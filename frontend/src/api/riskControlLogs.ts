import { del, get, post, put } from '@/utils/request'
import type { ApiResponse } from '@/types'

const API_PREFIX = '/api/v1'

export interface RiskLog {
  id: string
  cookie_id: string
  risk_type: string
  message: string
  processing_result: string
  processing_status: string
  captcha_engine: string | null
  call_type: string | null
  call_user: string | null
  error_message: string | null
  created_at: string
  updated_at: string
}

export const getRiskLogs = async (params?: {
  page?: number
  pageSize?: number
  cookie_id?: string
  start_date?: string
  end_date?: string
  processing_status?: string
  call_type?: string
  call_user?: string
}): Promise<{ success: boolean; data?: RiskLog[]; total?: number; message?: string }> => {
  const query = new URLSearchParams()
  const page = params?.page || 1
  const pageSize = params?.pageSize || 20
  const offset = (page - 1) * pageSize
  query.set('limit', String(pageSize))
  query.set('offset', String(offset))
  if (params?.cookie_id) query.set('cookie_id', params.cookie_id)
  if (params?.start_date) query.set('start_date', params.start_date)
  if (params?.end_date) query.set('end_date', params.end_date)
  if (params?.processing_status) query.set('processing_status', params.processing_status)
  if (params?.call_type) query.set('call_type', params.call_type)
  if (params?.call_user) query.set('call_user', params.call_user)
  const result = await get<{
    success: boolean
    message?: string
    data?: Array<{
      id: number
      cookie_id: string
      event_type: string
      event_description: string
      processing_result: string
      processing_status: string
      captcha_engine: string | null
      call_type: string | null
      call_user: string | null
      error_message: string | null
      created_at: string
      updated_at: string
      cookie_name: string
    }>
    total?: number
  }>(`${API_PREFIX}/risk-control-logs?${query.toString()}`)
  const logs: RiskLog[] = (result.data || []).map(item => ({
    id: String(item.id),
    cookie_id: item.cookie_id || item.cookie_name,
    risk_type: item.event_type,
    message: item.event_description || '',
    processing_result: item.processing_result || '',
    processing_status: item.processing_status || '',
    captcha_engine: item.captcha_engine ?? null,
    call_type: item.call_type ?? null,
    call_user: item.call_user ?? null,
    error_message: item.error_message,
    created_at: item.created_at,
    updated_at: item.updated_at,
  }))
  return { success: Boolean(result.success), data: logs, total: result.total, message: result.message }
}

export interface LocalSliderConfig {
  enabled: boolean
}

export const getLocalSliderConfig = async (): Promise<ApiResponse<LocalSliderConfig>> => {
  return get(`${API_PREFIX}/risk-control-logs/local-slider-config`)
}

export const updateLocalSliderConfig = async (enabled: boolean): Promise<ApiResponse<LocalSliderConfig>> => {
  return put(`${API_PREFIX}/risk-control-logs/local-slider-config`, { enabled })
}

export const clearRiskLogs = async (cookieId?: string): Promise<ApiResponse> => {
  const query = cookieId ? `?cookie_id=${cookieId}` : ''
  return del(`${API_PREFIX}/risk-control-logs${query}`)
}

export const clearProcessingRiskLogs = async (): Promise<ApiResponse> => {
  return del(`${API_PREFIX}/risk-control-logs?processing_status=processing`)
}

export interface RiskTodaySuccessRate {
  date: string
  total: number
  success: number
  rate: number
  local_total: number
  local_success: number
  local_rate: number
  remote_total: number
  remote_success: number
  remote_rate: number
  processing: number
  local_processing: number
  remote_processing: number
}

export const getRiskTodaySuccessRate = async (): Promise<{ success: boolean; data?: RiskTodaySuccessRate; message?: string }> => {
  return get<{ success: boolean; data?: RiskTodaySuccessRate; message?: string }>(`${API_PREFIX}/risk-control-logs/today-success-rate`)
}

export const testRemoteSliderSolve = async (
  url: string,
  secret_key: string,
): Promise<ApiResponse> => {
  return post(`${API_PREFIX}/captcha/slider-solve/test`, { url, secret_key })
}

export const getRemoteCaptchaConfig = async (): Promise<ApiResponse<{
  url: string
  secret_key: string
  pass_cookies: boolean
  block_remote_calls: boolean
  local_weight: number
  remote_weight: number
  remote_processing_max: number
  remote_cooldown_seconds: number
}>> => {
  return get(`${API_PREFIX}/captcha/remote-config`)
}

export const saveRemoteCaptchaConfig = async (
  url: string,
  secret_key: string,
  pass_cookies: boolean,
  block_remote_calls: boolean,
  local_weight: number,
  remote_weight: number,
  remote_processing_max: number,
  remote_cooldown_seconds: number,
): Promise<ApiResponse> => {
  return put(`${API_PREFIX}/captcha/remote-config`, {
    url,
    secret_key,
    pass_cookies,
    block_remote_calls,
    local_weight,
    remote_weight,
    remote_processing_max,
    remote_cooldown_seconds,
  })
}
