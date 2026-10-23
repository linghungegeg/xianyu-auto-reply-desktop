/**
 * 价格输入清洗工具
 *
 * 为什么需要它：`<input type="number">` 在用户敲到「0.」这类中间态时，
 * 浏览器判定为无效数字，`e.target.value` 会读成**空字符串**。于是受控组件
 * 的 state 被清空、输入框跟着清空——用户想输 0.5，实际得到 .5 或 5。
 *
 * 解决方式：价格输入一律用 `type="text"` + `inputMode="decimal"`，
 * 在 onChange 里调用本函数清洗输入。这样中间态能保留，小数点不会被吃掉。
 */

/**
 * 清洗价格输入：只保留数字与最多一个小数点，小数点后最多两位。
 *
 * 允许的中间态：空串、"0."、"."（用户还在输入中）。
 *
 * @example
 *   sanitizePriceInput('0.')     // '0.'   （中间态保留）
 *   sanitizePriceInput('0.555')  // '0.55' （限两位）
 *   sanitizePriceInput('1..5')   // '1.5'  （多余小数点清理）
 *   sanitizePriceInput('00.5')   // '0.5'  （前导零清理）
 *   sanitizePriceInput('abc1.5') // '1.5'
 */
export function sanitizePriceInput(raw: string): string {
  // 去掉非数字与非小数点
  let text = String(raw ?? '').replace(/[^\d.]/g, '')

  // 只保留第一个小数点
  const firstDot = text.indexOf('.')
  if (firstDot >= 0) {
    text = text.slice(0, firstDot + 1) + text.slice(firstDot + 1).replace(/\./g, '')
  }

  const [intPart, decPart] = text.split('.')

  // 最多两位小数
  let normalizedInt = intPart
  let normalizedDec = decPart
  if (normalizedDec !== undefined) {
    normalizedDec = normalizedDec.slice(0, 2)
  }

  // 去掉多余前导零，但保留单个 0（「0.5」不能变成「.5」）
  if (normalizedInt && normalizedInt.length > 1 && normalizedInt.startsWith('0')) {
    normalizedInt = normalizedInt.replace(/^0+/, '') || '0'
  }

  return normalizedDec !== undefined ? `${normalizedInt}.${normalizedDec}` : normalizedInt
}

/** 把清洗后的价格文本转成数字；空串或非法返回 fallback。 */
export function parsePriceInput(text: string, fallback = 0): number {
  const value = parseFloat(sanitizePriceInput(text))
  return Number.isFinite(value) ? value : fallback
}
