import { useState } from 'react'
import type { CSSProperties, ReactNode } from 'react'
import { Eye, EyeOff } from 'lucide-react'

export interface PasswordInputProps {
  value: string
  onChange: (value: string) => void
  placeholder?: string
  /** 外层 wrapper 追加类 */
  className?: string
  /** 追加到输入框基础类之后 */
  inputClassName?: string
  /** 替换默认输入框类（默认 'input-ios pr-10'） */
  inputBaseClassName?: string
  /** 替换默认显隐按钮定位/配色类 */
  buttonClassName?: string
  /** 显隐图标尺寸（默认 'h-4 w-4'） */
  iconClassName?: string
  disabled?: boolean
  required?: boolean
  autoComplete?: string
  showLabel?: string
  hideLabel?: string
  /** 受控显隐（默认内部状态；受控时可用于多字段共享显隐状态） */
  visible?: boolean
  onVisibleChange?: (visible: boolean) => void
  /** 文本域模式（多行私钥等） */
  multiline?: boolean
  /** 不切换 input type，用 WebkitTextSecurity 遮罩（卡密秘钥类明文字段） */
  masked?: boolean
  /** 与显隐按钮同排的附加操作（如复制按钮） */
  rightSlot?: ReactNode
  style?: CSSProperties
}

const DEFAULT_BUTTON_CLASS =
  'absolute right-3 top-1/2 -translate-y-1/2 text-slate-400 transition-colors hover:text-slate-600 disabled:cursor-not-allowed disabled:opacity-50 dark:text-slate-500 dark:hover:text-slate-300'
const SLOT_BUTTON_CLASS =
  'p-1.5 text-slate-400 hover:text-slate-600 dark:hover:text-slate-300 transition-colors'

export function PasswordInput({
  value,
  onChange,
  placeholder,
  className = '',
  inputClassName = '',
  inputBaseClassName,
  buttonClassName,
  iconClassName,
  disabled = false,
  required = false,
  autoComplete = 'off',
  showLabel = '显示密码',
  hideLabel = '隐藏密码',
  visible: controlledVisible,
  onVisibleChange,
  multiline = false,
  masked = false,
  rightSlot,
  style,
}: PasswordInputProps) {
  const [innerVisible, setInnerVisible] = useState(false)
  const visible = controlledVisible ?? innerVisible
  const toggleVisible = () => {
    const next = !visible
    setInnerVisible(next)
    onVisibleChange?.(next)
  }

  const baseClass = inputBaseClassName ?? 'input-ios pr-10'
  const inputClass = `${baseClass}${inputClassName ? ` ${inputClassName}` : ''}`
  const secureStyle: CSSProperties | undefined =
    multiline || masked
      ? ({ WebkitTextSecurity: visible ? 'none' : 'disc', ...style } as CSSProperties)
      : style
  const label = visible ? hideLabel : showLabel

  const toggle = (
    <button
      type="button"
      tabIndex={-1}
      disabled={disabled}
      onClick={toggleVisible}
      className={buttonClassName ?? (rightSlot ? SLOT_BUTTON_CLASS : DEFAULT_BUTTON_CLASS)}
      aria-label={label}
      title={label}
    >
      {visible ? <EyeOff className={iconClassName ?? 'h-4 w-4'} /> : <Eye className={iconClassName ?? 'h-4 w-4'} />}
    </button>
  )

  const sharedProps = {
    value,
    disabled,
    required,
    autoComplete,
    placeholder,
    className: inputClass,
    style: secureStyle,
    onChange: (event: { target: { value: string } }) => onChange(event.target.value),
  }

  return (
    <div className={`relative ${className}`.trim()}>
      {multiline ? (
        <textarea {...sharedProps} />
      ) : (
        <input type={masked ? 'text' : visible ? 'text' : 'password'} {...sharedProps} />
      )}
      {rightSlot ? (
        <div className="absolute right-2 top-1/2 -translate-y-1/2 flex items-center gap-1">
          {toggle}
          {rightSlot}
        </div>
      ) : (
        toggle
      )}
    </div>
  )
}
