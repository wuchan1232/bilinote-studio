export const validToken = (v: string) => /^bnm_[a-f0-9]{48}$/.test(v)

export function extractAndCleanPairingToken(urlLike: string, replaceUrlFn: (url: string) => void) {
  const url = new URL(urlLike, 'https://mobile.invalid')
  const parts = new URLSearchParams(url.hash.slice(1))
  if (url.hash || url.search) replaceUrlFn(url.pathname)
  const all = parts.getAll('token')
  return all.length === 1 && validToken(all[0]) ? all[0] : ''
}

export function companionAssetUrl(rawUrl: string, token: string) {
  if (!validToken(token) || !rawUrl || rawUrl.length > 1024 || !rawUrl.startsWith('/') ||
    /[\\?#%:]/.test(rawUrl) || Array.from(rawUrl).some(c => c.charCodeAt(0) < 32 || c.charCodeAt(0) === 127) || rawUrl.split('/').slice(1).some(s => !s || s.startsWith('.') || /[. ]$/.test(s))) return ''
  if (!/^\/(?:api\/notes\/[A-Za-z0-9_-][\w.-]*\/assets|static\/screenshots)\/.+/.test(rawUrl) || !/\.(png|jpe?g|webp|avif|gif)$/i.test(rawUrl)) return ''
  return rawUrl.split('/').map(encodeURIComponent).join('/') + '?companion_token=' + encodeURIComponent(token)
}

export type Rating = {
  task_id: string
  source_kind: 'qa' | 'image_occlusion' | 'pit' | 'wrong_quiz'
  section_id?: string
  annotation_id?: string
  card_id?: string
  rating: 1 | 2 | 3 | 4
  selected_key?: string
}

export interface MobileCard extends Omit<Rating, 'rating'> {
  card_key: string
  note_title: string
  section_title: string
  front: string
  back: string
  image_url?: string
  options?: { key: string; text: string }[]
  correct_key?: string
  occlusions?: { id: string; x: number; y: number; w: number; h: number }[]
  fsrs?: { rating_previews?: Record<string, { label: string }> }
}

export class ApiError extends Error {
  status: number
  constructor(status: number) {
    super(status === 403 ? '配对已失效，请重新连接。' : '未能完成请求，请检查桌面端。')
    this.status = status
  }
}

export function mobileApi(token: string, onExpired: () => void) {
  async function call<T>(path: string, payload?: Rating): Promise<T> {
    if (!validToken(token)) throw new ApiError(403)
    const controller = new AbortController()
    const timer = setTimeout(() => controller.abort(), 15000)
    try {
      const response = await fetch('/api/' + path, {
        headers: { 'X-Companion-Token': token, ...(payload ? { 'Content-Type': 'application/json' } : {}) },
        method: payload ? 'POST' : 'GET', body: payload ? JSON.stringify(payload) : undefined,
        signal: controller.signal, mode: 'same-origin', credentials: 'omit', redirect: 'error',
        cache: 'no-store', referrerPolicy: 'no-referrer',
      })
      if (!response.ok) throw new ApiError(response.status)
      const envelope = await response.json()
      if (envelope?.code !== 0 || envelope.data == null) throw new ApiError(Number(envelope?.code) || 500)
      return envelope.data as T
    } catch (e) {
      if (e instanceof ApiError && e.status === 403) onExpired()
      throw e
    } finally { clearTimeout(timer) }
  }
  return {
    ping: () => call<{ ok: boolean }>('companion/ping'),
    notes: () => call<unknown>('notes'),
    note: (id: string) => {
      if (!/^[a-zA-Z0-9_-][a-zA-Z0-9_.-]{0,511}$/.test(id)) return Promise.reject(new ApiError(400))
      return call<unknown>('notes/' + encodeURIComponent(id))
    },
    search: (query: string) => call<unknown>('library/search?q=' + encodeURIComponent(query)),
    deck: () => call<{ cards: MobileCard[] }>('learning/flashcards/deck?status=due&limit=100'),
    rate: (body: Rating) => call<{ card_key: string }>('learning/flashcards/rate', body),
  }
}
