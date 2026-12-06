export const STUDIO_TOKEN_HEADER = 'X-Studio-Token'
export const STUDIO_TOKEN_QUERY = 'studio_token'

let cachedToken: string | null = null
let pendingToken: Promise<string> | null = null

export function isTauriRuntime(): boolean {
  return typeof window !== 'undefined' && '__TAURI_INTERNALS__' in window
}

export function getCachedStudioToken(): string {
  return cachedToken || ''
}

export async function getStudioToken(): Promise<string> {
  if (cachedToken !== null) return cachedToken
  if (!isTauriRuntime()) return ''
  if (!pendingToken) {
    pendingToken = import('@tauri-apps/api/core')
      .then(({ invoke }) => invoke<string>('get_backend_token'))
      .then(value => {
        const normalized = typeof value === 'string' ? value.trim() : ''
        cachedToken = normalized
        return normalized
      })
      .catch(() => '')
      .finally(() => {
        pendingToken = null
      })
  }
  return pendingToken
}

export async function getStudioAuthHeaders(): Promise<Record<string, string>> {
  const token = await getStudioToken()
  return token ? { [STUDIO_TOKEN_HEADER]: token } : {}
}

function isProtectedBackendPath(pathname: string): boolean {
  return (
    pathname === '/api' ||
    pathname.startsWith('/api/') ||
    pathname.startsWith('/static/') ||
    pathname.startsWith('/uploads/')
  )
}

/**
 * 仅向指向本应用后端受保护路由的 URL 附加 studio_token 查询参数，
 * 供 EventSource / <img> / <video> 等无法自定义请求头的只读端点使用。
 * 绝不向第三方外链附加令牌，防止凭据泄露。
 */
export function appendStudioToken(
  url: string,
  token: string = getCachedStudioToken(),
  apiBase?: string,
  pageOrigin?: string,
): string {
  const normalizedToken = (token || '').trim()
  if (!url || !normalizedToken) return url

  const originFallback =
    pageOrigin || (typeof window !== 'undefined' && window.location?.origin ? window.location.origin : 'http://localhost')
  const envApiBase = import.meta.env?.VITE_API_BASE_URL
  const effectiveApiBase = apiBase ?? (envApiBase ? String(envApiBase) : '/api')

  let target: URL
  let backend: URL
  try {
    target = new URL(url, originFallback)
    backend = new URL(effectiveApiBase || '/api', originFallback)
  } catch {
    return url
  }

  if (target.origin !== backend.origin || !isProtectedBackendPath(target.pathname)) {
    return url
  }
  if (!target.searchParams.has(STUDIO_TOKEN_QUERY)) {
    target.searchParams.set(STUDIO_TOKEN_QUERY, normalizedToken)
  }

  const isAbsoluteInput = /^https?:\/\//i.test(url)
  return isAbsoluteInput ? target.toString() : `${target.pathname}${target.search}${target.hash}`
}

export function __setStudioTokenForTest(token: string | null): void {
  cachedToken = token
  pendingToken = null
}
