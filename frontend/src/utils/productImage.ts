export const toProductImagePreviewUrl = (imageRef: string): string => {
  const normalized = imageRef.replace(/\\/g, '/')
  const marker = '/uploads/products/'
  const markerIndex = normalized.toLowerCase().lastIndexOf(marker)

  if (markerIndex < 0 || normalized.startsWith('http://') || normalized.startsWith('https://')) {
    return imageRef
  }

  return `/static${normalized.slice(markerIndex)}`
}
