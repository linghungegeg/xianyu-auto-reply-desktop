/**
 * 支付相关API
 * 
 * 功能：
 * 1. 创建充值订单（支付二维码）
 * 2. 查询充值订单状态
 */
import { cloudApiConfig, post, get } from '@/utils/request'

const PAYMENT_PREFIX = '/api/v1/payment'

/** 充值订单响应数据 */
export interface RechargeData {
  order_id: number
  order_no: string
  amount: string
  qr_code: string
  pay_url?: string | null
  client_secret?: string | null
  intent_id?: string | null
  publishable_key?: string | null
  currency?: string | null
  country_code?: string | null
  payment_env?: string | null
  payment_type?: string | null
  payment_method?: string | null
  result_type?: string | null
}

/** 充值订单状态 */
export interface RechargeStatus {
  order_id: number
  order_no: string
  amount: string
  status: 'pending' | 'paid' | 'expired' | 'failed'
  trade_no?: string
  paid_at?: string
  created_at?: string
}

export type RechargePaymentType = 'alipay' | 'wxpay'

/** 创建充值订单 */
export const createRecharge = async (amount: string, paymentType: RechargePaymentType): Promise<{
  success: boolean
  message?: string
  data?: RechargeData
}> => {
  return post(`${PAYMENT_PREFIX}/recharge`, { amount, payment_type: paymentType }, cloudApiConfig())
}

/** 查询充值订单状态 */
export const getRechargeStatus = async (orderNo: string): Promise<{
  success: boolean
  message?: string
  data?: RechargeStatus
}> => {
  return get(`${PAYMENT_PREFIX}/recharge/${orderNo}`, cloudApiConfig())
}

export interface SettlementRecord {
  id: number
  alipay_id?: string
  alipay_name?: string
  payment_type?: 'alipay' | 'wechat'
  payment_qrcode?: string
  amount: string
  status: 'pending_review' | 'approved' | 'rejected' | 'paid'
  remark?: string
  reject_reason?: string
  created_at?: string
  updated_at?: string
}

export interface SettlementRecordListData {
  list: SettlementRecord[]
  total: number
  page: number
  page_size: number
  total_pages: number
}

/** 创建提现申请 */
export const createWithdraw = async (amount: string): Promise<{
  success: boolean
  message?: string
  data?: {
    id: number
    amount: string
    status: string
    alipay_id: string
    alipay_name?: string
    balance: string
    created_at?: string
  }
}> => {
  return post(`${PAYMENT_PREFIX}/withdraw`, { amount }, cloudApiConfig())
}

/** 查询结算记录 */
export const getSettlementRecords = async (page: number = 1, pageSize: number = 20): Promise<{
  success: boolean
  message?: string
  data?: SettlementRecordListData
}> => {
  return get(`${PAYMENT_PREFIX}/settlement-records?page=${page}&page_size=${pageSize}`, cloudApiConfig())
}
