/**
 * 批量删除通用 Hook
 *
 * 统一 10+ 个页面各自实现的「批量删除四件套」：
 * selectedIds + 批量删除按钮 + ConfirmModal 状态 + handleBatchDelete。
 *
 * 用法：
 *   const batch = useBatchDelete({
 *     deleteApi: batchDeleteCards,
 *     onDeleted: () => { addToast({type:'success',message:`成功删除 ${count} 项`}); load() },
 *     onError: () => addToast({type:'error',message:'批量删除失败'}),
 *   })
 *   // 按钮: <button onClick={batch.requestDelete} disabled={batch.selectedIds.size===0}>批量删除</button>
 *   // 弹窗: <ConfirmModal isOpen={batch.confirmOpen} type="danger" title="确认批量删除"
 *   //          message={`确定要删除选中的 ${batch.selectedIds.size} 项吗？`}
 *   //          loading={batch.deleting} onConfirm={batch.confirmDelete} onCancel={batch.cancelDelete} />
 */
import { useCallback, useState } from 'react'

export interface UseBatchDeleteOptions<Id extends string | number = string> {
  /** 批量删除 API（接收 id 数组，返回 Promise） */
  deleteApi: (ids: Id[]) => Promise<unknown>
  /** 删除成功后的回调（提示 + 刷新列表；删除成功后选择集已自动清空）
   *  result 为 deleteApi 的返回值，供需要读取 success_count 等字段的页面使用 */
  onDeleted?: (deletedCount: number, result?: unknown) => void
  /** 删除失败回调（错误提示） */
  onError?: (err: unknown) => void
}

export interface BatchDeleteController<Id extends string | number = string> {
  selectedIds: Set<Id>
  confirmOpen: boolean
  deleting: boolean
  toggleSelect: (id: Id) => void
  toggleSelectAll: (ids: Id[]) => void
  clearSelection: () => void
  pruneTo: (ids: Id[]) => void
  requestDelete: () => void
  cancelDelete: () => void
  confirmDelete: () => Promise<void>
}

export function useBatchDelete<Id extends string | number = string>({
  deleteApi,
  onDeleted,
  onError,
}: UseBatchDeleteOptions<Id>): BatchDeleteController<Id> {
  const [selectedIds, setSelectedIds] = useState<Set<Id>>(new Set())
  const [confirmOpen, setConfirmOpen] = useState(false)
  const [deleting, setDeleting] = useState(false)

  const toggleSelect = useCallback((id: Id) => {
    setSelectedIds((prev) => {
      const next = new Set(prev)
      if (next.has(id)) {
        next.delete(id)
      } else {
        next.add(id)
      }
      return next
    })
  }, [])

  const toggleSelectAll = useCallback((ids: Id[]) => {
    setSelectedIds((prev) => {
      if (ids.length > 0 && prev.size === ids.length) {
        return new Set()
      }
      return new Set(ids)
    })
  }, [])

  const clearSelection = useCallback(() => setSelectedIds(new Set()), [])

  /** 只保留 ids 集合中的选中项（对应"翻页后清除不在当前页的选中"语义） */
  const pruneTo = useCallback((ids: Id[]) => {
    setSelectedIds((prev) => {
      const keep = new Set(ids)
      return new Set([...prev].filter((id) => keep.has(id)))
    })
  }, [])

  const requestDelete = useCallback(() => setConfirmOpen(true), [])
  const cancelDelete = useCallback(() => setConfirmOpen(false), [])

  const confirmDelete = useCallback(async () => {
    if (deleting) return
    setDeleting(true)
    const ids = Array.from(selectedIds)
    try {
      const result = await deleteApi(ids)
      setSelectedIds(new Set())
      setConfirmOpen(false)
      onDeleted?.(ids.length, result)
    } catch (err) {
      onError?.(err)
    } finally {
      setDeleting(false)
    }
  }, [deleting, deleteApi, selectedIds, onDeleted, onError])

  return {
    selectedIds,
    confirmOpen,
    deleting,
    toggleSelect,
    toggleSelectAll,
    clearSelection,
    pruneTo,
    requestDelete,
    cancelDelete,
    confirmDelete,
  }
}
