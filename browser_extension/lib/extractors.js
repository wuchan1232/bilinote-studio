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

export function studioBase(base) {
  if (typeof base !== 'string' || !/^http:\/\/127\.0\.0\.1:[1-9]\d{0,4}\/?$/.test(base)) throw Error()
  return new URL(base).origin
}

export async function studio(config, op, input, transport=fetch) {
  const routes = {status:'/extension/status', jobs:'/jobs', lookup:'/notes/lookup-by-url', submit:'/generate_note'}
  if (!Object.hasOwn(routes,op) || !/^bne_[a-f0-9]{48}$/.test(config.token)) throw Error()
  const post = op === 'submit'
  const url = new URL('/api'+routes[op],studioBase(config.base))
  if (op === 'lookup' || post) {
    const video = post ? input.video_url : input
    if (!video || detectPageInfo(video)?.url !== video) throw Error()
    if (!post) url.searchParams.set('url',video)
  }
  const response = await transport(url, {
    method:post ? 'POST' : 'GET', credentials:'omit', redirect:'error', cache:'no-store',
    referrerPolicy:'no-referrer',signal:AbortSignal.timeout(10000),
    headers:{'X-Extension-Token':config.token,...(post ? {'Content-Type':'application/json'} : {})},
    body:post ? JSON.stringify(input) : undefined
  })
  if (!response.ok) throw Error()
  const result = await response.json()
  if (![0,200].includes(result?.code) || result.data == null) throw Error()
  return result.data
}

export function terminalState(data,id) {
  const rows = Array.isArray(data) ? data : data?.jobs ?? data?.items
  if (!Array.isArray(rows) || !id) return null
  const matches = rows.filter(j => j?.task_id === id)
  if (matches.length !== 1) return null
  const state = String(matches[0].status ?? matches[0].state).toLowerCase()
  if (['success','succeeded','completed'].includes(state)) return 'success'
  if (['failed','canceled','cancelled'].includes(state)) return 'failure'
  return null
}
