export function detectPageInfo(raw) {
  let u
  try { u = new URL(raw) } catch { return null }
  if (u.protocol !== 'https:' || u.username || u.password || u.port) return null
  const q = u.searchParams
  if (['bilibili.com','www.bilibili.com','m.bilibili.com'].includes(u.hostname)) {
    const id = /^\/video\/(BV[A-Za-z0-9]{10}|av[1-9]\d{0,18})\/?$/.exec(u.pathname)?.[1]
    const p = q.get('p') ?? '1'
    if (!id || q.getAll('p').length > 1 || !/^[1-9]\d{0,4}$/.test(p)) return null
    return {platform:'bilibili', id, part:Number(p), collection:q.has('p') || q.has('season_id'),
      url:'https://www.bilibili.com/video/' + id + (p === '1' ? '' : '?p=' + p)}
  }
  const short = u.hostname === 'youtu.be'
  if (!short && !['youtube.com','www.youtube.com','m.youtube.com'].includes(u.hostname)) return null
  const id = short ? /^\/([^/]+)\/?$/.exec(u.pathname)?.[1]
    : u.pathname === '/watch' && q.getAll('v').length === 1 ? q.get('v')
    : /^\/shorts\/([^/]+)\/?$/.exec(u.pathname)?.[1]
  if (!id || !/^[a-zA-Z0-9_-]{11}$/.test(id)) return null
  return {platform:'youtube', id, collection:Boolean(q.get('list')), url:'https://www.youtube.com/watch?v=' + id}
}

function clean(rows) {
  if (!Array.isArray(rows) || rows.length > 10000) return []
  return rows.filter(r => Number.isFinite(r?.start) && Number.isFinite(r.end) &&
    r.start >= 0 && r.end > r.start && typeof r.text === 'string' && r.text.trim())
    .map(({start,end,text}) => ({start,end,text:text.trim()})).sort((a,b) => a.start-b.start)
}

export function normalizeBilibiliSubtitle(data) {
  return Array.isArray(data?.body) ? clean(data.body.map(r =>
    ({start:r?.from,end:r?.to,text:r?.content}))) : []
}

export function normalizeYoutubeJson3(data) {
  if (!Array.isArray(data?.events)) return []
  return clean(data.events.map(e => {
    if (!Number.isFinite(e?.tStartMs) || !Number.isFinite(e.dDurationMs) || !Array.isArray(e.segs)) return null
    return {start:e.tStartMs/1000,end:(e.tStartMs+e.dDurationMs)/1000,
      text:e.segs.map(s => typeof s?.utf8 === 'string' ? s.utf8 : '').join('')}
  }))
}

export function buildPrefetchedTranscript(rows, language='und') {
  const segments = clean(rows)
  if (!segments.length || segments.length !== rows.length) return null
  const full_text = segments.map(r => r.text).join('\n')
  if (full_text.length > 300000) return null
  return {language:/^[a-zA-Z0-9-]{1,32}$/.test(language) ? language : 'und',full_text,segments}
}

export const DEFAULT_STUDIO_BASE = 'http://127.0.0.1:38484'

export class StudioError extends Error {
  constructor(code, message, status = 0) {
    super(message)
    this.code = code
    this.status = status
  }
}

export function studioBase(base) {
  const value = typeof base === 'string' ? base.trim() : ''
  if (!/^http:\/\/127\.0\.0\.1:[1-9]\d{0,4}\/?$/.test(value)) {
    throw new StudioError('BAD_BASE', '本机地址格式无效，须为 http://127.0.0.1:端口')
  }
  const url = new URL(value)
  const port = Number(url.port)
  if (!Number.isInteger(port) || port < 1 || port > 65535) {
    throw new StudioError('BAD_BASE', '本机端口须在 1–65535 之间')
  }
  return url.origin
}

export function parsePairingInput(rawToken, rawBase = DEFAULT_STUDIO_BASE) {
  const input = typeof rawToken === 'string' ? rawToken.trim() : ''
  let base = typeof rawBase === 'string' && rawBase.trim() ? rawBase.trim() : DEFAULT_STUDIO_BASE
  let token = input

  if (input.includes('|')) {
    const [left, right, ...rest] = input.split('|').map(part => part.trim())
    if (rest.length === 0 && left && right) {
      base = left
      token = right
    }
  } else if (/\s/.test(input)) {
    const tokens = input.split(/\s+/).filter(Boolean)
    const foundToken = tokens.find(part => /^bne_[a-f0-9]{48}$/.test(part))
    const foundBase = tokens.find(part => /^http:\/\/127\.0\.0\.1:[1-9]\d{0,4}\/?$/.test(part))
    if (foundToken) token = foundToken
    if (foundBase) base = foundBase
  }

  const normalizedBase = studioBase(base)
  if (!/^bne_[a-f0-9]{48}$/.test(token)) {
    throw new StudioError('BAD_TOKEN', '配对令牌格式无效，请粘贴桌面端生成的 bne_ 令牌')
  }
  return { base: normalizedBase, token }
}

export async function studio(config, op, input, transport=fetch) {
  const routes = {status:'/extension/status', jobs:'/jobs', lookup:'/notes/lookup-by-url', submit:'/generate_note'}
  if (!Object.hasOwn(routes,op)) throw new StudioError('BAD_OP', '不支持的扩展请求')
  if (!/^bne_[a-f0-9]{48}$/.test(config.token)) {
    throw new StudioError('BAD_TOKEN', '配对令牌格式无效，请重新配对')
  }
  const post = op === 'submit'
  const url = new URL('/api'+routes[op],studioBase(config.base))
  if (op === 'lookup' || post) {
    const video = post ? input.video_url : input
    if (!video || detectPageInfo(video)?.url !== video) {
      throw new StudioError('BAD_VIDEO', '当前页面不是可提交的视频链接')
    }
    if (!post) url.searchParams.set('url',video)
  }
  let response
  try {
    response = await transport(url, {
      method:post ? 'POST' : 'GET', mode:'cors', credentials:'omit', redirect:'error', cache:'no-store',
      referrerPolicy:'no-referrer', signal:AbortSignal.timeout(10000),
      headers:{'X-Extension-Token':config.token,...(post ? {'Content-Type':'application/json'} : {})},
      body:post ? JSON.stringify(input) : undefined
    })
  } catch (err) {
    if (err?.name === 'TimeoutError') {
      throw new StudioError('TIMEOUT', '连接本机 Studio 超时，请确认桌面端正常运行')
    }
    throw new StudioError(
      'NETWORK',
      '无法连接本机 Studio：请确认桌面端已启动、端口正确，且已在桌面端开启配对并保存扩展 ID'
    )
  }
  let result = null
  try { result = await response.json() } catch { /* non-JSON error body */ }
  if (!response.ok) {
    const detail = typeof result?.msg === 'string' && result.msg.trim() ? result.msg.trim() : ''
    if (response.status === 403) {
      throw new StudioError('UNAUTHORIZED', detail || '配对令牌无效或扩展 ID 未在桌面端白名单中', 403)
    }
    throw new StudioError('HTTP_ERROR', detail || `本机 Studio 返回异常状态（HTTP ${response.status}）`, response.status)
  }
  if (![0,200].includes(result?.code) || result.data == null) {
    const detail = typeof result?.msg === 'string' && result.msg.trim() ? result.msg.trim() : '本机 Studio 返回数据异常'
    throw new StudioError(result?.code === 403 ? 'UNAUTHORIZED' : 'BAD_RESPONSE', detail, Number(result?.code) || 0)
  }
  return result.data
}

export function terminalState(data,id) {
  const rows = Array.isArray(data)
    ? data
    : (Array.isArray(data?.active) || Array.isArray(data?.recent))
      ? [...(Array.isArray(data.active) ? data.active : []), ...(Array.isArray(data.recent) ? data.recent : [])]
      : data?.jobs ?? data?.items
  if (!Array.isArray(rows) || !id) return null
  const matches = rows.filter(j => j?.task_id === id)
  if (matches.length !== 1) return null
  const state = String(matches[0].status ?? matches[0].state).toLowerCase()
  if (['success','succeeded','completed'].includes(state)) return 'success'
  if (['failed','canceled','cancelled'].includes(state)) return 'failure'
  return null
}
