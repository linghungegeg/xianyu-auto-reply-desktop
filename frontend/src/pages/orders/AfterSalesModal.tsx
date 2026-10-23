/**
 * 订单售后操作弹窗：改价 / 延长提醒收货 / 赔付 / 小法庭 / 退运费
 *
 * 全部走闲鱼 mtop（见 .docs/AFTER_SALES_API_INVENTORY.md）。几个实测约束已体现在这里：
 *
 * - **改价**金额以元输入，后端换算成分；闲鱼要求价格大于 0。
 * - **延长收货**天数只支持 3/5/7/10（闲鱼页面的选项），后端传的是秒。
 * - **赔付支付**与同意退款共用支付宝实名验证令牌机制，所以也要先取验证链接。
 * - **批量接口**（延长/提醒收货）HTTP 层总是 SUCCESS，逐单结果在 module 里。
 *   后端已解析并如实返回，这里按成功/失败数分别提示。
 * - 举证类操作（赔付拒绝、小法庭、退运费拒绝）需要**闲鱼可访问的图片 URL**，
 *   本地地址闲鱼读不到，故这里明确提示用户填写图片链接。
 */
import { useState, type Dispatch, type SetStateAction } from 'react'
import { AlertTriangle, Loader2, X } from 'lucide-react'
import {
  adjustOrderPrice,
  agreeAddressModify,
  createDispute,
  delayReceive,
  getAddressModifyInfo,
  getCompensateDetail,
  getOrderTimeline,
  getPostageRefundDetail,
  getPriceAdjustRender,
  payCompensate,
  payPostageRefund,
  queryLogistics,
  refuseAddressModify,
  refuseCompensate,
  refusePostageRefund,
  remindReceive,
  submitComplaintProof,
  uploadXianyuImage,
} from '@/api/orders'
import { useUIStore } from '@/store/uiStore'
import { getApiErrorMessage } from '@/utils/request'

interface Props {
  cookieId: string
  orderNo: string
  /** 退款单号（赔付 / 退运费需要） */
  refundId?: string
  onClose: () => void
  onSuccess: () => void
}

type TabKey =
  | 'price'
  | 'receive'
  | 'compensate'
  | 'dispute'
  | 'postage'
  | 'complaint'
  | 'address'
  | 'logistics'

const TABS: { key: TabKey; label: string }[] = [
  { key: 'price', label: '改价' },
  { key: 'receive', label: '收货' },
  { key: 'compensate', label: '赔付' },
  { key: 'dispute', label: '小法庭' },
  { key: 'postage', label: '退运费' },
  { key: 'complaint', label: '投诉' },
  { key: 'address', label: '改地址' },
  { key: 'logistics', label: '物流' },
]

/** 把地址对象拼成一行可读文本（闲鱼字段名不统一，逐个兜底） */
function formatAddress(address: Record<string, unknown>): string {
  if (!address || !Object.keys(address).length) return '（无）'
  const parts = [
    address.name ?? address.contactName ?? address.receiverName,
    address.phone ?? address.mobilePhone ?? address.receiverPhone,
    address.province ?? address.provinceName,
    address.city ?? address.cityName,
    address.district ?? address.districtName,
    address.detailAddress ?? address.address ?? address.detail,
  ]
  const text = parts
    .filter((part) => part !== undefined && part !== null && part !== '')
    .join(' ')
  return text || JSON.stringify(address)
}

export function AfterSalesModal({ cookieId, orderNo, refundId = '', onClose, onSuccess }: Props) {
  const { addToast } = useUIStore()
  const [tab, setTab] = useState<TabKey>('price')
  const [busy, setBusy] = useState(false)

  // 改价
  const [currentPrice, setCurrentPrice] = useState<string>('')
  const [modifyFee, setModifyFee] = useState('')
  const [transportFee, setTransportFee] = useState('')

  // 收货
  const [delayDays, setDelayDays] = useState(3)

  // 赔付
  const [serviceCode, setServiceCode] = useState('')
  const [compensateAmount, setCompensateAmount] = useState('')
  const [compensateAuthToken, setCompensateAuthToken] = useState('')

  // 赔付拒绝（需原因与凭证）
  const [compensateRefuseReason, setCompensateRefuseReason] = useState('other')
  const [compensateRefuseDesc, setCompensateRefuseDesc] = useState('')

  // 投诉举证
  const [complainId, setComplainId] = useState('')
  const [complaintProofDesc, setComplaintProofDesc] = useState('')
  const [complaintImages, setComplaintImages] = useState<string[]>([])

  // 改地址（买家申请修改收货地址）
  const [addrModify, setAddrModify] = useState<{
    status: string
    deliverId: string
    current: Record<string, unknown>
    modified: Record<string, unknown>
  } | null>(null)

  // 物流与时间线
  const [trackMailNo, setTrackMailNo] = useState('')
  const [trackResult, setTrackResult] = useState<Record<string, unknown> | null>(null)
  const [timeline, setTimeline] = useState<Record<string, unknown>[]>([])

  // 小法庭
  const [disputeText, setDisputeText] = useState('')
  // 举证图片：先上传到闲鱼 CDN 换成公开 URL（本地地址闲鱼读不到）
  const [disputeImages, setDisputeImages] = useState<string[]>([])
  const [uploading, setUploading] = useState(false)

  // 退运费
  const [postageRefuseTag, setPostageRefuseTag] = useState('')
  const [postageReasonDesc, setPostageReasonDesc] = useState('')

  const run = async (label: string, action: () => Promise<{ success: boolean; message?: string }>) => {
    setBusy(true)
    try {
      const result = await action()
      if (result.success) {
        addToast({ type: 'success', message: result.message || `${label}成功` })
        onSuccess()
      } else {
        addToast({ type: 'error', message: result.message || `${label}失败` })
      }
      return result.success
    } catch (err) {
      addToast({ type: 'error', message: getApiErrorMessage(err, `${label}失败`) })
      return false
    } finally {
      setBusy(false)
    }
  }

  /** 改价前先拉当前价格，便于用户对照 */
  const handleLoadPrice = async () => {
    setBusy(true)
    try {
      const result = await getPriceAdjustRender(cookieId, orderNo)
      if (result.success && result.data) {
        const price = result.data.price || {}
        setCurrentPrice(String(price.auctionPrice ?? '-'))
        setModifyFee(String(price.auctionPrice ?? ''))
        setTransportFee(String(price.postFee ?? '0'))
      } else {
        addToast({ type: 'error', message: result.message || '获取改价信息失败' })
      }
    } catch (err) {
      addToast({ type: 'error', message: getApiErrorMessage(err, '获取改价信息失败') })
    } finally {
      setBusy(false)
    }
  }

  const handleAdjustPrice = async () => {
    const fee = Number(modifyFee)
    if (!Number.isFinite(fee) || fee <= 0) {
      addToast({ type: 'warning', message: '请输入大于 0 的商品价格' })
      return
    }
    const transport = transportFee.trim() === '' ? undefined : Number(transportFee)
    if (transport !== undefined && (!Number.isFinite(transport) || transport < 0)) {
      addToast({ type: 'warning', message: '运费不能为负数' })
      return
    }
    if (!window.confirm(`确认把订单价格改为 ¥${fee.toFixed(2)}？`)) return
    await run('改价', () => adjustOrderPrice(cookieId, orderNo, fee, transport))
  }

  const handleDelay = async () => {
    if (!window.confirm(`确认为该订单延长收货 ${delayDays} 天？`)) return
    await run('延长收货', () => delayReceive(cookieId, [orderNo], delayDays))
  }

  const handleRemind = async () => {
    if (!window.confirm('确认提醒买家确认收货？')) return
    await run('提醒收货', () => remindReceive(cookieId, [orderNo]))
  }

  const handleLoadCompensate = async () => {
    if (!serviceCode.trim()) {
      addToast({ type: 'warning', message: '请先填写赔付服务编码' })
      return
    }
    setBusy(true)
    try {
      const result = await getCompensateDetail(cookieId, orderNo, serviceCode.trim())
      if (result.success) {
        addToast({ type: 'success', message: '已获取赔付详情' })
      } else {
        addToast({ type: 'error', message: result.message || '获取赔付详情失败' })
      }
    } catch (err) {
      addToast({ type: 'error', message: getApiErrorMessage(err, '获取赔付详情失败') })
    } finally {
      setBusy(false)
    }
  }

  const handlePayCompensate = async () => {
    if (!serviceCode.trim()) {
      addToast({ type: 'warning', message: '请先填写赔付服务编码' })
      return
    }
    if (!compensateAuthToken.trim()) {
      addToast({
        type: 'warning',
        message: '请先完成支付宝实名验证并填写令牌（与同意退款同一套验证流程）',
      })
      return
    }
    if (!window.confirm('确认支付该笔赔付？该操作不可撤销。')) return
    await run('支付赔付', () =>
      payCompensate(cookieId, orderNo, serviceCode.trim(), compensateAmount.trim(), compensateAuthToken.trim()),
    )
  }

  const handleRefuseCompensate = async () => {
    if (!serviceCode.trim()) {
      addToast({ type: 'warning', message: '请先填写赔付服务编码' })
      return
    }
    if (!compensateRefuseReason.trim()) {
      addToast({ type: 'warning', message: '请填写拒绝原因' })
      return
    }
    if (!disputeImages.length) {
      addToast({ type: 'warning', message: '请先上传凭证图片（闲鱼要求至少一张）' })
      return
    }
    if (!window.confirm('确认拒绝该笔赔付？')) return
    await run('拒绝赔付', () =>
      refuseCompensate(
        cookieId,
        orderNo,
        serviceCode.trim(),
        [compensateRefuseReason.trim()],
        compensateRefuseDesc.trim(),
        disputeImages,
      ),
    )
  }

  /** 提交投诉举证（凭证图片必填，闲鱼要求至少一张） */
  const handleSubmitComplaintProof = async () => {
    if (!complainId.trim()) {
      addToast({ type: 'warning', message: '请填写投诉单号' })
      return
    }
    if (!complaintImages.length) {
      addToast({ type: 'warning', message: '请先上传凭证图片（闲鱼要求至少一张）' })
      return
    }
    if (!window.confirm('确认提交举证？')) return
    await run('提交举证', () =>
      submitComplaintProof(
        cookieId,
        complainId.trim(),
        complaintProofDesc.trim(),
        complaintImages,
        'seller',
      ),
    )
  }

  /** 查买家是否申请了改收货地址 */
  const handleLoadAddressModify = async () => {
    setBusy(true)
    try {
      const result = await getAddressModifyInfo(cookieId, orderNo)
      if (result.success && result.data) {
        const data = result.data
        setAddrModify({
          status: data.modify_status,
          deliverId: data.modify_deliver_id,
          current: data.current_address || {},
          modified: data.modify_address || {},
        })
        if (data.modify_status !== 'WAITING') {
          addToast({ type: 'info', message: '该订单当前没有待处理的改地址申请' })
        }
      } else {
        addToast({ type: 'error', message: result.message || '查询失败' })
      }
    } catch (err) {
      addToast({ type: 'error', message: getApiErrorMessage(err, '查询改地址申请失败') })
    } finally {
      setBusy(false)
    }
  }

  const handleAddressDecision = async (agree: boolean) => {
    if (!addrModify?.deliverId) {
      addToast({ type: 'warning', message: '缺少 deliverId，请先查询申请' })
      return
    }
    const action = agree ? '同意' : '拒绝'
    if (!window.confirm(`确认${action}买家修改收货地址？`)) return
    const done = await run(`${action}修改地址`, () =>
      agree
        ? agreeAddressModify(cookieId, orderNo, addrModify.deliverId)
        : refuseAddressModify(cookieId, orderNo, addrModify.deliverId),
    )
    if (done) setAddrModify(null)
  }

  /** 查物流轨迹 */
  const handleQueryLogistics = async () => {
    const trimmed = trackMailNo.trim()
    if (!trimmed) {
      addToast({ type: 'warning', message: '请填写快递单号' })
      return
    }
    setBusy(true)
    try {
      const result = await queryLogistics(cookieId, '', trimmed)
      if (result.success && result.data) {
        const track = result.data.track || {}
        setTrackResult(track)
        if (!Object.keys(track).length) {
          addToast({ type: 'info', message: '未查到该单号的物流信息' })
        }
      } else {
        addToast({ type: 'error', message: result.message || '查询物流失败' })
      }
    } catch (err) {
      addToast({ type: 'error', message: getApiErrorMessage(err, '查询物流失败') })
    } finally {
      setBusy(false)
    }
  }

  /** 查退款时间线 */
  const handleLoadTimeline = async () => {
    setBusy(true)
    try {
      const result = await getOrderTimeline(cookieId, orderNo)
      if (result.success && result.data) {
        const records = [
          ...(result.data.refund_records || []),
          ...(result.data.postage_refund_records || []),
        ]
        setTimeline(records)
        if (!records.length) {
          addToast({ type: 'info', message: '该订单暂无退款记录' })
        }
      } else {
        addToast({ type: 'error', message: result.message || '获取时间线失败' })
      }
    } catch (err) {
      addToast({ type: 'error', message: getApiErrorMessage(err, '获取退款时间线失败') })
    } finally {
      setBusy(false)
    }
  }

  const handleCreateDispute = async () => {
    if (!disputeText.trim()) {
      addToast({ type: 'warning', message: '请填写诉求说明' })
      return
    }
    if (!window.confirm('确认发起小法庭？平台将介入裁定。')) return
    await run('发起小法庭', () =>
      createDispute(cookieId, orderNo, disputeText.trim(), {
        refundId,
        imageList: disputeImages,
      }),
    )
  }

  /**
   * 选图后立即上传到闲鱼 CDN，拿到闲鱼可访问的 URL。
   *
   * 举证类接口只接受闲鱼能读到的地址，本地路径会被判为无效。
   */
  const handleUploadImagesFor = async (
    files: FileList | null,
    setTarget: Dispatch<SetStateAction<string[]>>,
  ) => {
    if (!files || !files.length) return
    setUploading(true)
    try {
      const uploaded: string[] = []
      for (const file of Array.from(files)) {
        const result = await uploadXianyuImage(cookieId, file)
        if (result.success && result.data?.image_url) {
          uploaded.push(result.data.image_url)
        } else {
          addToast({ type: 'error', message: result.message || `${file.name} 上传失败` })
        }
      }
      if (uploaded.length) {
        setTarget((previous) => [...previous, ...uploaded])
        addToast({ type: 'success', message: `已上传 ${uploaded.length} 张凭证图片` })
      }
    } catch (err) {
      addToast({ type: 'error', message: getApiErrorMessage(err, '上传凭证图片失败') })
    } finally {
      setUploading(false)
    }
  }

  const handleLoadPostage = async () => {
    if (!refundId) {
      addToast({ type: 'warning', message: '该订单没有退款单号，无法查询退运费' })
      return
    }
    setBusy(true)
    try {
      const result = await getPostageRefundDetail(cookieId, orderNo, refundId)
      if (result.success) {
        addToast({ type: 'success', message: '已获取退运费详情' })
      } else {
        addToast({ type: 'error', message: result.message || '获取退运费详情失败' })
      }
    } catch (err) {
      addToast({ type: 'error', message: getApiErrorMessage(err, '获取退运费详情失败') })
    } finally {
      setBusy(false)
    }
  }

  const handlePayPostage = async () => {
    if (!refundId) {
      addToast({ type: 'warning', message: '该订单没有退款单号，无法支付退运费' })
      return
    }
    if (!window.confirm('确认支付该笔退运费？该操作不可撤销。')) return
    await run('支付退运费', () => payPostageRefund(cookieId, orderNo, refundId))
  }

  const handleRefusePostage = async () => {
    if (!refundId) {
      addToast({ type: 'warning', message: '该订单没有退款单号' })
      return
    }
    if (!postageRefuseTag.trim()) {
      addToast({ type: 'warning', message: '请填写拒绝原因标识' })
      return
    }
    if (!window.confirm('确认拒绝该笔退运费？')) return
    await run('拒绝退运费', () =>
      refusePostageRefund(cookieId, orderNo, refundId, postageRefuseTag.trim(), postageReasonDesc.trim()),
    )
  }

  const inputClass =
    'w-full px-3 py-2 text-sm border border-slate-300 dark:border-slate-600 rounded-md bg-white dark:bg-slate-700 text-slate-700 dark:text-slate-200 focus:outline-none focus:ring-1 focus:ring-blue-500'
  const primaryBtn =
    'inline-flex items-center gap-1 px-4 py-2 text-sm rounded-md bg-blue-600 text-white hover:bg-blue-700 disabled:opacity-50'

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50">
      <div className="bg-white dark:bg-slate-800 rounded-lg shadow-xl w-full max-w-lg mx-4 max-h-[85vh] flex flex-col">
        {/* 头部 */}
        <div className="flex items-center justify-between px-6 py-4 border-b border-slate-200 dark:border-slate-700">
          <h3 className="text-lg font-medium text-slate-800 dark:text-slate-100">
            售后操作
            <span className="ml-2 text-xs font-normal text-slate-400">#{orderNo}</span>
          </h3>
          <button onClick={onClose} className="text-slate-400 hover:text-slate-600 dark:hover:text-slate-200">
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* 切换 */}
        <div className="flex border-b border-slate-200 dark:border-slate-700 overflow-x-auto">
          {TABS.map((item) => (
            <button
              key={item.key}
              onClick={() => setTab(item.key)}
              className={`px-4 py-2.5 text-sm whitespace-nowrap ${
                tab === item.key
                  ? 'border-b-2 border-blue-500 text-blue-600 dark:text-blue-400'
                  : 'text-slate-500 dark:text-slate-400'
              }`}
            >
              {item.label}
            </button>
          ))}
        </div>

        {/* 内容 */}
        <div className="px-6 py-4 space-y-4 overflow-y-auto flex-1">
          {tab === 'price' && (
            <>
              <div className="flex items-center gap-2">
                <button
                  onClick={handleLoadPrice}
                  disabled={busy}
                  className="inline-flex items-center gap-1 px-3 py-1.5 text-sm rounded-md border border-slate-300 dark:border-slate-600 text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-700 disabled:opacity-50"
                >
                  {busy && <Loader2 className="w-3 h-3 animate-spin" />}
                  读取当前价格
                </button>
                {currentPrice && (
                  <span className="text-xs text-slate-400">当前商品价格：¥{currentPrice}</span>
                )}
              </div>
              <div>
                <label className="block text-sm font-medium text-slate-700 dark:text-slate-300 mb-1">
                  新的商品价格（元）
                </label>
                <input
                  type="number"
                  step="0.01"
                  min="0.01"
                  value={modifyFee}
                  onChange={(e) => setModifyFee(e.target.value)}
                  placeholder="必须大于 0"
                  className={inputClass}
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-slate-700 dark:text-slate-300 mb-1">
                  新的运费（元，留空表示不改）
                </label>
                <input
                  type="number"
                  step="0.01"
                  min="0"
                  value={transportFee}
                  onChange={(e) => setTransportFee(e.target.value)}
                  className={inputClass}
                />
              </div>
              <p className="text-xs text-slate-400">
                改价后买家按新价格付款。闲鱼要求商品价格大于 0。
              </p>
              <button onClick={handleAdjustPrice} disabled={busy} className={primaryBtn}>
                {busy && <Loader2 className="w-3 h-3 animate-spin" />}
                提交改价
              </button>
            </>
          )}

          {tab === 'receive' && (
            <>
              <div>
                <label className="block text-sm font-medium text-slate-700 dark:text-slate-300 mb-1">
                  延长收货天数
                </label>
                <select
                  value={delayDays}
                  onChange={(e) => setDelayDays(Number(e.target.value))}
                  className={inputClass}
                >
                  {[3, 5, 7, 10].map((day) => (
                    <option key={day} value={day}>
                      {day} 天
                    </option>
                  ))}
                </select>
              </div>
              <div className="flex gap-2">
                <button onClick={handleDelay} disabled={busy} className={primaryBtn}>
                  {busy && <Loader2 className="w-3 h-3 animate-spin" />}
                  延长收货
                </button>
                <button
                  onClick={handleRemind}
                  disabled={busy}
                  className="inline-flex items-center gap-1 px-4 py-2 text-sm rounded-md border border-slate-300 dark:border-slate-600 text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-700 disabled:opacity-50"
                >
                  提醒买家收货
                </button>
              </div>
              <p className="text-xs text-slate-400">
                仅对待收货状态的订单有效；状态不符时闲鱼会返回具体原因。
              </p>
            </>
          )}

          {tab === 'compensate' && (
            <>
              <div>
                <label className="block text-sm font-medium text-slate-700 dark:text-slate-300 mb-1">
                  赔付服务编码
                </label>
                <input
                  type="text"
                  value={serviceCode}
                  onChange={(e) => setServiceCode(e.target.value)}
                  placeholder="来自赔付通知，例如服务类型编码"
                  className={inputClass}
                />
              </div>
              <button
                onClick={handleLoadCompensate}
                disabled={busy}
                className="inline-flex items-center gap-1 px-3 py-1.5 text-sm rounded-md border border-slate-300 dark:border-slate-600 text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-700 disabled:opacity-50"
              >
                查看赔付详情
              </button>
              <div className="rounded-md border border-amber-200 dark:border-amber-800 bg-amber-50 dark:bg-amber-900/20 px-3 py-2 space-y-2">
                <div className="flex items-start gap-2 text-xs text-amber-800 dark:text-amber-200">
                  <AlertTriangle className="w-3.5 h-3.5 mt-0.5 shrink-0" />
                  <span>
                    支付赔付是不可逆的资金操作，需先完成支付宝实名验证（与同意退款同一套流程）。
                  </span>
                </div>
                <input
                  type="text"
                  value={compensateAmount}
                  onChange={(e) => setCompensateAmount(e.target.value)}
                  placeholder="赔付金额（分）"
                  className={inputClass}
                />
                <input
                  type="text"
                  value={compensateAuthToken}
                  onChange={(e) => setCompensateAuthToken(e.target.value)}
                  placeholder="支付宝验证令牌 authToken"
                  className={inputClass}
                />
                <div className="flex gap-2">
                  <button onClick={handlePayCompensate} disabled={busy} className={primaryBtn}>
                    支付赔付
                  </button>
                </div>
              </div>

              {/* 拒绝赔付：需原因与凭证 */}
              <div className="rounded-md border border-slate-200 dark:border-slate-700 px-3 py-3 space-y-2">
                <div className="text-sm font-medium text-slate-700 dark:text-slate-300">
                  拒绝赔付
                </div>
                <input
                  type="text"
                  value={compensateRefuseReason}
                  onChange={(e) => setCompensateRefuseReason(e.target.value)}
                  placeholder="拒绝原因标识（来自原因选项）"
                  className={inputClass}
                />
                <input
                  type="text"
                  value={compensateRefuseDesc}
                  onChange={(e) => setCompensateRefuseDesc(e.target.value)}
                  placeholder="补充说明（可选）"
                  className={inputClass}
                />
                <div>
                  <label className="block text-xs text-slate-500 dark:text-slate-400 mb-1">
                    凭证图片（必填，闲鱼要求至少一张）
                  </label>
                  <input
                    type="file"
                    accept="image/*"
                    multiple
                    onChange={(e) => {
                      void handleUploadImagesFor(e.target.files, setDisputeImages)
                      e.target.value = ''
                    }}
                    disabled={uploading}
                    className="block w-full text-sm text-slate-500 file:mr-3 file:py-1.5 file:px-3 file:rounded-md file:border-0 file:text-sm file:bg-blue-50 file:text-blue-700 hover:file:bg-blue-100 disabled:opacity-50"
                  />
                  {uploading && (
                    <div className="mt-1 inline-flex items-center gap-1 text-xs text-slate-400">
                      <Loader2 className="w-3 h-3 animate-spin" />
                      正在上传到闲鱼...
                    </div>
                  )}
                  {disputeImages.length > 0 && (
                    <div className="mt-1 text-xs text-emerald-600 dark:text-emerald-400">
                      已上传 {disputeImages.length} 张凭证
                    </div>
                  )}
                </div>
                <button
                  onClick={handleRefuseCompensate}
                  disabled={busy}
                  className="inline-flex items-center gap-1 px-3 py-1.5 text-sm rounded-md border border-slate-300 dark:border-slate-600 text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-700 disabled:opacity-50"
                >
                  提交拒绝
                </button>
              </div>
            </>
          )}

          {tab === 'dispute' && (
            <>
              <div>
                <label className="block text-sm font-medium text-slate-700 dark:text-slate-300 mb-1">
                  诉求说明
                </label>
                <textarea
                  value={disputeText}
                  onChange={(e) => setDisputeText(e.target.value)}
                  rows={4}
                  placeholder="说明你的事实依据与诉求"
                  className={inputClass}
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-slate-700 dark:text-slate-300 mb-1">
                  举证图片（可选）
                </label>
                <input
                  type="file"
                  accept="image/*"
                  multiple
                  onChange={(e) => {
                    void handleUploadImagesFor(e.target.files, setDisputeImages)
                    e.target.value = ''
                  }}
                  disabled={uploading}
                  className="block w-full text-sm text-slate-500 file:mr-3 file:py-1.5 file:px-3 file:rounded-md file:border-0 file:text-sm file:bg-blue-50 file:text-blue-700 hover:file:bg-blue-100 disabled:opacity-50"
                />
                {uploading && (
                  <div className="mt-1 inline-flex items-center gap-1 text-xs text-slate-400">
                    <Loader2 className="w-3 h-3 animate-spin" />
                    正在上传到闲鱼...
                  </div>
                )}
                {disputeImages.length > 0 && (
                  <div className="mt-2 space-y-1">
                    {disputeImages.map((url) => (
                      <div key={url} className="flex items-center gap-2 text-xs text-slate-500">
                        <span className="truncate flex-1">{url}</span>
                        <button
                          onClick={() => setDisputeImages((prev) => prev.filter((item) => item !== url))}
                          className="text-red-500 hover:underline shrink-0"
                        >
                          移除
                        </button>
                      </div>
                    ))}
                  </div>
                )}
                <p className="mt-1 text-xs text-slate-400">
                  图片会自动上传到闲鱼（本地图片闲鱼读不到），上传后可在此预览与移除。
                </p>
              </div>
              <button onClick={handleCreateDispute} disabled={busy} className={primaryBtn}>
                {busy && <Loader2 className="w-3 h-3 animate-spin" />}
                发起小法庭
              </button>
              <p className="text-xs text-slate-400">
                小法庭由平台介入裁定，提交后按闲鱼流程处理。
              </p>
            </>
          )}

          {tab === 'postage' && (
            <>
              <button
                onClick={handleLoadPostage}
                disabled={busy}
                className="inline-flex items-center gap-1 px-3 py-1.5 text-sm rounded-md border border-slate-300 dark:border-slate-600 text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-700 disabled:opacity-50"
              >
                查看退运费详情
              </button>
              <div className="flex gap-2">
                <button onClick={handlePayPostage} disabled={busy} className={primaryBtn}>
                  支付退运费
                </button>
              </div>
              <div className="rounded-md border border-slate-200 dark:border-slate-700 px-3 py-3 space-y-2">
                <div className="text-sm font-medium text-slate-700 dark:text-slate-300">
                  拒绝退运费
                </div>
                <input
                  type="text"
                  value={postageRefuseTag}
                  onChange={(e) => setPostageRefuseTag(e.target.value)}
                  placeholder="拒绝原因标识（来自原因选项）"
                  className={inputClass}
                />
                <textarea
                  value={postageReasonDesc}
                  onChange={(e) => setPostageReasonDesc(e.target.value)}
                  rows={2}
                  placeholder="补充说明（可选）"
                  className={inputClass}
                />
                <button
                  onClick={handleRefusePostage}
                  disabled={busy}
                  className="inline-flex items-center gap-1 px-3 py-1.5 text-sm rounded-md border border-slate-300 dark:border-slate-600 text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-700 disabled:opacity-50"
                >
                  提交拒绝
                </button>
              </div>
            </>
          )}

          {tab === 'complaint' && (
            <>
              <div>
                <label className="block text-sm font-medium text-slate-700 dark:text-slate-300 mb-1">
                  投诉单号
                </label>
                <input
                  type="text"
                  value={complainId}
                  onChange={(e) => setComplainId(e.target.value)}
                  placeholder="来自投诉列表的 complainId"
                  className={inputClass}
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-slate-700 dark:text-slate-300 mb-1">
                  举证说明
                </label>
                <textarea
                  value={complaintProofDesc}
                  onChange={(e) => setComplaintProofDesc(e.target.value)}
                  rows={4}
                  placeholder="说明你的事实依据"
                  className={inputClass}
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-slate-700 dark:text-slate-300 mb-1">
                  凭证图片（必填，闲鱼要求至少一张）
                </label>
                <input
                  type="file"
                  accept="image/*"
                  multiple
                  onChange={(e) => {
                    void handleUploadImagesFor(e.target.files, setComplaintImages)
                    e.target.value = ''
                  }}
                  disabled={uploading}
                  className="block w-full text-sm text-slate-500 file:mr-3 file:py-1.5 file:px-3 file:rounded-md file:border-0 file:text-sm file:bg-blue-50 file:text-blue-700 hover:file:bg-blue-100 disabled:opacity-50"
                />
                {uploading && (
                  <div className="mt-1 inline-flex items-center gap-1 text-xs text-slate-400">
                    <Loader2 className="w-3 h-3 animate-spin" />
                    正在上传到闲鱼...
                  </div>
                )}
                {complaintImages.length > 0 && (
                  <div className="mt-1 text-xs text-emerald-600 dark:text-emerald-400">
                    已上传 {complaintImages.length} 张凭证
                  </div>
                )}
              </div>
              <button onClick={handleSubmitComplaintProof} disabled={busy} className={primaryBtn}>
                {busy && <Loader2 className="w-3 h-3 animate-spin" />}
                提交举证
              </button>
              <p className="text-xs text-slate-400">
                举证需上传凭证；闲鱼只接受可公开访问的图片，上传后会自动转换为闲鱼地址。
              </p>
            </>
          )}

          {tab === 'address' && (
            <>
              <button
                onClick={handleLoadAddressModify}
                disabled={busy}
                className="inline-flex items-center gap-1 px-3 py-1.5 text-sm rounded-md border border-slate-300 dark:border-slate-600 text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-700 disabled:opacity-50"
              >
                {busy && <Loader2 className="w-3 h-3 animate-spin" />}
                查询改地址申请
              </button>

              {addrModify && (
                <div className="rounded-md border border-slate-200 dark:border-slate-700 px-3 py-3 space-y-2 text-sm">
                  <div className="text-slate-500 dark:text-slate-400">
                    状态：
                    <span className="text-slate-700 dark:text-slate-200">
                      {addrModify.status === 'WAITING'
                        ? '待处理'
                        : addrModify.status || '无申请'}
                    </span>
                  </div>
                  <div className="space-y-2">
                    <div className="rounded bg-slate-50 dark:bg-slate-700/40 px-2 py-1.5">
                      <div className="text-xs text-slate-400">当前地址</div>
                      <div className="text-xs text-slate-700 dark:text-slate-200 break-all">
                        {formatAddress(addrModify.current)}
                      </div>
                    </div>
                    <div className="rounded bg-amber-50 dark:bg-amber-900/20 px-2 py-1.5">
                      <div className="text-xs text-slate-400">申请改为</div>
                      <div className="text-xs text-slate-700 dark:text-slate-200 break-all">
                        {formatAddress(addrModify.modified)}
                      </div>
                    </div>
                  </div>
                  {addrModify.status === 'WAITING' && (
                    <div className="flex gap-2 pt-1">
                      <button
                        onClick={() => handleAddressDecision(true)}
                        disabled={busy}
                        className={primaryBtn}
                      >
                        同意修改
                      </button>
                      <button
                        onClick={() => handleAddressDecision(false)}
                        disabled={busy}
                        className="inline-flex items-center gap-1 px-3 py-1.5 text-sm rounded-md border border-slate-300 dark:border-slate-600 text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-700 disabled:opacity-50"
                      >
                        拒绝修改
                      </button>
                    </div>
                  )}
                </div>
              )}
              <p className="text-xs text-slate-400">
                买家下单后可申请改收货地址，需卖家同意才生效；仅特定订单状态支持。
              </p>
            </>
          )}

          {tab === 'logistics' && (
            <>
              <div>
                <label className="block text-sm font-medium text-slate-700 dark:text-slate-300 mb-1">
                  快递单号
                </label>
                <div className="flex gap-2">
                  <input
                    type="text"
                    value={trackMailNo}
                    onChange={(e) => setTrackMailNo(e.target.value)}
                    placeholder="填写单号查物流轨迹"
                    className={inputClass}
                  />
                  <button onClick={handleQueryLogistics} disabled={busy} className={primaryBtn}>
                    查询
                  </button>
                </div>
              </div>

              {trackResult && Object.keys(trackResult).length > 0 && (
                <pre className="rounded-md bg-slate-50 dark:bg-slate-700/40 px-3 py-2 text-xs text-slate-600 dark:text-slate-300 overflow-x-auto max-h-40">
                  {JSON.stringify(trackResult, null, 2)}
                </pre>
              )}

              <div className="border-t border-slate-200 dark:border-slate-700 pt-3">
                <button
                  onClick={handleLoadTimeline}
                  disabled={busy}
                  className="inline-flex items-center gap-1 px-3 py-1.5 text-sm rounded-md border border-slate-300 dark:border-slate-600 text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-700 disabled:opacity-50"
                >
                  {busy && <Loader2 className="w-3 h-3 animate-spin" />}
                  查看退款时间线
                </button>
                {timeline.length > 0 && (
                  <ol className="mt-3 space-y-2">
                    {timeline.map((record, index) => (
                      <li key={index} className="text-xs text-slate-600 dark:text-slate-300">
                        <span className="text-slate-400">
                          {String(record.gmtCreatedTime || record.endTime || '')}
                        </span>
                        <span className="ml-2">
                          {String(record.refundType || '退款')} ¥{String(record.money || '')}
                        </span>
                        <span className="ml-2 text-slate-500">
                          {String(record.reasonText || '')}
                        </span>
                      </li>
                    ))}
                  </ol>
                )}
              </div>
            </>
          )}
        </div>

        {/* 底部 */}
        <div className="px-6 py-3 border-t border-slate-200 dark:border-slate-700 flex justify-end">
          <button
            onClick={onClose}
            className="px-4 py-2 text-sm rounded-md border border-slate-300 dark:border-slate-600 text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-700"
          >
            关闭
          </button>
        </div>
      </div>
    </div>
  )
}
