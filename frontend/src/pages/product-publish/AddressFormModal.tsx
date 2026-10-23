/**
 * 地址表单弹窗（合并 PublishAddressFormModal / PersonalAddressFormModal）
 *
 * kind 说明：
 * - global：管理员随机地址库（createPublishAddress/updatePublishAddress）
 * - personal：用户个人地址库（createPersonalAddress/updatePersonalAddress）
 *
 * 两个原组件（~90% 相同）已合并：表单骨架/校验/提交流/弹窗壳完全一致，
 * 仅 API 签名、初始化取值、文案不同。
 */
import { useState } from 'react'
import { Loader2, X } from 'lucide-react'
import {
  createPublishAddress,
  updatePublishAddress,
  type PublishAddress,
} from '@/api/publishAddresses'
import {
  createPersonalAddress,
  updatePersonalAddress,
  type PersonalAddress,
} from '@/api/personalAddresses'
import { Loading } from '@/components/common/Loading'
import { useUIStore } from '@/store/uiStore'
import { getApiErrorMessage } from '@/utils/apiError'

export type AddressFormKind = 'global' | 'personal'

export interface AddressFormModalProps {
  kind: AddressFormKind
  initial?: { id: number; address?: string | null; search_keyword?: string | null } | null
  onClose: () => void
  onSaved: (address: PublishAddress | PersonalAddress, mode: 'create' | 'update') => void
}

const KIND_LABELS: Record<
  AddressFormKind,
  { create: string; edit: string; creating: string; saving: string; failCreate: string; failSave: string; successCreate: string; successSave: string; helper: string }
> = {
  global: {
    create: '新增随机地址',
    edit: '编辑随机地址',
    creating: '正在创建随机地址...',
    saving: '正在保存随机地址...',
    failCreate: '创建随机地址失败',
    failSave: '保存随机地址失败',
    successCreate: '随机地址创建成功',
    successSave: '随机地址保存成功',
    helper: '发布时会把这里的内容输入到闲鱼“宝贝所在地”搜索框。',
  },
  personal: {
    create: '新增个人地址',
    edit: '编辑个人地址',
    creating: '正在创建个人地址...',
    saving: '正在保存个人地址...',
    failCreate: '创建个人地址失败',
    failSave: '保存个人地址失败',
    successCreate: '个人地址创建成功',
    successSave: '个人地址保存成功',
    helper: '发布你名下账号的商品时，会优先随机使用个人地址库中的地址作为“宝贝所在地”。',
  },
}

export function AddressFormModal({ kind, initial, onClose, onSaved }: AddressFormModalProps) {
  const { addToast } = useUIStore()
  const labels = KIND_LABELS[kind]
  const isEditMode = Boolean(initial)
  const [saving, setSaving] = useState(false)
  const [address, setAddress] = useState<string>(() => {
    if (!initial) return ''
    return (initial.address ?? initial.search_keyword ?? '') as string
  })

  const handleSubmit = async () => {
    const trimmed = address.trim()
    if (!trimmed) {
      addToast({ type: 'warning', message: '请填写地址' })
      return
    }

    setSaving(true)
    try {
      const result =
        kind === 'global'
          ? isEditMode && initial
            ? await updatePublishAddress((initial as unknown as PublishAddress).id, { address: trimmed })
            : await createPublishAddress({ address: trimmed })
          : isEditMode && initial
            ? await updatePersonalAddress((initial as unknown as PersonalAddress).id, trimmed)
            : await createPersonalAddress(trimmed)

      if (!result.success || !result.data?.address) {
        addToast({ type: 'error', message: result.message || (isEditMode ? labels.failSave : labels.failCreate) })
        return
      }

      addToast({
        type: 'success',
        message: result.message || (isEditMode ? labels.successSave : labels.successCreate),
      })
      onSaved(result.data.address, isEditMode ? 'update' : 'create')
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, isEditMode ? labels.failSave : labels.failCreate) })
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="modal-overlay">
      {saving && <Loading fullScreen text={isEditMode ? labels.saving : labels.creating} />}
      <div className="modal-content max-w-2xl">
        <div className="modal-header">
          <h2 className="modal-title">{isEditMode ? labels.edit : labels.create}</h2>
          <button className="modal-close" onClick={onClose} disabled={saving}>
            <X className="w-5 h-5" />
          </button>
        </div>

        <div className="modal-body">
          <div className="space-y-4">
            <div className="grid grid-cols-1 gap-4">
              <div className="input-group">
                <label className="input-label">地址 <span className="text-red-500">*</span></label>
                <input
                  className="input-ios"
                  placeholder="如：北京市朝阳区"
                  value={address}
                  onChange={(e) => setAddress(e.target.value)}
                />
                <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
                  {labels.helper}
                </p>
              </div>
            </div>
          </div>
        </div>

        <div className="modal-footer">
          <button className="btn-ios-secondary" onClick={onClose} disabled={saving}>取消</button>
          <button className="btn-ios-primary" onClick={handleSubmit} disabled={saving}>
            {saving && <Loader2 className="w-4 h-4 animate-spin" />}
            {isEditMode ? '保存修改' : '确认新增'}
          </button>
        </div>
      </div>
    </div>
  )
}
