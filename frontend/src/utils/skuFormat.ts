/**
 * SKU 配置展示工具
 * 统一把 SkuConfig 转成人类可读文字，避免各处直接渲染 JSON。
 */
import type { SkuConfig } from '@/api/productPublish'

/** 规格部分：颜色：红 / 蓝；尺码：M / L */
export function formatSkuSpecText(config: SkuConfig | null | undefined): string {
  if (!config?.specs?.length) return ''
  const parts = config.specs
    .filter((s) => s.name && (s.values?.length ?? 0) > 0)
    .map((s) => `${s.name}：${(s.values || []).map((v) => v.name).filter(Boolean).join(' / ')}`)
  return parts.join('；')
}

/** SKU 表部分：红/M(¥10/库存5)、蓝/L(¥12/库存3)；价格0表示跟随商品售价 */
export function formatSkuRowsText(config: SkuConfig | null | undefined): string {
  if (!config?.skus?.length) return ''
  return config.skus
    .map((row) => {
      const combo = (row.specs || []).join('/')
      const price = Number(row.price) > 0 ? `¥${row.price}` : '价格跟随售价'
      const stock = Number(row.stock) >= 0 ? `库存${row.stock}` : ''
      return `${combo}（${price}${stock ? ` ${stock}` : ''}）`
    })
    .join('、')
}

/** 完整展示：规格文字 + SKU 表（有价格库存时） */
export function formatSkuFullText(config: SkuConfig | null | undefined): string {
  const spec = formatSkuSpecText(config)
  const rows = formatSkuRowsText(config)
  if (!spec) return rows || ''
  if (!rows) return spec
  return `${spec}；${rows}`
}
