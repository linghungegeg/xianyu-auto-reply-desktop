import { useEffect, useState } from 'react'
import { Navigate } from 'react-router-dom'
import { CircleDollarSign, RefreshCw, Save } from 'lucide-react'
import {
  getAdminSettlementRecords,
  updateAdminSettlementStatus,
  type AdminSettlementRecord,
  type AdminSettlementStatus,
} from '@/api/admin'
import { getSystemSettings, updateSystemSettings } from '@/api/settings'
import { ButtonLoading, PageLoading } from '@/components/common/Loading'
import { PaginationBar } from '@/components/common/PaginationBar'
import { useAuthStore } from '@/store/authStore'
import { useUIStore } from '@/store/uiStore'
import { getApiErrorMessage } from '@/utils/apiError'

const STATUS_LABEL: Record<AdminSettlementStatus, string> = {
  pending_review: '待审核',
  approved: '已通过',
  rejected: '已拒绝',
  paid: '已打款',
}

const STATUS_CLASS: Record<AdminSettlementStatus, string> = {
  pending_review: 'bg-yellow-100 text-yellow-700 dark:bg-yellow-900/30 dark:text-yellow-300',
  approved: 'bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-300',
  rejected: 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-300',
  paid: 'bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-300',
}

export function WithdrawManagement() {
  const { addToast } = useUIStore()
  const { isAuthenticated, token, _hasHydrated, user } = useAuthStore()
  const [loading, setLoading] = useState(true)
  const [recordsLoading, setRecordsLoading] = useState(false)
  const [savingMinAmount, setSavingMinAmount] = useState(false)
  const [updatingId, setUpdatingId] = useState<number | null>(null)
  const [records, setRecords] = useState<AdminSettlementRecord[]>([])
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(20)
  const [total, setTotal] = useState(0)
  const [totalPages, setTotalPages] = useState(0)
  const [status, setStatus] = useState<AdminSettlementStatus | ''>('')
  const [minAmount, setMinAmount] = useState('')
  const [rejectReasons, setRejectReasons] = useState<Record<number, string>>({})

  const formatDateTime = (value?: string | null): string => {
    if (!value) return '-'
    return value.replace('T', ' ').slice(0, 19)
  }

  const loadRecords = async (
    nextPage = page,
    nextPageSize = pageSize,
    nextStatus = status,
  ) => {
    if (!_hasHydrated || !isAuthenticated || !token || !user?.is_admin) return
    try {
      setRecordsLoading(true)
      const result = await getAdminSettlementRecords(nextPage, nextPageSize, nextStatus)
      if (!result.success || !result.data) {
        addToast({ type: 'error', message: result.message || '加载提现记录失败' })
        return
      }
      setRecords(result.data.list)
      setPage(result.data.page)
      setPageSize(result.data.page_size)
      setTotal(result.data.total)
      setTotalPages(result.data.total_pages)
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '加载提现记录失败') })
    } finally {
      setRecordsLoading(false)
    }
  }

  useEffect(() => {
    if (!_hasHydrated || !isAuthenticated || !token) return
    if (!user?.is_admin) {
      setLoading(false)
      return
    }
    void (async () => {
      try {
        setLoading(true)
        const [settingsResult] = await Promise.all([
          getSystemSettings(),
          loadRecords(1, pageSize, status),
        ])
        if (settingsResult.success && settingsResult.data) {
          setMinAmount(String(settingsResult.data['withdraw.min_amount'] || ''))
        }
      } catch (error) {
        addToast({ type: 'error', message: getApiErrorMessage(error, '加载提现管理失败') })
      } finally {
        setLoading(false)
      }
    })()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [_hasHydrated, isAuthenticated, token, user?.is_admin])

  const saveMinAmount = async () => {
    const value = minAmount.trim()
    if (value && !/^\d+(\.\d{1,2})?$/.test(value)) {
      addToast({ type: 'warning', message: '最低提现金额必须为非负数字，最多两位小数' })
      return
    }
    try {
      setSavingMinAmount(true)
      const result = await updateSystemSettings({ 'withdraw.min_amount': value })
      if (!result.success) {
        addToast({ type: 'error', message: result.message || '保存最低提现金额失败' })
        return
      }
      addToast({ type: 'success', message: result.message || '最低提现金额已保存' })
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '保存最低提现金额失败') })
    } finally {
      setSavingMinAmount(false)
    }
  }

  const updateStatus = async (record: AdminSettlementRecord, nextStatus: AdminSettlementStatus) => {
    const rejectReason = (rejectReasons[record.id] || '').trim()
    if (nextStatus === 'rejected' && !rejectReason) {
      addToast({ type: 'warning', message: '拒绝提现必须填写拒绝原因' })
      return
    }
    try {
      setUpdatingId(record.id)
      const result = await updateAdminSettlementStatus(record.id, {
        status: nextStatus,
        reject_reason: nextStatus === 'rejected' ? rejectReason : '',
      })
      if (!result.success) {
        addToast({ type: 'error', message: result.message || '更新提现状态失败' })
        return
      }
      addToast({ type: 'success', message: result.message || '提现状态已更新' })
      await loadRecords(page, pageSize, status)
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '更新提现状态失败') })
    } finally {
      setUpdatingId(null)
    }
  }

  if (!_hasHydrated || loading) {
    return <PageLoading />
  }

  if (!user?.is_admin) {
    return <Navigate to="/dashboard" replace />
  }

  return (
    <div className="space-y-4">
      <div className="page-header flex-between flex-wrap gap-4">
        <div>
          <h1 className="page-title">提现管理</h1>
          <p className="page-description">查看提现申请并更新审核、打款状态</p>
        </div>
        <button onClick={() => void loadRecords(page, pageSize, status)} className="btn-ios-secondary" disabled={recordsLoading}>
          <RefreshCw className={`w-4 h-4 ${recordsLoading ? 'animate-spin' : ''}`} />
          刷新
        </button>
      </div>

      <div className="vben-card">
        <div className="vben-card-header">
          <h2 className="vben-card-title">
            <CircleDollarSign className="w-4 h-4" />
            提现配置
          </h2>
        </div>
        <div className="vben-card-body">
          <div className="grid grid-cols-1 sm:grid-cols-[240px_auto] gap-3 items-end">
            <div className="input-group">
              <label className="input-label">最低提现金额（元）</label>
              <input
                className="input-ios"
                value={minAmount}
                onChange={(e) => setMinAmount(e.target.value)}
                placeholder="留空表示不限制"
              />
            </div>
            <button className="btn-ios-primary w-fit" onClick={() => void saveMinAmount()} disabled={savingMinAmount}>
              {savingMinAmount ? <ButtonLoading /> : <Save className="w-4 h-4" />}
              保存
            </button>
          </div>
        </div>
      </div>

      <div className="vben-card">
        <div className="vben-card-body">
          <div className="flex flex-wrap items-center gap-3">
            <div className="flex items-center gap-2">
              <span className="text-sm text-gray-600 dark:text-gray-400">状态：</span>
              <select
                value={status}
                onChange={(e) => setStatus(e.target.value as AdminSettlementStatus | '')}
                className="input-ios w-auto py-1.5 px-3 text-sm"
              >
                <option value="">全部</option>
                <option value="pending_review">待审核</option>
                <option value="approved">已通过</option>
                <option value="rejected">已拒绝</option>
                <option value="paid">已打款</option>
              </select>
            </div>
            <span className="text-sm text-gray-500">共 {total} 条记录</span>
            <div className="ml-auto flex items-center gap-2">
              <button onClick={() => void loadRecords(1, pageSize, status)} className="btn-ios-primary">
                查询
              </button>
              {status && (
                <button
                  onClick={() => {
                    setStatus('')
                    void loadRecords(1, pageSize, '')
                  }}
                  className="btn-ios-secondary text-red-500"
                >
                  重置
                </button>
              )}
            </div>
          </div>
        </div>
      </div>

      <div className="vben-card">
        <div className="vben-card-body p-0">
          {recordsLoading ? (
            <PageLoading />
          ) : (
            <div className="table-ios-container">
              <table className="table-ios">
                <thead>
                  <tr>
                    <th>ID</th>
                    <th>用户</th>
                    <th>金额</th>
                    <th>支付宝账号</th>
                    <th>收款姓名</th>
                    <th>状态</th>
                    <th>拒绝原因</th>
                    <th>申请时间</th>
                    <th>操作</th>
                  </tr>
                </thead>
                <tbody>
                  {records.length === 0 ? (
                    <tr>
                      <td colSpan={9}>
                        <div className="empty-state py-8">
                          <CircleDollarSign className="empty-state-icon" />
                          <p className="text-gray-500">暂无提现记录</p>
                        </div>
                      </td>
                    </tr>
                  ) : (
                    records.map((record) => (
                      <tr key={record.id}>
                        <td>#{record.id}</td>
                        <td>{record.username || `用户#${record.user_id}`}</td>
                        <td className="font-medium text-red-600">¥{record.amount}</td>
                        <td className="font-mono">{record.alipay_id || '-'}</td>
                        <td>{record.alipay_name || '-'}</td>
                        <td>
                          <span className={`inline-block px-2 py-0.5 rounded text-xs font-medium ${STATUS_CLASS[record.status] || ''}`}>
                            {STATUS_LABEL[record.status] || record.status}
                          </span>
                        </td>
                        <td className="max-w-[160px]" title={record.reject_reason || ''}>
                          <span className="text-sm text-gray-500 truncate block">{record.reject_reason || '-'}</span>
                        </td>
                        <td className="whitespace-nowrap">{formatDateTime(record.created_at)}</td>
                        <td>
                          <div className="flex flex-wrap items-center gap-2 min-w-[260px]">
                            <select
                              className="input-ios w-28 py-1 px-2 text-sm"
                              value={record.status}
                              disabled={record.status === 'paid' || updatingId === record.id}
                              onChange={(e) => void updateStatus(record, e.target.value as AdminSettlementStatus)}
                            >
                              <option value="pending_review">待审核</option>
                              <option value="approved">已通过</option>
                              <option value="rejected">已拒绝</option>
                              <option value="paid">已打款</option>
                            </select>
                            {record.status !== 'paid' && (
                              <input
                                className="input-ios w-36 py-1 px-2 text-sm"
                                value={rejectReasons[record.id] || ''}
                                onChange={(e) => setRejectReasons((prev) => ({ ...prev, [record.id]: e.target.value }))}
                                placeholder="拒绝原因"
                              />
                            )}
                            {updatingId === record.id && <ButtonLoading />}
                          </div>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          )}

          {total > 0 && (
            <PaginationBar
              page={page}
              totalPages={totalPages}
              total={total}
              loading={recordsLoading}
              pageSize={pageSize}
              onPageChange={(p) => void loadRecords(p, pageSize, status)}
              onPageSizeChange={(size) => void loadRecords(1, size, status)}
              variant="text"
              bordered
            />
          )}
        </div>
      </div>
    </div>
  )
}
