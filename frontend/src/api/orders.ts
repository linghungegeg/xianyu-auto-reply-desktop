import { get, del, post } from '@/utils/request'
import type { Order, ApiResponse } from '@/types'

const ORDER_PREFIX = '/api/v1/orders'

// 订单详情类型
export interface OrderDetail extends Order {
  spec_name?: string
  spec_value?: string
  receiver_name?: string
  receiver_phone?: string
  receiver_address?: string
}

// 分页响应类型
export interface OrderListResponse {
  success: boolean
  data: Order[]
  total: number
  page: number
  page_size: number
  total_pages: number
}

// 手动发货响应类型
export interface ManualDeliveryResponse {
  success: boolean
  message: string
  data?: {
    order_no: string
    card_name: string
    card_type: string
  }
}

export interface FetchXianyuOrdersResponse {
  success: boolean
  message: string
  data?: {
    total_fetched: number
    new_inserted: number
    updated: number
    failed: number
    accounts_processed: number
    errors: string[]
  }
}

// 订单筛选参数
export interface OrderFilterParams {
  search?: string | null           // 搜索关键词（订单号、商品ID、买家ID）
  delivery_method?: string | null  // 发货方式：manual/auto/scheduled/none
  is_bargain?: boolean | null      // 是否小刀
  is_rated?: boolean | null        // 是否已评价
  start_date?: string | null       // 开始日期：YYYY-MM-DD
  end_date?: string | null         // 结束日期：YYYY-MM-DD
  delivery_send_status?: string | null  // 关联消息日志发送状态：success/failed/unknown
}

// 获取订单列表（分页）
export const getOrders = (
  cookieId?: string,
  status?: string,
  page: number = 1,
  pageSize: number = 20,
  filters?: OrderFilterParams
): Promise<OrderListResponse> => {
  const params = new URLSearchParams()
  if (cookieId) params.append('cookie_id', cookieId)
  if (status) params.append('status', status)
  params.append('page', String(page))
  params.append('page_size', String(pageSize))
  
  if (filters) {
    if (filters.search) {
      params.append('search', filters.search)
    }
    if (filters.delivery_method !== null && filters.delivery_method !== undefined) {
      params.append('delivery_method', filters.delivery_method)
    }
    if (filters.is_bargain !== null && filters.is_bargain !== undefined) {
      params.append('is_bargain', String(filters.is_bargain))
    }
    if (filters.is_rated !== null && filters.is_rated !== undefined) {
      params.append('is_rated', String(filters.is_rated))
    }
    if (filters.start_date) {
      params.append('start_date', filters.start_date)
    }
    if (filters.end_date) {
      params.append('end_date', filters.end_date)
    }
    if (filters.delivery_send_status !== null && filters.delivery_send_status !== undefined && filters.delivery_send_status !== '') {
      params.append('delivery_send_status', filters.delivery_send_status)
    }
  }
  
  return get(`${ORDER_PREFIX}?${params.toString()}`)
}

// 获取订单详情
export const getOrderDetail = (orderNo: string, refresh = false): Promise<{ success: boolean; data: OrderDetail }> => {
  return get(`${ORDER_PREFIX}/${orderNo}?refresh=${refresh}`)
}

// 删除订单
export const deleteOrder = (id: string): Promise<ApiResponse> => {
  return del(`${ORDER_PREFIX}/${id}`)
}

// 手动发货
export const manualDelivery = (orderNo: string): Promise<ManualDeliveryResponse> => {
  return post(`${ORDER_PREFIX}/manual-delivery`, { order_no: orderNo })
}

// 获取闲鱼订单并同步到数据库（单独设置10分钟超时）
export const noLogisticsDelivery = (orderNo: string): Promise<ManualDeliveryResponse> => {
  return post(`${ORDER_PREFIX}/no-logistics-delivery`, { order_no: orderNo })
}

export const cancelOrder = (orderNo: string): Promise<ApiResponse> => {
  return post(`${ORDER_PREFIX}/cancel`, { order_no: orderNo })
}

export const fetchXianyuOrders = (cookieId?: string): Promise<FetchXianyuOrdersResponse> => {
  return post(`${ORDER_PREFIX}/fetch-xianyu`, { cookie_id: cookieId || null }, { timeout: 600000 })
}

// 批量删除订单
export const batchDeleteOrders = (ids: number[]): Promise<ApiResponse> => {
  return post(`${ORDER_PREFIX}/batch-delete`, { ids })
}

// 更新订单状态 - 后端暂未实现
export const updateOrderStatus = async (_id: string, _status: string): Promise<ApiResponse> => {
  return { success: false, message: '后端暂未实现订单状态更新接口' }
}

// ==================== 售后（退款）操作 ====================
// 走闲鱼 mtop 接口，见 .docs/AFTER_SALES_API_INVENTORY.md

/** 退款详情里的一个渲染块（闲鱼服务端下发，按 render 类型展示） */
export interface RefundComponent {
  render: string
  data?: unknown
}

/** 退款详情里的可执行操作（服务端按当前状态下发，没出现的即不允许） */
export interface RefundAction {
  code: string | null
  name: string | null
  click_event_type?: string | null
  click_event_data?: Record<string, unknown>
}

export interface RefundDetail {
  refund_id: string
  order_id: string
  item_id: string
  refund_status: string
  components: RefundComponent[]
  actions: RefundAction[]
  basic: {
    refundStatusDesc?: string
    reasonText?: string
    applyMoney?: string
    goodsStatusDesc?: string
    csStatusDesc?: string
    gmtCreatedTime?: string
    disputeEndTime?: string
    [key: string]: unknown
  }
  status_nodes: { txt?: string; time?: string; nodeStatus?: string }[]
}

/** 退款详情 */
export const getRefundDetail = (
  cookieId: string,
  orderNo: string,
  refundId: string,
): Promise<ApiResponse<RefundDetail>> => {
  return post(`${ORDER_PREFIX}/refund/detail`, {
    cookie_id: cookieId,
    order_no: orderNo,
    refund_id: refundId,
  })
}

/**
 * 同意退款第一步：取支付宝实名验证链接与令牌。
 *
 * 闲鱼要求卖家先完成支付宝验证，验证通过后回传 token 才能提交同意退款。
 */
export const prepareAgreeRefund = (
  cookieId: string,
  refundId: string,
): Promise<ApiResponse<{ verify_url: string; token: string }>> => {
  return post(`${ORDER_PREFIX}/refund/agree/prepare`, {
    cookie_id: cookieId,
    refund_id: refundId,
  })
}

/** 同意退款（不可逆的资金操作） */
export const agreeRefund = (
  cookieId: string,
  refundId: string,
  authToken: string,
): Promise<ApiResponse> => {
  return post(`${ORDER_PREFIX}/refund/agree`, {
    cookie_id: cookieId,
    refund_id: refundId,
    auth_token: authToken,
  })
}

/** 取拒绝退款的原因选项 */
export const getRefundRefuseReasons = (
  cookieId: string,
  refundId: string,
): Promise<ApiResponse<{ module: unknown }>> => {
  return post(`${ORDER_PREFIX}/refund/refuse-reasons`, {
    cookie_id: cookieId,
    refund_id: refundId,
  })
}

/** 拒绝退款 */
export const refuseRefund = (
  cookieId: string,
  refundId: string,
  refuseReasonId: string,
  remark: string = '',
): Promise<ApiResponse> => {
  return post(`${ORDER_PREFIX}/refund/refuse`, {
    cookie_id: cookieId,
    refund_id: refundId,
    refuse_reason_id: refuseReasonId,
    remark,
  })
}

// ==================== 修改物流单号 / 订单备注 ====================

/** 按快递单号反查物流公司 */
export const guessCourier = (
  cookieId: string,
  mailNo: string,
): Promise<ApiResponse<{ cp_code: string; cp_name: string }>> => {
  return post(`${ORDER_PREFIX}/consign/guess-courier`, {
    cookie_id: cookieId,
    mail_no: mailNo,
  })
}

/** 修改物流单号（cp_code 留空时后端按单号自动识别） */
export const resendConsign = (
  cookieId: string,
  tradeId: string,
  mailNo: string,
  cpCode: string = '',
): Promise<ApiResponse> => {
  return post(`${ORDER_PREFIX}/consign/resend`, {
    cookie_id: cookieId,
    trade_id: tradeId,
    mail_no: mailNo,
    cp_code: cpCode,
  })
}

/**
 * 写订单备注（卖家侧备忘，买家看不到）。
 *
 * 闲鱼限制：不允许 emoji 与特殊符号，且**不能为空**（只能写入或覆盖）。
 */
export const addOrderMemo = (
  cookieId: string,
  orderId: string,
  memo: string,
): Promise<ApiResponse> => {
  return post(`${ORDER_PREFIX}/memo`, {
    cookie_id: cookieId,
    order_id: orderId,
    memo,
  })
}

// ==================== 投诉 ====================

export interface ComplaintListResult {
  list: Record<string, unknown>[]
  status_count_map: Record<string, number>
}

/** 投诉列表 */
export const listComplaints = (
  cookieId: string,
  orderId: string = '',
): Promise<ApiResponse<ComplaintListResult>> => {
  return post(`${ORDER_PREFIX}/complaint/list`, {
    cookie_id: cookieId,
    order_id: orderId,
  })
}

/** 投诉详情（按订单号查） */
export const getComplaintDetail = (
  cookieId: string,
  orderId: string,
): Promise<ApiResponse<{ detail: Record<string, unknown> }>> => {
  return post(`${ORDER_PREFIX}/complaint/detail`, {
    cookie_id: cookieId,
    order_id: orderId,
  })
}

/**
 * 提交投诉举证。
 *
 * 凭证图片需为闲鱼可访问的 URL（走 OSS 直传获取），本地地址闲鱼读不到。
 */
export const submitComplaintProof = (
  cookieId: string,
  complainId: string,
  proofDesc: string,
  proofMediaList: string[],
  mode: 'seller' | 'active' | 'passive' = 'seller',
): Promise<ApiResponse> => {
  return post(`${ORDER_PREFIX}/complaint/submit-proof`, {
    cookie_id: cookieId,
    complain_id: complainId,
    proof_desc: proofDesc,
    proof_media_list: proofMediaList,
    mode,
  })
}

/** 拒绝投诉（需带凭证） */
export const refuseComplaint = (
  cookieId: string,
  complainId: string,
  proofDesc: string,
  proofMediaList: string[],
): Promise<ApiResponse> => {
  return post(`${ORDER_PREFIX}/complaint/refuse`, {
    cookie_id: cookieId,
    complain_id: complainId,
    proof_desc: proofDesc,
    proof_media_list: proofMediaList,
  })
}

// ==================== 订单改价 / 延长提醒收货 / 赔付 / 小法庭 / 退运费 ====================
// 全部走闲鱼 mtop，见 .docs/AFTER_SALES_API_INVENTORY.md

/** 取改价页数据（商品信息与当前价格） */
export const getPriceAdjustRender = (
  cookieId: string,
  orderNo: string,
): Promise<ApiResponse<{ item: Record<string, unknown>; price: Record<string, unknown> }>> => {
  return post(`${ORDER_PREFIX}/price-adjust/render`, { cookie_id: cookieId, order_no: orderNo })
}

/**
 * 修改订单价格（卖家改价）。
 *
 * 金额单位是元，后端会换算成分；闲鱼要求价格大于 0。
 */
export const adjustOrderPrice = (
  cookieId: string,
  orderNo: string,
  modifyFee: number,
  newTransportFee?: number,
): Promise<ApiResponse> => {
  return post(`${ORDER_PREFIX}/price-adjust`, {
    cookie_id: cookieId,
    order_no: orderNo,
    modify_fee: modifyFee,
    new_transport_fee: newTransportFee ?? null,
  })
}

/** 延长买家收货时间（批量；days 仅支持 3/5/7/10） */
export const delayReceive = (
  cookieId: string,
  orderNos: string[],
  days: number,
): Promise<ApiResponse> => {
  return post(`${ORDER_PREFIX}/delay-receive`, {
    cookie_id: cookieId,
    order_nos: orderNos,
    days,
  })
}

/** 提醒买家确认收货（批量） */
export const remindReceive = (
  cookieId: string,
  orderNos: string[],
): Promise<ApiResponse> => {
  return post(`${ORDER_PREFIX}/remind-receive`, {
    cookie_id: cookieId,
    order_nos: orderNos,
  })
}

/** 取赔付详情 */
export const getCompensateDetail = (
  cookieId: string,
  orderNo: string,
  serviceCode: string,
): Promise<ApiResponse<{ detail: Record<string, unknown> }>> => {
  return post(`${ORDER_PREFIX}/compensate/detail`, {
    cookie_id: cookieId,
    order_no: orderNo,
    service_code: serviceCode,
  })
}

/** 支付赔付（需支付宝验证令牌，不可逆） */
export const payCompensate = (
  cookieId: string,
  orderNo: string,
  serviceCode: string,
  amount: number | string,
  authToken: string,
): Promise<ApiResponse> => {
  return post(`${ORDER_PREFIX}/compensate/pay`, {
    cookie_id: cookieId,
    order_no: orderNo,
    service_code: serviceCode,
    amount,
    auth_token: authToken,
  })
}

/** 取拒绝赔付的原因选项 */
export const getCompensateRefuseReasons = (
  cookieId: string,
  orderNo: string,
  serviceCode: string,
): Promise<ApiResponse<{ module: Record<string, unknown> }>> => {
  return post(`${ORDER_PREFIX}/compensate/refuse-reasons`, {
    cookie_id: cookieId,
    order_no: orderNo,
    service_code: serviceCode,
  })
}

/** 拒绝赔付（需上传凭证） */
export const refuseCompensate = (
  cookieId: string,
  orderNo: string,
  serviceCode: string,
  reasonChoices: string[],
  reasonDesc: string,
  refuseProofs: string[],
): Promise<ApiResponse> => {
  return post(`${ORDER_PREFIX}/compensate/refuse`, {
    cookie_id: cookieId,
    order_no: orderNo,
    service_code: serviceCode,
    reason_choices: reasonChoices,
    reason_desc: reasonDesc,
    refuse_proofs: refuseProofs,
  })
}

/** 取发起小法庭的页面数据 */
export const getDisputeCreatePage = (
  cookieId: string,
  orderNo: string,
  refundId: string = '',
): Promise<ApiResponse<{ page: Record<string, unknown> }>> => {
  return post(`${ORDER_PREFIX}/dispute/create-page`, {
    cookie_id: cookieId,
    order_no: orderNo,
    refund_id: refundId,
  })
}

/** 发起小法庭（平台介入裁定） */
export const createDispute = (
  cookieId: string,
  orderNo: string,
  text: string,
  options: {
    reasonTextId?: string
    reasonTag?: string
    reasonId?: string
    refundId?: string
    imageList?: string[]
  } = {},
): Promise<ApiResponse> => {
  return post(`${ORDER_PREFIX}/dispute/create`, {
    cookie_id: cookieId,
    order_no: orderNo,
    text,
    reason_text_id: options.reasonTextId || '',
    reason_tag: options.reasonTag || '',
    reason_id: options.reasonId || '',
    refund_id: options.refundId || '',
    image_list: options.imageList || [],
  })
}

/** 取纠纷会话 id */
export const getDisputeConversation = (
  cookieId: string,
  orderNo: string,
  refundId: string = '',
  disputeId: string = '',
): Promise<ApiResponse<{ conversation_id: string }>> => {
  return post(`${ORDER_PREFIX}/dispute/conversation`, {
    cookie_id: cookieId,
    order_no: orderNo,
    refund_id: refundId,
    dispute_id: disputeId,
  })
}

/** 取小法庭会话历史消息 */
export const getDisputeMessages = (
  cookieId: string,
  conversationId: string,
): Promise<ApiResponse<{ messages: Record<string, unknown>[] }>> => {
  return post(`${ORDER_PREFIX}/dispute/messages`, {
    cookie_id: cookieId,
    conversation_id: conversationId,
  })
}

/** 在小法庭会话里发消息 */
export const sendDisputeMessage = (
  cookieId: string,
  conversationId: string,
  text: string,
): Promise<ApiResponse> => {
  return post(`${ORDER_PREFIX}/dispute/send`, {
    cookie_id: cookieId,
    conversation_id: conversationId,
    text,
  })
}

/** 取退运费详情 */
export const getPostageRefundDetail = (
  cookieId: string,
  orderNo: string,
  refundId: string,
): Promise<ApiResponse<{ detail: Record<string, unknown> }>> => {
  return post(`${ORDER_PREFIX}/postage-refund/detail`, {
    cookie_id: cookieId,
    order_no: orderNo,
    refund_id: refundId,
  })
}

/** 支付退运费 */
export const payPostageRefund = (
  cookieId: string,
  orderNo: string,
  refundId: string,
  payType: string = 'alipay',
): Promise<ApiResponse> => {
  return post(`${ORDER_PREFIX}/postage-refund/pay`, {
    cookie_id: cookieId,
    order_no: orderNo,
    refund_id: refundId,
    pay_type: payType,
  })
}

/** 取拒绝退运费的原因选项 */
export const getPostageRefuseReasons = (
  cookieId: string,
  orderNo: string,
  refundId: string,
): Promise<ApiResponse<{ module: Record<string, unknown> }>> => {
  return post(`${ORDER_PREFIX}/postage-refund/refuse-reasons`, {
    cookie_id: cookieId,
    order_no: orderNo,
    refund_id: refundId,
  })
}

/** 拒绝退运费 */
export const refusePostageRefund = (
  cookieId: string,
  orderNo: string,
  refundId: string,
  refuseTag: string,
  reasonDesc: string = '',
  evidenceUrls: string[] = [],
): Promise<ApiResponse> => {
  return post(`${ORDER_PREFIX}/postage-refund/refuse`, {
    cookie_id: cookieId,
    order_no: orderNo,
    refund_id: refundId,
    refuse_tag: refuseTag,
    reason_desc: reasonDesc,
    evidence_urls: evidenceUrls,
  })
}

// ==================== 举证图片上传 ====================

/**
 * 把图片上传到闲鱼 CDN，返回闲鱼可访问的 URL。
 *
 * 售后举证类操作（投诉举证/赔付拒绝/小法庭/退运费拒绝）都要求凭证图片是
 * 闲鱼能读到的地址，本地地址闲鱼读不到，所以必须先走这一步换成公开 URL。
 */
export const uploadXianyuImage = (
  cookieId: string,
  file: File,
): Promise<ApiResponse<{ image_url: string }>> => {
  const form = new FormData()
  form.append('cookie_id', cookieId)
  form.append('image', file)
  return post('/api/v1/upload/upload-xianyu-image', form)
}

// ==================== P1 收货地址修改 ====================

/** 查买家是否申请了修改收货地址（modify_status=WAITING 表示待处理） */
export const getAddressModifyInfo = (
  cookieId: string,
  orderNo: string,
): Promise<
  ApiResponse<{
    modify_status: string
    modify_address: Record<string, unknown>
    current_address: Record<string, unknown>
    modify_deliver_id: string
  }>
> => {
  return post(`${ORDER_PREFIX}/address-modify/info`, { cookie_id: cookieId, order_no: orderNo })
}

/** 同意买家修改收货地址（deliverId 来自 info 接口） */
export const agreeAddressModify = (
  cookieId: string,
  orderNo: string,
  deliverId: string,
): Promise<ApiResponse> => {
  return post(`${ORDER_PREFIX}/address-modify/agree`, {
    cookie_id: cookieId,
    order_no: orderNo,
    deliver_id: deliverId,
  })
}

/** 拒绝买家修改收货地址 */
export const refuseAddressModify = (
  cookieId: string,
  orderNo: string,
  deliverId: string,
): Promise<ApiResponse> => {
  return post(`${ORDER_PREFIX}/address-modify/refuse`, {
    cookie_id: cookieId,
    order_no: orderNo,
    deliver_id: deliverId,
  })
}

/** 取订单的隐私收货地址（脱敏展示） */
export const getPrivacyAddress = (
  cookieId: string,
  orderNo: string,
): Promise<ApiResponse<{ address: Record<string, unknown> }>> => {
  return post(`${ORDER_PREFIX}/privacy-address`, { cookie_id: cookieId, order_no: orderNo })
}

// ==================== P2 退货地址库 ====================

export interface ReturnAddress {
  contactId?: string | number
  contactName?: string
  mobilePhone?: string
  provinceName?: string
  cityName?: string
  districtName?: string
  detailAddress?: string
  [key: string]: unknown
}

/** 取退货地址列表 */
export const listReturnAddresses = (
  cookieId: string,
): Promise<ApiResponse<{ addresses: ReturnAddress[] }>> => {
  return post(`${ORDER_PREFIX}/return-address/list`, { cookie_id: cookieId })
}

/** 取单个退货地址详情 */
export const getReturnAddress = (
  cookieId: string,
  contactId: string,
): Promise<ApiResponse<{ address: ReturnAddress }>> => {
  return post(`${ORDER_PREFIX}/return-address/detail`, {
    cookie_id: cookieId,
    contact_id: contactId,
  })
}

/** 新增退货地址 */
export const addReturnAddress = (
  cookieId: string,
  address: ReturnAddress,
): Promise<ApiResponse> => {
  return post(`${ORDER_PREFIX}/return-address/add`, { cookie_id: cookieId, address })
}

/** 更新退货地址（address 需含 contactId） */
export const updateReturnAddress = (
  cookieId: string,
  address: ReturnAddress,
): Promise<ApiResponse> => {
  return post(`${ORDER_PREFIX}/return-address/update`, { cookie_id: cookieId, address })
}

/** 删除退货地址 */
export const deleteReturnAddress = (
  cookieId: string,
  contactId: string,
): Promise<ApiResponse> => {
  return post(`${ORDER_PREFIX}/return-address/delete`, {
    cookie_id: cookieId,
    contact_id: contactId,
  })
}

/** 设为默认退货地址 */
export const setDefaultReturnAddress = (
  cookieId: string,
  contactId: string,
): Promise<ApiResponse> => {
  return post(`${ORDER_PREFIX}/return-address/set-default`, {
    cookie_id: cookieId,
    contact_id: contactId,
  })
}

// ==================== P2 发货地 ====================

/** 取默认发货地（部分账号可能无权限） */
export const getDeliveryPlace = (
  cookieId: string,
): Promise<ApiResponse<{ place: Record<string, unknown> }>> => {
  return post(`${ORDER_PREFIX}/delivery-place/detail`, { cookie_id: cookieId })
}

/** 设置发货地 */
export const setDeliveryPlace = (
  cookieId: string,
  place: Record<string, unknown>,
): Promise<ApiResponse> => {
  return post(`${ORDER_PREFIX}/delivery-place/set`, { cookie_id: cookieId, place })
}

// ==================== P2 发货与物流 ====================

/** 线下发货（填快递单号；cp_code 可用 guessCourier 反查） */
export const consignOffline = (
  cookieId: string,
  orderInfos: unknown,
  mailNo: string,
  cpCode: string,
  addressId?: string | number,
): Promise<ApiResponse> => {
  return post(`${ORDER_PREFIX}/consign/offline`, {
    cookie_id: cookieId,
    order_infos: orderInfos,
    mail_no: mailNo,
    cp_code: cpCode,
    address_id: addressId ?? null,
  })
}

/** Excel 批量发货（异步处理） */
export const consignExcel = (
  cookieId: string,
  fileKey: string,
): Promise<ApiResponse> => {
  return post(`${ORDER_PREFIX}/consign/excel`, { cookie_id: cookieId, file_key: fileKey })
}

/** 查物流轨迹（传订单号或快递单号任一） */
export const queryLogistics = (
  cookieId: string,
  tradeId: string = '',
  mailNo: string = '',
): Promise<ApiResponse<{ track: Record<string, unknown> }>> => {
  return post(`${ORDER_PREFIX}/logistics/track`, {
    cookie_id: cookieId,
    trade_id: tradeId,
    mail_no: mailNo,
  })
}

/** 取订单的退款时间线 */
export const getOrderTimeline = (
  cookieId: string,
  orderNo: string,
): Promise<
  ApiResponse<{
    refund_records: Record<string, unknown>[]
    postage_refund_records: Record<string, unknown>[]
  }>
> => {
  return post(`${ORDER_PREFIX}/timeline`, { cookie_id: cookieId, order_no: orderNo })
}

/** 取订单完整信息 */
export const getOrderFullInfo = (
  cookieId: string,
  orderNo: string,
): Promise<ApiResponse<{ order: Record<string, unknown> }>> => {
  return post(`${ORDER_PREFIX}/full-info`, { cookie_id: cookieId, order_no: orderNo })
}

/** 取未发货订单详情 */
export const getUnconsignDetail = (
  cookieId: string,
  orderNo: string,
): Promise<ApiResponse<{ detail: Record<string, unknown> }>> => {
  return post(`${ORDER_PREFIX}/unconsign-detail`, { cookie_id: cookieId, order_no: orderNo })
}

// ==================== P2 投诉赔付转账 ====================

/** 创建投诉赔付转账单，返回业务单号（随后调 payOrder 拉起支付宝） */
export const createComplainTransfer = (
  cookieId: string,
  payee: string,
  complainAmount: number | string,
  complainId: string,
): Promise<ApiResponse<{ biz_order_id: string }>> => {
  return post(`${ORDER_PREFIX}/complain/transfer`, {
    cookie_id: cookieId,
    payee,
    complain_amount: complainAmount,
    complain_id: complainId,
  })
}

/** 对支付单发起支付，返回支付宝跳转地址 */
export const payOrder = (
  cookieId: string,
  orderId: string,
): Promise<ApiResponse<{ alipay_url: string }>> => {
  return post(`${ORDER_PREFIX}/pay`, { cookie_id: cookieId, order_id: orderId })
}

// ==================== P3 发布辅助与投诉补充 ====================

/** 取发布可选类目（三级类目树） */
export const getPublishCategories = (
  cookieId: string,
): Promise<ApiResponse<{ categories: Record<string, unknown>[] }>> => {
  return post(`${ORDER_PREFIX}/publish/categories`, { cookie_id: cookieId, params: {} })
}

/** 取指定类目下的品牌（params 需含 channelCategoryId） */
export const getPublishBrands = (
  cookieId: string,
  channelCategoryId: string,
): Promise<ApiResponse<{ brands: Record<string, unknown>[] }>> => {
  return post(`${ORDER_PREFIX}/publish/brands`, {
    cookie_id: cookieId,
    params: { channelCategoryId },
  })
}

/** 取指定品牌下的型号 */
export const getPublishModels = (
  cookieId: string,
  params: Record<string, unknown>,
): Promise<ApiResponse<{ models: Record<string, unknown>[] }>> => {
  return post(`${ORDER_PREFIX}/publish/models`, { cookie_id: cookieId, params })
}

/** 撤销投诉申请 */
export const revokeComplaint = (
  cookieId: string,
  complainId: string,
): Promise<ApiResponse> => {
  return post(`${ORDER_PREFIX}/complain/revoke`, {
    cookie_id: cookieId,
    complain_id: complainId,
  })
}

/** 取投诉退款页面数据（赔付金额等） */
export const getComplainReturnMoneyPage = (
  cookieId: string,
  orderNo: string,
): Promise<ApiResponse<{ page: Record<string, unknown> }>> => {
  return post(`${ORDER_PREFIX}/complain/return-money-page`, {
    cookie_id: cookieId,
    order_no: orderNo,
  })
}
