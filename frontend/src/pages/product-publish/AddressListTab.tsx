/**
 * 地址列表 Tab（合并 GlobalAddressTab / PersonalAddressTab，87.8% 相同）
 *
 * kind 说明：
 * - global：全局随机地址池（管理员维护 canEdit=is_admin；普通用户只读；无导入导出）
 * - personal：个人地址库（本人维护，含 Excel 导入/导出；发布时优先使用）
 */
import { useEffect, useRef, useState } from 'react'
import {
  CheckSquare,
  ChevronLeft,
  ChevronRight,
  Download,
  Loader2,
  MapPin,
  Pencil,
  Plus,
  RefreshCw,
  Search,
  Square,
  Trash2,
  Upload,
} from 'lucide-react'
import {
  batchDeletePersonalAddresses,
  exportPersonalAddresses,
  getPersonalAddresses,
  importPersonalAddresses,
} from '@/api/personalAddresses'
import { batchDeletePublishAddresses, getPublishAddresses } from '@/api/publishAddresses'
import { useBatchDelete } from '@/hooks/useBatchDelete'
import { ConfirmModal } from '@/components/common/ConfirmModal'
import { useAuthStore } from '@/store/authStore'
import { useUIStore } from '@/store/uiStore'
import { getApiErrorMessage } from '@/utils/apiError'
import { downloadBlob } from '@/utils/download'
import { AddressFormModal } from './AddressFormModal'

export type AddressListKind = 'global' | 'personal'

interface AddressListTabProps {
  kind: AddressListKind
}

interface AddressItem {
  id: number
  address?: string | null
  search_keyword?: string | null
  use_count?: number
  last_used_at?: string | null
  updated_at?: string | null
}

const KIND_LABELS: Record<
  AddressListKind,
  {
    description: string
    listTitle: string
    emptyText: string
    createButton: string
    loadFail: string
    deleteFail: string
    batchDeleteMsg: (n: number) => string
    deletedToast: (n: number) => string
    emptyWarn: string
    exportName: string
  }
> = {
  global: {
    description: '',
    listTitle: '地址列表',
    emptyText: '暂无随机地址数据',
    createButton: '新增随机地址',
    loadFail: '加载随机地址池失败',
    deleteFail: '批量删除随机地址失败',
    batchDeleteMsg: (n) => `确定要删除选中的 ${n} 条随机地址吗？删除后将不会在列表中显示，也不会再参与发布。`,
    deletedToast: (n) => `成功删除 ${n} 条随机地址`,
    emptyWarn: '请先勾选要删除的随机地址',
    exportName: '随机地址库',
  },
  personal: {
    description: '维护你自己的发布地址，发布你名下账号的商品时会优先随机使用这里的地址；个人地址库为空时自动回退到全局随机地址库。',
    listTitle: '个人地址列表',
    emptyText: '暂无个人地址数据',
    createButton: '新增地址',
    loadFail: '加载个人地址库失败',
    deleteFail: '批量删除地址失败',
    batchDeleteMsg: (n) => `确定要删除选中的 ${n} 条个人地址吗？删除后将不会在列表中显示，也不会再参与发布。`,
    deletedToast: (n) => `成功删除 ${n} 条地址`,
    emptyWarn: '请先勾选要删除的地址',
    exportName: '个人地址库',
  },
}

export function AddressListTab({ kind }: AddressListTabProps) {
  const { addToast } = useUIStore()
  const { user } = useAuthStore()
  const isGlobal = kind === 'global'
  // global：管理员可编辑、普通用户只读；personal：本人维护
  const canEdit = isGlobal ? Boolean(user?.is_admin) : true
  const labels = KIND_LABELS[kind]

  const fileInputRef = useRef<HTMLInputElement>(null)

  const [tableLoading, setTableLoading] = useState(false)
  const [importing, setImporting] = useState(false)
  const [exporting, setExporting] = useState(false)
  const [addresses, setAddresses] = useState<AddressItem[]>([])
  const [keyword, setKeyword] = useState('')
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(20)
  const [total, setTotal] = useState(0)
  const [totalPages, setTotalPages] = useState(0)
  const [showFormModal, setShowFormModal] = useState(false)
  const [editingAddress, setEditingAddress] = useState<AddressItem | null>(null)

  // 批量删除（useBatchDelete hook；删除成功后按 success_count 决定是否回退页码）
  const batch = useBatchDelete<number>({
    deleteApi: isGlobal ? batchDeletePublishAddresses : batchDeletePersonalAddresses,
    onDeleted: async (_count, result) => {
      const res = result as { data?: { success_count?: number } } | undefined
      const successCount = res?.data?.success_count ?? 0
      addToast({ type: 'success', message: labels.deletedToast(successCount) })
      if (page > 1 && successCount > 0 && successCount >= addresses.length) {
        setPage((prev) => Math.max(1, prev - 1))
        return
      }
      await loadAddresses(page, pageSize)
    },
    onError: (error) => addToast({ type: 'error', message: getApiErrorMessage(error, labels.deleteFail) }),
  })

  const confirmBatchDelete = () => {
    if (batch.selectedIds.size === 0) {
      addToast({ type: 'warning', message: labels.emptyWarn })
      return
    }
    void batch.confirmDelete()
  }

  const loadAddresses = async (nextPage = page, nextPageSize = pageSize, searchKeyword = keyword) => {
    try {
      setTableLoading(true)
      const fetchApi = isGlobal ? getPublishAddresses : getPersonalAddresses
      const result = await fetchApi(nextPage, nextPageSize, {
        keyword: searchKeyword.trim() || undefined,
      })
      if (!result.success || !result.data) {
        setAddresses([])
        setTotal(0)
        setTotalPages(0)
        addToast({ type: 'error', message: result.message || labels.loadFail })
        return
      }
      const currentList = (result.data.list || []) as AddressItem[]
      setAddresses(currentList)
      setTotal(result.data.total || 0)
      setTotalPages(result.data.total_pages || 0)
      batch.pruneTo(currentList.map((item) => item.id))
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, labels.loadFail) })
    } finally {
      setTableLoading(false)
    }
  }

  useEffect(() => {
    loadAddresses(page, pageSize)
  }, [page, pageSize])

  const handleSearch = async () => {
    if (page === 1) {
      await loadAddresses(1, pageSize)
      return
    }
    setPage(1)
  }

  const handleReset = async () => {
    setKeyword('')
    if (page === 1) {
      await loadAddresses(1, pageSize, '')
      return
    }
    setPage(1)
  }

  const handleOpenCreate = () => {
    setEditingAddress(null)
    setShowFormModal(true)
  }

  const handleOpenEdit = (address: AddressItem) => {
    setEditingAddress(address)
    setShowFormModal(true)
  }

  const handleSaved = async () => {
    setShowFormModal(false)
    setEditingAddress(null)
    await loadAddresses(page, pageSize)
  }

  const handleSelectAll = () => {
    const currentPageIds = addresses.map((item) => item.id)
    if (currentPageIds.length === 0) {
      batch.clearSelection()
      return
    }
    batch.toggleSelectAll(currentPageIds)
  }

  const handleSelect = (addressId: number) => {
    batch.toggleSelect(addressId)
  }

  const handleExport = async () => {
    setExporting(true)
    try {
      const blob = await exportPersonalAddresses()
      downloadBlob(blob, `${labels.exportName}_${new Date().toLocaleDateString()}.xlsx`)
      addToast({ type: 'success', message: '导出成功' })
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '导出失败') })
    } finally {
      setExporting(false)
    }
  }

  const handleImport = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file) return
    setImporting(true)
    try {
      const result = await importPersonalAddresses(file)
      if (!result.success) {
        addToast({ type: 'error', message: result.message || '导入失败' })
        return
      }
      addToast({ type: 'success', message: result.message || '导入成功' })
      await loadAddresses(1, pageSize, keyword)
      setPage(1)
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '导入失败') })
    } finally {
      setImporting(false)
      if (fileInputRef.current) fileInputRef.current.value = ''
    }
  }

  const startIndex = total === 0 ? 0 : (page - 1) * pageSize + 1
  const endIndex = Math.min(page * pageSize, total)
  const isAllSelected = addresses.length > 0 && addresses.every((item) => batch.selectedIds.has(item.id))

  const addressText = (item: AddressItem) => item.address || item.search_keyword || ''

  return (
    <div className="space-y-4">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <p className="page-description">
          {isGlobal
            ? (canEdit
              ? '管理员维护全局通用的发布地址，发布时若用户没有个人地址，则自动随机使用这里的地址。'
              : '查看全局通用的发布地址，发布时若你没有个人地址，系统会自动从这里随机分配地址。')
            : labels.description}
        </p>
        <div className="flex gap-3 flex-wrap">
          {canEdit && batch.selectedIds.size > 0 && (
            <button className="btn-ios-danger" onClick={() => batch.requestDelete()} disabled={tableLoading || batch.deleting}>
              <Trash2 className="w-4 h-4" />
              删除选中 ({batch.selectedIds.size})
            </button>
          )}
          {!isGlobal && (
            <>
              <button className="btn-ios-secondary" onClick={handleExport} disabled={exporting}>
                {exporting ? <Loader2 className="w-4 h-4 animate-spin" /> : <Download className="w-4 h-4" />}
                导出
              </button>
              <button className="btn-ios-secondary" onClick={() => fileInputRef.current?.click()} disabled={importing}>
                {importing ? <Loader2 className="w-4 h-4 animate-spin" /> : <Upload className="w-4 h-4" />}
                导入
              </button>
              <input
                ref={fileInputRef}
                type="file"
                accept=".xlsx,.xls"
                className="hidden"
                onChange={handleImport}
              />
            </>
          )}
          {canEdit && (
            <button className="btn-ios-primary" onClick={handleOpenCreate}>
              <Plus className="w-4 h-4" />
              {labels.createButton}
            </button>
          )}
          <button className="btn-ios-secondary" onClick={() => loadAddresses(page, pageSize)} disabled={tableLoading || batch.deleting}>
            {tableLoading ? <Loader2 className="w-4 h-4 animate-spin" /> : <RefreshCw className="w-4 h-4" />}
            刷新
          </button>
        </div>
      </div>

      <div className="vben-card">
        <div className="vben-card-body">
          <div className="grid grid-cols-1 md:grid-cols-[1fr_auto] gap-3">
            <div className="input-group">
              <label className="input-label">关键词</label>
              <input
                className="input-ios"
                placeholder="输入地址关键词"
                value={keyword}
                onChange={(e) => setKeyword(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') {
                    void handleSearch()
                  }
                }}
              />
            </div>
            <div className="flex items-end gap-2">
              <button className="btn-ios-primary flex-1" onClick={() => void handleSearch()}>
                <Search className="w-4 h-4" />查询
              </button>
              <button className="btn-ios-secondary" onClick={() => void handleReset()}>
                重置
              </button>
            </div>
          </div>
        </div>
      </div>

      <div className="vben-card flex flex-col" style={{ height: 'calc(100vh - 380px)', minHeight: '360px' }}>
        <div className="vben-card-header flex items-center justify-between">
          <h2 className="vben-card-title">
            <MapPin className="w-4 h-4" />
            {labels.listTitle}
          </h2>
          <span className="badge-primary">共 {total} 条</span>
        </div>

        <div className="flex-1 overflow-auto">
          <table className="table-ios min-w-[720px]">
            <thead className="sticky top-0 bg-white dark:bg-slate-800 z-10">
              <tr>
                {canEdit && (
                  <th className="w-10 whitespace-nowrap">
                    <button
                      onClick={handleSelectAll}
                      className="p-1 hover:bg-gray-100 rounded"
                      title={isAllSelected ? '取消全选' : '全选'}
                    >
                      {isAllSelected ? (
                        <CheckSquare className="w-4 h-4 text-blue-600 dark:text-blue-400" />
                      ) : (
                        <Square className="w-4 h-4 text-gray-400" />
                      )}
                    </button>
                  </th>
                )}
                <th>地址</th>
                <th>使用次数</th>
                <th>最后使用</th>
                <th>更新时间</th>
                {canEdit && <th>操作</th>}
              </tr>
            </thead>
            <tbody>
              {tableLoading ? (
                <tr>
                  <td colSpan={canEdit ? 6 : 4} className="text-center py-12">
                    <Loader2 className="w-6 h-6 animate-spin text-blue-500 mx-auto" />
                  </td>
                </tr>
              ) : addresses.length === 0 ? (
                <tr>
                  <td colSpan={canEdit ? 6 : 4} className="text-center py-12 text-slate-400">
                    <div className="flex flex-col items-center gap-2">
                      <MapPin className="w-12 h-12 text-slate-300 dark:text-slate-600" />
                      <p>{labels.emptyText}</p>
                    </div>
                  </td>
                </tr>
              ) : (
                addresses.map((item) => (
                  <tr key={item.id}>
                    {canEdit && (
                      <td className="w-10 whitespace-nowrap">
                        <button
                          onClick={() => handleSelect(item.id)}
                          className="p-1 hover:bg-gray-100 rounded"
                          title={batch.selectedIds.has(item.id) ? '取消勾选' : '勾选'}
                        >
                          {batch.selectedIds.has(item.id) ? (
                            <CheckSquare className="w-4 h-4 text-blue-600 dark:text-blue-400" />
                          ) : (
                            <Square className="w-4 h-4 text-gray-400" />
                          )}
                        </button>
                      </td>
                    )}
                    <td className="max-w-[320px] font-medium text-slate-800 dark:text-slate-100">
                      <span className="truncate block" title={addressText(item)}>{addressText(item)}</span>
                    </td>
                    <td>{item.use_count}</td>
                    <td className="whitespace-nowrap text-slate-500 dark:text-slate-400">{item.last_used_at ? new Date(item.last_used_at).toLocaleString('zh-CN') : '-'}</td>
                    <td className="whitespace-nowrap text-slate-500 dark:text-slate-400">{item.updated_at ? new Date(item.updated_at).toLocaleString('zh-CN') : '-'}</td>
                    {canEdit && (
                      <td>
                        <div className="flex flex-wrap gap-2">
                          <button
                            onClick={() => handleOpenEdit(item)}
                            className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg hover:bg-blue-50 dark:hover:bg-blue-900/20 text-blue-600 dark:text-blue-400 transition-colors"
                          >
                            <Pencil className="w-4 h-4" />编辑
                          </button>
                        </div>
                      </td>
                    )}
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        {total > 0 && (
          <div className="flex-shrink-0 vben-card-footer flex flex-col sm:flex-row items-center justify-between gap-4 px-4 py-3 border-t border-slate-200 dark:border-slate-700">
            <div className="flex items-center gap-2 text-sm text-slate-500 dark:text-slate-400">
              <span>每页</span>
              <select
                value={pageSize}
                onChange={(e) => {
                  setPageSize(Number(e.target.value))
                  setPage(1)
                }}
                className="px-2 py-1 border border-slate-300 dark:border-slate-600 rounded bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-300"
              >
                <option value={10}>10</option>
                <option value={20}>20</option>
                <option value={50}>50</option>
                <option value={100}>100</option>
              </select>
              <span>条</span>
              <span className="ml-2">显示 {startIndex}-{endIndex} 条，共 {total} 条</span>
            </div>
            <div className="flex items-center gap-2">
              <button
                onClick={() => setPage((prev) => Math.max(1, prev - 1))}
                disabled={page === 1 || tableLoading}
                className="p-2 rounded border border-slate-300 dark:border-slate-600 disabled:opacity-50 disabled:cursor-not-allowed hover:bg-slate-100 dark:hover:bg-slate-700"
              >
                <ChevronLeft className="w-4 h-4" />
              </button>
              <span className="px-3 py-1 text-sm text-slate-600 dark:text-slate-400">第 {page} / {totalPages || 1} 页</span>
              <button
                onClick={() => setPage((prev) => Math.min(totalPages || 1, prev + 1))}
                disabled={page >= (totalPages || 1) || tableLoading}
                className="p-2 rounded border border-slate-300 dark:border-slate-600 disabled:opacity-50 disabled:cursor-not-allowed hover:bg-slate-100 dark:hover:bg-slate-700"
              >
                <ChevronRight className="w-4 h-4" />
              </button>
            </div>
          </div>
        )}
      </div>

      {showFormModal && (
        <AddressFormModal
          kind={kind}
          initial={editingAddress}
          onClose={() => {
            setShowFormModal(false)
            setEditingAddress(null)
          }}
          onSaved={handleSaved}
        />
      )}

      <ConfirmModal
        isOpen={batch.confirmOpen}
        title="批量删除确认"
        message={labels.batchDeleteMsg(batch.selectedIds.size)}
        confirmText="删除"
        cancelText="取消"
        type="danger"
        loading={batch.deleting}
        onConfirm={confirmBatchDelete}
        onCancel={batch.cancelDelete}
      />
    </div>
  )
}
