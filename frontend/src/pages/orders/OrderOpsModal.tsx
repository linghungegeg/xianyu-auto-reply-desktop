/**
 * 订单操作弹窗：修改物流单号 + 写订单备注
 *
 * 两个功能都是卖家侧写操作，走闲鱼 mtop 接口（见 .docs/AFTER_SALES_API_INVENTORY.md）。
 *
 * 几个实测约束已在这里体现：
 * - 改单号只需填单号：物流公司用 `guess.mailno` 自动识别，用户不必选（实测
 *   SF→顺丰速运、ZTO→中通快递）。
 * - 备注不允许 emoji 与特殊符号，且**不能为空**（闲鱼返回
 *   `PARAM_INVALID::备注不能为空`），所以这里只做写入/覆盖，不提供清空。
 */
import { useState } from 'react'
import { Loader2, X } from 'lucide-react'
import { addOrderMemo, guessCourier, resendConsign } from '@/api/orders'
import { useUIStore } from '@/store/uiStore'
import { getApiErrorMessage } from '@/utils/request'

interface Props {
  cookieId: string
  orderNo: string
  onClose: () => void
  onSuccess: () => void
}

type TabKey = 'consign' | 'memo'

export function OrderOpsModal({ cookieId, orderNo, onClose, onSuccess }: Props) {
  const { addToast } = useUIStore()
  const [tab, setTab] = useState<TabKey>('consign')

  // 改单号
  const [mailNo, setMailNo] = useState('')
  const [courier, setCourier] = useState<{ cp_code: string; cp_name: string } | null>(null)
  const [detecting, setDetecting] = useState(false)
  const [resending, setResending] = useState(false)

  // 备注
  const [memo, setMemo] = useState('')
  const [savingMemo, setSavingMemo] = useState(false)

  /** 单号失焦时自动识别物流公司，省去用户选择 */
  const handleDetectCourier = async () => {
    const trimmed = mailNo.trim()
    if (!trimmed) return
    setDetecting(true)
    setCourier(null)
    try {
      const result = await guessCourier(cookieId, trimmed)
      if (result.success && result.data) {
        setCourier(result.data)
      } else {
        addToast({
          type: 'warning',
          message: result.message || '未能识别该单号的物流公司，仍可尝试直接提交',
        })
      }
    } catch (err) {
      addToast({ type: 'error', message: getApiErrorMessage(err, '识别物流公司失败') })
    } finally {
      setDetecting(false)
    }
  }

  const handleResend = async () => {
    const trimmed = mailNo.trim()
    if (!trimmed) {
      addToast({ type: 'warning', message: '请填写新的快递单号' })
      return
    }
    const confirmed = window.confirm(
      `确认把订单 ${orderNo} 的物流单号改为 ${trimmed}？`,
    )
    if (!confirmed) return

    setResending(true)
    try {
      const result = await resendConsign(cookieId, orderNo, trimmed, courier?.cp_code || '')
      if (result.success) {
        addToast({ type: 'success', message: result.message || '物流单号已修改' })
        onSuccess()
        onClose()
      } else {
        addToast({ type: 'error', message: result.message || '修改物流单号失败' })
      }
    } catch (err) {
      addToast({ type: 'error', message: getApiErrorMessage(err, '修改物流单号失败') })
    } finally {
      setResending(false)
    }
  }

  const handleSaveMemo = async () => {
    const trimmed = memo.trim()
    if (!trimmed) {
      addToast({ type: 'warning', message: '备注内容不能为空' })
      return
    }
    setSavingMemo(true)
    try {
      const result = await addOrderMemo(cookieId, orderNo, trimmed)
      if (result.success) {
        addToast({ type: 'success', message: result.message || '备注已保存' })
        onSuccess()
        onClose()
      } else {
        addToast({ type: 'error', message: result.message || '保存备注失败' })
      }
    } catch (err) {
      addToast({ type: 'error', message: getApiErrorMessage(err, '保存备注失败') })
    } finally {
      setSavingMemo(false)
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50">
      <div className="bg-white dark:bg-slate-800 rounded-lg shadow-xl w-full max-w-lg mx-4">
        {/* 头部 */}
        <div className="flex items-center justify-between px-6 py-4 border-b border-slate-200 dark:border-slate-700">
          <h3 className="text-lg font-medium text-slate-800 dark:text-slate-100">
            订单操作
            <span className="ml-2 text-xs font-normal text-slate-400">#{orderNo}</span>
          </h3>
          <button
            onClick={onClose}
            className="text-slate-400 hover:text-slate-600 dark:hover:text-slate-200"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* 切换 */}
        <div className="flex border-b border-slate-200 dark:border-slate-700">
          <button
            onClick={() => setTab('consign')}
            className={`px-5 py-2.5 text-sm ${
              tab === 'consign'
                ? 'border-b-2 border-blue-500 text-blue-600 dark:text-blue-400'
                : 'text-slate-500 dark:text-slate-400'
            }`}
          >
            修改物流单号
          </button>
          <button
            onClick={() => setTab('memo')}
            className={`px-5 py-2.5 text-sm ${
              tab === 'memo'
                ? 'border-b-2 border-blue-500 text-blue-600 dark:text-blue-400'
                : 'text-slate-500 dark:text-slate-400'
            }`}
          >
            订单备注
          </button>
        </div>

        {/* 内容 */}
        <div className="px-6 py-4 space-y-4">
          {tab === 'consign' && (
            <>
              <div>
                <label className="block text-sm font-medium text-slate-700 dark:text-slate-300 mb-1">
                  新的快递单号
                </label>
                <input
                  type="text"
                  value={mailNo}
                  onChange={(e) => setMailNo(e.target.value)}
                  onBlur={handleDetectCourier}
                  placeholder="填写单号后自动识别物流公司"
                  className="w-full px-3 py-2 text-sm border border-slate-300 dark:border-slate-600 rounded-md bg-white dark:bg-slate-700 text-slate-700 dark:text-slate-200 focus:outline-none focus:ring-1 focus:ring-blue-500"
                />
                <div className="mt-1 text-xs text-slate-400 h-4">
                  {detecting && (
                    <span className="inline-flex items-center gap-1">
                      <Loader2 className="w-3 h-3 animate-spin" />
                      正在识别物流公司...
                    </span>
                  )}
                  {!detecting && courier && (
                    <span className="text-emerald-600 dark:text-emerald-400">
                      已识别：{courier.cp_name || courier.cp_code}
                    </span>
                  )}
                  {!detecting && !courier && mailNo.trim() && (
                    <span>未能识别物流公司，提交时由闲鱼按单号判断</span>
                  )}
                </div>
              </div>
              <p className="text-xs text-slate-400">
                修改单号会覆盖该订单当前的物流信息，请确认单号无误。
              </p>
            </>
          )}

          {tab === 'memo' && (
            <>
              <div>
                <label className="block text-sm font-medium text-slate-700 dark:text-slate-300 mb-1">
                  备注内容
                </label>
                <textarea
                  value={memo}
                  onChange={(e) => setMemo(e.target.value)}
                  rows={4}
                  placeholder="仅自己可见的备忘，例如：已与买家协商补发"
                  className="w-full px-3 py-2 text-sm border border-slate-300 dark:border-slate-600 rounded-md bg-white dark:bg-slate-700 text-slate-700 dark:text-slate-200 focus:outline-none focus:ring-1 focus:ring-blue-500"
                />
                <div className="mt-1 text-xs text-slate-400">
                  不支持 emoji 与特殊符号；备注不能为空，只能覆盖写入。
                </div>
              </div>
            </>
          )}
        </div>

        {/* 底部 */}
        <div className="px-6 py-3 border-t border-slate-200 dark:border-slate-700 flex justify-end gap-2">
          <button
            onClick={onClose}
            className="px-4 py-2 text-sm rounded-md border border-slate-300 dark:border-slate-600 text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-700"
          >
            取消
          </button>
          {tab === 'consign' ? (
            <button
              onClick={handleResend}
              disabled={resending}
              className="inline-flex items-center gap-1 px-4 py-2 text-sm rounded-md bg-blue-600 text-white hover:bg-blue-700 disabled:opacity-50"
            >
              {resending && <Loader2 className="w-3 h-3 animate-spin" />}
              提交修改
            </button>
          ) : (
            <button
              onClick={handleSaveMemo}
              disabled={savingMemo}
              className="inline-flex items-center gap-1 px-4 py-2 text-sm rounded-md bg-blue-600 text-white hover:bg-blue-700 disabled:opacity-50"
            >
              {savingMemo && <Loader2 className="w-3 h-3 animate-spin" />}
              保存备注
            </button>
          )}
        </div>
      </div>
    </div>
  )
}
