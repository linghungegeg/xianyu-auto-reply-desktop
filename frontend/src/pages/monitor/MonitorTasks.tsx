/**
 * 闲鱼监控任务页面
 *
 * 功能：
 * 1. 监控任务列表（4 种类型）与筛选
 * 2. 新建/编辑/启停/删除任务
 * 3. 立即采集一次（验证配置）
 * 4. 展示最近执行结果与下次执行时间
 */
import { useCallback, useEffect, useState } from 'react'
import { motion } from 'framer-motion'
import { Play, Plus, RefreshCw, Trash2 } from 'lucide-react'
import {
  batchDeleteMonitorTasks,
  createMonitorTask,
  getMonitorTasks,
  runMonitorTask,
  updateMonitorTask,
  updateMonitorTaskStatus,
  MONITOR_TYPE_OPTIONS,
  type MonitorTask,
  type MonitorTaskPayload,
} from '@/api/monitor'
import { getAccountDetails } from '@/api/accounts'
import { formatAccountLabel } from '@/utils/accountDisplay'
import { ConfirmModal } from '@/components/common/ConfirmModal'
import { PaginationBar } from '@/components/common/PaginationBar'
import { PageLoading } from '@/components/common/Loading'
import { Select } from '@/components/common/Select'
import { useAuthStore } from '@/store/authStore'
import { useUIStore } from '@/store/uiStore'
import { getApiErrorMessage } from '@/utils/request'
import { MonitorTaskFormModal } from './MonitorTaskFormModal'

function formatDateTime(value?: string | null): string {
  if (!value) return '-'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString('zh-CN', { hour12: false })
}

function describeTarget(task: MonitorTask): string {
  if (task.monitor_type === 'seller') {
    return task.seller_nick || task.seller_id || task.keyword || '-'
  }
  return task.keyword || '-'
}

function describeRules(task: MonitorTask): string {
  const parts: string[] = []
  if (task.price_min !== null || task.price_max !== null) {
    const min = task.price_min !== null ? `¥${task.price_min}` : ''
    const max = task.price_max !== null ? `¥${task.price_max}` : ''
    parts.push(`价格 ${min}${min && max ? '~' : ''}${max}`)
  }
  if (task.region) parts.push(`地区 ${task.region}`)
  if (task.min_want_count) parts.push(`想要≥${task.min_want_count}`)
  if (task.include_keywords?.length) parts.push(`含 ${task.include_keywords.join('/')}`)
  if (task.exclude_keywords?.length) parts.push(`排除 ${task.exclude_keywords.join('/')}`)
  if (task.only_price_drop) parts.push('仅降价')
  return parts.length ? parts.join('，') : '无筛选（全部入库）'
}

export function MonitorTasks() {
  const { addToast } = useUIStore()
  const { isAuthenticated, token, _hasHydrated } = useAuthStore()

  const [loading, setLoading] = useState(true)
  const [tasks, setTasks] = useState<MonitorTask[]>([])
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(1)
  const [pageSize] = useState(20)
  const [typeFilter, setTypeFilter] = useState('')
  const [statusFilter, setStatusFilter] = useState('')

  const [accountOptions, setAccountOptions] = useState<Array<{ value: string; label: string }>>([])

  const [modalOpen, setModalOpen] = useState(false)
  const [modalMode, setModalMode] = useState<'create' | 'edit'>('create')
  const [editingTask, setEditingTask] = useState<MonitorTask | null>(null)
  const [saving, setSaving] = useState(false)

  const [runningId, setRunningId] = useState<number | null>(null)
  const [deleteConfirm, setDeleteConfirm] = useState<{ open: boolean; task: MonitorTask | null }>({ open: false, task: null })
  const [deleting, setDeleting] = useState(false)

  const loadTasks = useCallback(async (nextPage = page) => {
    if (!_hasHydrated || !isAuthenticated || !token) return
    try {
      setLoading(true)
      const data = await getMonitorTasks({
        page: nextPage,
        page_size: pageSize,
        monitor_type: typeFilter || undefined,
        is_enabled: statusFilter === '' ? undefined : statusFilter === 'enabled',
      })
      setTasks(data.items)
      setTotal(data.total)
      setPage(data.page)
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '加载监控任务失败') })
    } finally {
      setLoading(false)
    }
  }, [_hasHydrated, isAuthenticated, token, page, pageSize, typeFilter, statusFilter, addToast])

  const loadAccounts = useCallback(async () => {
    if (!_hasHydrated || !isAuthenticated || !token) return
    try {
      const accounts = await getAccountDetails()
      setAccountOptions(
        accounts.map((account) => ({
          value: account.id,
          label: formatAccountLabel(account),
        }))
      )
    } catch {
      // 账号加载失败不影响任务管理
    }
  }, [_hasHydrated, isAuthenticated, token])

  useEffect(() => {
    if (!_hasHydrated || !isAuthenticated || !token) return
    loadAccounts()
  }, [_hasHydrated, isAuthenticated, token, loadAccounts])

  useEffect(() => {
    loadTasks(1)
  }, [typeFilter, statusFilter]) // eslint-disable-line react-hooks/exhaustive-deps

  const handleSave = async (payload: MonitorTaskPayload) => {
    try {
      setSaving(true)
      const result = modalMode === 'create'
        ? await createMonitorTask(payload)
        : await updateMonitorTask(editingTask!.id, payload)
      if (!result.success) {
        throw new Error(result.message || '保存失败')
      }
      addToast({ type: 'success', message: result.message || '已保存' })
      setModalOpen(false)
      loadTasks(modalMode === 'create' ? 1 : page)
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '保存监控任务失败') })
    } finally {
      setSaving(false)
    }
  }

  const handleToggle = async (task: MonitorTask) => {
    try {
      const result = await updateMonitorTaskStatus(task.id, !task.is_enabled)
      if (!result.success) throw new Error(result.message)
      addToast({ type: 'success', message: result.message })
      loadTasks(page)
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '操作失败') })
    }
  }

  const handleRun = async (task: MonitorTask) => {
    try {
      setRunningId(task.id)
      const result = await runMonitorTask(task.id)
      if (!result.success) throw new Error(result.message || '采集失败')
      const data = result.data || {}
      addToast({
        type: 'success',
        message: `采集完成：${data.fetched_count ?? 0} 条，新增 ${data.new_count ?? 0}，命中 ${data.matched_count ?? 0}`,
      })
      loadTasks(page)
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '采集失败') })
    } finally {
      setRunningId(null)
    }
  }

  const handleDelete = async () => {
    if (!deleteConfirm.task) return
    try {
      setDeleting(true)
      const result = await batchDeleteMonitorTasks([deleteConfirm.task.id])
      if (!result.success) throw new Error(result.message)
      addToast({ type: 'success', message: result.message })
      setDeleteConfirm({ open: false, task: null })
      loadTasks(page)
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '删除失败') })
    } finally {
      setDeleting(false)
    }
  }

  const totalPages = Math.max(1, Math.ceil(total / pageSize))

  if (loading && tasks.length === 0) {
    return <PageLoading />
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="page-title">监控任务</h1>
          <p className="page-description">
            按关键词或卖家采集闲鱼商品，命中规则的商品会标记出来，全部数据自动入库
          </p>
        </div>
        <div className="flex gap-3">
          <button onClick={() => loadTasks(page)} disabled={loading} className="btn-ios-secondary">
            <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
            刷新
          </button>
          <button
            onClick={() => {
              setModalMode('create')
              setEditingTask(null)
              setModalOpen(true)
            }}
            className="btn-ios-primary"
          >
            <Plus className="w-4 h-4" />
            新建任务
          </button>
        </div>
      </div>

      {/* 筛选 */}
      <div className="vben-card">
        <div className="vben-card-body">
          <div className="flex flex-wrap items-end gap-4">
            <div className="input-group min-w-[180px]">
              <label className="input-label">监控类型</label>
              <Select
                value={typeFilter}
                onChange={setTypeFilter}
                options={[
                  { value: '', label: '全部类型' },
                  ...MONITOR_TYPE_OPTIONS.map((opt) => ({ value: opt.value, label: opt.label })),
                ]}
              />
            </div>
            <div className="input-group min-w-[160px]">
              <label className="input-label">状态</label>
              <Select
                value={statusFilter}
                onChange={setStatusFilter}
                options={[
                  { value: '', label: '全部状态' },
                  { value: 'enabled', label: '已启用' },
                  { value: 'disabled', label: '已停用' },
                ]}
              />
            </div>
          </div>
        </div>
      </div>

      {/* 任务列表 */}
      <div className="vben-card">
        <div className="vben-card-header">
          <h2 className="vben-card-title">任务列表</h2>
          <span className="badge-primary">{total} 个任务</span>
        </div>
        <div className="overflow-x-auto">
          <table className="table-ios">
            <thead>
              <tr>
                <th>任务名称</th>
                <th>类型</th>
                <th>监控对象</th>
                <th>筛选规则</th>
                <th>调度</th>
                <th>最近执行</th>
                <th>下次执行</th>
                <th>状态</th>
                <th className="text-right">操作</th>
              </tr>
            </thead>
            <tbody>
              {tasks.length === 0 ? (
                <tr>
                  <td colSpan={9} className="text-center py-8 text-slate-500 dark:text-slate-400">
                    暂无监控任务，点击右上角「新建任务」开始
                  </td>
                </tr>
              ) : (
                tasks.map((task) => (
                  <motion.tr key={task.id} initial={{ opacity: 0 }} animate={{ opacity: 1 }}>
                    <td className="font-medium text-slate-800 dark:text-slate-100">
                      {task.name}
                      {task.remark && (
                        <div className="text-xs text-slate-400 dark:text-slate-500">{task.remark}</div>
                      )}
                    </td>
                    <td>
                      <span className="text-xs px-2 py-1 rounded bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400">
                        {task.monitor_type_label}
                      </span>
                    </td>
                    <td className="text-slate-600 dark:text-slate-300">{describeTarget(task)}</td>
                    <td className="max-w-[240px] text-xs text-slate-500 dark:text-slate-400">
                      {describeRules(task)}
                    </td>
                    <td className="text-xs text-slate-500 dark:text-slate-400 whitespace-nowrap">
                      每 {task.interval_minutes} 分钟
                      {task.active_hours_start && task.active_hours_end && (
                        <div>{task.active_hours_start}-{task.active_hours_end}</div>
                      )}
                      {task.daily_max_runs > 0 && <div>日限 {task.daily_max_runs} 次</div>}
                    </td>
                    <td className="text-xs text-slate-500 dark:text-slate-400 whitespace-nowrap">
                      {formatDateTime(task.last_run_at)}
                      {task.today_run_count > 0 && (
                        <div>今日已跑 {task.today_run_count} 次</div>
                      )}
                    </td>
                    <td className="text-xs text-slate-500 dark:text-slate-400 whitespace-nowrap">
                      {task.is_enabled ? formatDateTime(task.next_run_at) : '-'}
                    </td>
                    <td>
                      <button
                        onClick={() => handleToggle(task)}
                        className={`text-xs px-2 py-1 rounded ${
                          task.is_enabled
                            ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-400'
                            : 'bg-slate-100 text-slate-600 dark:bg-slate-700 dark:text-slate-300'
                        }`}
                      >
                        {task.is_enabled ? '已启用' : '已停用'}
                      </button>
                    </td>
                    <td>
                      <div className="flex items-center justify-end gap-2">
                        <button
                          onClick={() => handleRun(task)}
                          disabled={runningId === task.id}
                          className="text-xs text-blue-600 hover:text-blue-700 disabled:opacity-50 dark:text-blue-400"
                          title="立即采集一次"
                        >
                          <Play className={`w-4 h-4 ${runningId === task.id ? 'animate-pulse' : ''}`} />
                        </button>
                        <button
                          onClick={() => {
                            setModalMode('edit')
                            setEditingTask(task)
                            setModalOpen(true)
                          }}
                          className="text-xs text-slate-600 hover:text-slate-800 dark:text-slate-300"
                        >
                          编辑
                        </button>
                        <button
                          onClick={() => setDeleteConfirm({ open: true, task })}
                          className="text-xs text-red-600 hover:text-red-700 dark:text-red-400"
                        >
                          <Trash2 className="w-4 h-4" />
                        </button>
                      </div>
                    </td>
                  </motion.tr>
                ))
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
            onPageChange={(nextPage) => loadTasks(nextPage)}
            bordered
          />
        )}
      </div>

      <MonitorTaskFormModal
        isOpen={modalOpen}
        mode={modalMode}
        task={editingTask}
        accountOptions={accountOptions}
        saving={saving}
        onClose={() => setModalOpen(false)}
        onSubmit={handleSave}
      />

      <ConfirmModal
        isOpen={deleteConfirm.open}
        title="删除监控任务"
        message={`确定要删除「${deleteConfirm.task?.name || ''}」吗？已采集的商品会保留，便于回看。`}
        confirmText="删除"
        cancelText="取消"
        type="danger"
        loading={deleting}
        onConfirm={handleDelete}
        onCancel={() => setDeleteConfirm({ open: false, task: null })}
      />
    </div>
  )
}
