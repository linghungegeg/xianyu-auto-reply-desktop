/**
 * 客户端热更弹窗（强制更新）
 *
 * 流程：检查 → 下载（进度条）→ 应用 → 重启 → 完成
 * 全程用后端 /version/hotfix/status 轮询真实进度，不用前端估算值——
 * 估算值在慢网下会长时间停在某个百分比，用户会以为卡死。
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import { AlertCircle, CheckCircle2, Download, Loader2, RefreshCw } from 'lucide-react'

import {
  applyHotfix,
  checkHotfix,
  downloadHotfix,
  getCurrentVersion,
  getHotfixStatus,
  type HotfixAvailability,
  type HotfixStage,
} from '@/api/version'

interface HotfixUpdateModalProps {
  /** 服务器提供的最新版本信息（用于展示更新说明） */
  description?: string
  /** 关闭弹窗（仅在非强制模式下可用） */
  onClose?: () => void
  /** 是否强制更新（强制时不可关闭） */
  force?: boolean
}

/** 阶段到用户可读文案的映射 */
const STAGE_TEXT: Record<HotfixStage, string> = {
  idle: '准备中',
  downloading: '正在下载更新包',
  verifying: '正在校验完整性',
  ready: '等待应用更新',
  applying: '正在应用更新',
  restarting: '正在重启服务',
  done: '更新完成',
  failed: '更新失败',
}

function formatMB(bytes: number): string {
  if (!bytes || bytes <= 0) return '0.0MB'
  return `${(bytes / 1048576).toFixed(1)}MB`
}

export function HotfixUpdateModal({ description, onClose, force = false }: HotfixUpdateModalProps) {
  const [info, setInfo] = useState<HotfixAvailability | null>(null)
  const [stage, setStage] = useState<HotfixStage>('idle')
  const [percent, setPercent] = useState(0)
  const [downloaded, setDownloaded] = useState(0)
  const [total, setTotal] = useState(0)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [clientVersion, setClientVersion] = useState('')
  const pollTimer = useRef<number | null>(null)

  /** 拉一次状态；返回当前阶段，便于调用方决定是否继续轮询 */
  const refreshStatus = useCallback(async (): Promise<HotfixStage> => {
    try {
      const res = await getHotfixStatus()
      const data = res.data
      if (!data) return 'idle'
      setStage(data.stage)
      setPercent(data.percent || 0)
      setDownloaded(data.downloaded || 0)
      setTotal(data.total || 0)
      setMessage(data.message || '')
      setError(data.error || '')
      return data.stage
    } catch {
      return 'idle'
    }
  }, [])

  /** 轮询直到进入终态 */
  const startPolling = useCallback(() => {
    if (pollTimer.current) window.clearInterval(pollTimer.current)
    pollTimer.current = window.setInterval(async () => {
      const current = await refreshStatus()
      if (current === 'done' || current === 'failed') {
        if (pollTimer.current) {
          window.clearInterval(pollTimer.current)
          pollTimer.current = null
        }
      }
    }, 800)
  }, [refreshStatus])

  useEffect(() => {
    // 先取本机版本号：云端与服务端都读不到客户端版本，必须由客户端上报
    getCurrentVersion()
      .then(res => {
        const version = res.data?.version || ''
        setClientVersion(version)
        return checkHotfix(version)
      })
      .then(res => {
        if (res.data) {
          setInfo(res.data)
          if (res.data.error && !res.data.available) setError(res.data.error)
        }
      })
      .catch(() => setError('无法获取更新信息'))
    // 打开时先同步一次当前状态：可能上次已经下载好了
    void refreshStatus().then(current => {
      if (['downloading', 'verifying', 'applying', 'restarting'].includes(current)) startPolling()
    })
    return () => {
      if (pollTimer.current) window.clearInterval(pollTimer.current)
    }
  }, [refreshStatus, startPolling])

  const handleStart = async () => {
    setBusy(true)
    setError('')
    try {
      const res = await downloadHotfix(clientVersion)
      if (!res.success) {
        setError(res.message || '开始下载失败')
        return
      }
      setStage('downloading')
      startPolling()
    } catch (err) {
      setError(err instanceof Error ? err.message : '开始下载失败')
    } finally {
      setBusy(false)
    }
  }

  const handleApply = async () => {
    setBusy(true)
    setError('')
    try {
      const res = await applyHotfix()
      if (!res.success) {
        setError(res.message || '应用更新失败')
        return
      }
      setStage('applying')
      startPolling()
    } catch (err) {
      setError(err instanceof Error ? err.message : '应用更新失败')
    } finally {
      setBusy(false)
    }
  }

  const running = stage === 'downloading' || stage === 'verifying' || stage === 'applying' || stage === 'restarting'
  const isReady = stage === 'ready'
  const isDone = stage === 'done'
  const isFailed = stage === 'failed'

  return (
    <div className="modal-overlay">
      <div className="modal-content max-w-lg">
        <div className="modal-header">
          <h2 className="modal-title flex items-center gap-2">
            {isDone ? (
              <CheckCircle2 className="w-5 h-5 text-emerald-500" />
            ) : isFailed ? (
              <AlertCircle className="w-5 h-5 text-red-500" />
            ) : (
              <Download className="w-5 h-5 text-amber-500" />
            )}
            {isDone ? '更新完成' : isFailed ? '更新失败' : '发现新版本'}
          </h2>
          {!force && !running && onClose && (
            <button
              type="button"
              onClick={onClose}
              className="p-1 hover:bg-gray-100 dark:hover:bg-slate-700 rounded-lg"
            >
              ✕
            </button>
          )}
        </div>

        <div className="modal-body space-y-4">
          {/* 版本对比 */}
          {info && !isDone && (
            <div className="flex items-center justify-between p-4 bg-gradient-to-r from-amber-50 to-orange-50 dark:from-amber-900/20 dark:to-orange-900/20 rounded-lg">
              <div>
                <p className="text-sm text-slate-500 dark:text-slate-400">当前版本</p>
                <p className="text-lg font-bold text-slate-700 dark:text-slate-200">
                  v{info.current_version || '未知'}
                </p>
              </div>
              <div className="text-2xl text-slate-400">→</div>
              <div>
                <p className="text-sm text-slate-500 dark:text-slate-400">最新版本</p>
                <p className="text-lg font-bold text-emerald-600 dark:text-emerald-400">
                  v{info.remote_version || '—'}
                </p>
              </div>
            </div>
          )}

          {/* 更新说明 */}
          {description && !isDone && !running && (
            <div>
              <h3 className="text-sm font-medium text-slate-700 dark:text-slate-300 mb-2">更新内容：</h3>
              <ul className="space-y-1.5">
                {description
                  .split(/\r?\n/)
                  .map(line => line.trim())
                  .filter(Boolean)
                  .map((line, index) => (
                    <li key={index} className="flex items-start gap-2 text-sm text-slate-600 dark:text-slate-400">
                      <CheckCircle2 className="w-4 h-4 text-emerald-500 mt-0.5 flex-shrink-0" />
                      <span>{line}</span>
                    </li>
                  ))}
              </ul>
            </div>
          )}

          {/* 进度条 */}
          {(running || isReady || isFailed) && (
            <div className="space-y-2">
              <div className="flex items-center justify-between text-sm">
                <span className="text-slate-600 dark:text-slate-300 flex items-center gap-2">
                  {running && <Loader2 className="w-3.5 h-3.5 animate-spin text-blue-500" />}
                  {STAGE_TEXT[stage]}
                </span>
                {stage === 'downloading' && (
                  <span className="text-slate-500 dark:text-slate-400 tabular-nums">
                    {formatMB(downloaded)} / {total > 0 ? formatMB(total) : '未知'}
                  </span>
                )}
              </div>
              <div className="w-full h-2 bg-slate-200 dark:bg-slate-700 rounded-full overflow-hidden">
                <div
                  className={`h-full transition-all duration-300 ${
                    isFailed ? 'bg-red-500' : isDone ? 'bg-emerald-500' : 'bg-blue-500'
                  }`}
                  style={{ width: `${isFailed ? 100 : Math.min(100, Math.max(0, percent))}%` }}
                />
              </div>
              {percent > 0 && !isFailed && (
                <p className="text-xs text-slate-400 text-right tabular-nums">{percent.toFixed(0)}%</p>
              )}
            </div>
          )}

          {/* 提示信息 */}
          {message && !isFailed && (
            <p className="text-xs text-slate-500 dark:text-slate-400">{message}</p>
          )}

          {isDone && (
            <div className="p-3 bg-emerald-50 dark:bg-emerald-900/20 rounded-lg">
              <p className="text-sm text-emerald-700 dark:text-emerald-400">
                更新已完成验证，可以继续使用。
              </p>
            </div>
          )}

          {error && (
            <div className="p-3 bg-red-50 dark:bg-red-900/20 rounded-lg">
              <p className="text-sm text-red-600 dark:text-red-400">{error}</p>
            </div>
          )}

          {force && !isDone && (
            <p className="text-xs text-amber-600 dark:text-amber-400">
              本次更新包含重要修复，需更新后才能继续使用。
            </p>
          )}
        </div>

        <div className="modal-footer">
          {isDone ? (
            <button type="button" onClick={() => { onClose?.(); window.location.reload() }} className="btn-ios-primary">
              <RefreshCw className="w-4 h-4" />
              重新加载页面
            </button>
          ) : isReady ? (
            <button type="button" onClick={handleApply} disabled={busy} className="btn-ios-primary">
              {busy && <Loader2 className="w-4 h-4 animate-spin" />}
              立即应用并重启
            </button>
          ) : isFailed ? (
            <button type="button" onClick={handleStart} disabled={busy || !info?.available} className="btn-ios-primary">
              {busy && <Loader2 className="w-4 h-4 animate-spin" />}
              重试
            </button>
          ) : (
            <button
              type="button"
              onClick={handleStart}
              disabled={busy || running || !info?.available}
              className="btn-ios-primary"
            >
              {running ? <Loader2 className="w-4 h-4 animate-spin" /> : <Download className="w-4 h-4" />}
              {running ? '更新中...' : '立即更新'}
            </button>
          )}
        </div>
      </div>
    </div>
  )
}
