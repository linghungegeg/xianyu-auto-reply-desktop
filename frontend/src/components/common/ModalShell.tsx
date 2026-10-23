/**
 * 全站弹窗外壳（ModalShell）
 *
 * 统一遮罩层/容器层级策略：
 * - variant="css"：渲染全局 CSS 壳 .modal-overlay（配合 .modal-content/.modal-header 等），
 *   用于原 `{cond && (<div className="modal-overlay">...)}` 形态的弹窗，视觉零变化；
 * - variant="motion"：渲染 framer-motion 遮罩 + 内容槽，用于圆角卡片风弹窗
 *   （ConfirmModal / DisclaimerModal / PopupAnnouncementModal 等），替代手写 fixed 遮罩。
 *
 * 层级策略（MODAL_Z）：标准 50 → 嵌套 60/70 → 公告 100 → 确认/免责 200。
 * 遮罩默认禁止点击关闭（全站规范），需要时显式传 onBackdropClick。
 */
import type { ReactNode } from 'react'
import { AnimatePresence, motion } from 'framer-motion'

/** 全站弹窗层级策略（与 .modal-overlay 的 z-50 基线对齐） */
export const MODAL_Z = {
  /** 标准弹窗层（.modal-overlay 默认） */
  standard: 50,
  /** 弹窗上的嵌套弹窗 */
  nested: 60,
  /** 更高一级嵌套弹窗 */
  nestedTop: 70,
  /** 公告/全局提示弹窗 */
  popup: 100,
  /** 确认/免责等最高优先级弹窗 */
  top: 200,
} as const

export interface ModalShellProps {
  /** 是否展示（默认 true；由条件渲染控制挂载时可不传） */
  isOpen?: boolean
  /** css：全局 CSS 壳；motion：framer-motion 遮罩壳 */
  variant?: 'css' | 'motion'
  /** 层级（variant="css" 不传则用 .modal-overlay 默认 z-50；motion 默认 MODAL_Z.top） */
  zIndex?: number
  /** 追加到遮罩容器上的类（如 p-4） */
  className?: string
  /** variant="motion" 的遮罩配色（默认 bg-black/50 backdrop-blur-sm） */
  backdropClassName?: string
  /** 点击遮罩回调；不传则禁止点击遮罩关闭 */
  onBackdropClick?: () => void
  children?: ReactNode
}

export function ModalShell({
  isOpen = true,
  variant = 'css',
  zIndex,
  className = '',
  backdropClassName = 'bg-black/50 backdrop-blur-sm',
  onBackdropClick,
  children,
}: ModalShellProps) {
  if (variant === 'css') {
    return (
      <AnimatePresence>
        {isOpen && (
          <div
            className={`modal-overlay ${className}`.trim()}
            style={zIndex !== undefined ? { zIndex } : undefined}
          >
            {children}
          </div>
        )}
      </AnimatePresence>
    )
  }

  return (
    <AnimatePresence>
      {isOpen && (
        <div
          className={`fixed inset-0 flex items-center justify-center ${className}`.trim()}
          style={{ zIndex: zIndex ?? MODAL_Z.top }}
        >
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            className={`absolute inset-0 ${backdropClassName}`}
            onClick={onBackdropClick}
          />
          {children}
        </div>
      )}
    </AnimatePresence>
  )
}
