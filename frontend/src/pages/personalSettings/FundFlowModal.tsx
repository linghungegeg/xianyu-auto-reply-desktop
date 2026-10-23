/**
 * 个人资金流水弹窗
 *
 * 功能：在个人设置页的余额管理模块中，以弹窗形式展示当前用户的资金流水记录
 * 支持类型筛选、后端分页
 */
import { useState, useEffect, useCallback } from 'react'
import { RefreshCw, Wallet, X } from 'lucide-react'
import { getFundFlows } from '@/api/distribution'
import type { FundFlow } from '@/api/distribution'
import { useUIStore } from '@/store/uiStore'
import { PaginationBar } from '@/components/common/PaginationBar'

/** 流水类型中文映射 */
const FLOW_TYPE_MAP: Record<string, string> = {
  income: '收入',
  expense: '支出',
  fee: '手续费',
}

const PAYMENT_STATUS_MAP: Record<string, { label: string; className: string }> = {
  pending: { label: '未支付', className: 'bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-300' },
  paid: { label: '已支付', className: 'bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400' },
  expired: { label: '已超时', className: 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300' },
  failed: { label: '失败', className: 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400' },
}

const PAYMENT_METHOD_MAP: Record<string, string> = {
  alipay: '支付宝',
  wxpay: '微信支付',
}

const formatMoneyCell = (value?: string | null) => value ? `¥${value}` : '-'
const formatTimeCell = (value?: string | null) => value ? new Date(value).toLocaleString('zh-CN') : '-'

interface Props {
  visible: boolean
  onClose: () => void
}

export function FundFlowModal({ visible, onClose }: Props) {
  const { addToast } = useUIStore()
  const [loading, setLoading] = useState(true)
  const [flows, setFlows] = useState<FundFlow[]>([])
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(20)
  const [totalPages, setTotalPages] = useState(0)
  const [flowType, setFlowType] = useState('')

  // 加载数据
  const loadData = useCallback(async (p: number = 1, ps: number = pageSize, type: string = flowType) => {
    setLoading(true)
    try {
      const result = await getFundFlows(p, ps, type)
      setFlows(result.list)
      setTotal(result.total)
      setPage(result.page)
      setPageSize(result.page_size)
      setTotalPages(result.total_pages)
    } catch {
      addToast({ type: 'error', message: '加载资金流水失败' })
    } finally {
      setLoading(false)
    }
  }, [flowType, pageSize, addToast])

  // 弹窗打开时加载数据
  useEffect(() => {
    if (visible) {
      setFlowType('')
      setPage(1)
      loadData(1, 20, '')
    }
  }, [visible])

  // 类型筛选
  const handleTypeChange = (type: string) => {
    setFlowType(type)
    loadData(1, pageSize, type)
  }

  // 分页
  const handlePageChange = (newPage: number) => {
    if (newPage < 1 || newPage > totalPages) return
    loadData(newPage, pageSize, flowType)
  }

  const handlePageSizeChange = (newSize: number) => {
    setPageSize(newSize)
    loadData(1, newSize, flowType)
  }

  if (!visible) return null

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4" onClick={onClose}>
      <div
        className="flex h-[80vh] w-full max-w-5xl flex-col rounded-2xl bg-white p-6 shadow-2xl dark:bg-slate-900"
        onClick={(e) => e.stopPropagation()}
      >
        {/* 弹窗头部 */}
        <div className="mb-4 flex items-center justify-between gap-3">
          <div>
            <h3 className="text-lg font-semibold text-slate-900 dark:text-slate-100">资金流水</h3>
            <p className="text-xs text-slate-500 dark:text-slate-400">查看资金变动明细记录</p>
          </div>
          <div className="flex items-center gap-2">
            {/* 筛选 */}
            <select
              value={flowType}
              onChange={(e) => handleTypeChange(e.target.value)}
              className="input-ios w-auto py-1.5 px-3 text-sm"
            >
              <option value="">全部类型</option>
              <option value="income">收入</option>
              <option value="expense">支出</option>
              <option value="fee">手续费</option>
            </select>
            <span className="text-sm text-gray-500">共 {total} 条</span>
            <button
              onClick={() => loadData(page, pageSize, flowType)}
              className="btn-ios-secondary text-sm"
              disabled={loading}
            >
              <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
              刷新
            </button>
            <button
              onClick={onClose}
              className="rounded-lg p-2 text-slate-500 transition hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-slate-800 dark:hover:text-slate-200"
            >
              <X className="h-5 w-5" />
            </button>
          </div>
        </div>

        {/* 表格 */}
        <div className="flex-1 overflow-hidden rounded-xl border border-slate-200 dark:border-slate-700">
          <div className="h-full overflow-auto">
            <table className="table-ios">
              <thead>
                <tr>
                  <th className="whitespace-nowrap">ID</th>
                  <th className="whitespace-nowrap">类型</th>
                  <th className="whitespace-nowrap">支付状态</th>
                  <th className="whitespace-nowrap">支付方式</th>
                  <th className="whitespace-nowrap">发生额</th>
                  <th className="whitespace-nowrap">发生前余额</th>
                  <th className="whitespace-nowrap">发生后余额</th>
                  <th className="whitespace-nowrap">关联订单</th>
                  <th className="whitespace-nowrap">关联对接记录</th>
                  <th className="whitespace-nowrap">描述</th>
                  <th className="whitespace-nowrap">发生时间</th>
                </tr>
              </thead>
              <tbody>
                {loading ? (
                  <tr>
                    <td colSpan={11}>
                      <div className="py-10 text-center text-sm text-slate-500">加载中...</div>
                    </td>
                  </tr>
                ) : flows.length === 0 ? (
                  <tr>
                    <td colSpan={11}>
                      <div className="empty-state py-8">
                        <Wallet className="empty-state-icon" />
                        <p className="text-gray-500">暂无资金流水记录</p>
                      </div>
                    </td>
                  </tr>
                ) : (
                  flows.map(flow => {
                    const paymentStatus = flow.payment_status ? PAYMENT_STATUS_MAP[flow.payment_status] : null
                    return (
                    <tr key={`${flow.source || 'fund_flow'}-${flow.id}`}>
                      <td className="text-sm text-gray-500">{flow.id}</td>
                      <td>
                        <span className={`inline-block px-2 py-0.5 rounded text-xs font-medium ${
                          flow.type === 'income'
                            ? 'bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400'
                            : flow.type === 'fee'
                            ? 'bg-orange-100 text-orange-700 dark:bg-orange-900/30 dark:text-orange-400'
                            : 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400'
                        }`}>
                          {FLOW_TYPE_MAP[flow.type] || flow.type}
                        </span>
                      </td>
                      <td>
                        {paymentStatus ? (
                          <span className={`inline-block px-2 py-0.5 rounded text-xs font-medium ${paymentStatus.className}`}>
                            {paymentStatus.label}
                          </span>
                        ) : (
                          <span className="text-sm text-gray-400">-</span>
                        )}
                      </td>
                      <td className="text-sm text-gray-500">
                        {flow.payment_method ? (PAYMENT_METHOD_MAP[flow.payment_method] || flow.payment_method) : '-'}
                      </td>
                      <td className="text-sm font-medium">
                        <span className={flow.type === 'income' ? 'text-green-600' : flow.type === 'fee' ? 'text-orange-600' : 'text-red-600'}>
                          {flow.type === 'income' ? '+' : '-'}{flow.amount}
                        </span>
                      </td>
                      <td className="text-sm text-gray-600 dark:text-gray-400">{formatMoneyCell(flow.balance_before)}</td>
                      <td className="text-sm text-gray-600 dark:text-gray-400">{formatMoneyCell(flow.balance_after)}</td>
                      <td className="text-sm text-gray-500">{flow.order_no || flow.order_id || '-'}</td>
                      <td className="text-sm text-gray-500">{flow.dock_record_id || '-'}</td>
                      <td className="max-w-[200px]" title={flow.description || ''}>
                        <span className="text-sm text-gray-500 truncate block">{flow.description || '-'}</span>
                      </td>
                      <td className="text-sm text-gray-500 whitespace-nowrap">
                        {formatTimeCell(flow.created_at)}
                      </td>
                    </tr>
                    )
                  })
                )}
              </tbody>
            </table>
          </div>
        </div>

        {/* 分页 */}
        <PaginationBar
          page={page}
          totalPages={totalPages}
          total={total}
          loading={loading}
          pageSize={pageSize}
          onPageChange={handlePageChange}
          onPageSizeChange={handlePageSizeChange}
          variant="text"
          bordered
        />
      </div>
    </div>
  )
}
