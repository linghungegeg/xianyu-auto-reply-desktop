/**
 * 云端加密快照备份服务（路线A：复用 user-settings 云存储）
 *
 * 结构（云端 user-settings，按用户天然隔离）：
 * - backup.snapshot.meta     明文元数据（时间/大小/分片数/校验和）
 * - backup.snapshot.preview  明文摘要（各表行数 + 前5条打码样本，admin 弹窗用）
 * - backup.snapshot.shard.N  加密分片（AES-GCM，40KB/片，云端 TEXT 列安全）
 */
import { get, post } from '@/utils/request'
import { getCloudUserSetting, getCloudUserSettingKeys, updateCloudUserSetting, deleteCloudUserSetting } from '@/api/settings'
import { encryptPayload, decryptPayload, getStoredBackupKeyB64, setupBackupKey, saveBackupKeyB64 } from '@/utils/backupCrypto'

const META_KEY = 'backup.snapshot.meta'
const PREVIEW_KEY = 'backup.snapshot.preview'
const KEY_SETTING = 'backup.snapshot.key'
const SHARD_PREFIX = 'backup.snapshot.shard.'
const HISTORY_META_PREFIX = 'backup.snapshot.meta.'
const HISTORY_PREVIEW_PREFIX = 'backup.snapshot.preview.'
const MAX_SNAPSHOTS = 5 // 最新指针 + 历史存档共保留 5 份
const SHARD_SIZE = 40 * 1024 // 密文 40KB/片（< 云端 TEXT 64KB 上限，余量约 24KB）

// 模块级同步锁：定时同步/退出前同步/手动同步共用，防止分片交叉写入
let syncing = false

export interface BackupMeta {
  snapshot_id: string
  created_at: string
  version: number
  shards: number
  size: number
  checksum: string
  tables: Record<string, number>
}

export interface BackupPreviewTable {
  table: string
  label: string
  count: number
  samples: Array<Record<string, unknown>>
}

export interface BackupPreview {
  snapshot_id: string
  created_at: string
  tables: BackupPreviewTable[]
}

export interface ExportResult {
  version: number
  exported_at: string
  tables: Record<string, Array<Record<string, unknown>>>
  preview: BackupPreviewTable[]
}

/** 本地后端导出快照 */
export const exportSnapshot = async (): Promise<ExportResult> => {
  return get<ExportResult>('/api/v1/backup/export')
}

/** 本地后端导入快照 */
export const importSnapshot = async (payload: { version: number; tables: Record<string, Array<Record<string, unknown>>> }): Promise<{ success: boolean; message: string }> => {
  const res = await post<{ success: boolean; message?: string }>('/api/v1/backup/import', { payload })
  return { success: Boolean(res?.success), message: res?.message ?? '' }
}

/** 读取云端备份元数据（可能不存在；单 key 拉取，避免全量下发大分片） */
export const getCloudBackupMeta = async (): Promise<BackupMeta | null> => {
  try {
    const item = await getCloudUserSetting(META_KEY)
    const raw = item?.value
    if (!raw) return null
    return JSON.parse(raw) as BackupMeta
  } catch {
    return null
  }
}

export const getCloudBackupPreview = async (): Promise<BackupPreview | null> => {
  try {
    const item = await getCloudUserSetting(PREVIEW_KEY)
    const raw = item?.value
    if (!raw) return null
    return JSON.parse(raw) as BackupPreview
  } catch {
    return null
  }
}

async function computeChecksum(text: string): Promise<string> {
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text))
  return Array.from(new Uint8Array(digest)).map((b) => b.toString(16).padStart(2, '0')).join('')
}

function chunkText(text: string, size: number): string[] {
  const chunks: string[] = []
  for (let i = 0; i < text.length; i += size) {
    chunks.push(text.slice(i, i + size))
  }
  return chunks
}

/**
 * 执行一次完整云端备份：导出 → 加密 → 分片上传 → meta/preview 上传 → 清理旧分片。
 * 返回成功与否与错误信息（不抛异常，供调用方提示）。
 */
export async function syncCloudBackup(): Promise<{ success: boolean; message: string }> {
  if (syncing) {
    return { success: false, message: '备份正在进行中' }
  }
  syncing = true
  try {
    return await doSyncCloudBackup()
  } finally {
    syncing = false
  }
}

async function doSyncCloudBackup(): Promise<{ success: boolean; message: string }> {
  // 本机没有密钥则自动生成（密钥随后会随快照上传云端）
  let keyB64 = getStoredBackupKeyB64()
  if (!keyB64) {
    keyB64 = await setupBackupKey()
  }
  if (!keyB64) {
    return { success: false, message: '备份密钥初始化失败' }
  }
  try {
    // 1. 本地导出（本地=源：增删改全量镜像，云端紧跟本地，不做空库拦截——
    //    用户删光账号时云端也必须删光；"换包先拉"由 backupSync 的恢复检查保证时序）
    const exported = await exportSnapshot()
    if (!exported?.tables) {
      return { success: false, message: '本地数据导出失败' }
    }
    const plaintext = JSON.stringify(exported)
    const checksum = await computeChecksum(plaintext)
    const snapshotId = `${Date.now()}-${Math.random().toString(36).slice(2, 10)}`

    // 2. 加密 + 分片（分片 key 带 snapshot_id，与历史快照隔离：失败不污染已有备份）
    const cipherText = await encryptPayload(plaintext, keyB64)
    const shards = chunkText(cipherText, SHARD_SIZE)

    // 3. 上传分片（本快照专属 key，历史快照分片不受影响；分批并发 5 片提高速度）
    for (let i = 0; i < shards.length; i += 5) {
      const batch = shards.slice(i, i + 5)
      const results = await Promise.all(batch.map((shard, j) =>
        updateCloudUserSetting(`${SHARD_PREFIX}${snapshotId}.${i + j}`, shard, '数据备份分片'),
      ))
      for (let j = 0; j < results.length; j++) {
        if (!results[j]?.success) {
          return { success: false, message: `备份分片 ${i + j + 1}/${shards.length} 上传失败` }
        }
      }
    }

    // 4. 把当前"最新快照"存档为历史快照（保留最近 5 份，最新坏掉可从历史找回）
    const currentMeta = await getCloudBackupMeta()
    if (currentMeta && currentMeta.snapshot_id !== snapshotId) {
      await updateCloudUserSetting(
        `${HISTORY_META_PREFIX}${currentMeta.snapshot_id}`,
        JSON.stringify(currentMeta),
        '数据备份历史快照元数据',
      )
      const currentPreview = await getCloudBackupPreview()
      if (currentPreview) {
        await updateCloudUserSetting(
          `${HISTORY_PREVIEW_PREFIX}${currentPreview.snapshot_id}`,
          JSON.stringify(currentPreview),
          '数据备份历史快照摘要',
        )
      }
    }

    // 5. 上传最新 meta、preview 与解密密钥（密钥明文存云端：换设备可恢复）
    const meta: BackupMeta = {
      snapshot_id: snapshotId,
      created_at: new Date().toISOString(),
      version: exported.version || 1,
      shards: shards.length,
      size: plaintext.length,
      checksum,
      tables: Object.fromEntries(Object.entries(exported.tables).map(([k, v]) => [k, Array.isArray(v) ? v.length : 0])),
    }
    await updateCloudUserSetting(META_KEY, JSON.stringify(meta), '数据备份元数据')
    const preview: BackupPreview = {
      snapshot_id: snapshotId,
      created_at: meta.created_at,
      tables: exported.preview || [],
    }
    await updateCloudUserSetting(PREVIEW_KEY, JSON.stringify(preview), '数据备份摘要')
    await updateCloudUserSetting(KEY_SETTING, keyB64, '数据备份解密密钥')

    // 6. 历史快照上限：最新指针 + 历史存档共保留 5 份，更老的删掉（连同其分片）。
    //    删除只发生在"本地成功推新快照之后"，云端永远比本地旧、不会比本地新——
    //    本地是源，删旧历史不影响本地数据。
    await pruneOldSnapshots()

    return { success: true, message: `备份成功（${meta.size} 字节，${shards.length} 片）` }
  } catch (err) {
    return { success: false, message: `备份失败: ${err instanceof Error ? err.message : String(err)}` }
  }
}

/** 历史快照超出上限时清理最旧的（含其分片与摘要），保留最近 MAX_SNAPSHOTS 份。 */
async function pruneOldSnapshots(): Promise<void> {
  try {
    const keys = await getCloudUserSettingKeys()
    const histMetaKeys = keys.filter((k) => k.startsWith(HISTORY_META_PREFIX))
    if (histMetaKeys.length <= MAX_SNAPSHOTS - 1) return
    const histList: Array<{ key: string; id: string; created: string }> = []
    for (const k of histMetaKeys) {
      const id = k.slice(HISTORY_META_PREFIX.length)
      let created = ''
      try {
        const item = await getCloudUserSetting(k)
        const m = item?.value ? JSON.parse(item.value) : null
        created = m?.created_at || ''
      } catch {
        // 解析失败按最旧处理
      }
      histList.push({ key: k, id, created })
    }
    histList.sort((a, b) => b.created.localeCompare(a.created))
    const stale = histList.slice(MAX_SNAPSHOTS - 1)
    for (const h of stale) {
      await deleteCloudUserSetting(h.key).catch(() => undefined)
      await deleteCloudUserSetting(`${HISTORY_PREVIEW_PREFIX}${h.id}`).catch(() => undefined)
      for (const k of keys) {
        if (k.startsWith(`${SHARD_PREFIX}${h.id}.`)) {
          await deleteCloudUserSetting(k).catch(() => undefined)
        }
      }
    }
  } catch {
    // 清理失败不影响本次备份；下次同步会重试
  }
}

/**
 * 从云端恢复：拉 meta/分片 → 拼接 → 校验 → 解密 → 本地导入。
 * 密钥优先用本机存储；换设备时从云端拉取解密密钥。
 */
export async function restoreCloudBackup(): Promise<{ success: boolean; message: string }> {
  let keyB64 = getStoredBackupKeyB64()
  try {
    const meta = await getCloudBackupMeta()
    if (!meta || !meta.shards) {
      return { success: false, message: '云端没有可用的备份' }
    }
    if (!keyB64) {
      keyB64 = (await getCloudUserSetting(KEY_SETTING))?.value ?? ''
      if (!keyB64) {
        return { success: false, message: '云端备份缺少解密密钥，无法恢复' }
      }
    }
    // 逐分片分页拉取（按 meta 指向的快照 id，与旧快照隔离）
    const snapshotId = meta.snapshot_id
    let cipherText = ''
    for (let i = 0; i < meta.shards; i++) {
      const shard = (await getCloudUserSetting(snapshotId ? `${SHARD_PREFIX}${snapshotId}.${i}` : `${SHARD_PREFIX}${i}`))?.value
      if (!shard) {
        return { success: false, message: `备份分片 ${i + 1} 缺失，无法恢复` }
      }
      cipherText += shard
    }
    const plaintext = await decryptPayload(cipherText, keyB64)
    // 解密成功说明这把密钥可用：立刻存本机，避免下次同步生成新密钥把历史快照锁死。
    saveBackupKeyB64(keyB64)
    const checksum = await computeChecksum(plaintext)
    if (meta.checksum && checksum !== meta.checksum) {
      return { success: false, message: '备份数据校验失败（可能已损坏或密钥不匹配）' }
    }
    const payload = JSON.parse(plaintext)
    return await importSnapshot(payload)
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err)
    if (/decrypt|AES|OperationError/i.test(msg)) {
      return { success: false, message: '解密失败：备份密钥不匹配，请检查云端备份完整性' }
    }
    return { success: false, message: `恢复失败: ${msg}` }
  }
}

/** 检测云端是否有备份（供自动恢复判断） */
export const hasCloudBackup = async (): Promise<boolean> => {
  const meta = await getCloudBackupMeta()
  return Boolean(meta && meta.shards > 0)
}
