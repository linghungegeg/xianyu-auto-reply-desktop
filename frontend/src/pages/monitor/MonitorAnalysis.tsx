/**
 * 选品分析页面
 *
 * 功能：
 * 1. 汇总指标（采集量、去重量、均价、命中数、降价数）
 * 2. 价格区间分布与地区分布
 * 3. 想要数榜（热度）与降价榜
 */
import { useCallback, useEffect, useState } from 'react'
import { motion } from 'framer-motion'
import { BarChart3, RefreshCw, TrendingDown, TrendingUp } from 'lucide-react'
import {
  getMonitorAnalysis,
  getMonitorTaskOptions,
  MONITOR_TYPE_OPTIONS,
  type MonitorAnalysis,
  type MonitorTaskOption,
} from '@/api/monitor'
import { PageLoading } from '@/components/common/Loading'
import { Select } from '@/components/common/Select'
import { useAuthStore } from '@/store/authStore'
import { useUIStore } from '@/store/uiStore'
import { getApiErrorMessage } from '@/utils/request'

export function MonitorAnalysis() {
  const { addToast } = useUIStore()
  const { isAuthenticated, token, _hasHydrated } = useAuthStore()

  const [loading, setLoading] = useState(true)
  const [analysis, setAnalysis] = useState<MonitorAnalysis | null>(null)
  const [taskOptions, setTaskOptions] = useState<MonitorTaskOption[]>([])
  const [taskId, setTaskId] = useState('')
  const [typeFilter, setTypeFilter] = useState('')
  const [days, setDays] = useState('7')

  const loadAnalysis = useCallback(async () => {
    if (!_hasHydrated || !isAuthenticated || !token) return
    try {
      setLoading(true)
      const data = await getMonitorAnalysis({
        task_id: taskId ? Number(taskId) : undefined,
        monitor_type: typeFilter || undefined,
        days: Number(days) || 7,
        top_limit: 10,
      })
      setAnalysis(data)
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '加载分析数据失败') })
    } finally {
      setLoading(false)
    }
  }, [_hasHydrated, isAuthenticated, token, taskId, typeFilter, days, addToast])

  useEffect(() => {
    if (!_hasHydrated || !isAuthenticated || !token) return
    getMonitorTaskOptions().then(setTaskOptions).catch(() => setTaskOptions([]))
  }, [_hasHydrated, isAuthenticated, token])

  useEffect(() => {
    loadAnalysis()
  }, [loadAnalysis])

  if (loading && !analysis) {
    return <PageLoading />
  }

  const summary = analysis?.summary
  const maxPriceCount = Math.max(1, ...(analysis?.price_distribution || []).map((bucket) => bucket.count))
  const maxAreaCount = Math.max(1, ...(analysis?.area_distribution || []).map((row) => row.count))

  return (
    <div className="space-y-4">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="page-title">选品分析</h1>
          <p className="page-description">
            基于监控采集数据的统计：价格分布、地区分布、热度榜与降价榜
          </p>
        </div>
        <button onClick={loadAnalysis} disabled={loading} className="btn-ios-secondary">
          <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
          刷新
        </button>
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
            <div className="input-group min-w-[140px]">
              <label className="input-label">统计范围</label>
              <Select
                value={days}
                onChange={setDays}
                options={[
                  { value: '1', label: '最近 1 天' },
                  { value: '7', label: '最近 7 天' },
                  { value: '30', label: '最近 30 天' },
                  { value: '90', label: '最近 90 天' },
                ]}
              />
            </div>
          </div>
        </div>
      </div>

      {/* 汇总指标 */}
      <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-6">
        {[
          { label: '采集记录', value: summary?.total_count ?? 0, color: 'text-slate-700 dark:text-slate-200' },
          { label: '去重商品', value: summary?.unique_item_count ?? 0, color: 'text-blue-600 dark:text-blue-400' },
          { label: '命中规则', value: summary?.matched_count ?? 0, color: 'text-emerald-600 dark:text-emerald-400' },
          { label: '降价商品', value: summary?.price_drop_count ?? 0, color: 'text-red-600 dark:text-red-400' },
          {
            label: '平均价格',
            value: summary?.avg_price !== null && summary?.avg_price !== undefined
              ? `¥${summary.avg_price.toFixed(2)}`
              : '-',
            color: 'text-purple-600 dark:text-purple-400',
          },
          {
            label: '价格区间',
            value: summary?.min_price !== null && summary?.min_price !== undefined
              ? `¥${summary.min_price} ~ ¥${summary.max_price}`
              : '-',
            color: 'text-amber-600 dark:text-amber-400',
          },
        ].map((card) => (
          <motion.div
            key={card.label}
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            className="vben-card"
          >
            <div className="vben-card-body !py-4">
              <div className="text-xs text-slate-500 dark:text-slate-400">{card.label}</div>
              <div className={`mt-1 text-xl font-bold ${card.color}`}>{card.value}</div>
            </div>
          </motion.div>
        ))}
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {/* 价格分布 */}
        <div className="vben-card">
          <div className="vben-card-header">
            <h2 className="vben-card-title">
              <BarChart3 className="w-4 h-4" />
              价格区间分布
            </h2>
          </div>
          <div className="vben-card-body space-y-3">
            {(analysis?.price_distribution || []).map((bucket) => (
              <div key={bucket.label} className="flex items-center gap-3">
                <span className="w-20 text-sm text-slate-600 dark:text-slate-300">{bucket.label}</span>
                <div className="flex-1 h-6 rounded bg-slate-100 dark:bg-slate-700 overflow-hidden">
                  <div
                    className="h-full rounded bg-blue-500 transition-all"
                    style={{ width: `${(bucket.count / maxPriceCount) * 100}%` }}
                  />
                </div>
                <span className="w-14 text-right text-sm text-slate-600 dark:text-slate-300">
                  {bucket.count}
                </span>
              </div>
            ))}
          </div>
        </div>

        {/* 地区分布 */}
        <div className="vben-card">
          <div className="vben-card-header">
            <h2 className="vben-card-title">地区分布 Top 10</h2>
          </div>
          <div className="vben-card-body space-y-3">
            {(analysis?.area_distribution || []).length === 0 ? (
              <div className="py-6 text-center text-sm text-slate-500 dark:text-slate-400">
                暂无数据
              </div>
            ) : (
              (analysis?.area_distribution || []).map((row) => (
                <div key={row.area} className="flex items-center gap-3">
                  <span className="w-20 text-sm text-slate-600 dark:text-slate-300">{row.area}</span>
                  <div className="flex-1 h-6 rounded bg-slate-100 dark:bg-slate-700 overflow-hidden">
                    <div
                      className="h-full rounded bg-emerald-500 transition-all"
                      style={{ width: `${(row.count / maxAreaCount) * 100}%` }}
                    />
                  </div>
                  <span className="w-14 text-right text-sm text-slate-600 dark:text-slate-300">
                    {row.count}
                  </span>
                </div>
              ))
            )}
          </div>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {/* 热度榜 */}
        <div className="vben-card">
          <div className="vben-card-header">
            <h2 className="vben-card-title">
              <TrendingUp className="w-4 h-4 text-emerald-500" />
              想要数榜 Top 10
            </h2>
          </div>
          <div className="overflow-x-auto">
            <table className="table-ios">
              <thead>
                <tr>
                  <th>商品</th>
                  <th>价格</th>
                  <th>想要</th>
                </tr>
              </thead>
              <tbody>
                {(analysis?.top_want || []).length === 0 ? (
                  <tr>
                    <td colSpan={3} className="text-center py-6 text-slate-500 dark:text-slate-400">
                      暂无数据
                    </td>
                  </tr>
                ) : (
                  (analysis?.top_want || []).map((item) => (
                    <tr key={item.id}>
                      <td className="max-w-[240px]">
                        <a
                          href={item.target_url || '#'}
                          target="_blank"
                          rel="noreferrer"
                          className="text-sm text-slate-700 hover:text-blue-600 dark:text-slate-200 line-clamp-1"
                          title={item.title || ''}
                        >
                          {item.title || '-'}
                        </a>
                        <div className="text-xs text-slate-400">{item.area || '-'}</div>
                      </td>
                      <td className="whitespace-nowrap">{item.price_text || '-'}</td>
                      <td className="font-medium text-emerald-600 dark:text-emerald-400">
                        {item.want_count ?? '-'}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>

        {/* 降价榜 */}
        <div className="vben-card">
          <div className="vben-card-header">
            <h2 className="vben-card-title">
              <TrendingDown className="w-4 h-4 text-red-500" />
              降价榜 Top 10
            </h2>
          </div>
          <div className="overflow-x-auto">
            <table className="table-ios">
              <thead>
                <tr>
                  <th>商品ID</th>
                  <th>现价</th>
                  <th>原价</th>
                  <th>降幅</th>
                </tr>
              </thead>
              <tbody>
                {(analysis?.top_price_drop || []).length === 0 ? (
                  <tr>
                    <td colSpan={4} className="text-center py-6 text-slate-500 dark:text-slate-400">
                      暂无降价记录（需同一商品多次采集且价格变化）
                    </td>
                  </tr>
                ) : (
                  (analysis?.top_price_drop || []).map((row) => (
                    <tr key={row.item_id}>
                      <td className="text-xs text-slate-500 dark:text-slate-400">{row.item_id}</td>
                      <td className="whitespace-nowrap">{row.price_value ?? '-'}</td>
                      <td className="whitespace-nowrap text-slate-400">{row.prev_price_value ?? '-'}</td>
                      <td className="font-medium text-red-600 dark:text-red-400">
                        {row.change_percent !== null ? `${row.change_percent}%` : '-'}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  )
}
