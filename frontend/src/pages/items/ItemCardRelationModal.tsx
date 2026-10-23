/**
 * 商品关联卡券选择弹窗（RelationPickerModal 的卡券域适配器）
 *
 * 领域逻辑：自有卡券 + 一/二级对接记录统一为 UnifiedCardItem；
 * 行渲染含来源徽标/类型/规格/禁用标记；左侧行可查看卡券详情。
 */
import { useState } from 'react'
import { Loader2, Ticket, Eye } from 'lucide-react'
import {
  getCard,
  getCardsByItemId,
  getSelectableCards,
  getAllSelectableCardKeys,
  updateItemCards,
  type CardData,
  type CardRelationItem,
  type SelectableCard,
} from '@/api/cards'
import { CardDetailModal } from '@/pages/cards/CardDetailModal'
import { RelationPickerModal } from '@/components/common/RelationPickerModal'

// 统一卡券项（自有卡券 + 对接记录）
interface UnifiedCardItem {
  id?: number
  name: string
  type: string
  source: 'own' | 'dock_l1' | 'dock_l2'
  dockName?: string
  dockRecordId?: number
  is_multi_spec?: boolean
  spec_name?: string
  spec_value?: string
  enabled?: boolean
  price?: string | null
  uniqueKey: string  // 'own_{cardId}' | 'dock_{dockRecordId}'
}

// 卡券类型标签
const cardTypeLabels: Record<string, string> = {
  api: 'API',
  text: '文本',
  data: '批量',
  image: '图片',
  yifan_api: '亦凡API',
}

// SelectableCard → UnifiedCardItem
const toUnified = (sc: SelectableCard): UnifiedCardItem => ({
  id: sc.id,
  name: sc.name,
  type: sc.type,
  source: sc.source,
  dockName: sc.dock_name ?? undefined,
  dockRecordId: sc.dock_record_id ?? undefined,
  is_multi_spec: sc.is_multi_spec,
  spec_name: sc.spec_name,
  spec_value: sc.spec_value,
  enabled: sc.enabled,
  price: sc.price ?? null,
  uniqueKey: sc.unique_key,
})

interface ItemCardRelationModalProps {
  /** 商品ID */
  itemId: string
  /** 商品名称（用于弹窗标题） */
  itemName: string
  /** 关闭回调 */
  onClose: () => void
  /** 保存成功回调 */
  onSaved: () => void
}

export function ItemCardRelationModal({ itemId, itemName, onClose, onSaved }: ItemCardRelationModalProps) {
  const [viewingCard, setViewingCard] = useState<CardData | null>(null)
  const [detailLoadingKey, setDetailLoadingKey] = useState<string | null>(null)

  // 按需拉取卡券完整详情后再打开详情弹窗
  const openCardDetail = async (card: UnifiedCardItem) => {
    if (card.id === undefined) return
    setDetailLoadingKey(card.uniqueKey)
    try {
      setViewingCard(await getCard(card.id))
    } catch {
      // 详情加载失败保持关闭（错误提示由全局拦截器处理）
    } finally {
      setDetailLoadingKey(null)
    }
  }

  // 卡券来源标签
  const sourceBadge = (source: UnifiedCardItem['source']) => {
    if (source === 'own') {
      return <span className="inline-block px-1 py-0.5 mr-1 rounded text-[10px] font-medium bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400">自有</span>
    }
    if (source === 'dock_l1') {
      return <span className="inline-block px-1 py-0.5 mr-1 rounded text-[10px] font-medium bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400">一级对接</span>
    }
    return <span className="inline-block px-1 py-0.5 mr-1 rounded text-[10px] font-medium bg-purple-100 text-purple-700 dark:bg-purple-900/30 dark:text-purple-400">二级对接</span>
  }

  const renderRow = (card: UnifiedCardItem, showDisabled: boolean) => (
    <>
      <p className="text-sm font-medium text-gray-900 dark:text-white truncate">{card.name}</p>
      <p className="text-xs text-gray-500 truncate">
        {sourceBadge(card.source)}
        {card.source === 'own' && (cardTypeLabels[card.type] || card.type)}
        {card.source !== 'own' && card.dockName && card.dockName}
        {card.is_multi_spec && ` | ${card.spec_name}: ${card.spec_value}`}
        {showDisabled && !card.enabled && ' | 已禁用'}
      </p>
    </>
  )

  return (
    <>
      <RelationPickerModal<UnifiedCardItem>
        title={
          <>
            <Ticket className="w-5 h-5 text-blue-500 inline-block mr-2" />
            关联卡券
          </>
        }
        subtitle={`商品: ${itemName}`}
        keyOf={(card) => card.uniqueKey}
        leftTitle="待选卡券"
        rightTitle="已选卡券"
        emptyLeftText="暂无卡券"
        emptyRightHint="请在左侧勾选卡券"
        searchPlaceholder="搜索卡券名称、类型或对接名..."
        rightSearchPlaceholder="搜索已选卡券..."
        unitLabel="卡券"
        leftIcon={<Ticket className="w-8 h-8 mb-2" />}
        rightIcon={<Ticket className="w-8 h-8 mb-2" />}
        fetchFirstPage={async (search) => {
          const res = await getSelectableCards(itemId, 1, 50, search)
          return { items: (res.list || []).map(toUnified), total: res.total || 0 }
        }}
        fetchMore={async (page, search) => {
          const res = await getSelectableCards(itemId, page, 50, search)
          return { items: (res.list || []).map(toUnified), total: res.total || 0 }
        }}
        fetchAllKeys={async (search) => (await getAllSelectableCardKeys(search)).list.map(toUnified)}
        fetchAssociated={async () => {
          const relResult = await getCardsByItemId(itemId)
          const existing: CardData[] = relResult?.data || []
          const keys: string[] = []
          const items: UnifiedCardItem[] = []
          for (const ec of existing) {
            if (ec.id === undefined) continue
            let key: string
            let source: UnifiedCardItem['source']
            if (ec.card_source && ec.card_source !== 'own' && ec.dock_record_id) {
              key = `dock_${ec.dock_record_id}`
              source = ec.card_source
            } else {
              key = `own_${ec.id}`
              source = 'own'
            }
            keys.push(key)
            items.push({
              id: ec.id,
              name: ec.name,
              type: ec.type,
              source,
              dockRecordId: ec.dock_record_id ?? undefined,
              is_multi_spec: ec.is_multi_spec,
              spec_name: ec.spec_name,
              spec_value: ec.spec_value,
              enabled: ec.enabled,
              price: ec.price ?? null,
              uniqueKey: key,
            })
          }
          return { keys, items }
        }}
        onSave={async (_keys, items) => {
          const cardItems: CardRelationItem[] = items
            .filter((card) => card.id !== undefined)
            .map((card) => ({
              card_id: card.id as number,
              source: card.source,
              dock_record_id: card.dockRecordId ?? null,
            }))
          const result = await updateItemCards(itemId, cardItems)
          if (!result.success) {
            throw new Error(result.message || '保存失败')
          }
          return result.message || undefined
        }}
        onSaved={onSaved}
        onClose={onClose}
        renderRow={(card) => renderRow(card, true)}
        renderRightRow={(card) => renderRow(card, false)}
        searchText={(card) => `${card.name || ''} ${card.type || ''}`}
        renderRowAction={(card) =>
          card.source === 'own' ? (
            <button
              onClick={(e) => {
                e.stopPropagation()
                void openCardDetail(card)
              }}
              disabled={detailLoadingKey === card.uniqueKey}
              className="p-1 hover:bg-blue-100 dark:hover:bg-blue-900/30 rounded transition-colors flex-shrink-0 disabled:opacity-50"
              title="查看详情"
            >
              {detailLoadingKey === card.uniqueKey ? (
                <Loader2 className="w-4 h-4 text-blue-500 animate-spin" />
              ) : (
                <Eye className="w-4 h-4 text-blue-500" />
              )}
            </button>
          ) : null
        }
        loadFailText="加载卡券失败"
        loadMoreFailText="加载更多失败"
        selectAllFailText="全选加载失败"
        saveSuccessText="关联卡券保存成功"
      />
      {viewingCard && (
        <CardDetailModal card={viewingCard} onClose={() => setViewingCard(null)} zIndex={70} />
      )}
    </>
  )
}
