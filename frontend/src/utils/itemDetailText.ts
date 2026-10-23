/**
 * 商品详情展示工具
 * 商品同步会把闲鱼接口返回的完整 JSON 存进 item_detail，
 * 编辑弹窗里把它解析成人类可读的简短文字，而不是直接显示一串 JSON。
 */

const FIELD_LABELS: Array<[string, string]> = [
  ['title', '标题'],
  ['price_text', '价格'],
  ['price', '价格'],
  ['category_id', '分类ID'],
  ['auction_type', '拍卖类型'],
  ['item_status', '状态'],
]

const STATUS_TEXT: Record<string, string> = {
  '0': '在售',
  '1': '已下架',
  '2': '已删除',
  '3': '审核中',
}

const AUCTION_TEXT: Record<string, string> = {
  b: '一口价',
  a: '拍卖',
}

/** 嵌套对象字段直接丢弃（图片/埋点等内部数据对卖家无意义） */
const DROP_KEYS = new Set(['pic_info', 'detail_params', 'track_params', 'item_label_data', 'card_type', 'detail_url', 'id'])

/** fleamarket:// 跳转链接转成网页链接 */
function toWebUrl(value: unknown): string {
  const s = String(value)
  const m = s.match(/itemId=(\d+)/)
  if (m) return `https://www.goofish.com/item?id=${m[1]}`
  return s
}

/** 尝试把 JSON 详情解析成简短文字；非 JSON 或解析失败原样返回 */
export function itemDetailToText(raw: string | null | undefined): string {
  if (!raw) return ''
  const trimmed = raw.trim()
  if (!trimmed.startsWith('{') && !trimmed.startsWith('[')) return raw
  try {
    const obj = JSON.parse(trimmed)
    if (!obj || typeof obj !== 'object' || Array.isArray(obj)) return raw
    const lines: string[] = []
    const seen = new Set<string>()
    for (const [key, label] of FIELD_LABELS) {
      const value = obj[key]
      if (value === undefined || value === null || value === '') continue
      // price_text 与 price 同义，只保留其一
      if (key === 'price' && seen.has('price_text')) continue
      if (key === 'item_status' && STATUS_TEXT[String(value)]) {
        lines.push(`${label}: ${STATUS_TEXT[String(value)]}`)
        seen.add(key)
        continue
      }
      if (key === 'auction_type' && AUCTION_TEXT[String(value)]) {
        lines.push(`${label}: ${AUCTION_TEXT[String(value)]}`)
        seen.add(key)
        continue
      }
      lines.push(`${label}: ${value}`)
      seen.add(key)
    }
    // 商品网页链接独立成行（不依赖 id 字段非空）
    if (obj.detail_url) {
      lines.push(`商品链接: ${toWebUrl(obj.detail_url)}`)
      seen.add('detail_url')
    }
    // 其余字段：只保留简单值（字符串/数字），跳过嵌套对象与黑名单
    for (const [k, v] of Object.entries(obj)) {
      if (seen.has(k)) continue
      if (DROP_KEYS.has(k)) continue
      if (v === null || v === undefined || v === '') continue
      if (typeof v === 'object') continue
      lines.push(`${k}: ${v}`)
    }
    return lines.length ? lines.join('\n') : raw
  } catch {
    return raw
  }
}
