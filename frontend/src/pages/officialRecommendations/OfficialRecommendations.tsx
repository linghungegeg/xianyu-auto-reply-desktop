/**
 * 官方推荐页面
 *
 * 功能：
 * 1. 按推荐位筛选（标签），分页展示官方推荐的商品（每页 20 条）
 * 2. 卡片直接展示完整商品数据（主图/标题/价格/描述）与**按当前用户配置的联系方式**
 * 3. 一键「复制到素材库」（按云端快照建素材，不再请求闲鱼）
 *
 * 数据来自云端；复制动作走本地接口（下载图片 + 写素材库）。
 */
import { useCallback, useEffect, useState } from 'react'
import { motion } from 'framer-motion'
import { Loader2, Package, Phone, RefreshCw, Star } from 'lucide-react'
import {
  fetchOfficialRecommendationItems,
  fetchOfficialRecommendationTags,
  type OfficialRecommendationItem,
  type OfficialRecommendationTag,
} from '@/api/officialRecommendations'
import { copyFromSnapshot } from '@/api/itemMove'
import { PaginationBar } from '@/components/common/PaginationBar'
import { PageLoading } from '@/components/common/Loading'
import { useAuthStore } from '@/store/authStore'
import { useUIStore } from '@/store/uiStore'
import { getApiErrorMessage } from '@/utils/request'

const PAGE_SIZE = 20

/** 商品价格是采集原文（可能带 ¥），展示时原样显示更贴近闲鱼 */
function displayPrice(price: string | null | undefined): string {
  const value = String(price ?? '').trim()
  if (!value) return '-'
  return value.startsWith('¥') ? value : `¥${value}`
}

export function OfficialRecommendations() {
  const { addToast } = useUIStore()
  const { isAuthenticated, token, _hasHydrated } = useAuthStore()

  const [tags, setTags] = useState<OfficialRecommendationTag[]>([])
  const [activeTagId, setActiveTagId] = useState<number | null>(null)
  const [items, setItems] = useState<OfficialRecommendationItem[]>([])
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(1)
  const [loading, setLoading] = useState(false)
  const [copyingId, setCopyingId] = useState<string>('')

  const loadTags = useCallback(async () => {
    try {
      const res = await fetchOfficialRecommendationTags()
      const list = res.data ?? []
      setTags(list)
      // 首次加载默认选中第一个推荐位（"全部" 为 null，单独提供按钮）
      setActiveTagId((prev) => (prev === null ? null : prev))
    } catch {
      // 标签拉取失败不阻断商品展示（仍可按"全部"查看）
    }
  }, [])

  const loadItems = useCallback(
    async (targetPage: number, tagId: number | null) => {
      setLoading(true)
      try {
        const res = await fetchOfficialRecommendationItems({
          recommendation_id: tagId ?? undefined,
          page: targetPage,
          page_size: PAGE_SIZE,
        })
        const data = res.data
        setItems(data?.items ?? [])
        setTotal(data?.total ?? 0)
        setPage(data?.page ?? targetPage)
      } catch (error) {
        addToast({ type: 'error', message: getApiErrorMessage(error, '获取官方推荐失败') })
        setItems([])
        setTotal(0)
      } finally {
        setLoading(false)
      }
    },
    [addToast],
  )

  useEffect(() => {
    if (!_hasHydrated || !isAuthenticated || !token) return
    void loadTags()
    void loadItems(1, null)
  }, [_hasHydrated, isAuthenticated, token, loadTags, loadItems])

  const handleTagChange = (tagId: number | null) => {
    setActiveTagId(tagId)
    void loadItems(1, tagId)
  }

  const handleRefresh = () => {
    void loadTags()
    void loadItems(page, activeTagId)
  }

  const handleCopy = async (item: OfficialRecommendationItem) => {
    setCopyingId(item.item_id)
    try {
      const activeTag = tags.find((t) => t.id === item.recommendation_id)
      const res = await copyFromSnapshot({
        item_id: item.item_id,
        title: item.title,
        description: item.description,
        price: item.price,
        images: item.images,
        category: item.category,
        source_ref: activeTag?.name,
      })
      if (res.success) {
        addToast({ type: 'success', message: res.message || '已复制到素材库' })
      } else {
        addToast({ type: 'warning', message: res.message || '复制失败' })
      }
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '复制到素材库失败') })
    } finally {
      setCopyingId('')
    }
  }

  if (!_hasHydrated) return <PageLoading />

  return (
    <div className="page-container">
      <div className="page-header">
        <div className="flex items-center gap-3">
          <Star className="w-6 h-6 text-amber-500" />
          <div>
            <h1 className="page-title">官方推荐</h1>
            <p className="page-description">官方精选商品，可直接复制到素材库后发布</p>
          </div>
        </div>
        <button
          type="button"
          onClick={handleRefresh}
          disabled={loading}
          className="btn-ios-secondary flex items-center gap-2"
        >
          <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
          刷新
        </button>
      </div>

      {/* 推荐位标签 */}
      <div className="flex flex-wrap items-center gap-2 mb-4">
        <button
          type="button"
          onClick={() => handleTagChange(null)}
          className={`px-3 py-1.5 rounded-lg text-sm transition-colors ${
            activeTagId === null
              ? 'bg-blue-500 text-white'
              : 'bg-slate-100 text-slate-600 hover:bg-slate-200 dark:bg-slate-700 dark:text-slate-300 dark:hover:bg-slate-600'
          }`}
        >
          全部
        </button>
        {tags.map((tag) => (
          <button
            key={tag.id}
            type="button"
            onClick={() => handleTagChange(tag.id)}
            className={`px-3 py-1.5 rounded-lg text-sm transition-colors ${
              activeTagId === tag.id
                ? 'bg-blue-500 text-white'
                : 'bg-slate-100 text-slate-600 hover:bg-slate-200 dark:bg-slate-700 dark:text-slate-300 dark:hover:bg-slate-600'
            }`}
          >
            {tag.name}
          </button>
        ))}
      </div>

      {loading && items.length === 0 ? (
        <PageLoading />
      ) : items.length === 0 ? (
        <div className="flex flex-col items-center justify-center py-16 text-slate-400">
          <Package className="w-12 h-12 mb-3" />
          <p>暂无官方推荐商品</p>
        </div>
      ) : (
        <>
          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
            {items.map((item, index) => (
              <motion.div
                key={`${item.recommendation_id}-${item.item_id}`}
                initial={{ opacity: 0, y: 8 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ delay: Math.min(index * 0.02, 0.2) }}
                className="rounded-xl border border-slate-200 dark:border-slate-700 overflow-hidden flex flex-col bg-white dark:bg-slate-800"
              >
                <div className="aspect-[4/3] bg-slate-100 dark:bg-slate-700 flex items-center justify-center overflow-hidden">
                  {item.images?.[0] ? (
                    <img
                      src={item.images[0]}
                      alt={item.title}
                      className="w-full h-full object-cover"
                      loading="lazy"
                      referrerPolicy="no-referrer"
                    />
                  ) : (
                    <Package className="w-10 h-10 text-slate-300" />
                  )}
                </div>

                <div className="p-3 flex flex-col flex-1 gap-2">
                  <div className="font-medium text-slate-900 dark:text-slate-100 line-clamp-2" title={item.title}>
                    {item.title || '-'}
                  </div>
                  <div className="text-lg font-semibold text-amber-600">{displayPrice(item.price)}</div>
                  {item.description ? (
                    <div
                      className="text-xs text-slate-500 dark:text-slate-400 line-clamp-2"
                      title={item.description}
                    >
                      {item.description}
                    </div>
                  ) : null}

                  {/* 联系方式：按当前用户配置，云端下发，直接展示 */}
                  {item.contact ? (
                    <div className="flex items-start gap-1.5 rounded-lg bg-amber-50 dark:bg-amber-900/20 px-2 py-1.5 text-xs text-amber-700 dark:text-amber-300">
                      <Phone className="w-3.5 h-3.5 mt-0.5 shrink-0" />
                      <span className="break-all">{item.contact}</span>
                    </div>
                  ) : null}

                  <button
                    type="button"
                    onClick={() => void handleCopy(item)}
                    disabled={copyingId === item.item_id}
                    className="btn-ios-primary mt-auto flex items-center justify-center gap-2"
                  >
                    {copyingId === item.item_id ? (
                      <>
                        <Loader2 className="w-4 h-4 animate-spin" />
                        复制中...
                      </>
                    ) : (
                      '复制到素材库'
                    )}
                  </button>
                </div>
              </motion.div>
            ))}
          </div>

          <PaginationBar
            page={page}
            totalPages={Math.max(1, Math.ceil(total / PAGE_SIZE))}
            total={total}
            pageSize={PAGE_SIZE}
            loading={loading}
            onPageChange={(next) => void loadItems(next, activeTagId)}
          />
        </>
      )}
    </div>
  )
}
