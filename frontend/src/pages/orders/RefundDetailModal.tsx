/**
 * 退款详情弹窗
 *
 * 展示闲鱼下发的退款详情（状态节点 / 金额 / 原因 / 进度），并提供同意或拒绝退款。
 *
 * 两个关键设计约束（来自闲鱼接口实测，见 .docs/AFTER_SALES_API_INVENTORY.md）：
 *
 * 1. **可执行操作由服务端下发**：退款详情响应里的 `bottomBar` 块会按当前状态
 *    给出允许的按钮。我们不自己判断「能否同意退款」——那是闲鱼的业务规则，
 *    自己推断会与平台不一致。
 *
 * 2. **同意退款需要支付宝实名验证**：`agree.refund` 要携带 `authToken`，该令牌
 *    需先调 `agree/prepare` 拿到验证链接、由卖家完成支付宝验证后产生。因此同意
 *    流程是两步：先取验证链接并打开，再携带令牌提交。这是不可逆的资金操作，
 *    提交前必须二次确认。
 */
import { useCallback, useEffect, useState } from 'react'
import { AlertTriangle, ExternalLink, Loader2, X } from 'lucide-react'
import {
  agreeRefund,
  getRefundDetail,
  getRefundRefuseReasons,
  prepareAgreeRefund,
  refuseRefund,
  type RefundDetail,
} from '@/api/orders'
import { useUIStore } from '@/store/uiStore'
import { getApiErrorMessage } from '@/utils/request'

interface Props {
  cookieId: string
  orderNo: string
  refundId: string
  onClose: () => void
  /** 操作成功后回调（父组件据此刷新列表） */
  onSuccess: () => void
}

/** 拒绝原因选项（闲鱼 render 接口返回，结构随版本可能变化，做宽松解析） */
interface RefuseReason {
  id: string
  label: string
}

function parseRefuseReasons(module: unknown): RefuseReason[] {
  if (!module || typeof module !== 'object') return []
  const root = module as Record<string, unknown>
  // 闲鱼把选项放在 reasonList / refuseReasonList / list 之一，逐层尝试
  const candidates = [root.reasonList, root.refuseReasonList, root.list, root.refuseReasons]
  for (const candidate of candidates) {
    if (!Array.isArray(candidate)) continue
    const parsed = candidate
      .map((entry) => {
        if (!entry || typeof entry !== 'object') return null
        const row = entry as Record<string, unknown>
        const id = row.reasonId ?? row.id ?? row.refuseReasonId
        const label = row.reasonDesc ?? row.reason ?? row.name ?? row.label
        if (id === undefined || id === null || !label) return null
        return { id: String(id), label: String(label) }
      })
      .filter((entry): entry is RefuseReason => entry !== null)
    if (parsed.length) return parsed
  }
  return []
}

export function RefundDetailModal({ cookieId, orderNo, refundId, onClose, onSuccess }: Props) {
  const { addToast } = useUIStore()
  const [loading, setLoading] = useState(true)
  const [detail, setDetail] = useState<RefundDetail | null>(null)
  const [error, setError] = useState('')

  // 同意退款：两步流程
  const [verifyUrl, setVerifyUrl] = useState('')
  const [authToken, setAuthToken] = useState('')
  const [preparing, setPreparing] = useState(false)
  const [agreeing, setAgreeing] = useState(false)

  // 拒绝退款
  const [refuseReasons, setRefuseReasons] = useState<RefuseReason[]>([])
  const [refuseReasonId, setRefuseReasonId] = useState('')
  const [refuseRemark, setRefuseRemark] = useState('')
  const [refusing, setRefusing] = useState(false)
  const [showRefuse, setShowRefuse] = useState(false)

  const load = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      const result = await getRefundDetail(cookieId, orderNo, refundId)
      if (result.success && result.data) {
        setDetail(result.data)
      } else {
        setError(result.message || '获取退款详情失败')
      }
    } catch (err) {
      setError(getApiErrorMessage(err, '获取退款详情失败'))
    } finally {
      setLoading(false)
    }
  }, [cookieId, orderNo, refundId])

  useEffect(() => {
    void load()
  }, [load])

  /** 同意退款第一步：取支付宝验证链接并打开，让卖家完成实名验证 */
  const handlePrepareAgree = async () => {
    setPreparing(true)
    try {
      const result = await prepareAgreeRefund(cookieId, refundId)
      if (!result.success || !result.data) {
        addToast({ type: 'error', message: result.message || '获取验证链接失败' })
        return
      }
      setVerifyUrl(result.data.verify_url)
      setAuthToken(result.data.token)
      if (result.data.verify_url) {
        window.open(result.data.verify_url, '_blank', 'noopener,noreferrer')
        addToast({
          type: 'warning',
          message: '已打开支付宝验证页面，请完成验证后回到这里点「确认同意退款」',
        })
      }
    } catch (err) {
      addToast({ type: 'error', message: getApiErrorMessage(err, '获取验证链接失败') })
    } finally {
      setPreparing(false)
    }
  }

  /** 同意退款第二步：携带验证令牌提交（不可逆） */
  const handleAgree = async () => {
    if (!authToken) {
      addToast({ type: 'warning', message: '请先完成支付宝验证' })
      return
    }
    const confirmed = window.confirm(
      '确认同意退款？该操作不可撤销，款项将退还给买家。',
    )
    if (!confirmed) return

    setAgreeing(true)
    try {
      const result = await agreeRefund(cookieId, refundId, authToken)
      if (result.success) {
        addToast({ type: 'success', message: result.message || '已同意退款' })
        onSuccess()
        onClose()
      } else {
        addToast({ type: 'error', message: result.message || '同意退款失败' })
      }
    } catch (err) {
      addToast({ type: 'error', message: getApiErrorMessage(err, '同意退款失败') })
    } finally {
      setAgreeing(false)
    }
  }

  /** 展开拒绝表单时拉取原因选项 */
  const handleToggleRefuse = async () => {
    if (showRefuse) {
      setShowRefuse(false)
      return
    }
    setShowRefuse(true)
    if (refuseReasons.length) return
    try {
      const result = await getRefundRefuseReasons(cookieId, refundId)
      if (result.success && result.data) {
        const parsed = parseRefuseReasons(result.data.module)
        setRefuseReasons(parsed)
        if (!parsed.length) {
          addToast({
            type: 'warning',
            message: '闲鱼未返回拒绝原因选项，请到闲鱼端处理该退款',
          })
        }
      } else {
        addToast({ type: 'error', message: result.message || '获取拒绝原因失败' })
      }
    } catch (err) {
      addToast({ type: 'error', message: getApiErrorMessage(err, '获取拒绝原因失败') })
    }
  }

  const handleRefuse = async () => {
    if (!refuseReasonId) {
      addToast({ type: 'warning', message: '请选择拒绝原因' })
      return
    }
    const confirmed = window.confirm('确认拒绝该退款申请？')
    if (!confirmed) return

    setRefusing(true)
    try {
      const result = await refuseRefund(cookieId, refundId, refuseReasonId, refuseRemark)
      if (result.success) {
        addToast({ type: 'success', message: result.message || '已拒绝退款' })
        onSuccess()
        onClose()
      } else {
        addToast({ type: 'error', message: result.message || '拒绝退款失败' })
      }
    } catch (err) {
      addToast({ type: 'error', message: getApiErrorMessage(err, '拒绝退款失败') })
    } finally {
      setRefusing(false)
    }
  }

  const basic = detail?.basic || {}
  const actionCodes = new Set((detail?.actions || []).map((a) => a.code))
  // 闲鱼按状态下发按钮：出现对应 code 才允许操作
  const canAgree = actionCodes.has('agreeRefund') || actionCodes.has('agree')
  const canRefuse = actionCodes.has('refuseRefund') || actionCodes.has('refuse')

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50">
      <div className="bg-white dark:bg-slate-800 rounded-lg shadow-xl w-full max-w-2xl mx-4 max-h-[85vh] flex flex-col">
        {/* 头部 */}
        <div className="flex items-center justify-between px-6 py-4 border-b border-slate-200 dark:border-slate-700">
          <h3 className="text-lg font-medium text-slate-800 dark:text-slate-100">
            退款详情
            {refundId && (
              <span className="ml-2 text-xs font-normal text-slate-400">#{refundId}</span>
            )}
          </h3>
          <button
            onClick={onClose}
            className="text-slate-400 hover:text-slate-600 dark:hover:text-slate-200"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* 内容 */}
        <div className="px-6 py-4 space-y-4 overflow-y-auto flex-1">
          {loading && (
            <div className="flex items-center justify-center py-10 text-slate-400">
              <Loader2 className="w-5 h-5 animate-spin mr-2" />
              正在加载退款详情...
            </div>
          )}

          {!loading && error && (
            <div className="rounded-md bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 px-4 py-3 text-sm text-red-700 dark:text-red-300">
              {error}
            </div>
          )}

          {!loading && !error && detail && (
            <>
              {/* 金额与原因 */}
              <div className="grid grid-cols-2 gap-3 text-sm">
                <div className="rounded-md bg-slate-50 dark:bg-slate-700/40 px-3 py-2">
                  <div className="text-xs text-slate-400">退款金额</div>
                  <div className="text-base font-medium text-slate-800 dark:text-slate-100">
                    ¥{basic.applyMoney ?? '-'}
                  </div>
                </div>
                <div className="rounded-md bg-slate-50 dark:bg-slate-700/40 px-3 py-2">
                  <div className="text-xs text-slate-400">当前状态</div>
                  <div className="text-base font-medium text-slate-800 dark:text-slate-100">
                    {basic.refundStatusDesc ?? '-'}
                  </div>
                </div>
                <div className="rounded-md bg-slate-50 dark:bg-slate-700/40 px-3 py-2">
                  <div className="text-xs text-slate-400">退款原因</div>
                  <div className="text-slate-700 dark:text-slate-200">
                    {basic.reasonText ?? '-'}
                  </div>
                </div>
                <div className="rounded-md bg-slate-50 dark:bg-slate-700/40 px-3 py-2">
                  <div className="text-xs text-slate-400">货物状态</div>
                  <div className="text-slate-700 dark:text-slate-200">
                    {basic.goodsStatusDesc ?? '-'}
                  </div>
                </div>
              </div>

              {/* 状态节点 */}
              {detail.status_nodes.length > 0 && (
                <div>
                  <div className="text-sm font-medium text-slate-700 dark:text-slate-300 mb-2">
                    处理进度
                  </div>
                  <ol className="space-y-2">
                    {detail.status_nodes.map((node, index) => (
                      <li key={index} className="flex items-start gap-3 text-sm">
                        <span
                          className={
                            node.nodeStatus === 'finish'
                              ? 'mt-1.5 w-2 h-2 rounded-full bg-emerald-500 shrink-0'
                              : node.nodeStatus === 'complete'
                                ? 'mt-1.5 w-2 h-2 rounded-full bg-blue-500 shrink-0'
                                : 'mt-1.5 w-2 h-2 rounded-full bg-slate-300 shrink-0'
                          }
                        />
                        <span className="text-slate-700 dark:text-slate-200">
                          {node.txt}
                          {node.time && (
                            <span className="ml-2 text-xs text-slate-400">{node.time}</span>
                          )}
                        </span>
                      </li>
                    ))}
                  </ol>
                </div>
              )}

              {/* 同意退款：两步流程 */}
              {(canAgree || verifyUrl) && (
                <div className="rounded-md border border-amber-200 dark:border-amber-800 bg-amber-50 dark:bg-amber-900/20 px-4 py-3 space-y-3">
                  <div className="flex items-start gap-2 text-sm text-amber-800 dark:text-amber-200">
                    <AlertTriangle className="w-4 h-4 mt-0.5 shrink-0" />
                    <span>
                      同意退款前需完成支付宝实名验证。点击下方按钮获取验证链接并完成验证，
                      然后回到本窗口确认。
                    </span>
                  </div>

                  {verifyUrl && (
                    <a
                      href={verifyUrl}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 text-xs text-blue-600 dark:text-blue-400 hover:underline break-all"
                    >
                      <ExternalLink className="w-3 h-3 shrink-0" />
                      重新打开支付宝验证页面
                    </a>
                  )}

                  <div className="flex items-center gap-2">
                    <button
                      onClick={handlePrepareAgree}
                      disabled={preparing}
                      className="inline-flex items-center gap-1 px-3 py-1.5 text-sm rounded-md border border-slate-300 dark:border-slate-600 text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-700 disabled:opacity-50"
                    >
                      {preparing && <Loader2 className="w-3 h-3 animate-spin" />}
                      {verifyUrl ? '重新获取验证链接' : '获取支付宝验证链接'}
                    </button>
                    <button
                      onClick={handleAgree}
                      disabled={agreeing || !authToken}
                      className="inline-flex items-center gap-1 px-3 py-1.5 text-sm rounded-md bg-red-600 text-white hover:bg-red-700 disabled:opacity-50"
                    >
                      {agreeing && <Loader2 className="w-3 h-3 animate-spin" />}
                      确认同意退款
                    </button>
                  </div>
                </div>
              )}

              {/* 拒绝退款 */}
              {canRefuse && (
                <div className="space-y-3">
                  <button
                    onClick={handleToggleRefuse}
                    className="text-sm text-slate-600 dark:text-slate-300 hover:underline"
                  >
                    {showRefuse ? '收起' : '拒绝该退款申请'}
                  </button>

                  {showRefuse && (
                    <div className="rounded-md border border-slate-200 dark:border-slate-700 px-4 py-3 space-y-3">
                      <div>
                        <label className="block text-sm font-medium text-slate-700 dark:text-slate-300 mb-1">
                          拒绝原因
                        </label>
                        <select
                          value={refuseReasonId}
                          onChange={(e) => setRefuseReasonId(e.target.value)}
                          className="w-full px-3 py-2 text-sm border border-slate-300 dark:border-slate-600 rounded-md bg-white dark:bg-slate-700 text-slate-700 dark:text-slate-200"
                        >
                          <option value="">请选择</option>
                          {refuseReasons.map((reason) => (
                            <option key={reason.id} value={reason.id}>
                              {reason.label}
                            </option>
                          ))}
                        </select>
                      </div>
                      <div>
                        <label className="block text-sm font-medium text-slate-700 dark:text-slate-300 mb-1">
                          补充说明（可选）
                        </label>
                        <textarea
                          value={refuseRemark}
                          onChange={(e) => setRefuseRemark(e.target.value)}
                          rows={2}
                          className="w-full px-3 py-2 text-sm border border-slate-300 dark:border-slate-600 rounded-md bg-white dark:bg-slate-700 text-slate-700 dark:text-slate-200"
                        />
                      </div>
                      <button
                        onClick={handleRefuse}
                        disabled={refusing}
                        className="inline-flex items-center gap-1 px-3 py-1.5 text-sm rounded-md bg-slate-700 text-white hover:bg-slate-800 disabled:opacity-50"
                      >
                        {refusing && <Loader2 className="w-3 h-3 animate-spin" />}
                        提交拒绝
                      </button>
                    </div>
                  )}
                </div>
              )}

              {/* 无可用操作时说明原因，避免用户以为是功能缺失 */}
              {!canAgree && !canRefuse && !verifyUrl && (
                <p className="text-xs text-slate-400">
                  当前状态无可执行的售后操作。可执行操作由闲鱼按退款状态下发，
                  若需处理请到闲鱼端操作。
                </p>
              )}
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
