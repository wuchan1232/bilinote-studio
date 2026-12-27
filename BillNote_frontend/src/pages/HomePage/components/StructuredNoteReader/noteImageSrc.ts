import { appendStudioToken } from '@/utils/studioAuth'
import { localFlashcardPath } from '@/utils/imageOcclusion'

export function resolveImageSrc(src: string, baseURL: string, resourceBase?: string): string {
  if (!src) return ''
  let resolved = src
  if (resourceBase && !/^(?:[a-z][a-z\d+.-]*:|\/\/|\/)/i.test(src)) {
    try {
      resolved = new URL(src, new URL(baseURL + resourceBase, window.location.origin)).toString()
    } catch {
      resolved = src
    }
  } else if (src.startsWith('/')) {
    resolved = baseURL + src
  }
  const api = String(import.meta.env.VITE_API_BASE_URL || '')
  const origin = api.startsWith('/') ? window.location.origin : api || window.location.origin
  const path = localFlashcardPath(resolved, origin)
  if (!path) return resolved
  return appendStudioToken(new URL(path, origin).toString())
}
