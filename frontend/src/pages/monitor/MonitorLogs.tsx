/**
 * 监控执行日志页面
 *
 * 功能：
 * 1. 分页查看每次监控执行的采集/新增/更新/命中统计
 * 2. 按任务与状态筛选
 * 3. 查看失败原因（账号不可用、验证拦截、接口报错等）
 */
import { useCallback, useEffect, useState } from 'react'
import { RefreshCw } from 'lucide-react'
import { getMonitorLogs, getMonitorTaskOptions, type MonitorLog, type MonitorTaskOption } from '@/api/monitor'
import { PageLoading } from '@/components/common/Loading'
import { PaginationBar } from '@/components/common/PaginationBar'
import { Select } from '@/components/common/Select'
import { useAuthStore } from '@/store/authStore'
import { useUIStore } from '@/store/uiStore'
import { getApiErrorMessage } from '@/utils/request'

function formatDateTime(value?: string | null): string {
  if (!value) return '-'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString('zh-CN', { hour12: false })
}

const STATUS_LABELS: Record<string, { label: string; className: string }> = {
  success: { label: '成功', className: 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-400' },
  partial: { label: '部分成功', className: 'bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-400' },
  failed: { label: '失败', className: 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400' },
  skipped: { label: '跳过', className: 'bg-slate-100 text-slate-600 dark:bg-slate-700 dark:text-slate-300' },
}

export function MonitorLogs() {
  const { addToast } = useUIStore()
  const { isAuthenticated, token, _hasHydrated } = useAuthStore()

  const [loading, setLoading] = useState(true)
  const [logs, setLogs] = useState<MonitorLog[]>([])
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(1)
  const [pageSize] = useState(20)
  const [taskOptions, setTaskOptions] = useState<MonitorTaskOption[]>([])
  const [taskId, setTaskId] = useState('')
  const [statusFilter, setStatusFilter] = useState('')

  const loadLogs = useCallback(async (nextPage = page) => {
    if (!_hasHydrated || !isAuthenticated || !token) return
    try {
      setLoading(true)
      const data = await getMonitorLogs({
        page: nextPage,
        page_size: pageSize,
        task_id: taskId ? Number(taskId) : undefined,
        status: statusFilter || undefined,
      })
      setLogs(data.items)
      setTotal(data.total)
      setPage(data.page)
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '加载执行日志失败') })
    } finally {
      setLoading(false)
    }
  }, [_hasHydrated, isAuthenticated, token, page, pageSize, taskId, statusFilter, addToast])

  useEffect(() => {
    if (!_hasHydrated || !isAuthenticated || !token) return
    getMonitorTaskOptions().then(setTaskOptions).catch(() => setTaskOptions([]))
  }, [_hasHydrated, isAuthenticated, token])

  useEffect(() => {
    loadLogs(1)
  }, [taskId, statusFilter]) // eslint-disable-line react-hooks/exhaustive-deps

  const totalPages = Math.max(1, Math.ceil(total / pageSize))

  if (loading && logs.length === 0) {
    return <PageLoading />
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="page-title">执行日志</h1>
          <p className="page-description">每次监控采集的执行结果与失败原因</p>
        </div>
        <button onClick={() => loadLogs(page)} disabled={loading} className="btn-ios-secondary">
          <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
          刷新
        </button>
      </div>

      <div className="vben-card">
        <div className="vben-card-body">
          <div className="flex flex-wrap items-end gap-4">
            <div className="input-group min-w-[200px]">
              <label className="input-label">监控任务</label>
              <Select
                value={taskId}
                onChange={setTaskId}
                options={[
                  { value: '', label: '全部任务' },
                  ...taskOptions.map((opt) => ({ value: String(opt.value), label: opt.label })),
                ]}
              />
            </div>
            <div className="input-group min-w-[140px]">
              <label className="input-label">执行结果</label>
              <Select
                value={statusFilter}
                onChange={setStatusFilter}
                options={[
                  { value: '', label: '全部' },
                  { value: 'success', label: '成功' },
                  { value: 'failed', label: '失败' },
                ]}
              />
            </div>
          </div>
        </div>
      </div>

      <div className="vben-card">
        <div className="vben-card-header">
          <h2 className="vben-card-title">执行记录</h2>
          <span className="badge-primary">{total} 条</span>
        </div>
        <div className="overflow-x-auto">
          <table className="table-ios">
            <thead>
              <tr>
                <th>时间</th>
                <th>任务</th>
                <th>触发</th>
                <th>账号</th>
                <th>采集</th>
                <th>新增</th>
                <th>更新</th>
                <th>命中</th>
                <th>价格变化</th>
                <th>耗时</th>
                <th>结果</th>
              </tr>
            </thead>
            <tbody>
              {logs.length === 0 ? (
                <tr>
                  <td colSpan={11} className="text-center py-8 text-slate-500 dark:text-slate-400">
                    暂无执行记录
                  </td>
                </tr>
              ) : (
                logs.map((log) => {
                  const statusMeta = STATUS_LABELS[log.status] || STATUS_LABELS.success
                  return (
                    <tr key={log.id}>
                      <td className="text-xs text-slate-500 dark:text-slate-400 whitespace-nowrap">
                        {formatDateTime(log.created_at)}
                      </td>
                      <td className="text-slate-700 dark:text-slate-200">{log.task_name || '-'}</td>
                      <td className="text-xs text-slate-500 dark:text-slate-400">
                        {log.trigger_type === 'manual' ? '手动' : '定时'}
                      </td>
                      <td className="text-xs text-slate-500 dark:text-slate-400">
                        {log.account_id || '-'}
                      </td>
                      <td>{log.fetched_count}</td>
                      <td className="font-medium text-emerald-600 dark:text-emerald-400">{log.new_count}</td>
                      <td className="text-slate-600 dark:text-slate-300">{log.updated_count}</td>
                      <td className="text-blue-600 dark:text-blue-400">{log.matched_count}</td>
                      <td className="text-red-600 dark:text-red-400">
                        {log.price_changed_count > 0 ? log.price_changed_count : '-'}
                      </td>
                      <td className="text-xs text-slate-500 dark:text-slate-400">
                        {log.duration_ms !== null ? `${(log.duration_ms / 1000).toFixed(1)}s` : '-'}
                      </td>
                      <td>
                        <span className={`text-xs px-2 py-1 rounded ${statusMeta.className}`} title={log.error_message || ''}>
                          {statusMeta.label}
                        </span>
                        {log.error_message && (
                          <div className="mt-1 max-w-[200px] text-xs text-red-500 line-clamp-2" title={log.error_message}>
                            {log.error_message}
                          </div>
                        )}
                      </td>
                    </tr>
                  )
                })
              )}
            </tbody>
          </table>
        </div>

        {total > 0 && (
          <PaginationBar
            page={page}
            totalPages={totalPages}
            total={total}
            loading={loading}
            pageSize={pageSize}
            onPageChange={(nextPage) => loadLogs(nextPage)}
            bordered
          />
        )}
      </div>
    </div>
  )
}
