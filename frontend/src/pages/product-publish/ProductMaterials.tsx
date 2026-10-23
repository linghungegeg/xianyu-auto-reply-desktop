/**
 * 商品素材库页面
 *
 * 功能：
 * 1. 分页展示所有商品素材
 * 2. 新建/编辑/删除素材
 * 3. 筛选（标题、分类、成色）
 * 4. 勾选批量删除
 * 5. 素材用于单品发布和批量发布
 */
import { useState, useEffect } from 'react'
import { motion } from 'framer-motion'
import { Plus, Pencil, Trash2, RefreshCw, Image, ChevronLeft, ChevronRight, Search, X, Send, Clock, Loader2 } from 'lucide-react'
import { useUIStore } from '@/store/uiStore'
import { useAuthStore } from '@/store/authStore'
import { useBatchDelete } from '@/hooks/useBatchDelete'
import { cancelScheduledPublish, createScheduledPublish, getMaterials, deleteMaterial, batchDeleteMaterials, listScheduledPublish, pauseScheduledPublish, publishMaterial, retryScheduledPublish, type ProductMaterial, type ScheduledPublishTask } from '@/api/productPublish'
import { getAccountDetails } from '@/api/accounts'
import { formatAccountLabel } from '@/utils/accountDisplay'
import { formatSkuSpecText } from '@/utils/skuFormat'
import { PageLoading } from '@/components/common/Loading'
import { ConfirmModal } from '@/components/common/ConfirmModal'
import { MaterialFormModal } from './MaterialFormModal'

const CATEGORIES = ['数码家电', '服饰鞋包', '家居日用', '图书音像', '美妆个护', '母婴用品', '运动户外', '食品生鲜', '虚拟商品', '其他']
const CONDITIONS = ['全新', '99新', '95新', '9成新', '8成新', '7成新以下']

/** 搬家采集的分类是闲鱼数字 ID（发布时正是作为 catId 使用），标注出来避免被当成乱码。 */
function formatCategoryLabel(category: string | null | undefined): string {
  const value = String(category ?? '').trim()
  if (!value) return '-'
  return /^\d+$/.test(value) ? `闲鱼分类 ${value}` : value
}

export function ProductMaterials() {
  const { addToast } = useUIStore()
  const { user } = useAuthStore()
  const isAdmin = Boolean(user?.is_admin)
  const [loading, setLoading] = useState(true)
  const [tableLoading, setTableLoading] = useState(false)
  const [materials, setMaterials] = useState<ProductMaterial[]>([])
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(20)
  const [totalPages, setTotalPages] = useState(0)
  const [showModal, setShowModal] = useState(false)
  const [editTarget, setEditTarget] = useState<ProductMaterial | null>(null)
  const [deleteConfirm, setDeleteConfirm] = useState<{ open: boolean; item: ProductMaterial | null }>({ open: false, item: null })
  const [deleting, setDeleting] = useState(false)
  const [accounts, setAccounts] = useState<any[]>([])
  const [publishTarget, setPublishTarget] = useState<ProductMaterial | null>(null)
  const [publishAccountId, setPublishAccountId] = useState('')
  const [publishAt, setPublishAt] = useState('')
  const [publishSubmitting, setPublishSubmitting] = useState(false)
  const [showScheduledTasks, setShowScheduledTasks] = useState(false)
  const [scheduledTasks, setScheduledTasks] = useState<ScheduledPublishTask[]>([])
  const [scheduledTasksLoading, setScheduledTasksLoading] = useState(false)
  const [scheduledTaskActionId, setScheduledTaskActionId] = useState<number | null>(null)

  // 筛选状态
  const [filterTitle, setFilterTitle] = useState('')
  const [filterCategory, setFilterCategory] = useState('')
  const [filterCondition, setFilterCondition] = useState('')

  // 批量删除（useBatchDelete hook 统一四件套；选中集随翻页裁剪保持原语义）
  const batch = useBatchDelete<number>({
    deleteApi: batchDeleteMaterials,
    onDeleted: (count) => {
      addToast({ type: 'success', message: `成功删除 ${count} 条素材` })
      load(page, pageSize)
    },
    onError: () => addToast({ type: 'error', message: '批量删除失败，请重试' }),
  })

  /** 加载素材列表 */
  const load = async (p = page, size = pageSize) => {
    setTableLoading(true)
    try {
      const filters: { title?: string; category?: string; condition?: string } = {}
      if (filterTitle.trim()) filters.title = filterTitle.trim()
      if (filterCategory) filters.category = filterCategory
      if (filterCondition) filters.condition = filterCondition
      const res = await getMaterials(p, size, Object.keys(filters).length > 0 ? filters : undefined)
      if (res.success) {
        setMaterials(res.data.list)
        setTotal(res.data.total)
        setTotalPages(res.data.total_pages)
        // 清除不在当前页的选中项
        batch.pruneTo(res.data.list.map(m => m.id))
      } else {
        addToast({ type: 'error', message: res.message || '加载失败' })
      }
    } catch {
      addToast({ type: 'error', message: '网络错误，请重试' })
    } finally {
      setLoading(false)
      setTableLoading(false)
    }
  }

  useEffect(() => { load(page, pageSize) }, [page, pageSize])

  useEffect(() => {
    getAccountDetails().then(setAccounts).catch(() => setAccounts([]))
  }, [])

  const loadScheduledTasks = async () => {
    setScheduledTasksLoading(true)
    try {
      const result = await listScheduledPublish()
      if (result.success) {
        setScheduledTasks(result.data?.list || [])
      } else {
        addToast({ type: 'error', message: result.message || '加载定时发布任务失败' })
      }
    } catch {
      addToast({ type: 'error', message: '加载定时发布任务失败' })
    } finally {
      setScheduledTasksLoading(false)
    }
  }

  const openScheduledTasks = () => {
    setShowScheduledTasks(true)
    void loadScheduledTasks()
  }

  const runScheduledTaskAction = async (task: ScheduledPublishTask, action: 'pause' | 'cancel' | 'retry') => {
    setScheduledTaskActionId(task.id)
    try {
      const result = action === 'pause'
        ? await pauseScheduledPublish(task.id)
        : action === 'cancel'
          ? await cancelScheduledPublish(task.id)
          : await retryScheduledPublish(task.id)
      if (result.success) {
        addToast({ type: 'success', message: result.message || '任务状态已更新' })
        await loadScheduledTasks()
      } else {
        addToast({ type: 'error', message: result.message || '任务状态更新失败' })
      }
    } catch {
      addToast({ type: 'error', message: '任务状态更新失败' })
    } finally {
      setScheduledTaskActionId(null)
    }
  }

  const openPublishDialog = (material: ProductMaterial) => {
    setPublishTarget(material)
    setPublishAccountId(accounts[0]?.id || '')
    setPublishAt('')
  }

  const submitMaterialPublish = async () => {
    if (!publishTarget || !publishAccountId) {
      addToast({ type: 'warning', message: '请选择发布账号' })
      return
    }
    setPublishSubmitting(true)
    try {
      const result = publishAt
        ? await createScheduledPublish({
            account_id: publishAccountId,
            material_id: publishTarget.id,
            scheduled_at: new Date(publishAt).toISOString(),
          })
        : await publishMaterial(publishTarget.id, publishAccountId)
      addToast({
        type: result.success ? 'success' : 'warning',
        message: result.message || (publishAt ? '定时发布任务已创建' : '发布请求已提交'),
      })
      if (result.success) setPublishTarget(null)
    } catch {
      addToast({ type: 'error', message: publishAt ? '创建定时发布任务失败' : '提交发布失败' })
    } finally {
      setPublishSubmitting(false)
    }
  }

  /** 执行筛选 */
  const handleFilter = () => {
    setPage(1)
    batch.clearSelection()
    load(1, pageSize)
  }

  /** 重置筛选 */
  const handleResetFilter = () => {
    setFilterTitle('')
    setFilterCategory('')
    setFilterCondition('')
    setPage(1)
    batch.clearSelection()
    // 直接用空筛选加载
    setTableLoading(true)
    getMaterials(1, pageSize).then(res => {
      if (res.success) {
        setMaterials(res.data.list)
        setTotal(res.data.total)
        setTotalPages(res.data.total_pages)
        batch.clearSelection()
      }
    }).catch(() => {
      addToast({ type: 'error', message: '加载失败' })
    }).finally(() => {
      setLoading(false)
      setTableLoading(false)
    })
  }

  /** 确认删除单条 */
  const handleConfirmDelete = async () => {
    if (!deleteConfirm.item) return
    setDeleting(true)
    try {
      const res = await deleteMaterial(deleteConfirm.item.id)
      if (res.success) {
        addToast({ type: 'success', message: '删除成功' })
        setDeleteConfirm({ open: false, item: null })
        if (batch.selectedIds.has(deleteConfirm.item!.id)) {
          batch.toggleSelect(deleteConfirm.item!.id)
        }
        load(page, pageSize)
      } else {
        addToast({ type: 'error', message: res.message || '删除失败' })
      }
    } catch {
      addToast({ type: 'error', message: '删除失败，请重试' })
    } finally {
      setDeleting(false)
    }
  }

  /** 全选/取消全选当前页 */
  const handleSelectAll = () => {
    if (materials.length === 0) return
    batch.toggleSelectAll(materials.map(m => m.id))
  }

  /** 切换单条选中 */
  const toggleSelect = (id: number) => {
    batch.toggleSelect(id)
  }

  const allCurrentSelected = materials.length > 0 && materials.every(m => batch.selectedIds.has(m.id))

  const handlePageSizeChange = (size: number) => { setPageSize(size); setPage(1) }

  if (loading) return <PageLoading />

  return (
    <div className="space-y-3 sm:space-y-4">
      {/* 标题栏 */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h1 className="page-title">商品素材库</h1>
          <p className="page-description">管理商品素材，用于单品发布和批量发布</p>
        </div>
        <div className="flex gap-2">
          {batch.selectedIds.size > 0 && (
            <button className="btn-ios-danger" onClick={() => batch.requestDelete()}>
              <Trash2 className="w-4 h-4" />批量删除 ({batch.selectedIds.size})
            </button>
          )}
          <button className="btn-ios-secondary" onClick={() => load(page, pageSize)} disabled={tableLoading}>
            <RefreshCw className={`w-4 h-4 ${tableLoading ? 'animate-spin' : ''}`} />刷新
          </button>
          <button className="btn-ios-secondary" onClick={openScheduledTasks}>
            <Clock className="w-4 h-4" />定时任务
          </button>
          <button className="btn-ios-primary" onClick={() => { setEditTarget(null); setShowModal(true) }}>
            <Plus className="w-4 h-4" />新建素材
          </button>
        </div>
      </div>

      {/* 筛选栏 */}
      <div className="vben-card">
        <div className="vben-card-body py-3 px-4">
          <div className="flex flex-wrap items-center gap-3">
            <div className="flex items-center gap-2">
              <input
                className="input-ios w-48"
                placeholder="搜索标题..."
                value={filterTitle}
                onChange={e => setFilterTitle(e.target.value)}
                onKeyDown={e => e.key === 'Enter' && handleFilter()}
              />
            </div>
            <select
              className="input-ios w-32"
              value={filterCategory}
              onChange={e => { setFilterCategory(e.target.value); }}
            >
              <option value="">全部分类</option>
              {CATEGORIES.map(c => <option key={c} value={c}>{c}</option>)}
            </select>
            <select
              className="input-ios w-28"
              value={filterCondition}
              onChange={e => { setFilterCondition(e.target.value); }}
            >
              <option value="">全部成色</option>
              {CONDITIONS.map(c => <option key={c} value={c}>{c}</option>)}
            </select>
            <button className="btn-ios-primary btn-sm" onClick={handleFilter}>
              <Search className="w-3.5 h-3.5" />筛选
            </button>
            {(filterTitle || filterCategory || filterCondition) && (
              <button className="btn-ios-secondary btn-sm" onClick={handleResetFilter}>
                <X className="w-3.5 h-3.5" />重置
              </button>
            )}
          </div>
        </div>
      </div>

      {/* 表格卡片 */}
      <motion.div
        initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }}
        className="vben-card flex flex-col"
        style={{ height: 'calc(100vh - 280px)', minHeight: '400px' }}
      >
        <div className="vben-card-header">
          <h2 className="vben-card-title"><Image className="w-4 h-4" />素材列表</h2>
          <span className="badge-primary">共 {total} 条</span>
        </div>
        <div className="flex-1 overflow-x-auto overflow-y-auto">
          <table className="table-ios">
            <thead className="sticky top-0 bg-white dark:bg-slate-800 z-10">
              <tr>
                <th className="w-10">
                  <input
                    type="checkbox"
                    checked={allCurrentSelected}
                    onChange={handleSelectAll}
                    className="w-4 h-4 rounded border-slate-300 text-blue-600 focus:ring-blue-500"
                  />
                </th>
                {isAdmin && <th>所属用户</th>}
                <th>标题</th>
                <th>价格</th>
                <th>分类</th>
                <th>成色</th>
                <th>规格</th>
                <th>图片</th>
                <th>创建时间</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              {tableLoading ? (
                <tr><td colSpan={isAdmin ? 10 : 9} className="text-center py-12">
                  <RefreshCw className="w-6 h-6 animate-spin text-blue-500 mx-auto" />
                </td></tr>
              ) : materials.length === 0 ? (
                <tr><td colSpan={isAdmin ? 10 : 9} className="text-center py-12 text-slate-400">
                  <div className="flex flex-col items-center gap-2">
                    <Image className="w-12 h-12 text-slate-300" />
                    <p>暂无素材，点击「新建素材」添加</p>
                  </div>
                </td></tr>
              ) : materials.map(m => (
                <tr key={m.id} className={batch.selectedIds.has(m.id) ? 'bg-blue-50 dark:bg-blue-900/10' : ''}>
                  <td>
                    <input
                      type="checkbox"
                      checked={batch.selectedIds.has(m.id)}
                      onChange={() => toggleSelect(m.id)}
                      className="w-4 h-4 rounded border-slate-300 text-blue-600 focus:ring-blue-500"
                    />
                  </td>
                  {isAdmin && (
                    <td className="text-sm text-slate-600 dark:text-slate-400 whitespace-nowrap">
                      {m.username || '-'}
                    </td>
                  )}
                  <td className="max-w-[200px]">
                    <span className="truncate block font-medium text-slate-800 dark:text-slate-100" title={m.title}>{m.title}</span>
                  </td>
                  <td>
                    <span className="text-amber-600 font-medium">{m.price}</span>
                    {m.original_price && (
                      <span className="text-xs text-slate-400 line-through ml-1">{m.original_price}</span>
                    )}
                  </td>
                  <td className="text-slate-500">{formatCategoryLabel(m.category)}</td>
                  <td><span className="badge-gray">{m.condition}</span></td>
                  <td className="max-w-[220px]">
                    {formatSkuSpecText(m.sku_config) ? (
                      <span className="text-xs text-slate-600 dark:text-slate-300 block truncate" title={formatSkuSpecText(m.sku_config)}>
                        {formatSkuSpecText(m.sku_config)}
                      </span>
                    ) : (
                      <span className="text-xs text-slate-400">-</span>
                    )}
                  </td>
                  <td><span className="badge-info">{(m.images || []).length} 张</span></td>
                  <td className="text-sm text-slate-500 whitespace-nowrap">
                    {m.created_at ? new Date(m.created_at).toLocaleString('zh-CN', { year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit' }) : '-'}
                  </td>
                  <td>
                    <div className="table-actions">
                      <button className="table-action-btn" title="编辑"
                        onClick={() => { setEditTarget(m); setShowModal(true) }}>
                        <Pencil className="w-4 h-4 text-blue-500" />
                      </button>
                      <button className="table-action-btn" title="立即发布或定时发布"
                        onClick={() => openPublishDialog(m)}>
                        <Send className="w-4 h-4 text-emerald-500" />
                      </button>
                      <button className="table-action-btn" title="删除"
                        onClick={() => setDeleteConfirm({ open: true, item: m })}>
                        <Trash2 className="w-4 h-4 text-red-500" />
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        {/* 分页 */}
        {total > 0 && (
          <div className="flex-shrink-0 flex flex-col sm:flex-row items-center justify-between px-4 py-3 border-t border-slate-200 dark:border-slate-700 gap-3">
            <div className="flex items-center gap-2 text-sm text-slate-500">
              <span>每页</span>
              <select value={pageSize} onChange={e => handlePageSizeChange(Number(e.target.value))}
                className="px-2 py-1 border border-slate-300 dark:border-slate-600 rounded-md bg-white dark:bg-slate-800 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500">
                <option value={10}>10 条</option>
                <option value={20}>20 条</option>
                <option value={50}>50 条</option>
                <option value={100}>100 条</option>
              </select>
              <span>共 {total} 条</span>
            </div>
            <div className="flex items-center gap-2">
              <span className="text-sm text-slate-500">第 {page} / {totalPages} 页</span>
              <button onClick={() => setPage(p => p - 1)} disabled={page <= 1 || tableLoading}
                className="p-2 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-700 disabled:opacity-50 disabled:cursor-not-allowed transition-colors">
                <ChevronLeft className="w-4 h-4" />
              </button>
              <button onClick={() => setPage(p => p + 1)} disabled={page >= totalPages || tableLoading}
                className="p-2 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-700 disabled:opacity-50 disabled:cursor-not-allowed transition-colors">
                <ChevronRight className="w-4 h-4" />
              </button>
            </div>
          </div>
        )}
      </motion.div>

      {/* 新建/编辑弹窗 */}
      {showModal && (
        <MaterialFormModal
          initial={editTarget}
          onClose={() => setShowModal(false)}
          onSaved={() => { setShowModal(false); load(page, pageSize) }}
        />
      )}

      {publishTarget && (
        <div className="modal-overlay">
          <div className="modal-content max-w-md">
            <div className="modal-header">
              <h2 className="modal-title">发布商品</h2>
              <button className="modal-close" onClick={() => setPublishTarget(null)} disabled={publishSubmitting}>
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="modal-body space-y-4">
              <p className="text-sm text-slate-600 dark:text-slate-300 truncate" title={publishTarget.title}>{publishTarget.title}</p>
              <div className="input-group">
                <label className="input-label">发布账号</label>
                <select className="input-ios" value={publishAccountId} onChange={e => setPublishAccountId(e.target.value)}>
                  <option value="">请选择账号</option>
                  {accounts.map(account => (
                    <option key={account.id} value={account.id}>{formatAccountLabel(account)}</option>
                  ))}
                </select>
              </div>
              <div className="input-group">
                <label className="input-label">发布时间（留空立即发布）</label>
                <input type="datetime-local" className="input-ios" value={publishAt} onChange={e => setPublishAt(e.target.value)} />
              </div>
            </div>
            <div className="modal-footer">
              <button className="btn-ios-secondary" onClick={() => setPublishTarget(null)} disabled={publishSubmitting}>取消</button>
              <button className="btn-ios-primary" onClick={submitMaterialPublish} disabled={publishSubmitting}>
                {publishSubmitting ? <Loader2 className="w-4 h-4 animate-spin" /> : publishAt ? <Clock className="w-4 h-4" /> : <Send className="w-4 h-4" />}
                {publishAt ? '创建定时任务' : '立即发布'}
              </button>
            </div>
          </div>
        </div>
      )}

      {showScheduledTasks && (
        <div className="modal-overlay">
          <div className="modal-content max-w-3xl">
            <div className="modal-header">
              <h2 className="modal-title">定时发布任务</h2>
              <button className="modal-close" onClick={() => setShowScheduledTasks(false)} disabled={scheduledTaskActionId !== null}>
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="modal-body max-h-[55vh] overflow-auto">
              {scheduledTasksLoading ? (
                <div className="py-10 flex justify-center"><Loader2 className="w-5 h-5 animate-spin" /></div>
              ) : scheduledTasks.length === 0 ? (
                <div className="py-10 text-center text-slate-400">暂无定时发布任务</div>
              ) : (
                <table className="table-ios text-sm">
                  <thead><tr><th>素材</th><th>账号</th><th>计划时间</th><th>状态</th><th>尝试</th><th>操作</th></tr></thead>
                  <tbody>{scheduledTasks.map(task => (
                    <tr key={task.id}>
                      <td>#{task.material_id}</td>
                      <td>{task.account_id}</td>
                      <td>{task.scheduled_at ? new Date(task.scheduled_at).toLocaleString() : '-'}</td>
                      <td>{task.status === 'manual_required' ? '待人工完成' : task.status}</td>
                      <td>{task.attempt_count}/{task.max_attempts}</td>
                      <td><div className="flex gap-2">
                        {task.status === 'pending' && <button className="text-amber-600" onClick={() => runScheduledTaskAction(task, 'pause')} disabled={scheduledTaskActionId === task.id}>暂停</button>}
                        {['pending', 'paused', 'failed'].includes(task.status) && <button className="text-red-600" onClick={() => runScheduledTaskAction(task, 'cancel')} disabled={scheduledTaskActionId === task.id}>取消</button>}
                        {['paused', 'failed'].includes(task.status) && task.attempt_count < task.max_attempts && <button className="text-blue-600" onClick={() => runScheduledTaskAction(task, 'retry')} disabled={scheduledTaskActionId === task.id}>重试</button>}
                      </div></td>
                    </tr>
                  ))}</tbody>
                </table>
              )}
            </div>
            <div className="modal-footer">
              <button className="btn-ios-secondary" onClick={() => void loadScheduledTasks()} disabled={scheduledTasksLoading}><RefreshCw className="w-4 h-4" />刷新</button>
              <button className="btn-ios-primary" onClick={() => setShowScheduledTasks(false)} disabled={scheduledTaskActionId !== null}>关闭</button>
            </div>
          </div>
        </div>
      )}

      {/* 删除确认弹窗 */}
      <ConfirmModal
        isOpen={deleteConfirm.open}
        title="确认删除"
        message={`确认删除素材「${deleteConfirm.item?.title ?? ''}」？此操作不可撤销。`}
        confirmText="删除"
        type="danger"
        loading={deleting}
        onConfirm={handleConfirmDelete}
        onCancel={() => setDeleteConfirm({ open: false, item: null })}
      />

      {/* 批量删除确认弹窗 */}
      <ConfirmModal
        isOpen={batch.confirmOpen}
        title="确认批量删除"
        message={`确认删除选中的 ${batch.selectedIds.size} 条素材？此操作不可撤销。`}
        confirmText={`删除 ${batch.selectedIds.size} 条`}
        type="danger"
        loading={batch.deleting}
        onConfirm={batch.confirmDelete}
        onCancel={batch.cancelDelete}
      />
    </div>
  )
}

export default ProductMaterials
