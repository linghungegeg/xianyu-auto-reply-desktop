import { del, get, post, put } from '@/utils/request'
import type { Account, ApiResponse, User, UserRole, UserStatus } from '@/types'
import type { FundFlowListResponse } from '@/api/distribution'

// API前缀
const ADMIN_PREFIX = '/api/v1/admin'
const API_PREFIX = '/api/v1'

// ========== 用户管理 ==========

export interface AdminUserApiItem {
  id: number
  username: string
  email?: string
  phone?: string
  role?: UserRole
  status?: UserStatus
  is_admin: boolean
  account_limit?: number | null
  cookie_count?: number
  card_count?: number
  balance?: string | null
  expire_at?: string | null
  license_status?: 'none' | 'generated' | 'redeemed' | 'expired'
  license_period_type?: string | null
  license_expire_at?: string | null
  license_machine_id?: string | null
  license_rebind_count?: number
  license_redeemed_at?: string | null
}

export interface CreateAdminUserPayload {
  username: string
  email: string
  phone?: string
  password: string
  role: UserRole
  status: UserStatus
  account_limit: number | null
  // 到期日（北京时间，格式 'YYYY-MM-DDTHH:MM:SS'）。null 表示永不过期。
  expire_at?: string | null
}

export interface UpdateAdminUserPayload {
  username?: string
  email?: string
  phone?: string
  password?: string
  role?: UserRole
  status?: UserStatus
  account_limit?: number | null
  // 到期日（北京时间，格式 'YYYY-MM-DDTHH:MM:SS'）。显式传 null 表示清空到期日。
  expire_at?: string | null
}

const mapAdminUser = (user: AdminUserApiItem): User => ({
  user_id: user.id,
  username: user.username,
  email: user.email,
  phone: user.phone,
  role: user.role,
  status: user.status,
  is_admin: user.is_admin,
  account_limit: user.account_limit,
  balance: user.balance,
  expire_at: user.expire_at,
  license_status: user.license_status,
  license_period_type: user.license_period_type,
  license_expire_at: user.license_expire_at,
  license_machine_id: user.license_machine_id,
  license_rebind_count: user.license_rebind_count,
  license_redeemed_at: user.license_redeemed_at,
})

// 获取用户列表
export const getUsers = async (params?: { page?: number; pageSize?: number; username?: string }): Promise<{ success: boolean; data?: User[]; total?: number; message?: string }> => {
  const query = new URLSearchParams()
  const page = params?.page || 1
  const pageSize = params?.pageSize || 20
  const offset = (page - 1) * pageSize
  query.set('limit', String(pageSize))
  query.set('offset', String(offset))
  // 用户名筛选条件，仅在有值时附加
  const username = params?.username?.trim()
  if (username) {
    query.set('username', username)
  }

  const result = await get<{ success: boolean; message?: string; users?: AdminUserApiItem[]; total?: number }>(`${ADMIN_PREFIX}/users?${query.toString()}`)
  if (!result.success) {
    return { success: false, data: [], total: result.total, message: result.message }
  }
  const users: User[] = (result.users || []).map(mapAdminUser)
  return { success: true, data: users, total: result.total, message: result.message }
}

// ========== 用户云端备份数据摘要（admin 弹窗） ==========

export interface UserBackupSummary {
  user_id: number
  'backup.snapshot.meta'?: {
    parsed?: {
      snapshot_id?: string
      created_at?: string
      version?: number
      shards?: number
      size?: number
      checksum?: string
      tables?: Record<string, number>
    } | null
    updated_at?: string
  } | null
  'backup.snapshot.preview'?: {
    parsed?: {
      snapshot_id?: string
      created_at?: string
      tables?: Array<{ table: string; label: string; count: number; samples: Array<Record<string, unknown>> }>
    } | null
    updated_at?: string
  } | null
}

/** 管理员查看指定用户的云端备份摘要（需云端新版接口） */
export const getUserBackupSummary = async (userId: number): Promise<UserBackupSummary | null> => {
  try {
    return await get<UserBackupSummary>(`/api/v1/user-settings/admin/by-user/${userId}`)
  } catch {
    return null
  }
}

export interface UserBackupFull {
  user_id: number
  has_backup: boolean
  key?: string | null
  total_shards?: number
  meta?: { snapshot_id?: string; created_at?: string; shards?: number; size?: number; tables?: Record<string, number> } | null
}

/** 管理员获取指定用户云端备份的元信息（密钥+分片总数，不含分片内容） */
export const getUserBackupFull = async (userId: number): Promise<UserBackupFull | null> => {
  try {
    return await get<UserBackupFull>(`/api/v1/user-settings/admin/by-user/${userId}/full`)
  } catch {
    return null
  }
}

/** 管理员分页获取单个备份分片（snapshot_id 来自 full 接口的 meta.snapshot_id） */
export const getAdminBackupShard = async (userId: number, snapshotId: string, index: number): Promise<{ value?: string | null } | null> => {
  try {
    return await get<{ value?: string | null }>(`/api/v1/user-settings/admin/by-user/${userId}/shard/${encodeURIComponent(snapshotId)}/${index}`)
  } catch {
    return null
  }
}

export const addUser = (payload: CreateAdminUserPayload): Promise<ApiResponse<{ user: AdminUserApiItem }>> => {
  return post(`${ADMIN_PREFIX}/users`, payload)
}

export const updateUser = (userId: number, payload: UpdateAdminUserPayload): Promise<ApiResponse<{ user: AdminUserApiItem }>> => {
  return put(`${ADMIN_PREFIX}/users/${userId}`, payload)
}

// 停用用户
export const deleteUser = (userId: number): Promise<ApiResponse> => {
  return del(`${ADMIN_PREFIX}/users/${userId}`)
}

// 管理员手动调整用户余额（正数充值 / 负数扣减）
export interface AdminRechargeResult {
  balance_before: string
  balance_after: string
  amount: string
}

export const rechargeUser = (
  userId: number,
  payload: { amount: string; remark?: string },
): Promise<ApiResponse<AdminRechargeResult>> => {
  return post(`${ADMIN_PREFIX}/users/${userId}/recharge`, payload)
}

// ========== 系统日志 ==========

export interface SystemLog {
  id: string
  level: 'info' | 'warning' | 'error'
  message: string
  module: string
  created_at: string
}

// 获取系统日志
export const getSystemLogs = async (params?: { page?: number; limit?: number; level?: string }): Promise<{ success: boolean; data?: SystemLog[]; total?: number }> => {
  const query = new URLSearchParams()
  if (params?.page) query.set('page', String(params.page))
  if (params?.limit) query.set('lines', String(params.limit))  // 后端用 lines 参数
  if (params?.level) query.set('level', params.level.toUpperCase())
  const result = await get<{ logs?: string[]; total?: number }>(`${ADMIN_PREFIX}/logs?${query.toString()}`)
  // 后端返回 { logs: [...] } 格式，转换为 SystemLog 数组
  const logs: SystemLog[] = (result.logs || []).map((log, index) => ({
    id: String(index),
    level: log.includes('ERROR') ? 'error' : log.includes('WARNING') ? 'warning' : 'info',
    message: log,
    module: 'system',
    created_at: new Date().toISOString(),
  }))
  return { success: true, data: logs, total: result.total }
}

// 清空系统日志
export const clearSystemLogs = (): Promise<ApiResponse> => {
  return post(`${ADMIN_PREFIX}/logs/clear`)
}

export interface AdminAccountOptionApiItem {
  pk: number
  id: string
  remark?: string
  enabled: boolean
  show_browser?: boolean
}

export const getAdminAccountDetails = async (): Promise<Account[]> => {
  const data = await get<AdminAccountOptionApiItem[]>(`${ADMIN_PREFIX}/account-options`)
  return data.map((item) => ({
    pk: item.pk,
    id: item.id,
    cookie: '',
    enabled: item.enabled,
    auto_confirm: false,
    note: item.remark,
    show_browser: item.show_browser,
    use_ai_reply: false,
    use_default_reply: false,
  }))
}

// ========== 账号登录日志 ==========

export interface AccountLoginLog {
  id: number
  cookie_id: string
  username: string | null
  trigger_reason: string | null
  login_status: string
  failure_reason: string | null
  error_message: string | null
  updated_cookie_names: string | null
  duration_ms: number | null
  account_status: string
  disable_reason: string | null
  created_at: string
}

// 获取账号登录日志
export const getAccountLoginLogs = async (params?: {
  page?: number
  pageSize?: number
  cookie_id?: string
  start_date?: string
  end_date?: string
  login_status?: string
}): Promise<{ success: boolean; data?: AccountLoginLog[]; total?: number; message?: string }> => {
  const query = new URLSearchParams()
  const page = params?.page || 1
  const pageSize = params?.pageSize || 20
  const offset = (page - 1) * pageSize
  query.set('limit', String(pageSize))
  query.set('offset', String(offset))
  if (params?.cookie_id) query.set('cookie_id', params.cookie_id)
  if (params?.start_date) query.set('start_date', params.start_date)
  if (params?.end_date) query.set('end_date', params.end_date)
  if (params?.login_status) query.set('login_status', params.login_status)
  const result = await get<{
    success: boolean
    message?: string
    data?: AccountLoginLog[]
    total?: number
  }>(`${API_PREFIX}/account-login-logs?${query.toString()}`)
  return {
    success: Boolean(result.success),
    data: result.data || [],
    total: result.total,
    message: result.message,
  }
}

// 清理账号登录日志
// - 不传 days  => 清空全部
// - 传 days=10 => 仅删除 10 天前的日志（保留近 10 天）
// - cookieId   => 仅清理该账号的日志
export const clearAccountLoginLogs = async (params?: {
  days?: number
  cookieId?: string
}): Promise<ApiResponse> => {
  const query = new URLSearchParams()
  if (params?.days !== undefined && params.days !== null) query.set('days', String(params.days))
  if (params?.cookieId) query.set('cookie_id', params.cookieId)
  const qs = query.toString()
  return del(`${ADMIN_PREFIX}/account-login-logs${qs ? `?${qs}` : ''}`)
}

// ========== 资金流水 ==========

export const getAdminFundFlows = (
  page: number = 1,
  pageSize: number = 20,
  flowType: string = '',
): Promise<FundFlowListResponse> => {
  const params = new URLSearchParams()
  params.append('page', String(page))
  params.append('page_size', String(pageSize))
  if (flowType) params.append('type', flowType)
  return get(`${ADMIN_PREFIX}/fund-flows?${params.toString()}`)
}

// ========== 提现管理 ==========

export type AdminSettlementStatus = 'pending_review' | 'approved' | 'rejected' | 'paid'

export interface AdminSettlementRecord {
  id: number
  user_id: number
  username?: string | null
  alipay_id?: string | null
  alipay_name?: string | null
  amount: string
  status: AdminSettlementStatus
  remark?: string | null
  reject_reason?: string | null
  created_at?: string | null
  updated_at?: string | null
}

export interface AdminSettlementListResponse {
  success: boolean
  data?: {
    list: AdminSettlementRecord[]
    total: number
    page: number
    page_size: number
    total_pages: number
  }
  message?: string
}

export const getAdminSettlementRecords = (
  page: number = 1,
  pageSize: number = 20,
  status: AdminSettlementStatus | '' = '',
): Promise<AdminSettlementListResponse> => {
  const params = new URLSearchParams()
  params.append('page', String(page))
  params.append('page_size', String(pageSize))
  if (status) params.append('status', status)
  return get(`${ADMIN_PREFIX}/settlement-records?${params.toString()}`)
}

export const updateAdminSettlementStatus = (
  recordId: number,
  payload: { status: AdminSettlementStatus; remark?: string; reject_reason?: string },
): Promise<ApiResponse> => {
  return put(`${ADMIN_PREFIX}/settlement-records/${recordId}/status`, payload)
}

// ========== 数据库备份日志 ==========

export interface DbBackupLog {
  id: number
  status: string
  file_name: string | null
  file_path: string | null
  file_size: number | null
  table_count: number | null
  total_rows: number | null
  duration_ms: number | null
  error_message: string | null
  downloadable: boolean
  created_at: string
}

// 获取数据库备份日志
export const getDbBackupLogs = async (params?: {
  page?: number
  pageSize?: number
  status?: string
  start_date?: string
  end_date?: string
}): Promise<{ success: boolean; data?: DbBackupLog[]; total?: number; message?: string }> => {
  const query = new URLSearchParams()
  const page = params?.page || 1
  const pageSize = params?.pageSize || 20
  const offset = (page - 1) * pageSize
  query.set('limit', String(pageSize))
  query.set('offset', String(offset))
  if (params?.status) query.set('status', params.status)
  if (params?.start_date) query.set('start_date', params.start_date)
  if (params?.end_date) query.set('end_date', params.end_date)
  const result = await get<{
    success: boolean
    message?: string
    data?: DbBackupLog[]
    total?: number
  }>(`${API_PREFIX}/db-backup-logs?${query.toString()}`)
  return {
    success: Boolean(result.success),
    data: result.data || [],
    total: result.total,
    message: result.message,
  }
}

// 下载数据库备份文件（通过 fetch 获取 Blob，便于携带鉴权头并处理错误）
export const downloadDbBackupFile = async (
  logId: number,
): Promise<{ success: boolean; blob?: Blob; filename?: string; message?: string }> => {
  const token = localStorage.getItem('auth_token')
  const response = await fetch(`${API_PREFIX}/db-backup-logs/${logId}/download`, {
    headers: token ? { Authorization: `Bearer ${token}` } : undefined,
  })

  const contentType = response.headers.get('content-type') || ''
  // 文件不存在时后端返回 JSON（success=false），否则返回二进制文件流
  if (contentType.includes('application/json')) {
    const data = await response.json()
    return { success: false, message: data?.message || '下载失败' }
  }

  const blob = await response.blob()
  // 从响应头解析文件名
  const disposition = response.headers.get('content-disposition') || ''
  const match = disposition.match(/filename\*?=(?:UTF-8'')?["']?([^"';]+)["']?/i)
  const filename = match ? decodeURIComponent(match[1]) : `backup_${logId}.sql.gz`
  return { success: true, blob, filename }
}

// ========== 数据管理 ==========

// 获取表数据
export interface TableData {
  success: boolean
  data: Record<string, unknown>[]
  columns: string[]
  count: number
}

export const getTableData = async (tableName: string): Promise<TableData> => {
  return get<TableData>(`${ADMIN_PREFIX}/data/${tableName}`)
}

// 清空表数据
export const clearTableData = (tableName: string): Promise<ApiResponse> => {
  return del(`${ADMIN_PREFIX}/data/${tableName}`)
}

// ========== 管理员统计 ==========

export interface AdminStats {
  total_users: number
  total_cookies: number
  total_cards: number
  total_keywords: number
  total_orders: number
  today_reply_count: number
  yesterday_reply_count: number
  active_cookies: number
  online_cookies: number  // 真实 WebSocket 在线账号数
  password_configured: number  // 已配置账号密码数
  current_user_account_limit: number | null
  current_user_used_account_count: number
  current_user_remaining_account_count: number | null
}

export interface TodayStats {
  today_users: number
  today_accounts: number
  today_orders: number
  today_shipped: number
  today_pending: number
  today_amount: number
  today_agent_orders: number
}

// 获取管理员统计数据
export const getAdminStats = async (): Promise<{ success: boolean; data?: AdminStats }> => {
  try {
    const data = await get<AdminStats & { success: boolean }>(`${ADMIN_PREFIX}/stats`)
    return { success: true, data }
  } catch {
    return { success: false }
  }
}

// 获取今日统计数据（管理员专用）
export const getTodayStats = async (): Promise<{ success: boolean; data?: TodayStats }> => {
  try {
    const data = await get<TodayStats & { success: boolean }>(`${ADMIN_PREFIX}/stats/today`)
    return { success: true, data }
  } catch {
    return { success: false }
  }
}
