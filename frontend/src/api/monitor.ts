/**
 * 闲鱼监控 API
 *
 * 功能：
 * - 监控任务增删改查、启停、手动采集
 * - 采集商品查询与删除
 * - 选品分析统计、执行日志
 */
import { del, get, post, put } from '@/utils/request'

const PREFIX = '/api/v1/monitor'

/** 监控类型 */
export type MonitorType = 'keyword_new' | 'keyword_price' | 'seller' | 'analysis'

export const MONITOR_TYPE_OPTIONS: Array<{ value: MonitorType; label: string; description: string }> = [
  { value: 'keyword_new', label: '关键词上新', description: '按关键词监控最新发布的商品，用于发现新货源' },
  { value: 'keyword_price', label: '关键词降价', description: '按关键词监控降价商品，用于捕捉降价机会' },
  { value: 'seller', label: '指定卖家', description: '监控指定卖家店铺的上新' },
  { value: 'analysis', label: '选品分析', description: '采集关键词数据用于选品分析，不关注单条商品' },
]

export interface MonitorTask {
  id: number
  name: string
  monitor_type: MonitorType
  monitor_type_label: string
  keyword: string | null
  seller_id: string | null
  seller_nick: string | null
  collect_pages: number
  page_size: number
  price_min: number | null
  price_max: number | null
  region: string | null
  min_want_count: number | null
  include_keywords: string[]
  exclude_keywords: string[]
  only_price_drop: boolean
  interval_minutes: number
  active_hours_start: string | null
  active_hours_end: string | null
  daily_max_runs: number
  account_ids: string[]
  is_enabled: boolean
  last_run_at: string | null
  next_run_at: string | null
  today_run_count: number
  remark: string | null
  created_at: string | null
  updated_at: string | null
}

export interface MonitorTaskPayload {
  name: string
  monitor_type: MonitorType
  keyword?: string | null
  seller_id?: string | null
  seller_nick?: string | null
  collect_pages?: number
  page_size?: number
  price_min?: number | null
  price_max?: number | null
  region?: string | null
  min_want_count?: number | null
  include_keywords?: string[]
  exclude_keywords?: string[]
  only_price_drop?: boolean
  interval_minutes?: number
  active_hours_start?: string | null
  active_hours_end?: string | null
  daily_max_runs?: number
  account_ids?: string[]
  remark?: string | null
}

export interface MonitorItem {
  id: number
  monitor_task_id: number
  monitor_type: MonitorType
  monitor_type_label: string
  item_id: string
  title: string | null
  price_text: string | null
  price_value: number | null
  ori_price_text: string | null
  area: string | null
  pic_url: string | null
  target_url: string | null
  seller_id: string | null
  seller_user_id: string | null
  seller_nick: string | null
  want_count: number | null
  tags: string[]
  is_price_drop: boolean
  is_matched: boolean
  match_reason: string | null
  collected_at: string | null
  last_seen_at: string | null
  seen_count: number
}

export interface MonitorLog {
  id: number
  monitor_task_id: number
  task_name: string | null
  status: string
  trigger_type: string
  account_id: string | null
  fetched_count: number
  new_count: number
  updated_count: number
  matched_count: number
  price_changed_count: number
  duration_ms: number | null
  error_message: string | null
  created_at: string | null
}

export interface MonitorTaskOption {
  value: number
  label: string
  monitor_type: MonitorType
  monitor_type_label: string
  item_count: number
}

export interface PriceHistoryEntry {
  id: number
  price_value: number | null
  price_text: string | null
  prev_price_value: number | null
  change_amount: number | null
  change_percent: number | null
  recorded_at: string | null
}

export interface MonitorAnalysis {
  days: number
  summary: {
    total_count: number
    unique_item_count: number
    avg_price: number | null
    min_price: number | null
    max_price: number | null
    matched_count: number
    price_drop_count: number
  }
  price_distribution: Array<{ label: string; count: number }>
  area_distribution: Array<{ area: string; count: number }>
  top_want: MonitorItem[]
  top_price_drop: Array<{
    item_id: string
    price_value: number | null
    prev_price_value: number | null
    change_amount: number | null
    change_percent: number | null
    recorded_at: string | null
  }>
}

export interface Paginated<T> {
  items: T[]
  total: number
  total_pages: number
  page: number
  page_size: number
}

/** 任务列表 */
export async function getMonitorTasks(params: {
  page?: number
  page_size?: number
  monitor_type?: string
  is_enabled?: boolean
  keyword?: string
} = {}): Promise<Paginated<MonitorTask> & { monitor_types: Array<{ value: string; label: string }> }> {
  const result = await get<{ success: boolean; data: Paginated<MonitorTask> & { monitor_types: Array<{ value: string; label: string }> } }>(`${PREFIX}/tasks`, { params })
  return result?.data || { items: [], total: 0, total_pages: 1, page: 1, page_size: 20, monitor_types: [] }
}

/** 创建任务 */
export async function createMonitorTask(payload: MonitorTaskPayload): Promise<{ success: boolean; message: string; data?: MonitorTask }> {
  return post(`${PREFIX}/tasks`, payload)
}

/** 更新任务 */
export async function updateMonitorTask(id: number, payload: Partial<MonitorTaskPayload>): Promise<{ success: boolean; message: string; data?: MonitorTask }> {
  return put(`${PREFIX}/tasks/${id}`, payload)
}

/** 启停任务 */
export async function updateMonitorTaskStatus(id: number, isEnabled: boolean): Promise<{ success: boolean; message: string }> {
  return put(`${PREFIX}/tasks/${id}/status`, { is_enabled: isEnabled })
}

/** 批量删除任务 */
export async function batchDeleteMonitorTasks(ids: number[]): Promise<{ success: boolean; message: string }> {
  return post(`${PREFIX}/tasks/batch-delete`, { ids })
}

/** 立即采集一次 */
export async function runMonitorTask(id: number): Promise<{ success: boolean; message: string; data?: Record<string, number> }> {
  return post(`${PREFIX}/tasks/${id}/run`, {})
}

/** 采集商品列表 */
export async function getMonitorItems(params: {
  page?: number
  page_size?: number
  task_id?: number
  monitor_type?: string
  keyword?: string
  area?: string
  price_min?: number
  price_max?: number
  is_matched?: boolean
  is_price_drop?: boolean
  min_want_count?: number
  order_by?: string
  order_desc?: boolean
} = {}): Promise<Paginated<MonitorItem>> {
  const result = await get<{ success: boolean; data: Paginated<MonitorItem> }>(`${PREFIX}/items`, { params })
  return result?.data || { items: [], total: 0, total_pages: 1, page: 1, page_size: 20 }
}

/** 批量删除采集商品 */
export async function batchDeleteMonitorItems(ids: number[]): Promise<{ success: boolean; message: string }> {
  return post(`${PREFIX}/items/batch-delete`, { ids })
}

/** 商品价格历史 */
export async function getMonitorItemPriceHistory(itemId: string, limit = 100): Promise<PriceHistoryEntry[]> {
  const result = await get<{ success: boolean; data: PriceHistoryEntry[] }>(`${PREFIX}/items/${encodeURIComponent(itemId)}/price-history`, { params: { limit } })
  return result?.data || []
}

/** 选品分析 */
export async function getMonitorAnalysis(params: {
  task_id?: number
  monitor_type?: string
  days?: number
  top_limit?: number
} = {}): Promise<MonitorAnalysis | null> {
  const result = await get<{ success: boolean; data: MonitorAnalysis }>(`${PREFIX}/analysis/summary`, { params })
  return result?.data || null
}

/** 任务下拉选项 */
export async function getMonitorTaskOptions(): Promise<MonitorTaskOption[]> {
  const result = await get<{ success: boolean; data: MonitorTaskOption[] }>(`${PREFIX}/analysis/task-options`)
  return result?.data || []
}

/** 执行日志 */
export async function getMonitorLogs(params: {
  page?: number
  page_size?: number
  task_id?: number
  status?: string
} = {}): Promise<Paginated<MonitorLog>> {
  const result = await get<{ success: boolean; data: Paginated<MonitorLog> }>(`${PREFIX}/logs`, { params })
  return result?.data || { items: [], total: 0, total_pages: 1, page: 1, page_size: 20 }
}

export { del as deleteMonitorRequest }
