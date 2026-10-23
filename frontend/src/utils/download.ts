/**
 * 浏览器下载工具
 *
 * 统一 5 处逐字重复的 createObjectURL → a.download → click → revoke 下载逻辑。
 */

/**
 * 触发浏览器下载一个 Blob
 * @param blob 要下载的 Blob（调用方负责生成，如导出接口返回的数据）
 * @param filename 下载文件名
 */
export function downloadBlob(blob: Blob, filename: string): void {
  const url = window.URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
  window.URL.revokeObjectURL(url)
}
