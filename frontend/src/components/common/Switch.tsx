/**
 * 通用开关组件（role="switch"）
 *
 * 收敛各页面内联复制的开关按钮：轨道 + 滑块圆点 + 可选加载态 + 自定义开启配色。
 */
import { Loader2 } from 'lucide-react'
import { cn } from '@/utils/cn'

export interface SwitchProps {
  checked: boolean
  onChange: (checked: boolean) => void
  disabled?: boolean
  /** 加载态：显示旋转图标并禁用 */
  loading?: boolean
  /** 开启态背景色（默认 blue-500；危险类开关可传 red-500 等） */
  activeClassName?: string
  'aria-label'?: string
  className?: string
}

export function Switch({
  checked,
  onChange,
  disabled = false,
  loading = false,
  activeClassName = 'bg-blue-500',
  'aria-label': ariaLabel,
  className,
}: SwitchProps) {
  return (
    <button
      type="button"
      role="switch"
      aria-label={ariaLabel}
      aria-checked={checked}
      disabled={disabled || loading}
      onClick={() => onChange(!checked)}
      className={cn(
        'relative inline-flex h-5 w-10 items-center rounded-full transition-colors shrink-0',
        'disabled:cursor-not-allowed disabled:opacity-60',
        checked ? activeClassName : 'bg-gray-300 dark:bg-slate-600',
        className,
      )}
    >
      {loading ? (
        <Loader2 className="absolute left-3.5 h-3 w-3 animate-spin text-white" />
      ) : (
        <span
          className={cn(
            'inline-block h-4 w-4 transform rounded-full bg-white transition-transform',
            checked ? 'translate-x-5' : 'translate-x-0.5',
          )}
        />
      )}
    </button>
  )
}
