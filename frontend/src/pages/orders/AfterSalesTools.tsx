/**
 * 售后工具页
 *
 * 承载「不属于单个订单」的售后与辅助能力：
 * - 退货地址库（同意退货退款时要用它的 addressId）
 * - 线下发货 / Excel 批量发货
 * - 发布辅助数据（类目 / 品牌 / 型号级联，发布时选类目用）
 *
 * 这些接口此前只有后端能力、界面无入口（复检时发现 30 个 API 未被调用）。
 */
import { useCallback, useEffect, useState } from 'react'
import { Loader2, Plus, RefreshCw, Trash2, Star } from 'lucide-react'
import {
  addReturnAddress,
  consignExcel,
  consignOffline,
  deleteReturnAddress,
  getDeliveryPlace,
  getPublishBrands,
  getPublishCategories,
  getPublishModels,
  guessCourier,
  listReturnAddresses,
  setDefaultReturnAddress,
  type ReturnAddress,
} from '@/api/orders'
import { getAccountDetails } from '@/api/accounts'
import { formatAccountLabel } from '@/utils/accountDisplay'
import { useUIStore } from '@/store/uiStore'
import { getApiErrorMessage } from '@/utils/request'
import { Select } from '@/components/common/Select'
import type { AccountDetail } from '@/types'

type TabKey = 'returnAddress' | 'shipping' | 'publish'

const TABS: { key: TabKey; label: string }[] = [
  { key: 'returnAddress', label: '退货地址库' },
  { key: 'shipping', label: '发货' },
  { key: 'publish', label: '发布辅助数据' },
]

/** 把地址对象拼成一行文本 */
function formatAddress(address: ReturnAddress): string {
  const parts = [
    address.contactName,
    address.mobilePhone,
    address.provinceName,
    address.cityName,
    address.districtName,
    address.detailAddress,
  ]
  return parts.filter(Boolean).join(' ') || '（信息不完整）'
}

export function AfterSalesTools() {
  const { addToast } = useUIStore()
  const [accounts, setAccounts] = useState<AccountDetail[]>([])
  const [cookieId, setCookieId] = useState('')
  const [tab, setTab] = useState<TabKey>('returnAddress')
  const [busy, setBusy] = useState(false)

  // 退货地址库
  const [addresses, setAddresses] = useState<ReturnAddress[]>([])
  const [showAddForm, setShowAddForm] = useState(false)
  const [newAddress, setNewAddress] = useState<ReturnAddress>({
    contactName: '',
    mobilePhone: '',
    provinceName: '',
    cityName: '',
    districtName: '',
    detailAddress: '',
  })

  // 发货
  const [mailNo, setMailNo] = useState('')
  const [courier, setCourier] = useState<{ cp_code: string; cp_name: string } | null>(null)
  const [orderNos, setOrderNos] = useState('')
  const [excelFileKey, setExcelFileKey] = useState('')

  // 发布辅助
  const [categories, setCategories] = useState<Record<string, unknown>[]>([])
  const [brands, setBrands] = useState<Record<string, unknown>[]>([])
  const [models, setModels] = useState<Record<string, unknown>[]>([])

  useEffect(() => {
    void (async () => {
      try {
        const list = await getAccountDetails()
        setAccounts(list)
        if (list.length && !cookieId) setCookieId(list[0].id)
      } catch {
        // 账号加载失败时保持空，用户可稍后重试
      }
    })()
  }, [cookieId])

  const accountOptions = accounts.map((account) => ({
    value: account.id,
    label: formatAccountLabel(account),
    key: account.pk?.toString() || account.id,
  }))

  const run = async (label: string, action: () => Promise<{ success: boolean; message?: string }>) => {
    if (!cookieId) {
      addToast({ type: 'warning', message: '请先选择账号' })
      return false
    }
    setBusy(true)
    try {
      const result = await action()
      if (result.success) {
        addToast({ type: 'success', message: result.message || `${label}成功` })
        return true
      }
      addToast({ type: 'error', message: result.message || `${label}失败` })
      return false
    } catch (err) {
      addToast({ type: 'error', message: getApiErrorMessage(err, `${label}失败`) })
      return false
    } finally {
      setBusy(false)
    }
  }

  // ==================== 退货地址库 ====================

  const loadAddresses = useCallback(async () => {
    if (!cookieId) return
    setBusy(true)
    try {
      const result = await listReturnAddresses(cookieId)
      if (result.success && result.data) {
        setAddresses(result.data.addresses || [])
      } else {
        addToast({ type: 'error', message: result.message || '获取退货地址失败' })
      }
    } catch (err) {
      addToast({ type: 'error', message: getApiErrorMessage(err, '获取退货地址失败') })
    } finally {
      setBusy(false)
    }
  }, [cookieId, addToast])

  useEffect(() => {
    if (tab === 'returnAddress' && cookieId) void loadAddresses()
  }, [tab, cookieId, loadAddresses])

  const handleAddAddress = async () => {
    if (!newAddress.contactName || !newAddress.mobilePhone || !newAddress.detailAddress) {
      addToast({ type: 'warning', message: '请填写联系人、手机号与详细地址' })
      return
    }
    const done = await run('新增退货地址', () => addReturnAddress(cookieId, newAddress))
    if (done) {
      setShowAddForm(false)
      setNewAddress({
        contactName: '',
        mobilePhone: '',
        provinceName: '',
        cityName: '',
        districtName: '',
        detailAddress: '',
      })
      await loadAddresses()
    }
  }

  const handleDeleteAddress = async (contactId: string) => {
    if (!window.confirm('确认删除该退货地址？')) return
    const done = await run('删除退货地址', () => deleteReturnAddress(cookieId, contactId))
    if (done) await loadAddresses()
  }

  const handleSetDefault = async (contactId: string) => {
    const done = await run('设置默认地址', () => setDefaultReturnAddress(cookieId, contactId))
    if (done) await loadAddresses()
  }

  // ==================== 发货 ====================

  const handleDetectCourier = async () => {
    const trimmed = mailNo.trim()
    if (!trimmed || !cookieId) return
    try {
      const result = await guessCourier(cookieId, trimmed)
      if (result.success && result.data) setCourier(result.data)
    } catch {
      // 识别失败不阻断
    }
  }

  const handleConsignOffline = async () => {
    const trimmed = mailNo.trim()
    if (!trimmed) {
      addToast({ type: 'warning', message: '请填写快递单号' })
      return
    }
    const infos = orderNos
      .split('\n')
      .flatMap((line) => line.split(','))
      .map((item) => item.trim())
      .filter(Boolean)
    if (!infos.length) {
      addToast({ type: 'warning', message: '请填写订单号' })
      return
    }
    if (!window.confirm(`确认对 ${infos.length} 个订单线下发货，单号 ${trimmed}？`)) return
    const done = await run('线下发货', () =>
      consignOffline(cookieId, infos, trimmed, courier?.cp_code || ''),
    )
    if (done) {
      setMailNo('')
      setOrderNos('')
      setCourier(null)
    }
  }

  const handleConsignExcel = async () => {
    if (!excelFileKey.trim()) {
      addToast({ type: 'warning', message: '请填写 Excel 文件 key' })
      return
    }
    if (!window.confirm('确认提交 Excel 批量发货？闲鱼会异步处理。')) return
    await run('Excel 批量发货', () => consignExcel(cookieId, excelFileKey.trim()))
  }

  // ==================== 发布辅助 ====================

  const handleLoadCategories = async () => {
    const done = await run('获取类目', () => getPublishCategories(cookieId))
    if (!done) return
    try {
      const result = await getPublishCategories(cookieId)
      setCategories(result.data?.categories || [])
    } catch {
      // 已在 run 中提示
    }
  }

  const handleLoadBrands = async (channelCategoryId: string) => {
    if (!channelCategoryId) return
    setBusy(true)
    try {
      const result = await getPublishBrands(cookieId, channelCategoryId)
      if (result.success && result.data) {
        setBrands(result.data.brands || [])
      } else {
        addToast({ type: 'error', message: result.message || '获取品牌失败' })
      }
    } catch (err) {
      addToast({ type: 'error', message: getApiErrorMessage(err, '获取品牌失败') })
    } finally {
      setBusy(false)
    }
  }

  const handleLoadModels = async (params: Record<string, unknown>) => {
    setBusy(true)
    try {
      const result = await getPublishModels(cookieId, params)
      if (result.success && result.data) {
        setModels(result.data.models || [])
      } else {
        addToast({ type: 'error', message: result.message || '获取型号失败' })
      }
    } catch (err) {
      addToast({ type: 'error', message: getApiErrorMessage(err, '获取型号失败') })
    } finally {
      setBusy(false)
    }
  }

  const inputClass =
    'w-full px-3 py-2 text-sm border border-slate-300 dark:border-slate-600 rounded-md bg-white dark:bg-slate-700 text-slate-700 dark:text-slate-200 focus:outline-none focus:ring-1 focus:ring-blue-500'
  const primaryBtn =
    'inline-flex items-center gap-1 px-4 py-2 text-sm rounded-md bg-blue-600 text-white hover:bg-blue-700 disabled:opacity-50'

  return (
    <div className="space-y-4">
      {/* 账号选择 */}
      <div className="vben-card">
        <div className="vben-card-body flex items-center gap-3">
          <span className="text-sm text-slate-600 dark:text-slate-300 shrink-0">操作账号</span>
          <div className="w-64">
            <Select
              value={cookieId}
              onChange={setCookieId}
              options={accountOptions}
              placeholder="请选择账号"
            />
          </div>
          {busy && <Loader2 className="w-4 h-4 animate-spin text-slate-400" />}
        </div>
      </div>

      <div className="vben-card">
        {/* 切换 */}
        <div className="flex border-b border-slate-200 dark:border-slate-700">
          {TABS.map((item) => (
            <button
              key={item.key}
              onClick={() => setTab(item.key)}
              className={`px-5 py-2.5 text-sm ${
                tab === item.key
                  ? 'border-b-2 border-blue-500 text-blue-600 dark:text-blue-400'
                  : 'text-slate-500 dark:text-slate-400'
              }`}
            >
              {item.label}
            </button>
          ))}
        </div>

        <div className="vben-card-body space-y-4">
          {/* ==================== 退货地址库 ==================== */}
          {tab === 'returnAddress' && (
            <>
              <div className="flex items-center gap-2">
                <button
                  onClick={loadAddresses}
                  disabled={busy}
                  className="inline-flex items-center gap-1 px-3 py-1.5 text-sm rounded-md border border-slate-300 dark:border-slate-600 text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-700 disabled:opacity-50"
                >
                  <RefreshCw className="w-3.5 h-3.5" />
                  刷新
                </button>
                <button
                  onClick={() => setShowAddForm((prev) => !prev)}
                  className="inline-flex items-center gap-1 px-3 py-1.5 text-sm rounded-md border border-slate-300 dark:border-slate-600 text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-700"
                >
                  <Plus className="w-3.5 h-3.5" />
                  {showAddForm ? '收起' : '新增地址'}
                </button>
                <span className="text-xs text-slate-400">共 {addresses.length} 个地址</span>
              </div>

              {showAddForm && (
                <div className="rounded-md border border-slate-200 dark:border-slate-700 px-4 py-3 space-y-3">
                  <div className="grid grid-cols-2 gap-3">
                    {(
                      [
                        ['contactName', '联系人'],
                        ['mobilePhone', '手机号'],
                        ['provinceName', '省'],
                        ['cityName', '市'],
                        ['districtName', '区'],
                        ['detailAddress', '详细地址'],
                      ] as [keyof ReturnAddress, string][]
                    ).map(([field, label]) => (
                      <input
                        key={String(field)}
                        type="text"
                        value={String(newAddress[field] ?? '')}
                        onChange={(e) =>
                          setNewAddress((prev) => ({ ...prev, [field]: e.target.value }))
                        }
                        placeholder={label}
                        className={inputClass}
                      />
                    ))}
                  </div>
                  <button onClick={handleAddAddress} disabled={busy} className={primaryBtn}>
                    保存地址
                  </button>
                </div>
              )}

              {addresses.length === 0 && !busy && (
                <p className="text-sm text-slate-400">
                  该账号暂无退货地址。同意「退货退款」时需要选退货地址，建议先添加一个。
                </p>
              )}

              {addresses.length > 0 && (
                <div className="space-y-2">
                  {addresses.map((address, index) => {
                    const contactId = String(address.contactId ?? index)
                    return (
                      <div
                        key={contactId}
                        className="flex items-start justify-between gap-3 rounded-md border border-slate-200 dark:border-slate-700 px-3 py-2"
                      >
                        <div className="text-sm text-slate-700 dark:text-slate-200 break-all">
                          {formatAddress(address)}
                        </div>
                        <div className="flex items-center gap-1 shrink-0">
                          <button
                            onClick={() => handleSetDefault(contactId)}
                            disabled={busy}
                            className="p-1.5 rounded hover:bg-amber-50 dark:hover:bg-amber-900/20 disabled:opacity-50"
                            title="设为默认"
                          >
                            <Star className="w-4 h-4 text-amber-500" />
                          </button>
                          <button
                            onClick={() => handleDeleteAddress(contactId)}
                            disabled={busy}
                            className="p-1.5 rounded hover:bg-red-50 dark:hover:bg-red-900/20 disabled:opacity-50"
                            title="删除"
                          >
                            <Trash2 className="w-4 h-4 text-red-500" />
                          </button>
                        </div>
                      </div>
                    )
                  })}
                </div>
              )}
            </>
          )}

          {/* ==================== 发货 ==================== */}
          {tab === 'shipping' && (
            <>
              <div className="rounded-md border border-slate-200 dark:border-slate-700 px-4 py-3 space-y-3">
                <div className="text-sm font-medium text-slate-700 dark:text-slate-300">
                  线下发货（填快递单号）
                </div>
                <input
                  type="text"
                  value={mailNo}
                  onChange={(e) => setMailNo(e.target.value)}
                  onBlur={handleDetectCourier}
                  placeholder="快递单号（失焦自动识别物流公司）"
                  className={inputClass}
                />
                {courier && (
                  <div className="text-xs text-emerald-600 dark:text-emerald-400">
                    已识别：{courier.cp_name || courier.cp_code}
                  </div>
                )}
                <textarea
                  value={orderNos}
                  onChange={(e) => setOrderNos(e.target.value)}
                  rows={3}
                  placeholder="订单号（每行一个或用逗号分隔）"
                  className={inputClass}
                />
                <button onClick={handleConsignOffline} disabled={busy} className={primaryBtn}>
                  {busy && <Loader2 className="w-3 h-3 animate-spin" />}
                  提交发货
                </button>
              </div>

              <div className="rounded-md border border-slate-200 dark:border-slate-700 px-4 py-3 space-y-3">
                <div className="text-sm font-medium text-slate-700 dark:text-slate-300">
                  Excel 批量发货
                </div>
                <input
                  type="text"
                  value={excelFileKey}
                  onChange={(e) => setExcelFileKey(e.target.value)}
                  placeholder="已上传到闲鱼的 Excel 文件 key"
                  className={inputClass}
                />
                <button onClick={handleConsignExcel} disabled={busy} className={primaryBtn}>
                  提交批量发货
                </button>
                <p className="text-xs text-slate-400">
                  闲鱼异步处理，提交后可在闲鱼「消息」中查看进度。
                </p>
              </div>

              <div className="rounded-md border border-slate-200 dark:border-slate-700 px-4 py-3 space-y-2">
                <div className="text-sm font-medium text-slate-700 dark:text-slate-300">
                  默认发货地
                </div>
                <button
                  onClick={async () => {
                    await run('获取发货地', () => getDeliveryPlace(cookieId))
                  }}
                  disabled={busy}
                  className="inline-flex items-center gap-1 px-3 py-1.5 text-sm rounded-md border border-slate-300 dark:border-slate-600 text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-700 disabled:opacity-50"
                >
                  查询发货地
                </button>
                <p className="text-xs text-slate-400">
                  部分账号无该接口权限，会返回闲鱼的原始提示。
                </p>
              </div>
            </>
          )}

          {/* ==================== 发布辅助数据 ==================== */}
          {tab === 'publish' && (
            <>
              <button onClick={handleLoadCategories} disabled={busy} className={primaryBtn}>
                {busy && <Loader2 className="w-3 h-3 animate-spin" />}
                加载类目树
              </button>

              {categories.length > 0 && (
                <div className="space-y-2">
                  <div className="text-xs text-slate-400">共 {categories.length} 个顶层类目</div>
                  {categories.slice(0, 30).map((category, index) => {
                    const children = (category.childrenCategoryDOs as Record<string, unknown>[]) || []
                    return (
                      <div
                        key={String(category.categoryId ?? index)}
                        className="rounded-md border border-slate-200 dark:border-slate-700 px-3 py-2"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-sm text-slate-700 dark:text-slate-200">
                            {String(category.categoryName || '')}
                          </span>
                          <button
                            onClick={() => {
                              const first = children[0]
                              const channelId = first
                                ? String(first.categoryId || '')
                                : String(category.categoryId || '')
                              void handleLoadBrands(channelId)
                            }}
                            disabled={busy}
                            className="text-xs text-blue-600 dark:text-blue-400 hover:underline disabled:opacity-50 shrink-0"
                          >
                            查品牌
                          </button>
                        </div>
                        {children.length > 0 && (
                          <div className="mt-1 text-xs text-slate-400">
                            {children
                              .slice(0, 6)
                              .map((child) => String(child.categoryName || ''))
                              .join('、')}
                            {children.length > 6 ? ` 等 ${children.length} 个` : ''}
                          </div>
                        )}
                      </div>
                    )
                  })}
                </div>
              )}

              {brands.length > 0 && (
                <div>
                  <div className="text-xs text-slate-400 mb-1">品牌（{brands.length} 个）</div>
                  <div className="flex flex-wrap gap-1">
                    {brands.slice(0, 40).map((brand, index) => (
                      <button
                        key={index}
                        onClick={() => void handleLoadModels(brand)}
                        disabled={busy}
                        className="px-2 py-1 text-xs rounded border border-slate-300 dark:border-slate-600 text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-700 disabled:opacity-50"
                      >
                        {String(brand.brandName || brand.name || `品牌${index + 1}`)}
                      </button>
                    ))}
                  </div>
                </div>
              )}

              {models.length > 0 && (
                <div>
                  <div className="text-xs text-slate-400 mb-1">型号（{models.length} 个）</div>
                  <div className="flex flex-wrap gap-1">
                    {models.slice(0, 40).map((model, index) => (
                      <span
                        key={index}
                        className="px-2 py-1 text-xs rounded bg-slate-100 dark:bg-slate-700 text-slate-600 dark:text-slate-300"
                      >
                        {String(model.modelName || model.name || `型号${index + 1}`)}
                      </span>
                    ))}
                  </div>
                </div>
              )}

              <p className="text-xs text-slate-400">
                类目/品牌/型号是发布商品时的级联选择数据，供发布流程参考。
              </p>
            </>
          )}
        </div>
      </div>
    </div>
  )
}
