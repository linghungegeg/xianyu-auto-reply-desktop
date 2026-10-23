/**
 * 用户云端数据弹窗（管理员查看用户缓存数据的摘要）
 *
 * 展示：备份状态、时间、大小、分片数、各业务表行数与样本（敏感内容已打码），
 * 只读摘要，不含加密分片内容。
 */
import { useEffect, useState } from 'react'
import { X, Loader2, Database, HardDrive, Clock, Layers, Inbox, Eye, EyeOff, AlertTriangle } from 'lucide-react'
import { ModalShell } from '@/components/common/ModalShell'
import { getUserBackupSummary, getUserBackupFull, getAdminBackupShard, type UserBackupSummary } from '@/api/admin'
import { decryptPayload } from '@/utils/backupCrypto'

interface Props {
  userId: number
  username: string
  onClose: () => void
}

function formatSize(bytes: number | undefined): string {
  if (!bytes || bytes <= 0) return '-'
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / 1024 / 1024).toFixed(2)} MB`
}

function formatTime(iso: string | undefined): string {
  if (!iso) return '-'
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString('zh-CN')
}

export function UserDataModal({ userId, username, onClose }: Props) {
  const [loading, setLoading] = useState(true)
  const [summary, setSummary] = useState<UserBackupSummary | null>(null)
  // 完整数据查看
  const [showFull, setShowFull] = useState(false)
  const [fullLoading, setFullLoading] = useState(false)
  const [fullError, setFullError] = useState('')
  const [fullTables, setFullTables] = useState<Array<{ table: string; label: string; rows: Array<Record<string, unknown>> }> | null>(null)
  const [expandedTables, setExpandedTables] = useState<Set<string>>(new Set())
  const [tablePages, setTablePages] = useState<Record<string, number>>({})
  const FULL_PAGE_SIZE = 50

  useEffect(() => {
    let cancelled = false
    void getUserBackupSummary(userId).then((data) => {
      if (cancelled) return
      setSummary(data)
      setLoading(false)
    })
    return () => {
      cancelled = true
    }
  }, [userId])

  const handleShowFull = async () => {
    setShowFull(true)
    setFullLoading(true)
    setFullError('')
    setFullTables(null)
    try {
      const full = await getUserBackupFull(userId)
      if (!full?.has_backup || !full.key || !full.total_shards) {
        setFullError('云端没有完整的备份数据')
        return
      }
      const snapshotId = full.meta?.snapshot_id || ''
      // 逐分片分页拉取（云端接口按片返回，避免单接口数 MB 数据）
      let cipherText = ''
      for (let i = 0; i < full.total_shards; i++) {
        const shard = await getAdminBackupShard(userId, snapshotId, i)
        const value = shard?.value
        if (!value) {
          setFullError(`备份分片 ${i + 1}/${full.total_shards} 缺失`)
          return
        }
        cipherText += value
      }
      const plaintext = await decryptPayload(cipherText, full.key)
      const payload = JSON.parse(plaintext)
      const tables = payload?.tables
      if (!tables || typeof tables !== 'object') {
        setFullError('备份数据解析失败')
        return
      }
      const labelMap: Record<string, string> = {}
      for (const t of summary?.['backup.snapshot.preview']?.parsed?.tables ?? []) {
        labelMap[t.table] = t.label
      }
      setFullTables(
        Object.entries(tables).map(([table, rows]) => ({
          table,
          label: labelMap[table] || table,
          rows: Array.isArray(rows) ? (rows as Array<Record<string, unknown>>) : [],
        })),
      )
    } catch (err) {
      setFullError(`解密失败: ${err instanceof Error ? err.message : String(err)}`)
    } finally {
      setFullLoading(false)
    }
  }

  const toggleTable = (table: string) => {
    setExpandedTables((prev) => {
      const next = new Set(prev)
      if (next.has(table)) next.delete(table)
      else next.add(table)
      return next
    })
  }

  const meta = summary?.['backup.snapshot.meta']?.parsed
  const preview = summary?.['backup.snapshot.preview']?.parsed
  const hasBackup = Boolean(meta && (meta.shards ?? 0) > 0)

  return (
    <ModalShell variant="css">
      <div className="modal-content max-w-2xl">
        <div className="modal-header">
          <h2 className="modal-title flex items-center gap-2">
            <Database className="w-5 h-5 text-blue-500" />
            用户数据 · {username}
          </h2>
          <button className="modal-close" onClick={onClose}><X className="w-5 h-5" /></button>
        </div>
        <div className="modal-body">
          {loading ? (
            <div className="flex items-center justify-center py-12">
              <Loader2 className="w-6 h-6 animate-spin text-blue-500" />
            </div>
          ) : !hasBackup ? (
            <div className="flex flex-col items-center justify-center py-12 text-slate-400 dark:text-slate-500">
              <Inbox className="w-12 h-12 mb-3 text-slate-300 dark:text-slate-600" />
              <p className="text-sm font-medium">该用户暂未在云端备份数据</p>
              <p className="text-xs mt-1">用户使用客户端并登录后会自动加密上传备份</p>
            </div>
          ) : (
            <div className="space-y-4">
              {/* 备份概况卡片 */}
              <div className="rounded-xl border border-blue-200 dark:border-blue-800 bg-blue-50 dark:bg-blue-900/20 p-4">
                <div className="flex items-center gap-2 text-blue-700 dark:text-blue-300 font-medium">
                  <span className="relative flex h-2.5 w-2.5">
                    <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-blue-400 opacity-75"></span>
                    <span className="relative inline-flex h-2.5 w-2.5 rounded-full bg-blue-500"></span>
                  </span>
                  云端备份正常
                </div>
                <div className="mt-3 grid grid-cols-2 sm:grid-cols-4 gap-3">
                  <div className="rounded-lg bg-white dark:bg-slate-800/60 p-3">
                    <div className="flex items-center gap-1.5 text-[11px] text-slate-400"><Clock className="w-3.5 h-3.5" />备份时间</div>
                    <div className="mt-1 text-sm font-medium text-slate-700 dark:text-slate-200 break-all">{formatTime(meta?.created_at)}</div>
                  </div>
                  <div className="rounded-lg bg-white dark:bg-slate-800/60 p-3">
                    <div className="flex items-center gap-1.5 text-[11px] text-slate-400"><HardDrive className="w-3.5 h-3.5" />数据大小</div>
                    <div className="mt-1 text-sm font-medium text-slate-700 dark:text-slate-200">{formatSize(meta?.size)}</div>
                  </div>
                  <div className="rounded-lg bg-white dark:bg-slate-800/60 p-3">
                    <div className="flex items-center gap-1.5 text-[11px] text-slate-400"><Layers className="w-3.5 h-3.5" />分片数</div>
                    <div className="mt-1 text-sm font-medium text-slate-700 dark:text-slate-200">{meta?.shards ?? '-'} 片</div>
                  </div>
                  <div className="rounded-lg bg-white dark:bg-slate-800/60 p-3">
                    <div className="flex items-center gap-1.5 text-[11px] text-slate-400"><Database className="w-3.5 h-3.5" />数据表</div>
                    <div className="mt-1 text-sm font-medium text-slate-700 dark:text-slate-200">{Object.keys(meta?.tables ?? {}).length} 张</div>
                  </div>
                </div>
              </div>

              {/* 各表摘要 */}
              <div>
                <h3 className="text-sm font-medium text-slate-700 dark:text-slate-300 mb-2">数据摘要</h3>
                <div className="overflow-hidden rounded-lg border border-slate-200 dark:border-slate-700">
                  <table className="w-full text-sm">
                    <thead className="bg-slate-50 dark:bg-slate-800/60">
                      <tr className="text-left text-xs text-slate-400 dark:text-slate-500">
                        <th className="px-3 py-2 font-medium">数据</th>
                        <th className="px-3 py-2 font-medium w-20 text-right">条数</th>
                        <th className="px-3 py-2 font-medium">内容示例（敏感信息已打码）</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                      {(preview?.tables ?? []).map((table) => (
                        <tr key={table.table}>
                          <td className="px-3 py-2 text-slate-700 dark:text-slate-200 whitespace-nowrap">{table.label}</td>
                          <td className="px-3 py-2 text-right font-medium text-blue-600 dark:text-blue-400 tabular-nums">{table.count}</td>
                          <td className="px-3 py-2 text-xs text-slate-500 dark:text-slate-400">
                            {table.samples?.length ? (
                              <div className="flex flex-wrap gap-1.5">
                                {table.samples.slice(0, 5).map((sample, i) => (
                                  <span key={i} className="inline-flex max-w-[180px] truncate rounded-md bg-slate-100 dark:bg-slate-800 px-2 py-0.5" title={JSON.stringify(sample)}>
                                    {Object.values(sample).filter((v) => v !== null && v !== undefined).join(' / ') || '-'}
                                  </span>
                                ))}
                              </div>
                            ) : (
                              <span className="text-slate-300 dark:text-slate-600">-</span>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>

              <p className="text-xs text-slate-400 dark:text-slate-500">
                以上为备份摘要（明文元数据）；实际数据以 AES-256 加密分片存储，管理员无法查看具体内容。
              </p>

              {/* 完整数据查看（管理员找回用户数据用） */}
              <div className="border-t border-slate-200 dark:border-slate-700 pt-4">
                {!showFull ? (
                  <button onClick={() => void handleShowFull()} className="btn-ios-secondary w-full">
                    <Eye className="w-4 h-4" />
                    查看完整数据（找回用户遗忘的账号密码/卡券内容）
                  </button>
                ) : fullLoading ? (
                  <div className="flex items-center justify-center gap-2 py-6 text-slate-400">
                    <Loader2 className="w-5 h-5 animate-spin text-blue-500" />
                    正在解密用户数据...
                  </div>
                ) : fullError ? (
                  <div className="flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-600 dark:border-red-800 dark:bg-red-900/20 dark:text-red-400">
                    <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
                    {fullError}
                  </div>
                ) : fullTables && (
                  <div className="space-y-2">
                    <p className="text-xs text-slate-500 dark:text-slate-400">
                      完整数据（共 {fullTables.reduce((acc, t) => acc + t.rows.length, 0)} 条记录，点击展开）：
                    </p>
                    {fullTables.map((table) => (
                      <div key={table.table} className="rounded-lg border border-slate-200 dark:border-slate-700 overflow-hidden">
                        <button
                          type="button"
                          onClick={() => toggleTable(table.table)}
                          className="flex w-full items-center justify-between px-3 py-2.5 text-sm font-medium text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800/60 transition-colors"
                        >
                          <span>
                            {table.label}
                            <span className="ml-2 text-xs font-normal text-slate-400">{table.rows.length} 条</span>
                          </span>
                          {expandedTables.has(table.table) ? <EyeOff className="w-4 h-4 text-slate-400" /> : <Eye className="w-4 h-4 text-slate-400" />}
                        </button>
                        {expandedTables.has(table.table) && (
                          <div className="max-h-80 overflow-auto border-t border-slate-100 dark:border-slate-800 bg-slate-50 dark:bg-slate-900/40">
                            <table className="w-full text-xs">
                              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                                {(() => {
                                  const page = tablePages[table.table] ?? 1
                                  const start = (page - 1) * FULL_PAGE_SIZE
                                  return table.rows.slice(start, start + FULL_PAGE_SIZE).map((row, i) => (
                                    <tr key={start + i} className="align-top">
                                      <td className="px-3 py-1.5 whitespace-nowrap text-slate-400 font-mono w-8">#{start + i + 1}</td>
                                      <td className="px-2 py-1.5 text-slate-700 dark:text-slate-200 break-all">
                                        <pre className="whitespace-pre-wrap font-mono leading-relaxed">{JSON.stringify(row, null, 2)}</pre>
                                      </td>
                                    </tr>
                                  ))
                                })()}
                              </tbody>
                            </table>
                            {table.rows.length > FULL_PAGE_SIZE && (() => {
                              const page = tablePages[table.table] ?? 1
                              const totalPages = Math.ceil(table.rows.length / FULL_PAGE_SIZE)
                              return (
                                <div className="flex items-center justify-center gap-2 border-t border-slate-100 dark:border-slate-800 px-3 py-2">
                                  <button
                                    type="button"
                                    disabled={page <= 1}
                                    onClick={() => setTablePages((prev) => ({ ...prev, [table.table]: page - 1 }))}
                                    className="px-2 py-1 rounded text-xs border border-slate-200 dark:border-slate-700 disabled:opacity-40 hover:bg-slate-100 dark:hover:bg-slate-800"
                                  >
                                    上一页
                                  </button>
                                  <span className="text-xs text-slate-500">{page} / {totalPages} 页</span>
                                  <button
                                    type="button"
                                    disabled={page >= totalPages}
                                    onClick={() => setTablePages((prev) => ({ ...prev, [table.table]: page + 1 }))}
                                    className="px-2 py-1 rounded text-xs border border-slate-200 dark:border-slate-700 disabled:opacity-40 hover:bg-slate-100 dark:hover:bg-slate-800"
                                  >
                                    下一页
                                  </button>
                                </div>
                              )
                            })()}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
        <div className="modal-footer">
          <button className="btn-ios-secondary" onClick={onClose}>关闭</button>
        </div>
      </div>
    </ModalShell>
  )
}
