/**
 * 商品发布 API 接口层
 *
 * 功能：
 * 1. 素材库 CRUD
 * 2. 单品发布 / 批量发布
 * 3. 发布日志查询
 */
import { get, post, put, del, isLocalElectronClientRuntime } from '@/utils/request'
import type { ApiResponse } from '@/types'

const PREFIX = '/api/v1/product-publish'

// ==================== 类型定义 ====================

// SKU 配置（闲鱼发布映射前的本地只读配置）
export interface SkuSpecValue {
  name: string
  image?: string
}

export interface SkuSpec {
  name: string
  values: SkuSpecValue[]
}

export interface SkuItem {
  specs: string[]          // 规格值组合，与 specs 顺序对应
  price: number
  stock: number
}

export interface SkuConfig {
  specs: SkuSpec[]         // 最多2组规格类型
  skus: SkuItem[]
}

export interface ProductMaterial {
  id: number
  user_id: number
  username?: string  // 管理员场景返回
  title: string
  description: string
  price: number
  stock?: number | null
  original_price?: number | null
  category?: string | null
  images: string[]
  delivery_method: 'express' | 'pickup'
  postage: number
  address?: string | null
  brand?: string | null
  condition: string
  remark?: string | null
  sku_config?: SkuConfig | null
  created_at: string
  updated_at: string
}

export interface MaterialCreateParams {
  title: string
  description: string
  price: number
  stock?: number | null
  original_price?: number | null
  category?: string
  images: string[]
  delivery_method?: 'express' | 'pickup'
  postage?: number
  address?: string
  brand?: string
  condition?: string
  remark?: string
  sku_config?: SkuConfig | null
}

export type MaterialAIGenerateMode =
  | 'content'
  | 'text_to_image'
  | 'image_to_image'
  | 'white_bg'
  | 'scrape_optimize'

export interface MaterialAIGenerateResponseData {
  task_id: string
  provider?: string | null
  mode: MaterialAIGenerateMode
  material_id?: number | null
  title?: string
  description?: string
  prompt?: string
  images?: string[]
}

export interface MaterialAIGenerateParams {
  account_id?: string
  mode: MaterialAIGenerateMode
  material_id?: number | null
  apply_to_material?: boolean
  prompt?: string
  product_type?: string
  title?: string
  description?: string
  price?: number
  category?: string
  brand?: string
  condition?: string
  images?: string[]
  size?: string
  request_id?: string
  stream?: boolean
}

export interface MaterialListResponse {
  success: boolean
  message: string
  data: {
    list: ProductMaterial[]
    total: number
    page: number
    page_size: number
    total_pages: number
  }
}

export interface PublishLog {
  id: number
  user_id: number
  username?: string  // 管理员场景返回
  account_id: string
  title: string
  description?: string
  price?: string
  material_id?: number | null
  batch_id?: string | null
  status: 'pending' | 'publishing' | 'success' | 'failed' | 'manual_required'
  item_url?: string | null
  item_id?: string | null
  error_message?: string | null
  resolved_address_id?: number | null
  resolved_address_text?: string | null
  address_source?: 'material' | 'account_pool' | 'global_pool' | 'personal_pool' | null
  created_at: string
  updated_at: string
}

export interface PublishLogListResponse {
  success: boolean
  message: string
  data: {
    list: PublishLog[]
    total: number
    page: number
    page_size: number
    total_pages: number
  }
}

export interface BatchAccountStatus {
  account_id: string
  total: number
  success: number
  failed: number
  manual_required: number
  publishing: number
  pending: number
  sync_status: 'pending' | 'running' | 'success' | 'failed' | 'skipped' | 'unknown'
  sync_message: string
  sync_total_count: number
  sync_saved_count: number
}

export interface BatchStatusResponse {
  success: boolean
  message: string
  data: {
    batch_id: string
    total: number
    success: number
    failed: number
    manual_required: number
    publishing: number
    pending: number
    finished: boolean
    needs_manual_action: boolean
    account_statuses: BatchAccountStatus[]
  }
}

export interface PublishSingleResponseData {
  item_url?: string | null
  item_id?: string | null
  log_id?: number
  sync_status?: 'success' | 'failed' | 'skipped'
  sync_message?: string | null
  sync_total_count?: number
  sync_saved_count?: number
}

export type PublishSingleResponse = ApiResponse<PublishSingleResponseData>

export interface PublishBatchResponseData {
  batch_id: string
  total: number
}

export type PublishBatchResponse = ApiResponse<PublishBatchResponseData>

export interface ScheduledPublishTask {
  id: number
  owner_id: number
  account_id: string
  material_id: number
  scheduled_at: string
  next_retry_at?: string | null
  status: 'pending' | 'paused' | 'running' | 'success' | 'failed' | 'cancelled' | 'manual_required'
  attempt_count: number
  max_attempts: number
  idempotency_key: string
  publish_log_id?: number | null
  started_at?: string | null
  completed_at?: string | null
  last_error?: string | null
  created_at?: string
  updated_at?: string
}

export const publishMaterial = (
  materialId: number,
  accountId: string,
): Promise<ApiResponse<PublishSingleResponseData & { material_id: number }>> =>
  post(`${PREFIX}/publish/material/${materialId}`, { account_id: accountId }, { timeout: 0 })

export const createScheduledPublish = (params: {
  account_id: string
  material_id: number
  scheduled_at: string
  idempotency_key?: string
  max_attempts?: number
}): Promise<ApiResponse<ScheduledPublishTask>> =>
  post(`${PREFIX}/publish/scheduled`, params)

export const listScheduledPublish = (status?: string): Promise<ApiResponse<{ list: ScheduledPublishTask[] }>> => {
  const query = status ? `?status=${encodeURIComponent(status)}` : ''
  return get(`${PREFIX}/publish/scheduled${query}`)
}

export const pauseScheduledPublish = (taskId: number): Promise<ApiResponse<ScheduledPublishTask>> =>
  post(`${PREFIX}/publish/scheduled/${taskId}/pause`)

export const cancelScheduledPublish = (taskId: number): Promise<ApiResponse<ScheduledPublishTask>> =>
  post(`${PREFIX}/publish/scheduled/${taskId}/cancel`)

export const retryScheduledPublish = (taskId: number): Promise<ApiResponse<ScheduledPublishTask>> =>
  post(`${PREFIX}/publish/scheduled/${taskId}/retry`)

// ==================== 素材库接口 ====================

/** 创建素材 */
export const createMaterial = (params: MaterialCreateParams): Promise<ApiResponse> =>
  post(`${PREFIX}/materials`, params)

/** 分页查询素材列表 */
export const getMaterials = (
  page = 1,
  pageSize = 20,
  filters?: { title?: string; category?: string; condition?: string }
): Promise<MaterialListResponse> => {
  const params = new URLSearchParams({
    page: String(page),
    page_size: String(pageSize),
  })
  if (filters?.title) params.append('title', filters.title)
  if (filters?.category) params.append('category', filters.category)
  if (filters?.condition) params.append('condition', filters.condition)
  return get(`${PREFIX}/materials?${params}`)
}

/** 获取单条素材详情 */
export const getMaterial = (id: number): Promise<ApiResponse> =>
  get(`${PREFIX}/materials/${id}`)

/** 更新素材 */
export const updateMaterial = (
  id: number,
  params: Partial<MaterialCreateParams>
): Promise<ApiResponse> => put(`${PREFIX}/materials/${id}`, params)

/** 删除素材 */
export const deleteMaterial = (id: number): Promise<ApiResponse> =>
  del(`${PREFIX}/materials/${id}`)

/** 批量删除素材 */
export const batchDeleteMaterials = (ids: number[]): Promise<ApiResponse> =>
  post(`${PREFIX}/materials/batch-delete`, { ids })

/** AI生成标题/文案或商品图片，并可回填现有素材 */
export const generateMaterialAI = (params: MaterialAIGenerateParams): Promise<ApiResponse<MaterialAIGenerateResponseData>> =>
  post(`${PREFIX}/materials/ai-generate`, params, {
    timeout: 180000,
    ...(isLocalElectronClientRuntime() && localStorage.getItem('cloud_auth_token')
      ? { headers: { Authorization: `Bearer ${localStorage.getItem('cloud_auth_token')}` } }
      : {}),
  })

const parseSSEBlock = (block: string): { event: string; data: string } | null => {
  const lines = block.split(/\r?\n/)
  let event = 'message'
  const data: string[] = []
  for (const line of lines) {
    if (line.startsWith('event:')) {
      event = line.slice(6).trim()
      continue
    }
    if (line.startsWith('data:')) {
      data.push(line.slice(5).trimStart())
    }
  }
  if (!data.length) return null
  return { event, data: data.join('\n') }
}

const parseMaterialAINonStreamResponse = async (
  response: Response,
): Promise<ApiResponse<MaterialAIGenerateResponseData>> => {
  const text = await response.text().catch(() => '')
  try {
    return JSON.parse(text)
  } catch {
    return { success: false, message: text || `AI生成请求失败(${response.status})` }
  }
}

/** 流式生成标题/文案，最终仍返回标准素材 AI 结果 */
export const generateMaterialAIStream = async (
  params: MaterialAIGenerateParams,
  onChunk: (chunk: string) => void,
): Promise<ApiResponse<MaterialAIGenerateResponseData>> => {
  const token = isLocalElectronClientRuntime()
    ? localStorage.getItem('cloud_auth_token')
    : localStorage.getItem('auth_token')
  const response = await fetch(`${PREFIX}/materials/ai-generate`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify({ ...params, stream: true }),
  })
  const contentType = response.headers.get('content-type') || ''
  if (!contentType.includes('text/event-stream') || !response.body) {
    return parseMaterialAINonStreamResponse(response)
  }

  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  let finalData: MaterialAIGenerateResponseData | undefined
  let errorMessage = ''

  const handleBlock = (block: string) => {
    const parsed = parseSSEBlock(block)
    if (!parsed) return
    let payload: any = {}
    try {
      payload = JSON.parse(parsed.data)
    } catch {
      payload = { text: parsed.data }
    }
    if (parsed.event === 'chunk') {
      const text = String(payload.text || '')
      if (text) onChunk(text)
      return
    }
    if (parsed.event === 'done') {
      finalData = payload as MaterialAIGenerateResponseData
      return
    }
    if (parsed.event === 'error') {
      errorMessage = String(payload.message || 'AI生成失败')
    }
  }

  while (true) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    const blocks = buffer.split(/\n\n/)
    buffer = blocks.pop() || ''
    blocks.forEach(handleBlock)
  }
  buffer += decoder.decode()
  if (buffer.trim()) handleBlock(buffer)

  if (errorMessage) return { success: false, message: errorMessage }
  if (finalData) return { success: true, message: 'AI素材生成成功', data: finalData }
  return { success: false, message: 'AI生成未返回结果' }
}

// ==================== 发布接口 ====================

/** 单品发布（包含人工接管等待，由发布结果或关闭发布页结束） */
export const publishSingle = (params: {
  account_id: string
  title: string
  description: string
  price: number
  stock?: number
  original_price?: number | null
  category?: string
  images: string[]        // 本地绝对路径，由 uploadProductImages 返回
  address?: string
  delivery_method?: string
  postage?: number
  brand?: string
  condition?: string
  sku_config?: SkuConfig | null
}): Promise<PublishSingleResponse> =>
  post(`${PREFIX}/publish/single`, params, { timeout: 0 }) // 人工接管时保持等待，避免超时后重复发布

/** 批量发布（异步，立即返回 batch_id） */
export const publishBatch = (params: {
  account_ids: string[]
  material_ids: number[]
  category: string
}): Promise<PublishBatchResponse> => post(`${PREFIX}/publish/batch`, params)

/** 查询批量发布任务状态 */
export const getBatchStatus = (batchId: string): Promise<BatchStatusResponse> =>
  get(`${PREFIX}/publish/batch/${batchId}/status`)

// ==================== 图片上传 ====================

/** 上传商品图片（返回本地路径供 Playwright 使用 + URL 供预览）
 *  注意：不要手动设置 Content-Type，axios 会自动添加正确的 multipart boundary
 */
export const uploadProductImages = async (files: File[]): Promise<{
  success: boolean
  message: string
  data?: { paths: string[]; urls: string[] }
}> => {
  const formData = new FormData()
  files.forEach(f => formData.append('files', f))
  return post(`${PREFIX}/upload/images`, formData)
}

/** 分页查询发布日志 */
export const getPublishLogs = (
  page = 1,
  pageSize = 20,
  accountId?: string,
  status?: string
): Promise<PublishLogListResponse> => {
  const params = new URLSearchParams({
    page: String(page),
    page_size: String(pageSize),
  })
  if (accountId) params.append('account_id', accountId)
  if (status) params.append('status', status)
  return get(`${PREFIX}/logs?${params}`)
}

export const clearPublishLogs = async (): Promise<{ success: boolean; message: string }> => {
  return del<{ success: boolean; message: string }>(`${PREFIX}/logs/clear`)
}
