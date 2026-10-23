/**
 * 通用分页条组件
 *
 * 统一 ~20 个页面各自实现的「每页/共N条/上一页/下一页」分页块：
 * - variant="text"：上一页/下一页 文案按钮（默认，沿用 btn-ios 样式）
 * - variant="chevron"：ChevronLeft/Right 图标按钮
 * - 传入 onPageSizeChange 时渲染「每页 N 条」选择器
 * - bordered=true 时带上边距与上边框（弹窗内分页常用）
 */
import { ChevronLeft, ChevronRight } from 'lucide-react'
import { cn } from '@/utils/cn'

export interface PaginationBarProps {
  page: number
  totalPages: number
  total: number
  loading?: boolean
  pageSize?: number
  pageSizeOptions?: number[]
  onPageChange: (page: number) => void
  onPageSizeChange?: (size: number) => void
  variant?: 'text' | 'chevron'
  bordered?: boolean
  className?: string
}

export function PaginationBar({
  page,
  totalPages,
  total,
  loading = false,
  pageSize,
  pageSizeOptions = [10, 20, 50, 100],
  onPageChange,
  onPageSizeChange,
  variant = 'text',
  bordered = false,
  className,
}: PaginationBarProps) {
  const safeTotalPages = Math.max(totalPages || 1, 1)
  const prevDisabled = loading || page <= 1
  const nextDisabled = loading || page >= safeTotalPages

  return (
    <div
      className={cn(
        'flex flex-wrap items-center justify-between gap-3',
        bordered && 'p-4 border-t border-slate-200 dark:border-slate-700',
        className
      )}
    >
      <div className="flex items-center gap-2 text-sm text-gray-500">
        {pageSize !== undefined && onPageSizeChange && (
          <>
            <span>每页</span>
            <select
              value={pageSize}
              onChange={(e) => onPageSizeChange(Number(e.target.value))}
              disabled={loading}
              className="input-ios w-auto py-1 px-2 text-sm"
            >
              {pageSizeOptions.map((n) => (
                <option key={n} value={n}>{n}</option>
              ))}
            </select>
            <span>条，</span>
          </>
        )}
        <span>共 {total} 条</span>
      </div>
      <div className="flex items-center gap-2">
        {variant === 'chevron' ? (
          <>
            <button
              onClick={() => onPageChange(page - 1)}
              disabled={prevDisabled}
              title="上一页"
              className="p-2 rounded-lg hover:bg-gray-100 dark:hover:bg-gray-700 disabled:opacity-50 disabled:cursor-not-allowed"
            >
              <ChevronLeft className="w-5 h-5" />
            </button>
            <span className="px-3 text-sm text-gray-600 dark:text-gray-400">
              {page} / {safeTotalPages}
            </span>
            <button
              onClick={() => onPageChange(page + 1)}
              disabled={nextDisabled}
              title="下一页"
              className="p-2 rounded-lg hover:bg-gray-100 dark:hover:bg-gray-700 disabled:opacity-50 disabled:cursor-not-allowed"
            >
              <ChevronRight className="w-5 h-5" />
            </button>
          </>
        ) : (
          <>
            <span className="text-sm text-slate-500 dark:text-slate-400">
              第 {page} / {safeTotalPages} 页
            </span>
            <button
              onClick={() => onPageChange(page - 1)}
              disabled={prevDisabled}
              title="上一页"
              className="btn-ios-secondary btn-sm"
            >
              上一页
            </button>
            <button
              onClick={() => onPageChange(page + 1)}
              disabled={nextDisabled}
              title="下一页"
              className="btn-ios-secondary btn-sm"
            >
              下一页
            </button>
          </>
        )}
      </div>
    </div>
  )
}
