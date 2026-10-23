/**
 * 商品搬家 API
 *
 * 功能：
 * - 按链接搬家（单条）
 * - 按监控采集商品搬家（支持批量勾选）
 * - 按卖家批量搬家
 * - 搬家候选列表（带分页）
 */
import { get, post } from '@/utils/request'

const PREFIX = '/api/v1/item-move'

export interface MoveResult {
  success: boolean
  message: string
  material_id?: number
  item_id?: string
  title?: string
  image_count?: number
}

export interface MoveBatchOutcome {
  success: boolean
  message: string
  succeeded: number
  failed: number
  results: Array<{
    success: boolean
    item_id: string
    message?: string
    material_id?: number
    title?: string
    image_count?: number
  }>
}

export interface MoveCandidate {
  id: number
  item_id: string
  title: string | null
  price_text: string | null
  price_value: number | null
  area: string | null
  pic_url: string | null
  target_url: string | null
  seller_nick: string | null
  want_count: number | null
  is_matched: boolean
  collected_at: string | null
}

export interface MoveCandidatesPage {
  items: MoveCandidate[]
  total: number
  total_pages: number
  page: number
  page_size: number
}

/** 按链接搬家 */
export async function moveByUrl(url: string, accountId?: string): Promise<MoveResult> {
  return post(`${PREFIX}/by-url`, { url, account_id: accountId || null })
}

/** 从快照复制到素材库的入参（官方推荐用） */
export interface CopyFromSnapshotPayload {
  item_id: string
  title: string
  description?: string
  price: unknown
  images?: string[]
  category?: string | null
  source_ref?: string
}

/**
 * 按已有快照复制到素材库（官方推荐）。
 *
 * 与 moveByUrl 的区别：不请求闲鱼详情——官方推荐的商品数据由云端快照维护，
 * 本地只下载图片并建素材，避免再次抓取（慢且可能触发风控）。
 */
export async function copyFromSnapshot(
  payload: CopyFromSnapshotPayload,
): Promise<{ success: boolean; message?: string; data?: MoveResult }> {
  return post(`${PREFIX}/copy-from-snapshot`, payload)
}

/** 按监控采集商品搬家（勾选记录ID） */
export async function moveByMonitor(
  monitorItemIds: number[],
  accountId?: string,
): Promise<MoveBatchOutcome> {
  return post(`${PREFIX}/by-monitor`, {
    monitor_item_ids: monitorItemIds,
    account_id: accountId || null,
  })
}

/** 按卖家批量搬家 */
export async function moveBySeller(payload: {
  seller_keyword: string
  seller_id?: string | null
  limit?: number
  account_id?: string | null
}): Promise<MoveBatchOutcome> {
  return post(`${PREFIX}/by-seller`, payload)
}

/** 搬家候选列表（分页） */
export async function getMoveCandidates(params: {
  page?: number
  page_size?: number
  task_id?: number
  keyword?: string
  only_matched?: boolean
} = {}): Promise<MoveCandidatesPage> {
  const result = await get<{ success: boolean; data: MoveCandidatesPage }>(`${PREFIX}/candidates`, { params })
  return result?.data || { items: [], total: 0, total_pages: 1, page: 1, page_size: 20 }
}
