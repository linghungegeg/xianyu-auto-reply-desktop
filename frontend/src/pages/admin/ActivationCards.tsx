import { useEffect, useState } from 'react'
import { Navigate } from 'react-router-dom'
import { Copy, CreditCard, RefreshCw } from 'lucide-react'
import { ACTIVATION_CARD_PERIOD_OPTIONS, adminGenerateActivationCards, getAdminActivationCards, type ActivationPeriodType, type AdminActivationCard, type AdminActivationCardStatus, type AdminGeneratedCard } from '@/api/activation'
import { copyToClipboard } from '@/utils/clipboard'
import { getApiErrorMessage } from '@/utils/apiError'
import { useAuthStore } from '@/store/authStore'
import { useUIStore } from '@/store/uiStore'
import { ButtonLoading, PageLoading } from '@/components/common/Loading'
import { PaginationBar } from '@/components/common/PaginationBar'

export function ActivationCards() {
  const { addToast } = useUIStore()
  const { isAuthenticated, token, _hasHydrated, user } = useAuthStore()
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [activationPeriod, setActivationPeriod] = useState<ActivationPeriodType>('month')
  const [activationQuantity, setActivationQuantity] = useState('1')
  const [activationRemark, setActivationRemark] = useState('')
  const [generatedActivationCards, setGeneratedActivationCards] = useState<AdminGeneratedCard[]>([])
  const [activationCards, setActivationCards] = useState<AdminActivationCard[]>([])
  const [activationCardsTotal, setActivationCardsTotal] = useState(0)
  const [activationCardsPage, setActivationCardsPage] = useState(1)
  const [activationCardsStatus, setActivationCardsStatus] = useState<AdminActivationCardStatus | ''>('')
  const [activationCardsLoading, setActivationCardsLoading] = useState(false)
  const activationCardsPageSize = 10

  const formatDateTime = (value?: string | null): string => {
    if (!value) return '-'
    return value.replace('T', ' ').slice(0, 19)
  }

  const cardStatusLabel: Record<AdminActivationCardStatus, string> = {
    generated: '未兑换',
    redeemed: '已兑换',
    expired: '已到期',
  }

  const cardPeriodLabel = ACTIVATION_CARD_PERIOD_OPTIONS.reduce<Record<ActivationPeriodType, string>>((labels, item) => {
    labels[item.period_type] = item.label
    return labels
  }, {} as Record<ActivationPeriodType, string>)

  const loadActivationCards = async (
    page = activationCardsPage,
    status = activationCardsStatus,
  ) => {
    if (!_hasHydrated || !isAuthenticated || !token || !user?.is_admin) return
    try {
      setActivationCardsLoading(true)
      const result = await getAdminActivationCards({ page, pageSize: activationCardsPageSize, status })
      if (!result.success || !result.data) {
        addToast({ type: 'error', message: result.message || '加载卡密状态失败' })
        return
      }
      setActivationCards(result.data.items)
      setActivationCardsTotal(result.data.total)
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '加载卡密状态失败') })
    } finally {
      setActivationCardsLoading(false)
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
        await loadActivationCards(1, activationCardsStatus)
      } finally {
        setLoading(false)
      }
    })()
  }, [_hasHydrated, isAuthenticated, token, user?.is_admin])

  useEffect(() => {
    if (!_hasHydrated || !isAuthenticated || !token || !user?.is_admin) return
    void loadActivationCards(activationCardsPage, activationCardsStatus)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [_hasHydrated, isAuthenticated, token, user?.is_admin, activationCardsPage, activationCardsStatus])

  const handleGenerateActivationCards = async () => {
    const quantity = Number(activationQuantity)
    if (!Number.isInteger(quantity) || quantity < 1 || quantity > 100) {
      addToast({ type: 'error', message: '单次生成数量必须在1到100之间' })
      return
    }
    try {
      setSaving(true)
      const result = await adminGenerateActivationCards(activationPeriod, quantity, activationRemark.trim())
      if (!result.success || !result.data?.cards) {
        addToast({ type: 'error', message: result.message || '生成卡密失败' })
        return
      }
      setGeneratedActivationCards(result.data.cards)
      setActivationCardsPage(1)
      await loadActivationCards(1, activationCardsStatus)
      addToast({ type: 'success', message: result.message || '卡密生成成功' })
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '生成卡密失败') })
    } finally {
      setSaving(false)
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
      <div>
        <h1 className="page-title">卡密激活</h1>
        <p className="page-description">生成和查看激活卡密</p>
      </div>

      <div className="vben-card">
        <div className="vben-card-header">
          <h2 className="vben-card-title">
            <CreditCard className="w-4 h-4" />
            激活卡密
          </h2>
        </div>
        <div className="vben-card-body space-y-4">
          <div className="grid grid-cols-1 sm:grid-cols-[180px_1fr_120px_auto] gap-3">
            <div className="input-group">
              <label className="input-label">卡密类型</label>
              <select className="input-ios" value={activationPeriod} onChange={(e) => setActivationPeriod(e.target.value as ActivationPeriodType)}>
                {ACTIVATION_CARD_PERIOD_OPTIONS.map((item) => (
                  <option key={item.period_type} value={item.period_type}>{item.label}</option>
                ))}
              </select>
            </div>
            <div className="input-group">
              <label className="input-label">备注</label>
              <input
                className="input-ios"
                value={activationRemark}
                maxLength={500}
                onChange={(e) => setActivationRemark(e.target.value)}
                placeholder="可选，显示在卡密列表"
              />
            </div>
            <div className="input-group">
              <label className="input-label">数量</label>
              <input
                className="input-ios"
                value={activationQuantity}
                onChange={(e) => {
                  const val = e.target.value
                  if (val === '' || /^\d{0,3}$/.test(val)) setActivationQuantity(val)
                }}
                placeholder="1-100"
              />
            </div>
            <div className="flex items-end">
              <button className="btn-ios-primary w-full" onClick={() => void handleGenerateActivationCards()} disabled={saving}>
                {saving ? <ButtonLoading /> : <CreditCard className="w-4 h-4" />}
                生成卡密
              </button>
            </div>
          </div>

          {generatedActivationCards.length > 0 && (
            <div className="rounded-lg border border-slate-200 dark:border-slate-700 overflow-hidden">
              <table className="table-ios">
                <thead>
                  <tr>
                    <th>ID</th>
                    <th>卡密</th>
                    <th>时长</th>
                    <th>操作</th>
                  </tr>
                </thead>
                <tbody>
                  {generatedActivationCards.map((card) => (
                    <tr key={card.id}>
                      <td>#{card.id}</td>
                      <td className="font-mono">{card.card_code}</td>
                      <td>{card.duration_text || `${card.days}天`}</td>
                      <td>
                        <button
                          className="btn-ios-secondary btn-sm"
                          onClick={() => void copyToClipboard(card.card_code).then((ok) => addToast({ type: ok ? 'success' : 'error', message: ok ? '卡密已复制' : '复制失败，请手动复制' }))}
                        >
                          <Copy className="w-3 h-3" />
                          复制
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 pt-2">
            <div>
              <h3 className="text-sm font-semibold text-slate-700 dark:text-slate-200">卡密状态</h3>
              <p className="text-xs text-slate-400 mt-1">历史卡密仅显示脱敏卡密和脱敏机器码。</p>
            </div>
            <div className="flex items-center gap-2">
              <select
                value={activationCardsStatus}
                onChange={(e) => {
                  setActivationCardsStatus(e.target.value as AdminActivationCardStatus | '')
                  setActivationCardsPage(1)
                }}
                className="input-ios w-32"
              >
                <option value="">全部状态</option>
                <option value="generated">未兑换</option>
                <option value="redeemed">已兑换</option>
                <option value="expired">已到期</option>
              </select>
              <button className="btn-ios-secondary" onClick={() => void loadActivationCards(activationCardsPage, activationCardsStatus)} disabled={activationCardsLoading}>
                {activationCardsLoading ? <ButtonLoading /> : <RefreshCw className="w-4 h-4" />}
                刷新
              </button>
            </div>
          </div>

          <div className="rounded-lg border border-slate-200 dark:border-slate-700 overflow-x-auto">
            <table className="table-ios">
              <thead>
                <tr>
                  <th>ID</th>
                  <th>卡密</th>
                  <th>类型</th>
                  <th>状态</th>
                  <th>用户</th>
                  <th>机器码</th>
                  <th>到期时间</th>
                  <th>备注</th>
                  <th>换绑</th>
                </tr>
              </thead>
              <tbody>
                {activationCards.length === 0 ? (
                  <tr>
                    <td colSpan={9} className="text-center py-6 text-slate-500 dark:text-slate-400">
                      {activationCardsLoading ? '加载中...' : '暂无卡密记录'}
                    </td>
                  </tr>
                ) : (
                  activationCards.map((card) => (
                    <tr key={card.id}>
                      <td>#{card.id}</td>
                      <td className="font-mono">{card.card_code_masked}</td>
                      <td>{cardPeriodLabel[card.period_type] || card.period_type}</td>
                      <td>{cardStatusLabel[card.status] || card.status}</td>
                      <td>{card.username || (card.user_id ? `用户#${card.user_id}` : '-')}</td>
                      <td className="font-mono">{card.machine_id || '-'}</td>
                      <td>{formatDateTime(card.expire_at)}</td>
                      <td className="max-w-[220px] truncate" title={card.remark || ''}>{card.remark || '-'}</td>
                      <td>{card.rebind_count}</td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>

          {activationCardsTotal > activationCardsPageSize && (
            <PaginationBar
              page={activationCardsPage}
              totalPages={Math.ceil(activationCardsTotal / activationCardsPageSize)}
              total={activationCardsTotal}
              loading={activationCardsLoading}
              onPageChange={setActivationCardsPage}
              variant="text"
            />
          )}
        </div>
      </div>
    </div>
  )
}
