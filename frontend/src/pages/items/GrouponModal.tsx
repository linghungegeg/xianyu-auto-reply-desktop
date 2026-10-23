/**
 * 2人小刀弹窗（拼购营销）——与闲鱼工作台页面同款操作
 *
 * 选择账号 → 「未开启宝贝/已开启宝贝」两个大 tab →
 * 未开启卡片点「开启」弹窗填小刀价；已开启卡片可「关闭」或「修改」小刀价。
 * 协议：mtop.idle.groupon.item.activity.search / open / close（按账号 Cookie 隔离）。
 */
import { useState, useEffect } from 'react'
import { X, Loader2, RefreshCw, Ticket } from 'lucide-react'
import { useUIStore } from '@/store/uiStore'
import { grouponSearch, grouponOpen, grouponClose, type GrouponItem } from '@/api/items'
import { formatAccountLabel } from '@/utils/accountDisplay'
import { ModalShell, MODAL_Z } from '@/components/common/ModalShell'
import type { Account } from '@/types'

interface Props {
  accounts: Account[]
  onClose: () => void
}

/** 开启/修改小刀价的确认弹窗（闲鱼同款：先出价格再确认） */
function GrouponPriceModal({ item, onConfirm, onCancel, acting }: {
  item: GrouponItem
  onConfirm: (price: number) => void
  onCancel: () => void
  acting: boolean
}) {
  const { addToast } = useUIStore()
  // 修改场景预填当前小刀价
  const [draft, setDraft] = useState(item.groupon_price != null ? String(item.groupon_price) : '')
  const original = Number(item.price || 0)
  const isModify = item.groupon_price != null

  const handleSubmit = () => {
    const price = parseFloat(draft)
    if (!Number.isFinite(price) || price <= 0) {
      addToast({ type: 'warning', message: '请填写有效的小刀价' })
      return
    }
    if (original > 0 && price >= original) {
      addToast({ type: 'warning', message: '小刀价必须低于原价' })
      return
    }
    // 不设「5 折下限」：实测闲鱼接受低于原价 5 折的小刀价
    // （原价 6.60 填 2.64 返回 success 且回读生效），此前那条拦截是多余的。
    onConfirm(price)
  }

  return (
    <ModalShell variant="css" zIndex={MODAL_Z.nested}>
      <div className="modal-content max-w-sm">
        <div className="modal-header">
          <h2 className="modal-title flex items-center gap-2">
            <Ticket className="w-4 h-4 text-orange-500" />
            {isModify ? '修改小刀价' : '开启2人小刀'}
          </h2>
          <button className="modal-close" onClick={onCancel}><X className="w-5 h-5" /></button>
        </div>
        <div className="modal-body space-y-3">
          <div className="flex items-center gap-3 rounded-lg bg-slate-50 dark:bg-slate-800/50 p-3">
            {item.img_url && <img src={item.img_url} alt="" className="w-12 h-12 rounded-md object-cover shrink-0" />}
            <div className="min-w-0">
              <p className="text-sm font-medium text-slate-800 dark:text-slate-100 truncate">{item.title || item.item_id}</p>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                原价 ¥{item.price ?? '-'} · 库存 {item.stock ?? '-'}
                {isModify && <span className="text-orange-500 ml-2">当前小刀价 ¥{item.groupon_price}</span>}
              </p>
            </div>
          </div>
          <div className="input-group">
            <label className="input-label">小刀价（元）</label>
            <input
              type="number"
              min="0"
              step="0.01"
              autoFocus
              className="input-ios"
              placeholder={original > 0 ? `必须低于 ¥${original}` : '输入小刀价'}
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && handleSubmit()}
            />
            <p className="text-xs text-slate-400 dark:text-slate-500 mt-1">
              需低于原价 ¥{original > 0 ? original.toFixed(2) : '-'}
            </p>
          </div>
        </div>
        <div className="modal-footer">
          <button type="button" className="btn-ios-secondary" onClick={onCancel}>取消</button>
          <button type="button" className="btn-ios-primary" disabled={acting} onClick={handleSubmit}>
            {acting ? <Loader2 className="w-4 h-4 animate-spin" /> : (isModify ? '确定修改' : '确定开启')}
          </button>
        </div>
      </div>
    </ModalShell>
  )
}

export function GrouponModal({ accounts, onClose }: Props) {
  const { addToast } = useUIStore()
  const [accountId, setAccountId] = useState(accounts[0]?.id ?? '')
  const [tab, setTab] = useState<'enabled' | 'disabled'>('disabled')
  const [items, setItems] = useState<GrouponItem[]>([])
  const [hasNext, setHasNext] = useState(false)
  const [page, setPage] = useState(1)
  const [loading, setLoading] = useState(false)
  const [actingItem, setActingItem] = useState<string | null>(null)
  const [priceTarget, setPriceTarget] = useState<GrouponItem | null>(null)

  const load = async (p: number = 1, currentTab: 'enabled' | 'disabled' = tab) => {
    if (!accountId) return
    setLoading(true)
    try {
      const result = await grouponSearch(accountId, currentTab === 'enabled', p, 20)
      if (!result.success) {
        addToast({ type: 'error', message: result.message || '查询失败' })
        setItems([])
        return
      }
      setItems(result.data?.items ?? [])
      setHasNext(Boolean(result.data?.has_next_page))
      setPage(p)
    } catch {
      addToast({ type: 'error', message: '查询失败，请确认账号在线' })
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    if (accountId) void load(1, tab)
  }, [accountId, tab])

  const doOpen = async (item: GrouponItem, price: number) => {
    setActingItem(item.item_id)
    try {
      const result = await grouponOpen(accountId, item.item_id, price)
      if (result.success) {
        addToast({ type: 'success', message: '小刀已开启' })
        setPriceTarget(null)
        void load(1, tab)
      } else {
        addToast({ type: 'error', message: result.message || '开启失败' })
      }
    } catch {
      addToast({ type: 'error', message: '开启失败，请确认账号在线' })
    } finally {
      setActingItem(null)
    }
  }

  const handleClose = async (item: GrouponItem) => {
    setActingItem(item.item_id)
    try {
      const result = await grouponClose(accountId, item.item_id)
      if (result.success) {
        addToast({ type: 'success', message: '小刀已关闭' })
        void load(1, tab)
      } else {
        addToast({ type: 'error', message: result.message || '关闭失败' })
      }
    } catch {
      addToast({ type: 'error', message: '关闭失败，请确认账号在线' })
    } finally {
      setActingItem(null)
    }
  }

  return (
    <ModalShell variant="css">
      <div className="modal-content max-w-3xl">
        <div className="modal-header">
          <h2 className="modal-title flex items-center gap-2">
            <Ticket className="w-5 h-5 text-orange-500" />
            2人小刀
          </h2>
          <button className="modal-close" onClick={onClose}><X className="w-5 h-5" /></button>
        </div>
        <div className="modal-body">
          <div className="space-y-4">
            {/* 账号 + 刷新 */}
            <div className="flex flex-wrap items-center gap-3">
              <div className="input-group flex-1 min-w-[200px]">
                <label className="input-label">选择账号</label>
                <select
                  className="input-ios"
                  value={accountId}
                  onChange={(e) => {
                    setAccountId(e.target.value)
                    setPriceTarget(null)
                    setItems([])
                  }}
                >
                  {accounts.map((a) => (
                    <option key={a.id} value={a.id}>{formatAccountLabel(a)}</option>
                  ))}
                </select>
              </div>
              <div className="pt-5">
                <button type="button" className="btn-ios-secondary btn-sm" disabled={loading} onClick={() => void load(1, tab)}>
                  {loading ? <Loader2 className="w-4 h-4 animate-spin" /> : <RefreshCw className="w-4 h-4" />}
                  刷新
                </button>
              </div>
            </div>

            {/* 大 tab（与闲鱼工作台一致） */}
            <div className="flex border-b border-slate-200 dark:border-slate-700">
              {([['disabled', '未开启宝贝'], ['enabled', '已开启宝贝']] as const).map(([key, label]) => (
                <button
                  key={key}
                  type="button"
                  onClick={() => setTab(key)}
                  className={`flex-1 py-2.5 text-sm font-medium border-b-2 -mb-px transition-colors ${
                    tab === key
                      ? 'border-orange-500 text-orange-500'
                      : 'border-transparent text-slate-500 dark:text-slate-400 hover:text-slate-700 dark:hover:text-slate-200'
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>

            <p className="text-xs text-slate-400 dark:text-slate-500">
              小刀价需低于原价；成交时按小刀价结算（2 人成团）。
            </p>

            {loading && (
              <div className="flex justify-center py-8"><Loader2 className="w-6 h-6 animate-spin text-orange-500" /></div>
            )}
            {!loading && items.length === 0 && (
              <div className="text-center py-10">
                <p className="text-sm font-medium text-slate-400 dark:text-slate-500">当前没有宝贝</p>
                <p className="text-xs text-slate-400 dark:text-slate-500 mt-1">需从已发布的宝贝中选择开启</p>
              </div>
            )}
            <div className="space-y-2">
              {items.map((item) => (
                <div key={item.item_id} className="flex items-center gap-3 border border-slate-200 dark:border-slate-700 rounded-lg p-3">
                  {item.img_url ? (
                    <img src={item.img_url} alt="" className="w-14 h-14 rounded-md object-cover shrink-0" />
                  ) : (
                    <div className="w-14 h-14 rounded-md bg-slate-100 dark:bg-slate-700 shrink-0 flex items-center justify-center text-slate-400">
                      <Ticket className="w-5 h-5" />
                    </div>
                  )}
                  <div className="flex-1 min-w-0">
                    <p className="text-sm font-medium text-slate-800 dark:text-slate-100 truncate" title={item.title}>
                      {item.title || item.item_id}
                    </p>
                    <p className="text-xs text-slate-400 mt-0.5">
                      原价 ¥{item.price ?? '-'} · 库存 {item.stock ?? '-'}
                      {item.groupon_price != null && (
                        <span className="text-orange-500 ml-2">小刀价 ¥{item.groupon_price}</span>
                      )}
                    </p>
                    {item.error_description && (
                      <p className="text-xs text-rose-500 mt-0.5">{item.error_description}</p>
                    )}
                  </div>
                  {tab === 'disabled' ? (
                    <button
                      type="button"
                      className="btn-ios-primary btn-sm shrink-0"
                      disabled={actingItem === item.item_id}
                      onClick={() => setPriceTarget(item)}
                    >
                      {actingItem === item.item_id ? <Loader2 className="w-4 h-4 animate-spin" /> : '开启'}
                    </button>
                  ) : (
                    <div className="flex items-center gap-2 shrink-0">
                      <button
                        type="button"
                        className="btn-ios-secondary btn-sm"
                        disabled={actingItem === item.item_id}
                        onClick={() => setPriceTarget(item)}
                      >
                        {actingItem === item.item_id ? <Loader2 className="w-4 h-4 animate-spin" /> : '修改'}
                      </button>
                      <button
                        type="button"
                        className="btn-ios-secondary btn-sm text-rose-500 hover:text-rose-600"
                        disabled={actingItem === item.item_id}
                        onClick={() => void handleClose(item)}
                      >
                        {actingItem === item.item_id ? <Loader2 className="w-4 h-4 animate-spin" /> : '关闭'}
                      </button>
                    </div>
                  )}
                </div>
              ))}
            </div>
            {hasNext && (
              <div className="flex justify-center">
                <button type="button" className="btn-ios-secondary btn-sm" onClick={() => void load(page + 1, tab)}>
                  加载更多
                </button>
              </div>
            )}
          </div>
        </div>
        <div className="modal-footer">
          <button className="btn-ios-secondary" onClick={onClose}>关闭</button>
        </div>
      </div>

      {/* 开启/修改小刀价确认弹窗 */}
      {priceTarget && (
        <GrouponPriceModal
          item={priceTarget}
          acting={actingItem === priceTarget.item_id}
          onCancel={() => setPriceTarget(null)}
          onConfirm={(price) => void doOpen(priceTarget, price)}
        />
      )}
    </ModalShell>
  )
}
