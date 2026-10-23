/**
 * 卡券关联商品弹窗（RelationPickerModal 的商品域适配器）
 *
 * 领域逻辑：商品选择项（item_id/title/price）；支持 readonly 只读查看；
 * 选中态以 getCardItemIds 为准（含已删除商品的孤儿关联），保存时不丢失。
 */
import { Package } from 'lucide-react'
import { getItemsPaginated, getAllSelectableItemKeys, getItemsByCardId, type SelectableItem } from '@/api/items'
import { getCardItemIds, updateCardItems } from '@/api/cards'
import { RelationPickerModal } from '@/components/common/RelationPickerModal'
import type { Item } from '@/types'

// 选择项轻量结构（左右列表 + 缓存统一使用）
interface LightItem {
  item_id: string
  title: string
  price: string | null
}

// 完整商品(Item) → 轻量项
const itemToLight = (it: Item): LightItem => ({
  item_id: it.item_id,
  title: it.title || it.item_title || it.item_id,
  price: (it.price || it.item_price || null) as string | null,
})

// 后端轻量商品项 → 轻量项
const selectableToLight = (s: SelectableItem): LightItem => ({
  item_id: s.item_id,
  title: s.title || s.item_id,
  price: s.price ?? null,
})

interface CardItemRelationModalProps {
  /** 卡券ID */
  cardId: number
  /** 卡券名称（用于弹窗标题） */
  cardName: string
  /** 关闭回调 */
  onClose: () => void
  /** 保存成功回调 */
  onSaved: () => void
  /** 是否只读模式（仅查看，不可编辑） */
  readonly?: boolean
}

export function CardItemRelationModal({ cardId, cardName, onClose, onSaved, readonly = false }: CardItemRelationModalProps) {
  const renderRow = (item: LightItem) => (
    <>
      <p className="text-sm font-medium text-gray-900 dark:text-white truncate">{item.title}</p>
      <p className="text-xs text-gray-500 truncate">
        ID: {item.item_id}
        {item.price ? ` | ¥${item.price}` : ''}
      </p>
    </>
  )

  return (
    <RelationPickerModal<LightItem>
      title={`${readonly ? '查看关联商品' : '关联商品'} - ${cardName}`}
      readonly={readonly}
      keyOf={(item) => item.item_id}
      leftTitle="待选商品"
      rightTitle="已选商品"
      readonlyRightTitle="已关联商品"
      emptyLeftText="暂无商品"
      emptyRightHint="请在左侧勾选商品"
      searchPlaceholder="搜索商品名称或ID..."
      rightSearchPlaceholder="搜索已选商品..."
      unitLabel="商品"
      leftIcon={<Package className="w-8 h-8 mb-2" />}
      rightIcon={<Package className="w-8 h-8 mb-2" />}
      fetchFirstPage={async (search) => {
        const res = await getItemsPaginated(1, 50, undefined, { keyword: search || null })
        return { items: (res.data || []).map(itemToLight), total: res.total || 0 }
      }}
      fetchMore={async (page, search) => {
        const res = await getItemsPaginated(page, 50, undefined, { keyword: search || null })
        return { items: (res.data || []).map(itemToLight), total: res.total || 0 }
      }}
      fetchAllKeys={async (search) => (await getAllSelectableItemKeys(search)).list.map(selectableToLight)}
      fetchAssociated={async () => {
        const [idsResult, detailResult] = await Promise.all([
          getCardItemIds(cardId),
          getItemsByCardId(cardId),
        ])
        const keys = idsResult?.data?.item_ids || []
        return { keys, items: (detailResult?.list || []).map(selectableToLight) }
      }}
      onSave={async (keys) => {
        const result = await updateCardItems(cardId, keys)
        if (!result.success) {
          throw new Error(result.message || '保存失败')
        }
      }}
      onSaved={onSaved}
      onClose={onClose}
      renderRow={renderRow}
      searchText={(item) => `${item.title || ''} ${item.item_id}`}
      loadFailText="加载商品失败"
      loadMoreFailText="加载更多失败"
      selectAllFailText="全选加载失败"
      saveSuccessText="关联商品保存成功"
    />
  )
}
