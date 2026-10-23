/**
 * 云端备份自动同步服务（单例，全自动无手动步骤）
 *
 * - 启动后每 30 分钟自动加密备份一次
 * - 页面关闭前尽力备份一次
 * - 登录后若本地无账号数据且云端有备份，静默自动恢复（换设备零操作）
 */
import { syncCloudBackup, hasCloudBackup, restoreCloudBackup } from '@/api/cloudBackup'
import { useUIStore } from '@/store/uiStore'

const SYNC_INTERVAL_MS = 30 * 60 * 1000 // 30 分钟
const MIN_ACCOUNTS_FOR_SKIP = 0
const RESTORED_FLAG = 'xianyu_backup_restored_once'

let syncTimer: ReturnType<typeof setInterval> | null = null
let autoRestoreChecked = false
let lastSyncAt = 0

/** 数据变更后的即时同步（2 秒短防抖：连续写合并，增删后云端马上更新） */
let debounceTimer: ReturnType<typeof setTimeout> | null = null

export function scheduleDebouncedSync(delayMs = 2000): void {
  if (debounceTimer) clearTimeout(debounceTimer)
  debounceTimer = setTimeout(() => {
    debounceTimer = null
    void syncNow('变更同步', true)
  }, delayMs)
}

/** 窗口隐藏（最小化到托盘/切后台）时同步一次；退出前 beforeunload 再尽力补一次 */
let visibilityHandler: (() => void) | null = null

function onVisibilityChange(): void {
  if (document.hidden) {
    void syncNow('窗口隐藏同步', true)
  }
}

export function startBackupAutoSync(): void {
  if (syncTimer) return
  syncTimer = setInterval(() => {
    void syncNow('自动', true)
  }, SYNC_INTERVAL_MS)
  if (!visibilityHandler) {
    visibilityHandler = onVisibilityChange
    document.addEventListener('visibilitychange', visibilityHandler)
  }
}

export function stopBackupAutoSync(): void {
  if (syncTimer) {
    clearInterval(syncTimer)
    syncTimer = null
  }
  if (visibilityHandler) {
    document.removeEventListener('visibilitychange', visibilityHandler)
    visibilityHandler = null
  }
  teardownBeforeUnloadSync()
}

export async function syncNow(reason = '手动', silent = false): Promise<{ success: boolean; message: string }> {
  // 时序保护（唯一一道）：本会话首次同步前先做"换包/换设备恢复检查"——
  // 本地业务数据为空且云端有备份时，先把云端拉回本地，恢复完成前绝不推。
  // 恢复检查通过后（或云端无备份），本地=源：增删改全量镜像推云端，本地删光云端也删光。
  if (!autoRestoreChecked) {
    try {
      await autoRestoreIfNeeded()
    } catch {
      // 恢复检查异常：继续允许同步（本地=源），避免同步被永久卡死
    }
  }
  const result = await syncCloudBackup()
  if (result.success) {
    lastSyncAt = Date.now()
    if (!silent) {
      useUIStore.getState().addToast({ type: 'success', message: `${reason}备份完成` })
    }
  } else if (!silent) {
    useUIStore.getState().addToast({ type: 'error', message: result.message })
  }
  return result
}

export function getLastSyncAt(): number {
  return lastSyncAt
}

/**
 * 登录后调用一次：本地没有任何闲鱼账号数据且云端有备份时，静默自动恢复。
 * 全程无确认步骤；恢复成功提示并刷新页面。
 */
export async function autoRestoreIfNeeded(): Promise<void> {
  if (autoRestoreChecked) return
  autoRestoreChecked = true
  // 本会话已恢复过（刷新后 sessionStorage 仍在），避免恢复→刷新死循环
  try {
    if (sessionStorage.getItem(RESTORED_FLAG)) return
  } catch {
    // 忽略
  }
  try {
    const hasBackup = await hasCloudBackup()
    if (!hasBackup) return
    const localRows = await countLocalRows()
    // 本地有任何备份表数据（>0）或探测失败（<0 未知状态）都不自动恢复，防止误覆盖
    if (localRows !== MIN_ACCOUNTS_FOR_SKIP) return
    const result = await restoreCloudBackup()
    if (result.success) {
      try {
        sessionStorage.setItem(RESTORED_FLAG, '1')
      } catch {
        // 忽略
      }
      useUIStore.getState().addToast({ type: 'success', message: '已自动从云端恢复数据，即将刷新页面' })
      setTimeout(() => window.location.reload(), 1200)
    } else {
      useUIStore.getState().addToast({ type: 'error', message: `云端数据自动恢复失败：${result.message}` })
    }
  } catch {
    // 静默失败，不影响使用
  }
}

/** 轻量判断本地业务数据是否为空：只看核心表（账号/卡券/商品/素材）行数。
 * 0=空设备可自动恢复；-1=探测失败跳过。
 * 历史事故：total_rows 含系统预置地址 155 行，把空库误判成"有数据"，跳过恢复还上传空快照。 */
async function countLocalRows(): Promise<number> {
  try {
    const { get } = await import('@/utils/request')
    const data = await get<{ core_rows?: number; total_rows?: number }>('/api/v1/backup/status')
    const core = data?.core_rows
    if (typeof core === 'number') return core
    return typeof data?.total_rows === 'number' ? data.total_rows : -1
  } catch {
    // 探测失败返回 -1（未知状态），调用方会跳过自动恢复避免误覆盖
    return -1
  }
}

/** 页面关闭前尽力备份（best-effort：浏览器卸载时异步请求可能被中断，主保障是30分钟定时同步） */
let beforeUnloadHandler: (() => void) | null = null

export function setupBeforeUnloadSync(): void {
  if (beforeUnloadHandler) return
  beforeUnloadHandler = () => {
    // 与定时同步共用 syncCloudBackup 内部锁，防止并发分片交叉写入
    void syncCloudBackup().catch(() => undefined)
  }
  window.addEventListener('beforeunload', beforeUnloadHandler)
}

export function teardownBeforeUnloadSync(): void {
  if (beforeUnloadHandler) {
    window.removeEventListener('beforeunload', beforeUnloadHandler)
    beforeUnloadHandler = null
  }
}
