/**
 * 商品搬家页面
 *
 * 功能：
 * 1. 按链接搬家：粘贴闲鱼商品链接或商品ID，抓取后入素材库
 * 2. 从监控商品搬家：勾选监控采集到的商品，支持全选与批量搬家（带分页）
 * 3. 按卖家搬家：输入卖家检索词，批量搬运该卖家的商品
 */
import { useCallback, useEffect, useState } from 'react'
import { motion } from 'framer-motion'
import { Link2, Package, RefreshCw, Store } from 'lucide-react'
import {
  getMoveCandidates,
  moveByMonitor,
  moveBySeller,
  moveByUrl,
  type MoveBatchOutcome,
  type MoveCandidate,
} from '@/api/itemMove'
import { getMonitorTaskOptions, type MonitorTaskOption } from '@/api/monitor'
import { PaginationBar } from '@/components/common/PaginationBar'
import { Select } from '@/components/common/Select'
import { useAuthStore } from '@/store/authStore'
import { useUIStore } from '@/store/uiStore'
import { getApiErrorMessage } from '@/utils/request'

type TabKey = 'link' | 'monitor' | 'seller'

export function ItemMove() {
  const { addToast } = useUIStore()
  const { isAuthenticated, token, _hasHydrated } = useAuthStore()

  const [activeTab, setActiveTab] = useState<TabKey>('monitor')

  // 按链接搬家
  const [urlInput, setUrlInput] = useState('')
  const [urlMoving, setUrlMoving] = useState(false)

  // 按卖家搬家
  const [sellerKeyword, setSellerKeyword] = useState('')
  const [sellerId, setSellerId] = useState('')
  const [sellerLimit, setSellerLimit] = useState('10')
  const [sellerMoving, setSellerMoving] = useState(false)

  // 从监控搬家
  const [candidates, setCandidates] = useState<MoveCandidate[]>([])
  const [total, setTotal] = useState(0)
  const [totalPages, setTotalPages] = useState(1)
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(20)
  const [loading, setLoading] = useState(false)
  const [selectedIds, setSelectedIds] = useState<number[]>([])
  const [batchMoving, setBatchMoving] = useState(false)

  // 监控筛选
  const [taskOptions, setTaskOptions] = useState<MonitorTaskOption[]>([])
  const [taskId, setTaskId] = useState('')
  const [keyword, setKeyword] = useState('')
  const [onlyMatched, setOnlyMatched] = useState(false)

  const loadCandidates = useCallback(async (nextPage = page, nextPageSize = pageSize) => {
    if (!_hasHydrated || !isAuthenticated || !token) return
    try {
      setLoading(true)
      const data = await getMoveCandidates({
        page: nextPage,
        page_size: nextPageSize,
        task_id: taskId ? Number(taskId) : undefined,
        keyword: keyword.trim() || undefined,
        only_matched: onlyMatched || undefined,
      })
      setCandidates(data.items)
      setTotal(data.total)
      setTotalPages(data.total_pages)
      setPage(data.page)
      setSelectedIds([])
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '加载监控商品失败') })
    } finally {
      setLoading(false)
    }
  }, [_hasHydrated, isAuthenticated, token, page, pageSize, taskId, keyword, onlyMatched, addToast])

  useEffect(() => {
    if (!_hasHydrated || !isAuthenticated || !token) return
    getMonitorTaskOptions().then(setTaskOptions).catch(() => setTaskOptions([]))
  }, [_hasHydrated, isAuthenticated, token])

  useEffect(() => {
    loadCandidates(1, pageSize)
  }, [_hasHydrated, isAuthenticated, token]) // eslint-disable-line react-hooks/exhaustive-deps

  const reportOutcome = (outcome: MoveBatchOutcome, fallback: string) => {
    const succeeded = outcome?.succeeded ?? 0
    const failed = outcome?.failed ?? 0
    if (succeeded > 0 && failed === 0) {
      addToast({ type: 'success', message: `已搬家 ${succeeded} 个商品到素材库` })
      return
    }
    if (succeeded > 0) {
      // 部分成功时把失败原因带出来，便于定位是哪些商品有问题
      const firstError = (outcome.results || []).find((row) => !row.success)?.message
      addToast({
        type: 'warning',
        message: `成功 ${succeeded} 个，失败 ${failed} 个${firstError ? `（如：${firstError}）` : ''}`,
      })
      return
    }
    const firstError = (outcome?.results || []).find((row) => !row.success)?.message
    addToast({ type: 'error', message: firstError || outcome?.message || fallback })
  }

  const handleMoveByUrl = async () => {
    if (!urlInput.trim()) {
      addToast({ type: 'error', message: '请粘贴闲鱼商品链接或商品ID' })
      return
    }
    try {
      setUrlMoving(true)
      const result = await moveByUrl(urlInput.trim())
      if (!result.success) throw new Error(result.message || '搬家失败')
      addToast({ type: 'success', message: `已搬家到素材库（${result.image_count ?? 0} 张图片）` })
      setUrlInput('')
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '搬家失败') })
    } finally {
      setUrlMoving(false)
    }
  }

  const handleMoveBySeller = async () => {
    if (!sellerKeyword.trim()) {
      addToast({ type: 'error', message: '请输入卖家检索词' })
      return
    }
    try {
      setSellerMoving(true)
      const outcome = await moveBySeller({
        seller_keyword: sellerKeyword.trim(),
        seller_id: sellerId.trim() || null,
        limit: Number(sellerLimit) || 10,
      })
      reportOutcome(outcome, '搬家失败')
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '搬家失败') })
    } finally {
      setSellerMoving(false)
    }
  }

  const handleBatchMove = async () => {
    if (!selectedIds.length) {
      addToast({ type: 'error', message: '请先勾选要搬家的商品' })
      return
    }
    try {
      setBatchMoving(true)
      const outcome = await moveByMonitor(selectedIds)
      reportOutcome(outcome, '搬家失败')
      loadCandidates(page, pageSize)
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '搬家失败') })
    } finally {
      setBatchMoving(false)
    }
  }

  const allSelected = candidates.length > 0 && selectedIds.length === candidates.length

  const tabs: Array<{ key: TabKey; label: string; icon: typeof Link2 }> = [
    { key: 'monitor', label: '从监控商品搬家', icon: Package },
    { key: 'link', label: '按链接搬家', icon: Link2 },
    { key: 'seller', label: '按卖家搬家', icon: Store },
  ]

  return (
    <div className="space-y-4">
      <div>
        <h1 className="page-title">商品搬家</h1>
        <p className="page-description">
          把闲鱼上的商品搬到素材库，编辑后即可发布。图片会下载到本地，原商品下架也不受影响。
        </p>
      </div>

      {/* 来源切换 */}
      <div className="vben-card">
        <div className="vben-card-body !py-2">
          <div className="flex flex-wrap gap-2">
            {tabs.map((tab) => {
              const Icon = tab.icon
              const active = activeTab === tab.key
              return (
                <button
                  key={tab.key}
                  onClick={() => setActiveTab(tab.key)}
                  className={`flex items-center gap-2 rounded-md px-3 py-2 text-sm transition-colors ${
                    active
                      ? 'bg-blue-50 text-blue-700 dark:bg-blue-900/30 dark:text-blue-300'
                      : 'text-slate-600 hover:bg-slate-50 dark:text-slate-300 dark:hover:bg-slate-700/50'
                  }`}
                >
                  <Icon className="w-4 h-4" />
                  {tab.label}
                </button>
              )
            })}
          </div>
        </div>
      </div>

      {/* 按链接搬家 */}
      {activeTab === 'link' && (
        <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className="vben-card">
          <div className="vben-card-header">
            <h2 className="vben-card-title">按链接搬家</h2>
          </div>
          <div className="vben-card-body space-y-3">
            <p className="text-sm text-slate-500 dark:text-slate-400">
              粘贴闲鱼商品链接（如 https://www.goofish.com/item?id=xxx）或直接输入商品ID。
            </p>
            <div className="flex flex-wrap gap-3">
              <input
                type="text"
                value={urlInput}
                onChange={(e) => setUrlInput(e.target.value)}
                onKeyDown={(e) => { if (e.key === 'Enter' && !e.nativeEvent.isComposing) handleMoveByUrl() }}
                placeholder="https://www.goofish.com/item?id=..."
                className="input-ios flex-1 min-w-[280px]"
              />
              <button onClick={handleMoveByUrl} disabled={urlMoving} className="btn-ios-primary">
                {urlMoving ? '搬家处理中...' : '开始搬家'}
              </button>
            </div>
            <p className="text-xs text-slate-400 dark:text-slate-500">
              搬家会抓取商品标题、描述、图片、价格与分类，图片自动转 JPG 存到本地。
            </p>
          </div>
        </motion.div>
      )}

      {/* 按卖家搬家 */}
      {activeTab === 'seller' && (
        <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className="vben-card">
          <div className="vben-card-header">
            <h2 className="vben-card-title">按卖家搬家</h2>
          </div>
          <div className="vben-card-body space-y-4">
            <p className="text-sm text-slate-500 dark:text-slate-400">
              输入卖家检索词（如店铺名），系统搜索该卖家的在售商品并批量搬运。
              建议同时填写卖家ID以确保只搬该卖家的商品。
            </p>
            <div className="flex flex-wrap items-end gap-4">
              <div className="input-group min-w-[220px]">
                <label className="input-label">卖家检索词 *</label>
                <input
                  type="text"
                  value={sellerKeyword}
                  onChange={(e) => setSellerKeyword(e.target.value)}
                  placeholder="如：某某资料铺"
                  className="input-ios"
                />
              </div>
              <div className="input-group min-w-[200px]">
                <label className="input-label">卖家ID（可选，精确过滤）</label>
                <input
                  type="text"
                  value={sellerId}
                  onChange={(e) => setSellerId(e.target.value)}
                  placeholder="卖家用户ID"
                  className="input-ios"
                />
              </div>
              <div className="input-group w-32">
                <label className="input-label">最多搬几个</label>
                <input
                  type="number"
                  min={1}
                  max={50}
                  value={sellerLimit}
                  onChange={(e) => setSellerLimit(e.target.value)}
                  className="input-ios"
                />
              </div>
              <button onClick={handleMoveBySeller} disabled={sellerMoving} className="btn-ios-primary">
                {sellerMoving ? '搬家处理中...' : '开始搬家'}
              </button>
            </div>
            <p className="text-xs text-slate-400 dark:text-slate-500">
              每个商品需单独抓取详情，数量越多耗时越长（每个约 1-2 秒）。
            </p>
          </div>
        </motion.div>
      )}

      {/* 从监控商品搬家 */}
      {activeTab === 'monitor' && (
        <>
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
                <div className="input-group min-w-[180px]">
                  <label className="input-label">标题关键词</label>
                  <input
                    type="text"
                    value={keyword}
                    onChange={(e) => setKeyword(e.target.value)}
                    onKeyDown={(e) => { if (e.key === 'Enter' && !e.nativeEvent.isComposing) loadCandidates(1, pageSize) }}
                    placeholder="模糊匹配"
                    className="input-ios"
                  />
                </div>
                <label className="flex items-center gap-2 text-sm text-slate-700 dark:text-slate-200">
                  <input
                    type="checkbox"
                    checked={onlyMatched}
                    onChange={(e) => setOnlyMatched(e.target.checked)}
                    className="rounded"
                  />
                  只看命中规则的
                </label>
                <button onClick={() => loadCandidates(1, pageSize)} className="btn-ios-primary">
                  查询
                </button>
                <button onClick={() => loadCandidates(page, pageSize)} disabled={loading} className="btn-ios-secondary">
                  <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
                  刷新
                </button>
              </div>
            </div>
          </div>

          <div className="vben-card">
            <div className="vben-card-header">
              <h2 className="vben-card-title">监控采集商品</h2>
              <div className="flex items-center gap-3">
                <span className="badge-primary">共 {total} 条</span>
                <button
                  onClick={handleBatchMove}
                  disabled={batchMoving || selectedIds.length === 0}
                  className="btn-ios-primary btn-sm disabled:opacity-50"
                >
                  {batchMoving ? '搬家处理中...' : `批量搬家（${selectedIds.length}）`}
                </button>
              </div>
            </div>
            <div className="overflow-x-auto">
              <table className="table-ios">
                <thead>
                  <tr>
                    <th className="w-10">
                      <input
                        type="checkbox"
                        checked={allSelected}
                        onChange={(e) =>
                          setSelectedIds(e.target.checked ? candidates.map((item) => item.id) : [])
                        }
                        className="rounded"
                      />
                    </th>
                    <th>商品</th>
                    <th>价格</th>
                    <th>想要</th>
                    <th>地区</th>
                    <th>卖家</th>
                    <th>命中</th>
                  </tr>
                </thead>
                <tbody>
                  {candidates.length === 0 ? (
                    <tr>
                      <td colSpan={7} className="text-center py-8 text-slate-500 dark:text-slate-400">
                        暂无监控采集商品，请先在「闲鱼监控 → 监控任务」中创建任务并采集
                      </td>
                    </tr>
                  ) : (
                    candidates.map((item) => (
                      <tr key={item.id}>
                        <td>
                          <input
                            type="checkbox"
                            checked={selectedIds.includes(item.id)}
                            onChange={(e) =>
                              setSelectedIds(
                                e.target.checked
                                  ? [...selectedIds, item.id]
                                  : selectedIds.filter((id) => id !== item.id)
                              )
                            }
                            className="rounded"
                          />
                        </td>
                        <td className="max-w-[340px]">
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
                              <div className="text-xs text-slate-400 dark:text-slate-500">ID: {item.item_id}</div>
                            </div>
                          </div>
                        </td>
                        <td className="whitespace-nowrap">{item.price_text || '-'}</td>
                        <td>{item.want_count ?? '-'}</td>
                        <td className="whitespace-nowrap">{item.area || '-'}</td>
                        <td>{item.seller_nick || '-'}</td>
                        <td>
                          <span
                            className={`text-xs px-2 py-1 rounded ${
                              item.is_matched
                                ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-400'
                                : 'bg-slate-100 text-slate-500 dark:bg-slate-700 dark:text-slate-400'
                            }`}
                          >
                            {item.is_matched ? '已命中' : '未命中'}
                          </span>
                        </td>
                      </tr>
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
                onPageChange={(nextPage) => loadCandidates(nextPage, pageSize)}
                onPageSizeChange={(size) => {
                  setPageSize(size)
                  loadCandidates(1, size)
                }}
                bordered
              />
            )}
          </div>
        </>
      )}
    </div>
  )
}
