/**
 * 通用"左右双栏关联选择"弹窗骨架（泛型）
 *
 * 合并 ItemCardRelationModal（商品↔卡券）与 CardItemRelationModal（卡券↔商品）的
 * 共同骨架：服务端分页 + 滚动加载更多 + 防抖搜索 + 全选（拉全量）+ 右侧已选列表
 * （本地搜索 + 分批渲染）。领域差异（API/行渲染/保存）由调用方以泛型 T 注入，
 * 骨架内部持有 Map<key, T> 缓存。
 */
import { useState, useEffect, useMemo, useRef, type UIEvent } from 'react'
import { X, Loader2, Search, CheckSquare, Square } from 'lucide-react'
import { useUIStore } from '@/store/uiStore'
import { MODAL_Z } from '@/components/common/ModalShell'
import { getApiErrorMessage } from '@/utils/request'

export interface RelationPickerModalProps<T> {
  /** 标题 */
  title: React.ReactNode
  /** 标题下方副标题（如 "商品: xxx"） */
  subtitle?: React.ReactNode
  /** 只读模式（仅查看已关联，不可编辑） */
  readonly?: boolean
  /** 行唯一键 */
  keyOf: (item: T) => string
  leftTitle: string
  rightTitle: string
  readonlyRightTitle?: string
  emptyLeftText: string
  emptyRightHint: string
  searchPlaceholder: string
  rightSearchPlaceholder: string
  /** 数量单位（保存按钮文案） */
  unitLabel: string
  leftIcon: React.ReactNode
  rightIcon: React.ReactNode
  fetchFirstPage: (search: string) => Promise<{ items: T[]; total: number }>
  fetchMore: (page: number, search: string) => Promise<{ items: T[]; total: number }>
  fetchAllKeys: (search: string) => Promise<T[]>
  fetchAssociated: () => Promise<{ keys: string[]; items: T[] }>
  /** 保存：keys 为最终选中 key 列表，items 为缓存中命中的领域对象（按 key 序）；可返回自定义成功文案 */
  onSave: (keys: string[], items: T[]) => Promise<string | void>
  onSaved: () => void
  onClose: () => void
  renderRow: (item: T) => React.ReactNode
  /** 右侧已选行渲染（缺省复用 renderRow，例如右侧不显示"已禁用"标记时单独定制） */
  renderRightRow?: (item: T) => React.ReactNode
  /** 右侧本地搜索的匹配文本（缺省用 keyOf） */
  searchText?: (item: T) => string
  renderRowAction?: (item: T) => React.ReactNode
  loadFailText: string
  loadMoreFailText: string
  selectAllFailText: string
  saveSuccessText: string
}

const RIGHT_PAGE_SIZE = 60
const SEARCH_DEBOUNCE = 300

export function RelationPickerModal<T>({
  title,
  subtitle,
  readonly = false,
  keyOf,
  leftTitle,
  rightTitle,
  readonlyRightTitle,
  emptyLeftText,
  emptyRightHint,
  searchPlaceholder,
  rightSearchPlaceholder,
  unitLabel,
  leftIcon,
  rightIcon,
  fetchFirstPage,
  fetchMore,
  fetchAllKeys,
  fetchAssociated,
  onSave,
  onSaved,
  onClose,
  renderRow,
  renderRightRow,
  searchText,
  renderRowAction,
  loadFailText,
  loadMoreFailText,
  selectAllFailText,
  saveSuccessText,
}: RelationPickerModalProps<T>) {
  const { addToast } = useUIStore()
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)

  const [leftItems, setLeftItems] = useState<T[]>([])
  const [leftPage, setLeftPage] = useState(1)
  const [leftTotal, setLeftTotal] = useState(0)
  const [leftLoadingMore, setLeftLoadingMore] = useState(false)
  const loadingMoreRef = useRef(false)

  const [selectedKeys, setSelectedKeys] = useState<Set<string>>(new Set())
  const [itemCache, setItemCache] = useState<Map<string, T>>(new Map())

  const [leftSearch, setLeftSearch] = useState('')
  const [appliedSearch, setAppliedSearch] = useState('')
  const [rightSearch, setRightSearch] = useState('')
  const [rightVisibleCount, setRightVisibleCount] = useState(RIGHT_PAGE_SIZE)
  const [selectAllLoading, setSelectAllLoading] = useState(false)

  const mergeCache = (items: T[]) => {
    if (items.length === 0) return
    setItemCache(prev => {
      const next = new Map(prev)
      for (const item of items) next.set(keyOf(item), item)
      return next
    })
  }

  useEffect(() => {
    loadAssociated()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => {
    const t = setTimeout(() => setAppliedSearch(leftSearch.trim()), SEARCH_DEBOUNCE)
    return () => clearTimeout(t)
  }, [leftSearch])

  useEffect(() => {
    loadFirstPage(appliedSearch)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [appliedSearch])

  useEffect(() => {
    setRightVisibleCount(RIGHT_PAGE_SIZE)
  }, [rightSearch])

  const loadAssociated = async () => {
    try {
      const { keys, items } = await fetchAssociated()
      setSelectedKeys(new Set(keys))
      mergeCache(items)
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, loadFailText) })
    }
  }

  const loadFirstPage = async (search: string) => {
    setLoading(true)
    try {
      const { items, total } = await fetchFirstPage(search)
      setLeftItems(items)
      setLeftPage(1)
      setLeftTotal(total)
      mergeCache(items)
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, loadFailText) })
    } finally {
      setLoading(false)
    }
  }

  const loadMore = async () => {
    if (loadingMoreRef.current || loading) return
    if (leftItems.length >= leftTotal) return
    loadingMoreRef.current = true
    setLeftLoadingMore(true)
    try {
      const nextPage = leftPage + 1
      const { items, total } = await fetchMore(nextPage, appliedSearch)
      setLeftItems(prev => [...prev, ...items])
      setLeftPage(nextPage)
      setLeftTotal(total)
      mergeCache(items)
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, loadMoreFailText) })
    } finally {
      loadingMoreRef.current = false
      setLeftLoadingMore(false)
    }
  }

  const handleLeftScroll = (e: UIEvent<HTMLDivElement>) => {
    const el = e.currentTarget
    if (el.scrollHeight - el.scrollTop - el.clientHeight < 200) {
      void loadMore()
    }
  }

  const handleRightScroll = (e: UIEvent<HTMLDivElement>) => {
    const el = e.currentTarget
    if (el.scrollHeight - el.scrollTop - el.clientHeight < 200) {
      setRightVisibleCount(prev => (prev < selectedItems.length ? prev + RIGHT_PAGE_SIZE : prev))
    }
  }

  const toggleRow = (key: string) => {
    setSelectedKeys(prev => {
      const next = new Set(prev)
      if (next.has(key)) {
        next.delete(key)
      } else {
        next.add(key)
      }
      return next
    })
  }

  const handleSelectAll = async (select: boolean) => {
    setSelectAllLoading(true)
    try {
      const items = await fetchAllKeys(appliedSearch)
      mergeCache(items)
      const keys = items.map(keyOf)
      setSelectedKeys(prev => {
        const next = new Set(prev)
        if (select) {
          keys.forEach(k => next.add(k))
        } else {
          keys.forEach(k => next.delete(k))
        }
        return next
      })
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, selectAllFailText) })
    } finally {
      setSelectAllLoading(false)
    }
  }

  const selectedItems = useMemo(() => {
    const items: T[] = []
    for (const key of selectedKeys) {
      const item = itemCache.get(key)
      if (item) items.push(item)
    }
    return items
  }, [selectedKeys, itemCache])

  const rightFilteredItems = useMemo(() => {
    if (!rightSearch) return selectedItems
    const kw = rightSearch.toLowerCase()
    return selectedItems.filter(item => {
      const text = (searchText ? searchText(item) : keyOf(item)).toLowerCase()
      return text.includes(kw)
    })
  }, [selectedItems, rightSearch, keyOf, searchText])

  const allLoadedSelected = leftItems.length > 0 && leftItems.every(item => selectedKeys.has(keyOf(item)))

  const handleSave = async () => {
    setSaving(true)
    try {
      const keys = Array.from(selectedKeys)
      const items = keys.map(key => itemCache.get(key)).filter((item): item is T => item !== undefined)
      const message = await onSave(keys, items)
      addToast({ type: 'success', message: message || saveSuccessText })
      onSaved()
      onClose()
    } catch {
      addToast({ type: 'error', message: '保存失败' })
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="modal-overlay" style={{ zIndex: MODAL_Z.nested }}>
      <div className="modal-content max-w-5xl max-h-[90vh] overflow-hidden flex flex-col">
        <div className="modal-header flex items-center justify-between flex-shrink-0">
          <div>
            <h2 className="text-lg font-semibold">{title}</h2>
            {subtitle && <p className="text-sm text-gray-500 mt-1">{subtitle}</p>}
          </div>
          <button onClick={onClose} className="p-1 hover:bg-gray-100 dark:hover:bg-gray-800 rounded-lg">
            <X className="w-4 h-4 text-gray-500" />
          </button>
        </div>

        <div className="modal-body flex-1 overflow-hidden p-0">
          <div className="grid grid-cols-2 gap-0 h-full" style={{ height: '60vh' }}>
            {/* 左侧：待选列表 */}
            <div className="flex flex-col border-r border-gray-200 dark:border-gray-700 overflow-hidden">
              <div className="flex-shrink-0 px-4 py-3 border-b border-gray-200 dark:border-gray-700 bg-gray-50 dark:bg-gray-800">
                <div className="flex items-center justify-between mb-2">
                  <h3 className="font-medium text-gray-900 dark:text-white text-sm">{leftTitle}</h3>
                  <div className="flex items-center gap-2">
                    {!readonly && (
                      <button
                        onClick={() => void handleSelectAll(!allLoadedSelected)}
                        disabled={selectAllLoading || leftTotal === 0}
                        className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-md text-xs font-medium transition-colors disabled:opacity-50 ${
                          allLoadedSelected
                            ? 'bg-orange-100 text-orange-700 hover:bg-orange-200 dark:bg-orange-900/30 dark:text-orange-400'
                            : 'bg-blue-100 text-blue-700 hover:bg-blue-200 dark:bg-blue-900/30 dark:text-blue-400'
                        }`}
                      >
                        {selectAllLoading ? (
                          <Loader2 className="w-3.5 h-3.5 animate-spin" />
                        ) : allLoadedSelected ? (
                          <CheckSquare className="w-3.5 h-3.5" />
                        ) : (
                          <Square className="w-3.5 h-3.5" />
                        )}
                        {allLoadedSelected ? '取消全选' : '全选'}
                      </button>
                    )}
                    <span className="text-xs text-gray-500">共 {leftTotal} 个</span>
                  </div>
                </div>
                <div className="relative">
                  <Search className="absolute left-2 top-1/2 -translate-y-1/2 w-3.5 h-3.5 text-gray-400" />
                  <input
                    type="text"
                    value={leftSearch}
                    onChange={e => setLeftSearch(e.target.value)}
                    placeholder={searchPlaceholder}
                    className="input-ios text-sm pl-8 py-1.5"
                  />
                </div>
              </div>
              <div className="flex-1 overflow-y-auto" onScroll={handleLeftScroll}>
                {loading ? (
                  <div className="flex items-center justify-center py-16">
                    <Loader2 className="w-6 h-6 animate-spin text-blue-500" />
                    <span className="ml-2 text-gray-500 text-sm">加载中...</span>
                  </div>
                ) : leftItems.length === 0 ? (
                  <div className="flex flex-col items-center justify-center py-8 text-gray-400">
                    {leftIcon}
                    <p className="text-sm">{emptyLeftText}</p>
                  </div>
                ) : (
                  <>
                    {leftItems.map(item => {
                      const checked = selectedKeys.has(keyOf(item))
                      return (
                        <div
                          key={keyOf(item)}
                          onClick={() => !readonly && toggleRow(keyOf(item))}
                          className={`flex items-center gap-3 px-4 py-2.5 border-b border-gray-100 dark:border-gray-800 transition-colors ${readonly ? '' : 'cursor-pointer hover:bg-blue-50 dark:hover:bg-blue-900/20'} ${checked ? 'bg-blue-50 dark:bg-blue-900/20' : ''}`}
                        >
                          {checked ? (
                            <CheckSquare className="w-4 h-4 text-blue-600 dark:text-blue-400 flex-shrink-0" />
                          ) : (
                            <Square className="w-4 h-4 text-gray-400 flex-shrink-0" />
                          )}
                          <div className="flex-1 min-w-0">{renderRow(item)}</div>
                          {renderRowAction && renderRowAction(item)}
                        </div>
                      )
                    })}
                    {leftLoadingMore && (
                      <div className="py-3 flex items-center justify-center text-gray-400">
                        <Loader2 className="w-4 h-4 animate-spin mr-2" />
                        <span className="text-xs">加载中...</span>
                      </div>
                    )}
                    {!leftLoadingMore && leftItems.length < leftTotal && (
                      <div className="py-2 text-center text-xs text-gray-400">
                        向下滚动加载更多（剩余 {leftTotal - leftItems.length} 个）
                      </div>
                    )}
                  </>
                )}
              </div>
            </div>

            {/* 右侧：已选列表 */}
            <div className="flex flex-col overflow-hidden">
              <div className="flex-shrink-0 px-4 py-3 border-b border-gray-200 dark:border-gray-700 bg-green-50 dark:bg-green-900/20">
                <div className="flex items-center justify-between mb-2">
                  <h3 className="font-medium text-green-700 dark:text-green-400 text-sm">
                    {readonly && readonlyRightTitle ? readonlyRightTitle : rightTitle}
                  </h3>
                  <span className="text-xs text-green-600 dark:text-green-500 font-medium">{selectedKeys.size} 个</span>
                </div>
                <div className="relative">
                  <Search className="absolute left-2 top-1/2 -translate-y-1/2 w-3.5 h-3.5 text-gray-400" />
                  <input
                    type="text"
                    value={rightSearch}
                    onChange={e => setRightSearch(e.target.value)}
                    placeholder={rightSearchPlaceholder}
                    className="input-ios text-sm pl-8 py-1.5"
                  />
                </div>
              </div>
              <div className="flex-1 overflow-y-auto" onScroll={handleRightScroll}>
                {rightFilteredItems.length === 0 ? (
                  <div className="flex flex-col items-center justify-center py-8 text-gray-400">
                    {rightIcon}
                    <p className="text-sm">{selectedKeys.size === 0 ? emptyRightHint : '无匹配结果'}</p>
                  </div>
                ) : (
                  <>
                    {rightFilteredItems.slice(0, rightVisibleCount).map(item => (
                      <div
                        key={keyOf(item)}
                        className="flex items-center gap-3 px-4 py-2.5 border-b border-gray-100 dark:border-gray-800"
                      >
                        <div className="flex-1 min-w-0">{renderRightRow ? renderRightRow(item) : renderRow(item)}</div>
                        {!readonly && (
                          <button
                            onClick={() => toggleRow(keyOf(item))}
                            className="text-red-500 hover:text-red-600 p-1 hover:bg-red-50 rounded transition-colors flex-shrink-0"
                            title="移除"
                          >
                            <X className="w-4 h-4" />
                          </button>
                        )}
                      </div>
                    ))}
                    {rightFilteredItems.length > rightVisibleCount && (
                      <div className="py-2 text-center text-xs text-gray-400">
                        向下滚动加载更多（剩余 {rightFilteredItems.length - rightVisibleCount} 个）
                      </div>
                    )}
                  </>
                )}
              </div>
            </div>
          </div>
        </div>

        <div className="modal-footer flex-shrink-0">
          <button onClick={onClose} className="btn-ios-secondary" disabled={saving}>
            {readonly ? '关闭' : '取消'}
          </button>
          {!readonly && (
            <button onClick={handleSave} className="btn-ios-primary" disabled={saving || loading}>
              {saving ? (
                <span className="flex items-center gap-2">
                  <Loader2 className="w-4 h-4 animate-spin" />
                  保存中...
                </span>
              ) : (
                `保存 (${selectedKeys.size} 个${unitLabel})`
              )}
            </button>
          )}
        </div>
      </div>
    </div>
  )
}
