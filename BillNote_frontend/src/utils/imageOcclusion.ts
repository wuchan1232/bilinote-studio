export const MIN_OCCLUSION_RATIO = 0.02
export const MAX_OCCLUSION_RECTS = 20

export interface OcclusionBox { x: number; y: number; w: number; h: number }
export interface OcclusionRect extends OcclusionBox { id: string; label?: string }
const unit = (value: number) => Math.min(1, Math.max(0, value))

export function clampOcclusionRect({ x, y, w, h }: OcclusionBox): OcclusionBox | null {
  if (![x, y, w, h].every(Number.isFinite)) return null
  const left = unit(x)
  const top = unit(y)
  const width = unit(x + w) - left
  const height = unit(y + h) - top
  if (width + Number.EPSILON < MIN_OCCLUSION_RATIO || height + Number.EPSILON < MIN_OCCLUSION_RATIO) return null
  return { x: left, y: top, w: width, h: height }
}

export function normalizeDragRect(startX: number, startY: number, endX: number, endY: number, width: number, height: number) {
  if (![width, height].every(v => Number.isFinite(v) && v > 0)) return null
  return clampOcclusionRect({
    x: Math.min(startX, endX) / width, y: Math.min(startY, endY) / height,
    w: Math.abs(endX - startX) / width, h: Math.abs(endY - startY) / height,
  })
}

export const createOcclusionRect = (box: OcclusionBox, index: number): OcclusionRect =>
  ({ ...box, id: `rect-${index + 1}` })
export const areAllOcclusionsRevealed = (rects: OcclusionRect[], map: Record<string, boolean>) =>
  rects.length > 0 && rects.every(r => map[r.id] === true)
export const revealAllOcclusionsMap = (rects: OcclusionRect[]): Record<string, boolean> =>
  Object.fromEntries(rects.map(rect => [rect.id, true]))

// Store only a canonical asset path. A rendered URL may already carry a session token.
export function localFlashcardPath(raw: string, backend: string): string {
  try {
    if (!raw || /[\\\r\n]/.test(raw) || raw.startsWith('//')) return ''
    const base = new URL(backend)
    const url = new URL(raw, base.origin)
    if (!/^https?:$/.test(base.protocol) || url.origin !== base.origin || url.username || url.password) return ''
    const path = url.pathname
    if (!/^\/(?:api\/notes\/[A-Za-z0-9._-]+\/assets|static\/screenshots)\/.+/.test(path)) return ''
    if (/%(?:2f|5c|25|00)/.test(path)) return ''
    const clean = decodeURIComponent(path)
    if (clean.split('/').some(p => p === '..' || p === '.') || clean.includes('\\') || [...clean].some(ch => ch.charCodeAt(0) < 32)) return ''
    return path
  } catch { return '' }
}
