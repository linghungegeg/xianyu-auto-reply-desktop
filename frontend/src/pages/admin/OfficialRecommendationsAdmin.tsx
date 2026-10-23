/**
 * 官方推荐管理（Admin）
 *
 * 功能：
 * 1. 推荐位管理：增删改（名称/排序/启用），客户端作为筛选标签
 * 2. 来源账号管理：填账号 → 该账号全部商品上报后自动进推荐（免审核）
 * 3. 推荐商品管理：查看列表、单个/批量审核、移除
 * 4. 联系方式：按用户配置（可全局默认，也可按推荐位覆盖）
 */
import { useCallback, useEffect, useMemo, useState } from 'react'
import { Eye, EyeOff, Loader2, Plus, RefreshCw, Star, Trash2, UserCog } from 'lucide-react'
import {
  adminCreateRecommendation,
  adminCreateRecommendationItem,
  adminCreateSource,
  adminDeleteContact,
  adminDeleteRecommendation,
  adminDeleteRecommendationItem,
  adminDeleteSource,
  adminListContacts,
  adminListRecommendationItems,
  adminListRecommendations,
  adminListSources,
  adminReviewRecommendationItems,
  adminUpdateRecommendation,
  adminUpsertContact,
  type OfficialRecommendationContact,
  type OfficialRecommendationItem,
  type OfficialRecommendationSource,
  type OfficialRecommendationTag,
} from '@/api/officialRecommendations'
import { PaginationBar } from '@/components/common/PaginationBar'
import { ConfirmModal } from '@/components/common/ConfirmModal'
import { useUIStore } from '@/store/uiStore'
import { getApiErrorMessage } from '@/utils/request'

const PAGE_SIZE = 20

type TabKey = 'positions' | 'sources' | 'items' | 'contacts'

const STATUS_LABEL: Record<string, string> = {
  pending: '待审核',
  approved: '已显示',
  rejected: '已隐藏',
}

export function OfficialRecommendationsAdmin() {
  const { addToast } = useUIStore()
  const [activeTab, setActiveTab] = useState<TabKey>('positions')

  // 推荐位
  const [positions, setPositions] = useState<OfficialRecommendationTag[]>([])
  const [newName, setNewName] = useState('')
  const [saving, setSaving] = useState(false)

  // 来源账号
  const [sources, setSources] = useState<OfficialRecommendationSource[]>([])
  const [sourceAccount, setSourceAccount] = useState('')
  const [sourcePosition, setSourcePosition] = useState<number | ''>('')

  // 商品
  const [items, setItems] = useState<OfficialRecommendationItem[]>([])
  const [itemsTotal, setItemsTotal] = useState(0)
  const [itemsPage, setItemsPage] = useState(1)
  // 默认看全部状态：来源账号的商品上报后直接是「已上架」，若默认只看「待审核」，
  // 管理员会以为列表是空的（实际商品都在，只是被状态筛选挡住了）。
  const [statusFilter, setStatusFilter] = useState<string>('')
  const [positionFilter, setPositionFilter] = useState<number | ''>('')
  const [selectedItemIds, setSelectedItemIds] = useState<number[]>([])
  const [newItemId, setNewItemId] = useState('')
  const [newItemPosition, setNewItemPosition] = useState<number | ''>('')
  const [loadingItems, setLoadingItems] = useState(false)

  // 联系方式
  const [contacts, setContacts] = useState<OfficialRecommendationContact[]>([])
  const [contactUserId, setContactUserId] = useState('')
  const [contactValue, setContactValue] = useState('')
  const [contactPosition, setContactPosition] = useState<number | ''>('')

  const [loading, setLoading] = useState(false)
  const [confirmTarget, setConfirmTarget] = useState<{ type: string; id: number; label: string } | null>(null)

  const positionOptions = useMemo(
    () => positions.map((p) => ({ value: p.id, label: p.name })),
    [positions],
  )

  const loadPositions = useCallback(async () => {
    try {
      const res = await adminListRecommendations()
      setPositions(res.data ?? [])
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '获取推荐位失败') })
    }
  }, [addToast])

  const loadSources = useCallback(async () => {
    try {
      const res = await adminListSources()
      setSources(res.data ?? [])
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '获取来源账号失败') })
    }
  }, [addToast])

  const loadItems = useCallback(
    async (page: number, status: string, positionId: number | '') => {
      setLoadingItems(true)
      try {
        const res = await adminListRecommendationItems({
          status: status || undefined,
          recommendation_id: positionId === '' ? undefined : positionId,
          page,
          page_size: PAGE_SIZE,
        })
        setItems(res.data?.items ?? [])
        setItemsTotal(res.data?.total ?? 0)
        setItemsPage(res.data?.page ?? page)
      } catch (error) {
        addToast({ type: 'error', message: getApiErrorMessage(error, '获取推荐商品失败') })
      } finally {
        setLoadingItems(false)
      }
    },
    [addToast],
  )

  const loadContacts = useCallback(async () => {
    try {
      const res = await adminListContacts()
      setContacts(res.data ?? [])
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '获取联系方式失败') })
    }
  }, [addToast])

  const reloadAll = useCallback(async () => {
    setLoading(true)
    await Promise.all([loadPositions(), loadSources(), loadContacts()])
    setLoading(false)
  }, [loadPositions, loadSources, loadContacts])

  useEffect(() => {
    void reloadAll()
  }, [reloadAll])

  useEffect(() => {
    void loadItems(1, statusFilter, positionFilter)
  }, [loadItems, statusFilter, positionFilter])

  const handleCreatePosition = async () => {
    const name = newName.trim()
    if (!name) {
      addToast({ type: 'warning', message: '请输入推荐位名称' })
      return
    }
    setSaving(true)
    try {
      const res = await adminCreateRecommendation({ name })
      if (res.success) {
        addToast({ type: 'success', message: '推荐位已创建' })
        setNewName('')
        await loadPositions()
      } else {
        addToast({ type: 'warning', message: res.message || '创建失败' })
      }
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '创建失败') })
    } finally {
      setSaving(false)
    }
  }

  const handleTogglePosition = async (row: OfficialRecommendationTag) => {
    try {
      const res = await adminUpdateRecommendation(row.id, { enabled: !row.enabled })
      if (res.success) await loadPositions()
      else addToast({ type: 'warning', message: res.message || '更新失败' })
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '更新失败') })
    }
  }

  const handleCreateSource = async () => {
    const accountId = sourceAccount.trim()
    if (!accountId) {
      addToast({ type: 'warning', message: '请输入闲鱼账号ID' })
      return
    }
    if (sourcePosition === '') {
      addToast({ type: 'warning', message: '请选择推荐位' })
      return
    }
    try {
      const res = await adminCreateSource({ recommendation_id: sourcePosition, account_id: accountId })
      if (res.success) {
        addToast({ type: 'success', message: res.message || '已添加' })
        setSourceAccount('')
        await loadSources()
      } else {
        addToast({ type: 'warning', message: res.message || '添加失败' })
      }
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '添加失败') })
    }
  }

  const handleCreateItem = async () => {
    const itemId = newItemId.trim()
    if (!itemId) {
      addToast({ type: 'warning', message: '请输入商品ID' })
      return
    }
    if (newItemPosition === '') {
      addToast({ type: 'warning', message: '请选择推荐位' })
      return
    }
    try {
      const res = await adminCreateRecommendationItem({
        recommendation_id: newItemPosition,
        item_id: itemId,
      })
      if (res.success) {
        addToast({ type: 'success', message: res.message || '已加入待审核' })
        setNewItemId('')
        await loadItems(1, statusFilter, positionFilter)
      } else {
        addToast({ type: 'warning', message: res.message || '添加失败' })
      }
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '添加失败') })
    }
  }

  const handleReview = async (itemIds: number[], action: 'show' | 'hide') => {
    if (itemIds.length === 0) {
      addToast({ type: 'warning', message: '请先勾选商品' })
      return
    }
    try {
      const res = await adminReviewRecommendationItems({ item_ids: itemIds, action })
      if (res.success) {
        addToast({ type: 'success', message: res.message || '操作完成' })
        setSelectedItemIds([])
        await loadItems(itemsPage, statusFilter, positionFilter)
      } else {
        addToast({ type: 'warning', message: res.message || '操作失败' })
      }
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '操作失败') })
    }
  }

  const handleSaveContact = async () => {
    const userId = Number(contactUserId)
    if (!userId || Number.isNaN(userId)) {
      addToast({ type: 'warning', message: '请输入用户ID' })
      return
    }
    try {
      const res = await adminUpsertContact({
        user_id: userId,
        recommendation_id: contactPosition === '' ? null : contactPosition,
        contact: contactValue,
      })
      if (res.success) {
        addToast({ type: 'success', message: '联系方式已保存' })
        setContactValue('')
        await loadContacts()
      } else {
        addToast({ type: 'warning', message: res.message || '保存失败' })
      }
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '保存失败') })
    }
  }

  const handleConfirm = async () => {
    if (!confirmTarget) return
    const { type, id } = confirmTarget
    try {
      if (type === 'position') await adminDeleteRecommendation(id)
      else if (type === 'source') await adminDeleteSource(id)
      else if (type === 'item') await adminDeleteRecommendationItem(id)
      else if (type === 'contact') await adminDeleteContact(id)
      addToast({ type: 'success', message: '已删除' })
      setConfirmTarget(null)
      await reloadAll()
      await loadItems(itemsPage, statusFilter, positionFilter)
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '删除失败') })
    }
  }

  const allSelected = items.length > 0 && selectedItemIds.length === items.length

  return (
    <div className="page-container">
      <div className="page-header">
        <div className="flex items-center gap-3">
          <Star className="w-6 h-6 text-amber-500" />
          <div>
            <h1 className="page-title">官方推荐</h1>
            <p className="page-description">管理推荐位、来源账号、推荐商品与联系方式</p>
          </div>
        </div>
        <button type="button" onClick={() => void reloadAll()} disabled={loading} className="btn-ios-secondary flex items-center gap-2">
          <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
          刷新
        </button>
      </div>

      <div className="flex gap-2 mb-4 border-b border-slate-200 dark:border-slate-700">
        {([
          ['positions', '推荐位'],
          ['sources', '来源账号'],
          ['items', '推荐商品'],
          ['contacts', '联系方式'],
        ] as [TabKey, string][]).map(([key, label]) => (
          <button
            key={key}
            type="button"
            onClick={() => setActiveTab(key)}
            className={`px-4 py-2 text-sm border-b-2 -mb-px transition-colors ${
              activeTab === key
                ? 'border-blue-500 text-blue-600 dark:text-blue-400'
                : 'border-transparent text-slate-500 hover:text-slate-700 dark:hover:text-slate-300'
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {/* ==================== 推荐位 ==================== */}
      {activeTab === 'positions' ? (
        <div className="space-y-4">
          <div className="flex gap-2">
            <input
              type="text"
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              placeholder="推荐位名称，如：官方精选"
              className="input-ios flex-1"
            />
            <button type="button" onClick={() => void handleCreatePosition()} disabled={saving} className="btn-ios-primary flex items-center gap-2">
              <Plus className="w-4 h-4" />
              新建推荐位
            </button>
          </div>

          <div className="table-container">
            <table className="table-ios">
              <thead>
                <tr>
                  <th>ID</th>
                  <th>名称</th>
                  <th>排序</th>
                  <th>状态</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {positions.map((p) => (
                  <tr key={p.id}>
                    <td>{p.id}</td>
                    <td className="font-medium">{p.name}</td>
                    <td>{p.sort_order}</td>
                    <td>
                      <span className={p.enabled ? 'text-green-600' : 'text-slate-400'}>
                        {p.enabled ? '启用' : '停用'}
                      </span>
                    </td>
                    <td>
                      <div className="flex items-center gap-3">
                        <button type="button" onClick={() => void handleTogglePosition(p)} className="text-blue-500 hover:text-blue-600 text-sm">
                          {p.enabled ? '停用' : '启用'}
                        </button>
                        <button
                          type="button"
                          onClick={() => setConfirmTarget({ type: 'position', id: p.id, label: p.name })}
                          className="text-red-500 hover:text-red-600"
                        >
                          <Trash2 className="w-4 h-4" />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
                {positions.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="text-center text-slate-400 py-8">
                      暂无推荐位，请先新建
                    </td>
                  </tr>
                ) : null}
              </tbody>
            </table>
          </div>
        </div>
      ) : null}

      {/* ==================== 来源账号 ==================== */}
      {activeTab === 'sources' ? (
        <div className="space-y-4">
          <p className="text-sm text-slate-500">
            添加来源账号后，该账号发布的<strong>全部商品</strong>上报时会自动进入推荐位（免审核）。
          </p>
          <div className="flex gap-2">
            <select
              value={sourcePosition}
              onChange={(e) => setSourcePosition(e.target.value === '' ? '' : Number(e.target.value))}
              className="input-ios w-48"
            >
              <option value="">选择推荐位</option>
              {positionOptions.map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </select>
            <input
              type="text"
              value={sourceAccount}
              onChange={(e) => setSourceAccount(e.target.value)}
              placeholder="闲鱼账号ID（如 2297263553）"
              className="input-ios flex-1"
            />
            <button type="button" onClick={() => void handleCreateSource()} className="btn-ios-primary flex items-center gap-2">
              <Plus className="w-4 h-4" />
              添加
            </button>
          </div>

          <div className="table-container">
            <table className="table-ios">
              <thead>
                <tr>
                  <th>ID</th>
                  <th>推荐位</th>
                  <th>闲鱼账号</th>
                  <th>状态</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {sources.map((s) => (
                  <tr key={s.id}>
                    <td>{s.id}</td>
                    <td>{positions.find((p) => p.id === s.recommendation_id)?.name ?? s.recommendation_id}</td>
                    <td className="font-mono">{s.account_id}</td>
                    <td>{s.enabled ? '启用' : '停用'}</td>
                    <td>
                      <button
                        type="button"
                        onClick={() => setConfirmTarget({ type: 'source', id: s.id, label: s.account_id })}
                        className="text-red-500 hover:text-red-600"
                      >
                        <Trash2 className="w-4 h-4" />
                      </button>
                    </td>
                  </tr>
                ))}
                {sources.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="text-center text-slate-400 py-8">
                      暂无来源账号
                    </td>
                  </tr>
                ) : null}
              </tbody>
            </table>
          </div>
        </div>
      ) : null}

      {/* ==================== 推荐商品 ==================== */}
      {activeTab === 'items' ? (
        <div className="space-y-4">
          <div className="flex flex-wrap gap-2">
            <select value={positionFilter} onChange={(e) => setPositionFilter(e.target.value === '' ? '' : Number(e.target.value))} className="input-ios w-44">
              <option value="">全部推荐位</option>
              {positionOptions.map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </select>
            <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)} className="input-ios w-36">
              <option value="">全部状态</option>
              <option value="approved">已显示</option>
              <option value="rejected">已隐藏</option>
              <option value="pending">待审核</option>
            </select>
            <input
              type="text"
              value={newItemId}
              onChange={(e) => setNewItemId(e.target.value)}
              placeholder="手动添加商品ID（进待审核）"
              className="input-ios flex-1 min-w-[200px]"
            />
            <select value={newItemPosition} onChange={(e) => setNewItemPosition(e.target.value === '' ? '' : Number(e.target.value))} className="input-ios w-40">
              <option value="">选择推荐位</option>
              {positionOptions.map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </select>
            <button type="button" onClick={() => void handleCreateItem()} className="btn-ios-secondary flex items-center gap-2">
              <Plus className="w-4 h-4" />
              添加
            </button>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => void handleReview(selectedItemIds, 'show')}
              disabled={selectedItemIds.length === 0}
              className="btn-ios-primary flex items-center gap-1 text-sm"
            >
              <Eye className="w-4 h-4" />
              批量显示（{selectedItemIds.length}）
            </button>
            <button
              type="button"
              onClick={() => void handleReview(selectedItemIds, 'hide')}
              disabled={selectedItemIds.length === 0}
              className="btn-ios-secondary flex items-center gap-1 text-sm"
            >
              <EyeOff className="w-4 h-4" />
              批量隐藏
            </button>
          </div>

          <div className="table-container">
            <table className="table-ios">
              <thead>
                <tr>
                  <th className="w-10">
                    <input
                      type="checkbox"
                      checked={allSelected}
                      onChange={(e) => setSelectedItemIds(e.target.checked ? items.map((i) => i.id) : [])}
                    />
                  </th>
                  <th>商品</th>
                  <th>价格</th>
                  <th>来源</th>
                  <th>状态</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {loadingItems ? (
                  <tr>
                    <td colSpan={6} className="text-center py-8">
                      <Loader2 className="w-5 h-5 animate-spin inline text-slate-400" />
                    </td>
                  </tr>
                ) : items.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="text-center text-slate-400 py-8">
                      暂无推荐商品
                    </td>
                  </tr>
                ) : (
                  items.map((it) => (
                    <tr key={it.id}>
                      <td>
                        <input
                          type="checkbox"
                          checked={selectedItemIds.includes(it.id)}
                          onChange={(e) =>
                            setSelectedItemIds((prev) =>
                              e.target.checked ? [...prev, it.id] : prev.filter((x) => x !== it.id),
                            )
                          }
                        />
                      </td>
                      <td>
                        <div className="flex items-center gap-2">
                          {it.images?.[0] ? (
                            <img src={it.images[0]} alt="" className="w-10 h-10 rounded object-cover" referrerPolicy="no-referrer" />
                          ) : null}
                          <div>
                            <div className="font-medium line-clamp-1">{it.title || '(待上报数据)'}</div>
                            <div className="text-xs text-slate-400 font-mono">{it.item_id}</div>
                          </div>
                        </div>
                      </td>
                      <td className="text-amber-600">{it.price ?? '-'}</td>
                      <td className="text-xs">
                        {it.source_type === 'account' ? `账号 ${it.source_account_id}` : '指定商品'}
                      </td>
                      <td>
                        <span
                          className={
                            it.status === 'approved'
                              ? 'text-green-600'
                              : it.status === 'rejected'
                                ? 'text-slate-400'
                                : 'text-amber-600'
                          }
                        >
                          {STATUS_LABEL[it.status] ?? it.status}
                        </span>
                      </td>
                      <td>
                        <div className="flex items-center gap-3">
                          {it.status !== 'approved' ? (
                            <button
                              type="button"
                              onClick={() => void handleReview([it.id], 'show')}
                              className="text-green-600 hover:text-green-700 text-sm flex items-center gap-1"
                            >
                              <Eye className="w-4 h-4" />
                              显示
                            </button>
                          ) : (
                            <button
                              type="button"
                              onClick={() => void handleReview([it.id], 'hide')}
                              className="text-amber-600 hover:text-amber-700 text-sm flex items-center gap-1"
                            >
                              <EyeOff className="w-4 h-4" />
                              隐藏
                            </button>
                          )}
                          <button
                            type="button"
                            onClick={() => setConfirmTarget({
                              type: 'item',
                              id: it.id,
                              label: it.title ? `${it.title}（${it.item_id}）` : it.item_id,
                            })}
                            className="text-red-500 hover:text-red-600"
                          >
                            <Trash2 className="w-4 h-4" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>

          <PaginationBar
            page={itemsPage}
            totalPages={Math.max(1, Math.ceil(itemsTotal / PAGE_SIZE))}
            total={itemsTotal}
            pageSize={PAGE_SIZE}
            loading={loadingItems}
            onPageChange={(next) => void loadItems(next, statusFilter, positionFilter)}
          />
        </div>
      ) : null}

      {/* ==================== 联系方式 ==================== */}
      {activeTab === 'contacts' ? (
        <div className="space-y-4">
          <p className="text-sm text-slate-500">
            为指定用户配置联系方式，客户端官方推荐卡片上直接展示。
            不选推荐位表示该用户的<strong>全局默认</strong>；选了则只对那个推荐位生效（优先于全局）。
          </p>
          <div className="flex flex-wrap gap-2">
            <input
              type="text"
              value={contactUserId}
              onChange={(e) => setContactUserId(e.target.value.replace(/\D/g, ''))}
              placeholder="用户ID"
              className="input-ios w-32"
            />
            <select value={contactPosition} onChange={(e) => setContactPosition(e.target.value === '' ? '' : Number(e.target.value))} className="input-ios w-48">
              <option value="">全局默认</option>
              {positionOptions.map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </select>
            <input
              type="text"
              value={contactValue}
              onChange={(e) => setContactValue(e.target.value)}
              placeholder="联系方式内容，如：微信 abc123"
              className="input-ios flex-1 min-w-[220px]"
            />
            <button type="button" onClick={() => void handleSaveContact()} className="btn-ios-primary flex items-center gap-2">
              <UserCog className="w-4 h-4" />
              保存
            </button>
          </div>

          <div className="table-container">
            <table className="table-ios">
              <thead>
                <tr>
                  <th>ID</th>
                  <th>用户ID</th>
                  <th>生效范围</th>
                  <th>联系方式</th>
                  <th>状态</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {contacts.map((c) => (
                  <tr key={c.id}>
                    <td>{c.id}</td>
                    <td>{c.user_id}</td>
                    <td>{c.recommendation_id ? (positions.find((p) => p.id === c.recommendation_id)?.name ?? c.recommendation_id) : '全局默认'}</td>
                    <td className="break-all">{c.contact}</td>
                    <td>{c.enabled ? '启用' : '停用'}</td>
                    <td>
                      <button
                        type="button"
                        onClick={() =>
                          setConfirmTarget({
                            type: 'contact',
                            id: c.id,
                            label: `用户 ${c.user_id} 的联系方式`,
                          })
                        }
                        className="text-red-500 hover:text-red-600"
                        title="删除"
                      >
                        <Trash2 className="w-4 h-4" />
                      </button>
                    </td>
                  </tr>
                ))}
                {contacts.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="text-center text-slate-400 py-8">
                      暂无联系方式配置
                    </td>
                  </tr>
                ) : null}
              </tbody>
            </table>
          </div>
        </div>
      ) : null}

      <ConfirmModal
        isOpen={Boolean(confirmTarget)}
        title={confirmTarget?.type === 'item' ? '确认移除' : '确认删除'}
        message={
          confirmTarget?.type === 'item'
            ? `确定要把「${confirmTarget?.label ?? ''}」从推荐位移除吗？只会取消展示，不会删除卖家本地的商品，之后可以重新添加。`
            : `确定要删除「${confirmTarget?.label ?? ''}」吗？此操作不可撤销。`
        }
        confirmText={confirmTarget?.type === 'item' ? '移除' : '删除'}
        onConfirm={() => void handleConfirm()}
        onCancel={() => setConfirmTarget(null)}
      />
    </div>
  )
}
