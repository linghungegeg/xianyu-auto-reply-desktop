/**
 * 激活码公开API接口
 *
 * 功能：
 * 1. 根据机器码生成试用激活码（15天）
 * 2. 根据机器码生成续期码（5天）
 * 均为公开接口，无需登录
 */
import { cloudApiConfig, get, post } from '@/utils/request'

const ACTIVATION_PREFIX = '/api/v1/activation'

/** 激活码生成响应数据 */
export interface ActivationResult {
  activation_code: string
  expire_time: string
  days: number
  machine_id: string
}

/** 续期码生成响应数据 */
export interface RenewResult {
  renew_code: string
  days: number
  machine_id: string
}

/** 通用API响应 */
interface ApiResp<T> {
  success: boolean
  message: string | null
  data: T | null
}

/** 生成试用激活码（公开接口，无需登录） */
export const generateTrialActivation = (machineId: string): Promise<ApiResp<ActivationResult>> => {
  return post(`${ACTIVATION_PREFIX}/generate`, { machine_id: machineId }, cloudApiConfig())
}

/** 生成续期码（公开接口，无需登录） */
export const generateRenewCode = (machineId: string): Promise<ApiResp<RenewResult>> => {
  return post(`${ACTIVATION_PREFIX}/renew`, { machine_id: machineId }, cloudApiConfig())
}

/** 历史记录项 */
export interface ActivationHistoryRecord {
  id: number
  code_type: string
  code_type_name: string
  generated_code: string
  days: number
  ip_address: string
  expire_time: string | null
  expired: boolean | null
  expire_status: string
  created_at: string
}

/** 历史记录查询响应 */
export interface ActivationHistoryResult {
  records: ActivationHistoryRecord[]
  total: number
  page: number
  page_size: number
  total_pages: number
}

/** 查询激活码生成历史（公开接口，无需登录） */
export const getActivationHistory = (
  machineId: string,
  page: number = 1,
  pageSize: number = 20
): Promise<ApiResp<ActivationHistoryResult>> => {
  return post(`${ACTIVATION_PREFIX}/history?page=${page}&page_size=${pageSize}`, { machine_id: machineId }, cloudApiConfig())
}

export type ActivationPeriodType = 'hour' | 'day' | 'week' | 'month' | 'quarter' | 'year'

export const ACTIVATION_CARD_PERIOD_OPTIONS: Array<{
  period_type: ActivationPeriodType
  label: string
  defaultDays: number
  fixedDurationText?: string
}> = [
  { period_type: 'hour', label: '小时卡', defaultDays: 0, fixedDurationText: '1小时' },
  { period_type: 'day', label: '天卡', defaultDays: 1 },
  { period_type: 'week', label: '周卡', defaultDays: 7 },
  { period_type: 'month', label: '月卡', defaultDays: 30 },
  { period_type: 'quarter', label: '季卡', defaultDays: 90 },
  { period_type: 'year', label: '年卡', defaultDays: 365 },
]

export interface ActivationCardProduct {
  period_type: ActivationPeriodType
  label: string
  price: string | null
  days: number
  duration_text: string
  enabled: boolean
}

export interface ActivationCardPurchaseResult {
  card_code: string
  period_type: ActivationPeriodType
  days: number
  duration_text: string
  price: string
  balance: string
  created_at: string
}

export interface AdminGeneratedCard {
  id: number
  card_code: string
  card_code_masked: string
  period_type: ActivationPeriodType
  days: number
  duration_text: string
}

export type AdminActivationCardStatus = 'generated' | 'redeemed' | 'expired'

export interface AdminActivationCard {
  id: number
  card_code_masked: string
  period_type: ActivationPeriodType
  days: number
  duration_text: string
  status: AdminActivationCardStatus
  user_id: number | null
  username: string | null
  machine_id: string | null
  redeemed_at: string | null
  expire_at: string | null
  rebind_count: number
  last_event: string | null
  remark: string | null
  created_at: string | null
}

export interface AdminActivationCardList {
  items: AdminActivationCard[]
  total: number
  limit: number
  offset: number
  summary: Record<AdminActivationCardStatus, number>
}

export const getActivationCardProducts = (): Promise<ApiResp<{ products: ActivationCardProduct[]; purchase_enabled: boolean }>> => {
  return get(`${ACTIVATION_PREFIX}/card-products`, cloudApiConfig())
}

export const purchaseActivationCard = (
  periodType: ActivationPeriodType
): Promise<ApiResp<ActivationCardPurchaseResult>> => {
  return post(`${ACTIVATION_PREFIX}/client/purchase`, { period_type: periodType }, cloudApiConfig())
}

export const adminGenerateActivationCards = (
  periodType: ActivationPeriodType,
  quantity: number,
  remark = ''
): Promise<ApiResp<{ cards: AdminGeneratedCard[] }>> => {
  return post(`${ACTIVATION_PREFIX}/admin/cards`, { period_type: periodType, quantity, remark }, cloudApiConfig())
}

export const getAdminActivationCards = (
  params?: { status?: AdminActivationCardStatus | ''; page?: number; pageSize?: number }
): Promise<ApiResp<AdminActivationCardList>> => {
  const query = new URLSearchParams()
  const page = params?.page || 1
  const pageSize = params?.pageSize || 20
  query.set('limit', String(pageSize))
  query.set('offset', String((page - 1) * pageSize))
  if (params?.status) query.set('status', params.status)
  return get(`${ACTIVATION_PREFIX}/admin/cards?${query.toString()}`, cloudApiConfig())
}

export const redeemActivationCard = (
  cardCode: string,
  machineId: string
): Promise<ApiResp<{ expire_at: string; machine_id: string }>> => {
  return post(`${ACTIVATION_PREFIX}/redeem`, { card_code: cardCode, machine_id: machineId }, cloudApiConfig())
}

export const rebindActivationMachine = (
  machineId: string
): Promise<ApiResp<{ machine_id: string }>> => {
  return post(`${ACTIVATION_PREFIX}/rebind`, { machine_id: machineId }, cloudApiConfig())
}

export const getActivationStatus = (
  machineId: string
): Promise<ApiResp<{ expire_at: string; machine_id: string }>> => {
  return post(`${ACTIVATION_PREFIX}/status`, { machine_id: machineId }, cloudApiConfig())
}

export const clientRedeemActivationCard = (
  cardCode: string,
  machineId: string
): Promise<ApiResp<{ expire_at: string; machine_id: string }>> => {
  return post(`${ACTIVATION_PREFIX}/client/redeem`, { card_code: cardCode, machine_id: machineId }, cloudApiConfig())
}

export const claimClientActivationCard = (
  cardCode: string,
  machineId: string,
): Promise<ApiResp<Record<string, never>>> => {
  return post(`${ACTIVATION_PREFIX}/client/claim`, { card_code: cardCode, machine_id: machineId }, cloudApiConfig())
}

export const clientRebindActivationCard = (
  cardCode: string,
  machineId: string
): Promise<ApiResp<{ machine_id: string }>> => {
  return post(`${ACTIVATION_PREFIX}/client/rebind`, { card_code: cardCode, machine_id: machineId }, cloudApiConfig())
}

export const clientGetActivationStatus = (
  cardCode: string,
  machineId: string
): Promise<ApiResp<{ expire_at: string; machine_id: string }>> => {
  return post(`${ACTIVATION_PREFIX}/client/status`, { card_code: cardCode, machine_id: machineId }, cloudApiConfig())
}
