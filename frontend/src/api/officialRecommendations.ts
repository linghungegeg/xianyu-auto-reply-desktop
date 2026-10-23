/**
 * 官方推荐接口
 *
 * 数据源在云端（xy.1yxku.com），客户端用 cloudApiConfig() 携带云端令牌访问。
 * 商品数据是云端保存的快照：客户端拉取用于展示，「复制到素材库」时由本地后端
 * 依据快照下载图片并写入素材库。
 */
import { cloudApiConfig, get, post, del, put } from '@/utils/request'
import type { ApiResponse } from '@/types'

const PREFIX = '/api/v1/official-recommendations'

/** 推荐位（客户端展示为筛选标签） */
export interface OfficialRecommendationTag {
  id: number
  name: string
  sort_order: number
  enabled: boolean
}

/** 推荐商品（含完整商品数据，卡片直接展示） */
export interface OfficialRecommendationItem {
  id: number
  recommendation_id: number
  source_type: 'account' | 'item'
  source_account_id?: string | null
  item_id: string
  title: string
  price?: string | null
  description: string
  images: string[]
  category?: string | null
  status: 'pending' | 'approved' | 'rejected'
  sort_order: number
  synced_at?: string | null
  created_at?: string | null
  /** 按当前用户配置的联系方式（云端下发，直接展示） */
  contact: string
}

export interface OfficialRecommendationPage {
  items: OfficialRecommendationItem[]
  total: number
  page: number
  page_size: number
  total_pages: number
}

/** 上报的商品数据 */
export interface OfficialRecommendationReportItem {
  item_id: string
  title: string
  price?: string | null
  description?: string | null
  images?: string[]
  category?: string | null
  account_id?: string | null
}

/** 拉取筛选标签（启用的推荐位） */
export const fetchOfficialRecommendationTags = (): Promise<ApiResponse<OfficialRecommendationTag[]>> => {
  return get(`${PREFIX}/public/tags`, cloudApiConfig())
}

/** 分页拉取已上架的推荐商品（每页 20，带当前用户的联系方式） */
export const fetchOfficialRecommendationItems = (params: {
  recommendation_id?: number
  page?: number
  page_size?: number
}): Promise<ApiResponse<OfficialRecommendationPage>> => {
  const query = new URLSearchParams()
  if (params.recommendation_id != null) query.set('recommendation_id', String(params.recommendation_id))
  query.set('page', String(params.page ?? 1))
  query.set('page_size', String(params.page_size ?? 20))
  return get(`${PREFIX}/public?${query.toString()}`, cloudApiConfig())
}

/**
 * 上报商品数据（发布成功后调用）。
 *
 * 云端按「来源账号」配置决定：命中来源账号的商品自动上架，其余进待审核。
 * 失败不抛给调用方，避免影响发布主流程。
 */
export const reportOfficialRecommendationItems = (
  items: OfficialRecommendationReportItem[],
): Promise<ApiResponse<{ created: number; updated: number }>> => {
  return post(`${PREFIX}/report`, { items }, cloudApiConfig())
}

// ==================== 管理端（Admin）====================

export interface OfficialRecommendationSource {
  id: number
  recommendation_id: number
  account_id: string
  enabled: boolean
  created_at?: string | null
}

export interface OfficialRecommendationContact {
  id: number
  user_id: number
  recommendation_id: number | null
  contact: string
  enabled: boolean
}

export const adminListRecommendations = (): Promise<ApiResponse<OfficialRecommendationTag[]>> =>
  get(PREFIX, cloudApiConfig())

export const adminCreateRecommendation = (data: {
  name: string
  sort_order?: number
  enabled?: boolean
}): Promise<ApiResponse<OfficialRecommendationTag>> => post(PREFIX, data, cloudApiConfig())

// 单条推荐位操作走 /positions/{id}：裸 /{id} 会与 /sources、/items、/contacts
// 这些固定前缀冲突（FastAPI 按声明顺序匹配，会把 "contacts" 当 id 解析）。
export const adminUpdateRecommendation = (
  id: number,
  data: { name?: string; sort_order?: number; enabled?: boolean },
): Promise<ApiResponse<OfficialRecommendationTag>> => put(`${PREFIX}/positions/${id}`, data, cloudApiConfig())

export const adminDeleteRecommendation = (id: number): Promise<ApiResponse> =>
  del(`${PREFIX}/positions/${id}`, cloudApiConfig())

export const adminListSources = (recommendationId?: number): Promise<ApiResponse<OfficialRecommendationSource[]>> => {
  const q = recommendationId != null ? `?recommendation_id=${recommendationId}` : ''
  return get(`${PREFIX}/sources${q}`, cloudApiConfig())
}

export const adminCreateSource = (data: {
  recommendation_id: number
  account_id: string
  enabled?: boolean
}): Promise<ApiResponse<OfficialRecommendationSource>> => post(`${PREFIX}/sources`, data, cloudApiConfig())

export const adminDeleteSource = (id: number): Promise<ApiResponse> =>
  del(`${PREFIX}/sources/${id}`, cloudApiConfig())

export const adminListRecommendationItems = (params: {
  recommendation_id?: number
  status?: string
  page?: number
  page_size?: number
}): Promise<ApiResponse<OfficialRecommendationPage>> => {
  const q = new URLSearchParams()
  if (params.recommendation_id != null) q.set('recommendation_id', String(params.recommendation_id))
  if (params.status) q.set('status', params.status)
  q.set('page', String(params.page ?? 1))
  q.set('page_size', String(params.page_size ?? 20))
  return get(`${PREFIX}/items?${q.toString()}`, cloudApiConfig())
}

export const adminCreateRecommendationItem = (data: {
  recommendation_id: number
  item_id: string
  sort_order?: number
}): Promise<ApiResponse<OfficialRecommendationItem>> => post(`${PREFIX}/items`, data, cloudApiConfig())

/** 审核（单个或批量，item_ids 传数组即可） */
/** 显示 / 隐藏推荐商品（支持单个与批量）。隐藏只改展示状态，不删商品数据。 */
export const adminReviewRecommendationItems = (data: {
  item_ids: number[]
  action: 'show' | 'hide'
  recommendation_id?: number
  sort_order?: number
}): Promise<ApiResponse<{ updated: number; status: string; hidden: boolean }>> =>
  post(`${PREFIX}/items/review`, data, cloudApiConfig())

export const adminDeleteRecommendationItem = (id: number): Promise<ApiResponse> =>
  del(`${PREFIX}/items/${id}`, cloudApiConfig())

export const adminListContacts = (userId?: number): Promise<ApiResponse<OfficialRecommendationContact[]>> => {
  const q = userId != null ? `?user_id=${userId}` : ''
  return get(`${PREFIX}/contacts${q}`, cloudApiConfig())
}

export const adminUpsertContact = (data: {
  user_id: number
  recommendation_id?: number | null
  contact: string
  enabled?: boolean
}): Promise<ApiResponse<OfficialRecommendationContact>> => put(`${PREFIX}/contacts`, data, cloudApiConfig())

export const adminDeleteContact = (id: number): Promise<ApiResponse> =>
  del(`${PREFIX}/contacts/${id}`, cloudApiConfig())
