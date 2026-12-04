export const MIN_IMAGE_ZOOM = 0.25

export function computeImageZoomBounds(fit: number): { minZoom: number; maxZoom: number } {
  const safeFit = Number.isFinite(fit) && fit > 0 ? fit : 1
  return {
    minZoom: MIN_IMAGE_ZOOM,
    maxZoom: Math.max(4, 1 / safeFit),
  }
}

export function clampImageZoom(value: number, minZoom = MIN_IMAGE_ZOOM, maxZoom = 4): number {
  if (!Number.isFinite(value)) return 1
  return Math.max(minZoom, Math.min(maxZoom, value))
}

export function nextDoubleClickZoom(zoom: number, fit: number, maxZoom: number): number {
  if (Math.abs(zoom - 1) > 0.01) return 1
  const safeFit = Number.isFinite(fit) && fit > 0 ? fit : 1
  return Math.min(maxZoom, Math.max(2, 1 / safeFit))
}
