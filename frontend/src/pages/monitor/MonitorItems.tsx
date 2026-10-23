/**
 * 采集商品页面
 *
 * 功能：
 * 1. 分页查看已采集的商品（全部入库，含未命中规则的）
 * 2. 按任务/类型/价格/地区/命中状态/标题筛选
 * 3. 按价格、想要数、采集时间排序
 * 4. 查看价格变化历史
 */
import { useCallback, useEffect, useState } from 'react'
import { motion } from 'framer-motion'
import { ExternalLink, PackagePlus, RefreshCw, Trash2 } from 'lucide-react'
import {
  batchDeleteMonitorItems,
  getMonitorItemPriceHistory,
  getMonitorItems,
  getMonitorTaskOptions,
  MONITOR_TYPE_OPTIONS,
  type MonitorItem,
  type MonitorTaskOption,
  type PriceHistoryEntry,
} from '@/api/monitor'
import { moveByMonitor } from '@/api/itemMove'
import { ConfirmModal } from '@/components/common/ConfirmModal'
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

export function MonitorItems() {
  const { addToast } = useUIStore()
  const { isAuthenticated, token, _hasHydrated } = useAuthStore()

  const [loading, setLoading] = useState(true)
  const [items, setItems] = useState<MonitorItem[]>([])
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(20)
  const [taskOptions, setTaskOptions] = useState<MonitorTaskOption[]>([])

  // 筛选
  const [taskId, setTaskId] = useState('')
  const [typeFilter, setTypeFilter] = useState('')
  const [keyword, setKeyword] = useState('')
  const [area, setArea] = useState('')
  const [priceMin, setPriceMin] = useState('')
  const [priceMax, setPriceMax] = useState('')
  const [matchFilter, setMatchFilter] = useState('')
  const [priceDropOnly, setPriceDropOnly] = useState(false)
  const [orderBy, setOrderBy] = useState('collected_at')
  const [orderDesc, setOrderDesc] = useState(true)

  const [selectedIds, setSelectedIds] = useState<number[]>([])
  const [deleteConfirm, setDeleteConfirm] = useState(false)
  const [movingToMaterial, setMovingToMaterial] = useState(false)
  const [deleting, setDeleting] = useState(false)

  // 价格历史弹窗
  const [historyItem, setHistoryItem] = useState<MonitorItem | null>(null)
  const [history, setHistory] = useState<PriceHistoryEntry[]>([])
  const [historyLoading, setHistoryLoading] = useState(false)

  const loadItems = useCallback(async (nextPage = page, nextPageSize = pageSize) => {
    if (!_hasHydrated || !isAuthenticated || !token) return
    try {
      setLoading(true)
      const data = await getMonitorItems({
        page: nextPage,
        page_size: nextPageSize,
        task_id: taskId ? Number(taskId) : undefined,
        monitor_type: typeFilter || undefined,
        keyword: keyword.trim() || undefined,
        area: area.trim() || undefined,
        price_min: priceMin.trim() ? Number(priceMin) : undefined,
        price_max: priceMax.trim() ? Number(priceMax) : undefined,
        is_matched: matchFilter === '' ? undefined : matchFilter === 'matched',
        is_price_drop: priceDropOnly ? true : undefined,
        order_by: orderBy,
        order_desc: orderDesc,
      })
      setItems(data.items)
      setTotal(data.total)
      setPage(data.page)
      setSelectedIds([])
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '加载采集商品失败') })
    } finally {
      setLoading(false)
    }
  }, [
    _hasHydrated, isAuthenticated, token, page, pageSize, taskId, typeFilter, keyword,
    area, priceMin, priceMax, matchFilter, priceDropOnly, orderBy, orderDesc, addToast,
  ])

  useEffect(() => {
    if (!_hasHydrated || !isAuthenticated || !token) return
    getMonitorTaskOptions()
      .then(setTaskOptions)
      .catch(() => setTaskOptions([]))
  }, [_hasHydrated, isAuthenticated, token])

  useEffect(() => {
    loadItems(1, pageSize)
  }, [_hasHydrated, isAuthenticated, token]) // eslint-disable-line react-hooks/exhaustive-deps

  const handleMoveToMaterial = async () => {
    if (!selectedIds.length) return
    try {
      setMovingToMaterial(true)
      const outcome = await moveByMonitor(selectedIds)
      const succeeded = outcome?.succeeded ?? 0
      const failed = outcome?.failed ?? 0
      if (succeeded > 0 && failed === 0) {
        addToast({ type: 'success', message: `已搬家 ${succeeded} 个商品到素材库` })
      } else if (succeeded > 0) {
        const firstError = (outcome.results || []).find((row) => !row.success)?.message
        addToast({
          type: 'warning',
          message: `成功 ${succeeded} 个，失败 ${failed} 个${firstError ? `（如：${firstError}）` : ''}`,
        })
      } else {
        const firstError = (outcome?.results || []).find((row) => !row.success)?.message
        addToast({ type: 'error', message: firstError || outcome?.message || '搬家失败' })
      }
      setSelectedIds([])
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '搬家失败') })
    } finally {
      setMovingToMaterial(false)
    }
  }

  const handleDelete = async () => {
    if (!selectedIds.length) return
    try {
      setDeleting(true)
      const result = await batchDeleteMonitorItems(selectedIds)
      if (!result.success) throw new Error(result.message)
      addToast({ type: 'success', message: result.message })
      setDeleteConfirm(false)
      loadItems(page, pageSize)
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '删除失败') })
    } finally {
      setDeleting(false)
    }
  }

  const openHistory = async (item: MonitorItem) => {
    setHistoryItem(item)
    setHistoryLoading(true)
    try {
      const data = await getMonitorItemPriceHistory(item.item_id)
      setHistory(data)
    } catch {
      setHistory([])
    } finally {
      setHistoryLoading(false)
    }
  }

  const totalPages = Math.max(1, Math.ceil(total / pageSize))
  const allSelected = items.length > 0 && selectedIds.length === items.length

  if (loading && items.length === 0) {
    return <PageLoading />
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="page-title">采集商品</h1>
          <p className="page-description">
            监控采集到的商品全部入库，未命中规则的也会保留，便于回看和调整筛选条件
          </p>
        </div>
        <div className="flex gap-3">
          {selectedIds.length > 0 && (
            <>
              <button
                onClick={handleMoveToMaterial}
                disabled={movingToMaterial}
                className="btn-ios-primary disabled:opacity-50"
              >
                <PackagePlus className="w-4 h-4" />
                {movingToMaterial ? '搬家处理中...' : `搬家到素材库（${selectedIds.length}）`}
              </button>
              <button onClick={() => setDeleteConfirm(true)} className="btn-ios-danger">
                <Trash2 className="w-4 h-4" />
                删除选中（{selectedIds.length}）
              </button>
            </>
          )}
          <button onClick={() => loadItems(page, pageSize)} disabled={loading} className="btn-ios-secondary">
            <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
            刷新
          </button>
        </div>
      </div>

      {/* 筛选 */}
      <div className="vben-card">
        <div className="vben-card-body">
          <div className="flex flex-wrap items-end gap-4">
            <div className="input-group min-w-[180px]">
              <label className="input-label">监控任务</label>
              <Select
                value={taskId}
                onChange={setTaskId}
                options={[
                  { value: '', label: '全部任务' },
                  ...taskOptions.map((opt) => ({
                    value: String(opt.value),
                    label: `${opt.label}（${opt.item_count}）`,
                  })),
                ]}
              />
            </div>
            <div className="input-group min-w-[150px]">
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
            <div className="input-group min-w-[150px]">
              <label className="input-label">命中状态</label>
              <Select
                value={matchFilter}
                onChange={setMatchFilter}
                options={[
                  { value: '', label: '全部' },
                  { value: 'matched', label: '仅命中规则' },
                  { value: 'unmatched', label: '仅未命中' },
                ]}
              />
            </div>
            <div className="input-group">
              <label className="input-label">标题关键词</label>
              <input
                type="text"
                value={keyword}
                onChange={(e) => setKeyword(e.target.value)}
                onKeyDown={(e) => { if (e.key === 'Enter' && !e.nativeEvent.isComposing) loadItems(1, pageSize) }}
                placeholder="模糊匹配"
                className="input-ios"
              />
            </div>
            <div className="input-group w-28">
              <label className="input-label">地区</label>
              <input
                type="text"
                value={area}
                onChange={(e) => setArea(e.target.value)}
                placeholder="如：广东"
                className="input-ios"
              />
            </div>
            <div className="input-group w-24">
              <label className="input-label">价格下限</label>
              <input
                type="number"
                value={priceMin}
                onChange={(e) => setPriceMin(e.target.value)}
                className="input-ios"
              />
            </div>
            <div className="input-group w-24">
              <label className="input-label">价格上限</label>
              <input
                type="number"
                value={priceMax}
                onChange={(e) => setPriceMax(e.target.value)}
                className="input-ios"
              />
            </div>
            <div className="input-group min-w-[150px]">
              <label className="input-label">排序</label>
              <Select
                value={`${orderBy}:${orderDesc ? 'desc' : 'asc'}`}
                onChange={(value) => {
                  const [field, dir] = value.split(':')
                  setOrderBy(field)
                  setOrderDesc(dir === 'desc')
                }}
                options={[
                  { value: 'collected_at:desc', label: '采集时间（新→旧）' },
                  { value: 'collected_at:asc', label: '采集时间（旧→新）' },
                  { value: 'price_value:asc', label: '价格（低→高）' },
                  { value: 'price_value:desc', label: '价格（高→低）' },
                  { value: 'want_count:desc', label: '想要数（高→低）' },
                ]}
              />
            </div>
            <label className="flex items-center gap-2 text-sm text-slate-700 dark:text-slate-200">
              <input
                type="checkbox"
                checked={priceDropOnly}
                onChange={(e) => setPriceDropOnly(e.target.checked)}
                className="rounded"
              />
              仅降价商品
            </label>
            <button onClick={() => loadItems(1, pageSize)} className="btn-ios-primary">
              查询
            </button>
          </div>
        </div>
      </div>

      {/* 商品列表 */}
      <div className="vben-card">
        <div className="vben-card-header">
          <h2 className="vben-card-title">商品列表</h2>
          <span className="badge-primary">{total} 条</span>
        </div>
        <div className="overflow-x-auto">
          <table className="table-ios">
            <thead>
              <tr>
                <th className="w-10">
                  <input
                    type="checkbox"
                    checked={allSelected}
                    onChange={(e) => setSelectedIds(e.target.checked ? items.map((item) => item.id) : [])}
                    className="rounded"
                  />
                </th>
                <th>商品</th>
                <th>价格</th>
                <th>想要</th>
                <th>地区</th>
                <th>卖家</th>
                <th>标签</th>
                <th>命中</th>
                <th>采集时间</th>
                <th className="text-right">操作</th>
              </tr>
            </thead>
            <tbody>
              {items.length === 0 ? (
                <tr>
                  <td colSpan={10} className="text-center py-8 text-slate-500 dark:text-slate-400">
                    暂无采集数据，请先在「监控任务」中创建任务并执行采集
                  </td>
                </tr>
              ) : (
                items.map((item) => (
                  <motion.tr key={item.id} initial={{ opacity: 0 }} animate={{ opacity: 1 }}>
                    <td>
                      <input
                        type="checkbox"
                        checked={selectedIds.includes(item.id)}
                        onChange={(e) => {
                          setSelectedIds(
                            e.target.checked
                              ? [...selectedIds, item.id]
                              : selectedIds.filter((id) => id !== item.id)
                          )
                        }}
                        className="rounded"
                      />
                    </td>
                    <td className="max-w-[320px]">
                      <div className="flex items-start gap-2">
                        {item.pic_url && (
                          <img
                            src={item.pic_url}
                            alt=""
                            className="w-10 h-10 rounded object-cover flex-shrink-0"
                            loading="lazy"
                          />
                        )}
                        <div className="min-w-0">
                          <a
                            href={item.target_url || '#'}
                            target="_blank"
                            rel="noreferrer"
                            className="text-sm text-slate-700 hover:text-blue-600 dark:text-slate-200 line-clamp-2"
                            title={item.title || ''}
                          >
                            {item.title || '-'}
                          </a>
                          <div className="text-xs text-slate-400 dark:text-slate-500">
                            ID: {item.item_id}
                            {item.seen_count > 1 && ` · 采集 ${item.seen_count} 次`}
                          </div>
                        </div>
                      </div>
                    </td>
                    <td className="font-medium text-slate-800 dark:text-slate-100 whitespace-nowrap">
                      {item.price_text || '-'}
                    </td>
                    <td className="text-slate-600 dark:text-slate-300">{item.want_count ?? '-'}</td>
                    <td className="text-slate-600 dark:text-slate-300 whitespace-nowrap">{item.area || '-'}</td>
                    <td className="text-slate-600 dark:text-slate-300">{item.seller_nick || '-'}</td>
                    <td className="max-w-[160px] text-xs">
                      {item.is_price_drop && (
                        <span className="mr-1 px-1.5 py-0.5 rounded bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400">
                          降价
                        </span>
                      )}
                      <span className="text-slate-500 dark:text-slate-400">
                        {item.tags.filter((tag) => !tag.includes('人想要')).slice(0, 2).join('，')}
                      </span>
                    </td>
                    <td>
                      <span
                        className={`text-xs px-2 py-1 rounded ${
                          item.is_matched
                            ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-400'
                            : 'bg-slate-100 text-slate-500 dark:bg-slate-700 dark:text-slate-400'
                        }`}
                        title={item.match_reason || ''}
                      >
                        {item.is_matched ? '已命中' : '未命中'}
                      </span>
                    </td>
                    <td className="text-xs text-slate-500 dark:text-slate-400 whitespace-nowrap">
                      {formatDateTime(item.collected_at)}
                    </td>
                    <td>
                      <div className="flex items-center justify-end gap-2">
                        <button
                          onClick={() => openHistory(item)}
                          className="text-xs text-slate-600 hover:text-slate-800 dark:text-slate-300"
                          title="价格历史"
                        >
                          价格史
                        </button>
                        {item.target_url && (
                          <a
                            href={item.target_url}
                            target="_blank"
                            rel="noreferrer"
                            className="text-blue-600 hover:text-blue-700 dark:text-blue-400"
                            title="打开闲鱼商品页"
                          >
                            <ExternalLink className="w-4 h-4" />
                          </a>
                        )}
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
            onPageChange={(nextPage) => loadItems(nextPage, pageSize)}
            onPageSizeChange={(size) => {
              setPageSize(size)
              loadItems(1, size)
            }}
            bordered
          />
        )}
      </div>

      {/* 价格历史弹窗 */}
      {historyItem && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
          <div className="w-full max-w-lg rounded-lg bg-white dark:bg-slate-800 shadow-xl">
            <div className="flex items-center justify-between border-b border-slate-200 px-5 py-4 dark:border-slate-700">
              <h3 className="font-semibold text-slate-800 dark:text-slate-100">价格变化历史</h3>
              <button
                onClick={() => { setHistoryItem(null); setHistory([]) }}
                className="text-slate-400 hover:text-slate-600 dark:hover:text-slate-300"
              >
                关闭
              </button>
            </div>
            <div className="px-5 py-4 max-h-[60vh] overflow-y-auto">
              <div className="mb-3 text-sm text-slate-600 dark:text-slate-300 line-clamp-2">
                {historyItem.title}
              </div>
              {historyLoading ? (
                <div className="py-6 text-center text-slate-500">加载中...</div>
              ) : history.length === 0 ? (
                <div className="py-6 text-center text-slate-500 dark:text-slate-400">
                  暂无价格变化记录（首次采集记录初始价，后续价格变动才会产生记录）
                </div>
              ) : (
                <table className="table-ios">
                  <thead>
                    <tr>
                      <th>时间</th>
                      <th>价格</th>
                      <th>变化</th>
                    </tr>
                  </thead>
                  <tbody>
                    {history.map((entry) => (
                      <tr key={entry.id}>
                        <td className="text-xs text-slate-500 dark:text-slate-400">
                          {formatDateTime(entry.recorded_at)}
                        </td>
                        <td>{entry.price_text || '-'}</td>
                        <td>
                          {entry.change_percent === null ? (
                            <span className="text-xs text-slate-400">初始价</span>
                          ) : (
                            <span className={entry.change_percent < 0 ? 'text-emerald-600' : 'text-red-600'}>
                              {entry.change_percent < 0 ? '↓' : '↑'} {Math.abs(entry.change_percent)}%
                              {entry.change_amount !== null && ` (${entry.change_amount})`}
                            </span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          </div>
        </div>
      )}

      <ConfirmModal
        isOpen={deleteConfirm}
        title="删除采集商品"
        message={`确定要删除选中的 ${selectedIds.length} 条采集商品吗？此操作不可恢复。`}
        confirmText="删除"
        cancelText="取消"
        type="danger"
        loading={deleting}
        onConfirm={handleDelete}
        onCancel={() => setDeleteConfirm(false)}
      />
    </div>
  )
}
