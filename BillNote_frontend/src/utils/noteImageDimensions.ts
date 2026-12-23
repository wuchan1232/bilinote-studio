export type ImageDimensions = readonly [number, number]
export type ImageDimensionsMap = Readonly<Record<string, ImageDimensions>>

const MAX_CACHE_ENTRIES = 2000
const dimensionCache = new Map<string, ImageDimensions>()

function isValidDimensions(value: unknown): value is ImageDimensions {
  return (
    Array.isArray(value)
    && value.length === 2
    && typeof value[0] === 'number'
    && typeof value[1] === 'number'
    && Number.isFinite(value[0])
    && Number.isFinite(value[1])
    && value[0] > 0
    && value[1] > 0
  )
}

export function normalizeImageCacheKey(src: string): string {
  if (!src) return ''
  try {
    const parsed = new URL(src, 'http://bilinote.local')
    parsed.searchParams.delete('token')
    parsed.hash = ''
    if (/^[a-z][a-z\d+.-]*:/i.test(src)) return parsed.toString()
    return `${parsed.pathname}${parsed.search}`
  } catch {
    return src.split('#')[0].replace(/([?&])token=[^&]*(&|$)/, (_, prefix: string, suffix: string) =>
      suffix === '&' ? prefix : '',
    )
  }
}

export function rememberImageDimensions(src: string, width: number, height: number): void {
  if (!src || !Number.isFinite(width) || !Number.isFinite(height) || width <= 0 || height <= 0) return
  const key = normalizeImageCacheKey(src)
  if (!key) return
  if (dimensionCache.size >= MAX_CACHE_ENTRIES && !dimensionCache.has(key)) {
    const oldest = dimensionCache.keys().next().value
    if (oldest !== undefined) dimensionCache.delete(oldest)
  }
  dimensionCache.set(key, [Math.round(width), Math.round(height)])
}

export function getCachedImageDimensions(src: string): ImageDimensions | null {
  if (!src) return null
  return dimensionCache.get(normalizeImageCacheKey(src)) ?? null
}

export function clearImageDimensionsCache(): void {
  dimensionCache.clear()
}

export function extractImageFilename(src: string): string | null {
  if (!src) return null
  const withoutHash = src.split('#')[0]
  const withoutQuery = withoutHash.split('?')[0]
  const clean = withoutQuery.replace(/\\/g, '/')
  const segment = clean.slice(clean.lastIndexOf('/') + 1)
  if (!segment) return null
  try {
    return decodeURIComponent(segment)
  } catch {
    return segment
  }
}

export function resolveNoteImageDimensions(
  src: string,
  taskDimensions?: ImageDimensionsMap | null,
): ImageDimensions | null {
  const cached = getCachedImageDimensions(src)
  if (cached) return cached
  if (!taskDimensions || !src) return null
  const filename = extractImageFilename(src)
  if (!filename) return null
  const match = taskDimensions[filename]
  return isValidDimensions(match) ? match : null
}

export function noteImageMaxWidthCss(dims: ImageDimensions, maxHeight = 500): string {
  const [width, height] = dims
  return `min(100%, ${width}px, calc(${maxHeight}px * ${width} / ${height}))`
}

export function noteImageAspectRatioCss(dims: ImageDimensions): string {
  return `${dims[0]} / ${dims[1]}`
}
