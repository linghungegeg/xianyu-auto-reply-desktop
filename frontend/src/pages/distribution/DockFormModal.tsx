/**
 * 对接表单弹窗（合并 DockModal / EditDockModal / SubDockModal 三件套）
 *
 * mode 说明：
 * - create：一级分销商对接货源卡券（createDockRecord）
 * - edit：编辑已有对接记录（updateDockRecord）
 * - sub：二级分销商对接一级分销商开放的卡券（createSubDockRecord）
 *
 * 三个原组件（78-89% 相同）已合并：字段 dockName/remark、手续费设置读取、
 * 手续费提示文案、表单校验与提交骨架完全一致，仅数据源/API/标题文案不同。
 */
import { useState, useEffect } from 'react'
import { X, RefreshCw } from 'lucide-react'
import {
  createDockRecord,
  updateDockRecord,
  createSubDockRecord,
  type SupplyCard,
  type DockRecord,
  type SubSupplyRecord,
} from '@/api/distribution'
import { useUIStore } from '@/store/uiStore'
import { getSystemSettings } from '@/api/settings'

export type DockFormMode = 'create' | 'edit' | 'sub'

export interface DockFormModalProps {
  mode: DockFormMode
  isOpen: boolean
  onClose: () => void
  onSuccess: () => void
  /** mode=create：选中的货源卡券 */
  card?: SupplyCard | null
  /** mode=edit：编辑的对接记录 */
  dockRecord?: DockRecord | null
  /** mode=sub：一级分销商记录 */
  subRecord?: SubSupplyRecord | null
}

const LABELS: Record<
  DockFormMode,
  { title: string; submit: string; submitting: string; success: string; failure: string }
> = {
  create: { title: '对接货源', submit: '确认对接', submitting: '提交中...', success: '对接成功', failure: '对接失败' },
  edit: { title: '编辑对接记录', submit: '保存', submitting: '保存中...', success: '更新成功', failure: '更新失败' },
  sub: { title: '二级对接', submit: '确认对接', submitting: '提交中...', success: '二级对接成功', failure: '对接失败' },
}

export function DockFormModal({
  mode,
  isOpen,
  onClose,
  onSuccess,
  card,
  dockRecord,
  subRecord,
}: DockFormModalProps) {
  const { addToast } = useUIStore()
  const labels = LABELS[mode]
  const [submitting, setSubmitting] = useState(false)
  const [dockName, setDockName] = useState('')
  const [remark, setRemark] = useState('')
  const [feeRate, setFeeRate] = useState('')
  const [feeType, setFeeType] = useState('fixed')

  const hasSource = (mode === 'create' && !!card) || (mode === 'edit' && !!dockRecord) || (mode === 'sub' && !!subRecord)

  // 弹窗打开时初始化表单并获取手续费设置
  useEffect(() => {
    if (isOpen && hasSource) {
      if (mode === 'create' && card) {
        setDockName(card.name || '')
        setRemark('')
      } else if (mode === 'edit' && dockRecord) {
        setDockName(dockRecord.dock_name || '')
        setRemark(dockRecord.remark || '')
      } else if (mode === 'sub' && subRecord) {
        setDockName(subRecord.card_name || '')
        setRemark('')
      }
      getSystemSettings().then(res => {
        if (res.success && res.data) {
          setFeeRate(res.data['distribution.fee_rate'] as string || '0')
          setFeeType(res.data['distribution.fee_type'] as string || 'fixed')
        }
      })
    }
  }, [isOpen, hasSource, mode, card, dockRecord, subRecord])

  // 表单校验
  const validate = (): boolean => {
    if (!dockName.trim()) {
      addToast({ type: 'warning', message: '请输入对接名称' })
      return false
    }
    return true
  }

  // 提交
  const handleSubmit = async () => {
    if (!hasSource || !validate()) return

    setSubmitting(true)
    try {
      let result
      if (mode === 'create' && card) {
        result = await createDockRecord({
          card_id: card.id,
          dock_name: dockName.trim(),
          remark: remark.trim() || undefined,
        })
      } else if (mode === 'edit' && dockRecord) {
        result = await updateDockRecord(dockRecord.id, {
          dock_name: dockName.trim(),
          remark: remark.trim() || undefined,
        })
      } else if (mode === 'sub' && subRecord) {
        result = await createSubDockRecord({
          parent_dock_id: subRecord.id,
          dock_name: dockName.trim(),
          remark: remark.trim() || undefined,
        })
      } else {
        return
      }

      if (result.success) {
        addToast({ type: 'success', message: labels.success })
        onSuccess()
        onClose()
      } else {
        addToast({ type: 'error', message: result.message || labels.failure })
      }
    } catch {
      addToast({ type: 'error', message: labels.failure })
    } finally {
      setSubmitting(false)
    }
  }

  if (!isOpen || !hasSource) return null

  // 各模式的展示数据（只读区块）
  const priceText = (() => {
    if (mode === 'create' && card) return card.price ? `¥${card.price}` : '未设置'
    if (mode === 'edit' && dockRecord) return dockRecord.card_price ? `¥${dockRecord.card_price}` : '未设置'
    if (mode === 'sub' && subRecord) {
      return subRecord.sub_dock_price ? `¥${subRecord.sub_dock_price}` : subRecord.card_price ? `¥${subRecord.card_price}` : '未设置'
    }
    return '未设置'
  })()
  const minPrice =
    (mode === 'create' && card ? card.min_price : null) ??
    (mode === 'sub' && subRecord ? subRecord.min_price : null)
  const feePayer =
    (mode === 'create' && card ? card.fee_payer : null) ??
    (mode === 'edit' && dockRecord ? dockRecord.fee_payer : null) ??
    (mode === 'sub' && subRecord ? subRecord.fee_payer : null)

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center">
      {/* 遮罩 */}
      <div className="absolute inset-0 bg-black/50" onClick={onClose} />

      {/* 弹窗内容 */}
      <div className="relative w-full max-w-lg mx-4 bg-white dark:bg-slate-800 rounded-xl shadow-2xl">
        {/* 头部 */}
        <div className="flex items-center justify-between px-6 py-4 border-b border-slate-200 dark:border-slate-700">
          <h3 className="text-lg font-semibold text-slate-900 dark:text-white">
            {labels.title}
          </h3>
          <button
            onClick={onClose}
            className="p-1.5 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-700 transition-colors"
          >
            <X className="w-5 h-5 text-slate-500" />
          </button>
        </div>

        {/* 表单 */}
        <div className="px-6 py-5 space-y-4">
          {/* 二级对接：来源信息 */}
          {mode === 'sub' && subRecord && (
            <div className="px-4 py-3 rounded-lg bg-blue-50 dark:bg-blue-900/20 border border-blue-200 dark:border-blue-800">
              <p className="text-sm text-blue-700 dark:text-blue-400">
                上级分销商：<strong>{subRecord.source_username}</strong>
                {subRecord.card_name && <span> · 卡券：{subRecord.card_name}</span>}
              </p>
            </div>
          )}

          {/* 对接名称 */}
          <div>
            <label className="input-label">
              对接名称 <span className="text-red-500">*</span>
            </label>
            <input
              type="text"
              value={dockName}
              onChange={(e) => setDockName(e.target.value)}
              className="input-ios"
              placeholder="请输入对接名称"
            />
          </div>

          {/* 对接价格（只读） */}
          <div>
            <label className="input-label">对接价格（元）</label>
            <input
              type="text"
              value={priceText}
              disabled
              className="input-ios bg-gray-50 dark:bg-gray-800 cursor-not-allowed"
            />
            {mode === 'sub' && (
              <p className="text-xs text-gray-500 mt-1">此价格为一级分销商设定的对接价</p>
            )}
          </div>

          {/* 最低售价（只读）：create / sub 有 */}
          {minPrice && (
            <div>
              <label className="input-label">最低售价（元）</label>
              <input
                type="text"
                value={`¥${minPrice}`}
                disabled
                className="input-ios bg-gray-50 dark:bg-gray-800 cursor-not-allowed"
              />
              <p className="text-xs text-orange-600 dark:text-orange-400 mt-1">您的售价不能低于此最低售价</p>
            </div>
          )}

          {/* 手续费提示 */}
          {feePayer && (
            <div className="px-4 py-3 rounded-lg bg-amber-50 dark:bg-amber-900/20 border border-amber-200 dark:border-amber-800">
              <p className="text-sm text-amber-700 dark:text-amber-400">
                {feePayer === 'distributor'
                  ? (feeType === 'percent'
                    ? `每笔订单您的上游需要支付订单金额的 ${feeRate}% 作为手续费`
                    : `每笔订单您的上游需要支付 ${feeRate} 元手续费`)
                  : (feeType === 'percent'
                    ? `每笔订单您需要支付订单金额的 ${feeRate}% 作为手续费`
                    : `每笔订单您需要支付 ${feeRate} 元手续费`)
                }
              </p>
            </div>
          )}

          {/* 备注 */}
          <div>
            <label className="input-label">备注</label>
            <textarea
              value={remark}
              onChange={(e) => setRemark(e.target.value)}
              className="input-ios"
              rows={3}
              placeholder="可选，填写备注信息"
            />
          </div>
        </div>

        {/* 底部按钮 */}
        <div className="flex items-center justify-end gap-3 px-6 py-4 border-t border-slate-200 dark:border-slate-700">
          <button onClick={onClose} className="btn-ios-secondary">
            取消
          </button>
          <button
            onClick={handleSubmit}
            disabled={submitting}
            className="btn-ios-primary"
          >
            {submitting ? (
              <span className="flex items-center gap-2">
                <RefreshCw className="w-4 h-4 animate-spin" />
                {labels.submitting}
              </span>
            ) : (
              labels.submit
            )}
          </button>
        </div>
      </div>
    </div>
  )
}
