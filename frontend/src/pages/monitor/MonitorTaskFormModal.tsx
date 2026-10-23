/**
 * 监控任务表单弹窗
 *
 * 功能：
 * 1. 新建/编辑监控任务（4 种监控类型）
 * 2. 配置筛选规则（价格、地区、想要数、标题关键词）
 * 3. 配置调度（间隔、生效时段、每日上限）与采集账号
 */
import { useEffect, useState } from 'react'
import { X } from 'lucide-react'
import {
  MONITOR_TYPE_OPTIONS,
  type MonitorTask,
  type MonitorTaskPayload,
  type MonitorType,
} from '@/api/monitor'
import { Select } from '@/components/common/Select'
import { useUIStore } from '@/store/uiStore'

interface MonitorTaskFormModalProps {
  isOpen: boolean
  mode: 'create' | 'edit'
  task: MonitorTask | null
  accountOptions: Array<{ value: string; label: string }>
  saving: boolean
  onClose: () => void
  onSubmit: (payload: MonitorTaskPayload) => void
}

interface FormState {
  name: string
  monitor_type: MonitorType
  keyword: string
  seller_id: string
  seller_nick: string
  collect_pages: string
  page_size: string
  price_min: string
  price_max: string
  region: string
  min_want_count: string
  include_keywords: string
  exclude_keywords: string
  only_price_drop: boolean
  interval_minutes: string
  active_hours_start: string
  active_hours_end: string
  daily_max_runs: string
  account_ids: string[]
  remark: string
}

const DEFAULT_FORM: FormState = {
  name: '',
  monitor_type: 'keyword_new',
  keyword: '',
  seller_id: '',
  seller_nick: '',
  collect_pages: '1',
  page_size: '30',
  price_min: '',
  price_max: '',
  region: '',
  min_want_count: '',
  include_keywords: '',
  exclude_keywords: '',
  only_price_drop: false,
  interval_minutes: '10',
  active_hours_start: '09:00',
  active_hours_end: '23:00',
  daily_max_runs: '0',
  account_ids: [],
  remark: '',
}

function toNumberOrNull(value: string): number | null {
  const trimmed = value.trim()
  if (!trimmed) return null
  const num = Number(trimmed)
  return Number.isFinite(num) ? num : null
}

function toKeywordList(value: string): string[] {
  return value
    .split(/[,，\n]/)
    .map((part) => part.trim())
    .filter(Boolean)
}

export function MonitorTaskFormModal({
  isOpen,
  mode,
  task,
  accountOptions,
  saving,
  onClose,
  onSubmit,
}: MonitorTaskFormModalProps) {
  const { addToast } = useUIStore()
  const [form, setForm] = useState<FormState>(DEFAULT_FORM)

  useEffect(() => {
    if (!isOpen) return
    if (mode === 'edit' && task) {
      setForm({
        name: task.name,
        monitor_type: task.monitor_type,
        keyword: task.keyword || '',
        seller_id: task.seller_id || '',
        seller_nick: task.seller_nick || '',
        collect_pages: String(task.collect_pages),
        page_size: String(task.page_size),
        price_min: task.price_min !== null ? String(task.price_min) : '',
        price_max: task.price_max !== null ? String(task.price_max) : '',
        region: task.region || '',
        min_want_count: task.min_want_count !== null ? String(task.min_want_count) : '',
        include_keywords: (task.include_keywords || []).join(','),
        exclude_keywords: (task.exclude_keywords || []).join(','),
        only_price_drop: task.only_price_drop,
        interval_minutes: String(task.interval_minutes),
        active_hours_start: task.active_hours_start || '',
        active_hours_end: task.active_hours_end || '',
        daily_max_runs: String(task.daily_max_runs),
        account_ids: task.account_ids || [],
        remark: task.remark || '',
      })
      return
    }
    setForm(DEFAULT_FORM)
  }, [isOpen, mode, task])

  if (!isOpen) return null

  const isKeywordType = form.monitor_type === 'keyword_new'
    || form.monitor_type === 'keyword_price'
    || form.monitor_type === 'analysis'
  const isSellerType = form.monitor_type === 'seller'

  const handleSubmit = () => {
    if (!form.name.trim()) {
      addToast({ type: 'error', message: '请填写任务名称' })
      return
    }
    if (isKeywordType && !form.keyword.trim()) {
      addToast({ type: 'error', message: '请填写搜索关键词' })
      return
    }
    if (isSellerType && !form.keyword.trim() && !form.seller_id.trim()) {
      addToast({ type: 'error', message: '指定卖家监控请填写卖家检索词或卖家ID' })
      return
    }
    const priceMin = toNumberOrNull(form.price_min)
    const priceMax = toNumberOrNull(form.price_max)
    if (priceMin !== null && priceMax !== null && priceMin > priceMax) {
      addToast({ type: 'error', message: '价格下限不能大于上限' })
      return
    }

    const payload: MonitorTaskPayload = {
      name: form.name.trim(),
      monitor_type: form.monitor_type,
      keyword: form.keyword.trim() || null,
      seller_id: form.seller_id.trim() || null,
      seller_nick: form.seller_nick.trim() || null,
      collect_pages: Number(form.collect_pages) || 1,
      page_size: Number(form.page_size) || 30,
      price_min: priceMin,
      price_max: priceMax,
      region: form.region.trim() || null,
      min_want_count: toNumberOrNull(form.min_want_count),
      include_keywords: toKeywordList(form.include_keywords),
      exclude_keywords: toKeywordList(form.exclude_keywords),
      only_price_drop: form.only_price_drop,
      interval_minutes: Number(form.interval_minutes) || 10,
      active_hours_start: form.active_hours_start || null,
      active_hours_end: form.active_hours_end || null,
      daily_max_runs: Number(form.daily_max_runs) || 0,
      account_ids: form.account_ids,
      remark: form.remark.trim() || null,
    }
    onSubmit(payload)
  }

  const inputClass = 'input-ios w-full'
  const labelClass = 'input-label'

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center bg-black/50 p-4 overflow-y-auto">
      <div className="w-full max-w-3xl rounded-lg bg-white dark:bg-slate-800 shadow-xl my-8">
        <div className="flex items-center justify-between border-b border-slate-200 px-5 py-4 dark:border-slate-700">
          <h2 className="text-lg font-semibold text-slate-800 dark:text-slate-100">
            {mode === 'create' ? '新建监控任务' : '编辑监控任务'}
          </h2>
          <button onClick={onClose} className="text-slate-400 hover:text-slate-600 dark:hover:text-slate-300">
            <X className="w-5 h-5" />
          </button>
        </div>

        <div className="space-y-5 px-5 py-5 max-h-[70vh] overflow-y-auto">
          {/* 基本信息 */}
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label className={labelClass}>任务名称 *</label>
              <input
                type="text"
                value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value })}
                placeholder="如：显卡低价货源"
                className={inputClass}
              />
            </div>
            <div>
              <label className={labelClass}>监控类型 *</label>
              <Select
                value={form.monitor_type}
                onChange={(value) => setForm({ ...form, monitor_type: value as MonitorType })}
                options={MONITOR_TYPE_OPTIONS.map((opt) => ({ value: opt.value, label: opt.label }))}
              />
              <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                {MONITOR_TYPE_OPTIONS.find((opt) => opt.value === form.monitor_type)?.description}
              </p>
            </div>
          </div>

          {/* 采集目标 */}
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label className={labelClass}>
                {isSellerType ? '卖家检索词 *' : '搜索关键词 *'}
              </label>
              <input
                type="text"
                value={form.keyword}
                onChange={(e) => setForm({ ...form, keyword: e.target.value })}
                placeholder={isSellerType ? '用于搜索该卖家商品的词' : '如：显卡、iPhone、显卡 拆机'}
                className={inputClass}
              />
            </div>
            {isSellerType && (
              <div>
                <label className={labelClass}>卖家ID（精确过滤）</label>
                <input
                  type="text"
                  value={form.seller_id}
                  onChange={(e) => setForm({ ...form, seller_id: e.target.value })}
                  placeholder="卖家用户ID，留空则不做精确过滤"
                  className={inputClass}
                />
              </div>
            )}
          </div>

          {/* 采集参数 */}
          <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
            <div>
              <label className={labelClass}>采集页数</label>
              <input
                type="number"
                min={1}
                max={20}
                value={form.collect_pages}
                onChange={(e) => setForm({ ...form, collect_pages: e.target.value })}
                className={inputClass}
              />
            </div>
            <div>
              <label className={labelClass}>每页条数</label>
              <input
                type="number"
                min={1}
                max={100}
                value={form.page_size}
                onChange={(e) => setForm({ ...form, page_size: e.target.value })}
                className={inputClass}
              />
            </div>
            <div>
              <label className={labelClass}>价格下限</label>
              <input
                type="number"
                value={form.price_min}
                onChange={(e) => setForm({ ...form, price_min: e.target.value })}
                placeholder="不限"
                className={inputClass}
              />
            </div>
            <div>
              <label className={labelClass}>价格上限</label>
              <input
                type="number"
                value={form.price_max}
                onChange={(e) => setForm({ ...form, price_max: e.target.value })}
                placeholder="不限"
                className={inputClass}
              />
            </div>
          </div>

          {/* 筛选规则 */}
          <div className="rounded-md border border-slate-200 p-4 dark:border-slate-700">
            <div className="mb-3 text-sm font-medium text-slate-700 dark:text-slate-200">筛选规则</div>
            <p className="mb-3 text-xs text-slate-500 dark:text-slate-400">
              未命中的商品同样会入库，仅标记为「未命中」，便于回看与调整规则。
              闲鱼部分商品不展示想要数，缺失时按放行处理（不因拿不到热度而漏掉）。
            </p>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div>
                <label className={labelClass}>地区（包含匹配）</label>
                <input
                  type="text"
                  value={form.region}
                  onChange={(e) => setForm({ ...form, region: e.target.value })}
                  placeholder="如：广东，留空不限"
                  className={inputClass}
                />
              </div>
              <div>
                <label className={labelClass}>最小想要数</label>
                <input
                  type="number"
                  value={form.min_want_count}
                  onChange={(e) => setForm({ ...form, min_want_count: e.target.value })}
                  placeholder="不限"
                  className={inputClass}
                />
              </div>
              <div>
                <label className={labelClass}>标题必须包含（逗号分隔）</label>
                <input
                  type="text"
                  value={form.include_keywords}
                  onChange={(e) => setForm({ ...form, include_keywords: e.target.value })}
                  placeholder="如：显卡,拆机（任一命中即通过）"
                  className={inputClass}
                />
              </div>
              <div>
                <label className={labelClass}>标题排除（逗号分隔）</label>
                <input
                  type="text"
                  value={form.exclude_keywords}
                  onChange={(e) => setForm({ ...form, exclude_keywords: e.target.value })}
                  placeholder="如：坏,故障,配件"
                  className={inputClass}
                />
              </div>
            </div>
            <label className="mt-3 flex items-center gap-2 text-sm text-slate-700 dark:text-slate-200">
              <input
                type="checkbox"
                checked={form.only_price_drop}
                onChange={(e) => setForm({ ...form, only_price_drop: e.target.checked })}
                className="rounded"
              />
              仅保留带降价标记的商品
            </label>
          </div>

          {/* 调度配置 */}
          <div className="rounded-md border border-slate-200 p-4 dark:border-slate-700">
            <div className="mb-3 text-sm font-medium text-slate-700 dark:text-slate-200">调度配置</div>
            <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
              <div>
                <label className={labelClass}>执行间隔（分钟）</label>
                <input
                  type="number"
                  min={1}
                  value={form.interval_minutes}
                  onChange={(e) => setForm({ ...form, interval_minutes: e.target.value })}
                  className={inputClass}
                />
              </div>
              <div>
                <label className={labelClass}>时段开始</label>
                <input
                  type="time"
                  value={form.active_hours_start}
                  onChange={(e) => setForm({ ...form, active_hours_start: e.target.value })}
                  className={inputClass}
                />
              </div>
              <div>
                <label className={labelClass}>时段结束</label>
                <input
                  type="time"
                  value={form.active_hours_end}
                  onChange={(e) => setForm({ ...form, active_hours_end: e.target.value })}
                  className={inputClass}
                />
              </div>
              <div>
                <label className={labelClass}>每日最多执行</label>
                <input
                  type="number"
                  min={0}
                  value={form.daily_max_runs}
                  onChange={(e) => setForm({ ...form, daily_max_runs: e.target.value })}
                  placeholder="0=不限"
                  className={inputClass}
                />
              </div>
            </div>
            <p className="mt-2 text-xs text-slate-500 dark:text-slate-400">
              只在生效时段内执行；每日上限用于控制请求频率（风控保护），0 表示不限制。
            </p>
          </div>

          {/* 账号选择 */}
          <div>
            <label className={labelClass}>采集账号</label>
            <div className="flex flex-wrap gap-2 rounded-md border border-slate-200 p-3 dark:border-slate-700">
              {accountOptions.length === 0 && (
                <span className="text-sm text-slate-500 dark:text-slate-400">暂无可用账号</span>
              )}
              {accountOptions.map((opt) => {
                const checked = form.account_ids.includes(opt.value)
                return (
                  <label
                    key={opt.value}
                    className={`flex cursor-pointer items-center gap-2 rounded-md border px-3 py-1.5 text-sm ${
                      checked
                        ? 'border-blue-500 bg-blue-50 text-blue-700 dark:bg-blue-900/30 dark:text-blue-300'
                        : 'border-slate-200 text-slate-600 dark:border-slate-700 dark:text-slate-300'
                    }`}
                  >
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={(e) => {
                        const next = e.target.checked
                          ? [...form.account_ids, opt.value]
                          : form.account_ids.filter((id) => id !== opt.value)
                        setForm({ ...form, account_ids: next })
                      }}
                      className="rounded"
                    />
                    {opt.label}
                  </label>
                )
              })}
            </div>
            <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
              不选则自动使用任一可用账号。多个账号建议按任务分摊（不同任务用不同账号），
              而不是同一批关键词用多个账号重复采集。
            </p>
          </div>

          <div>
            <label className={labelClass}>备注</label>
            <input
              type="text"
              value={form.remark}
              onChange={(e) => setForm({ ...form, remark: e.target.value })}
              className={inputClass}
            />
          </div>
        </div>

        <div className="flex justify-end gap-3 border-t border-slate-200 px-5 py-4 dark:border-slate-700">
          <button onClick={onClose} className="btn-ios-secondary" disabled={saving}>
            取消
          </button>
          <button onClick={handleSubmit} className="btn-ios-primary" disabled={saving}>
            {saving ? '保存中...' : '保存'}
          </button>
        </div>
      </div>
    </div>
  )
}
