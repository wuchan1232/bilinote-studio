import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { companionAssetUrl, extractAndCleanPairingToken, mobileApi, validToken, validTrackId, type AudioTrack, type MobileCard, type Rating } from './api'
import { forgetAudioSession, getCachedAudio, listCachedAudioIds, removeCachedAudio, saveCachedAudio } from './audioCache'
import { clearPendingRatings, enqueuePendingRating, flushPendingRatings, readPendingRatings, resolveUncertainRating } from './offlineQueue'

const tokenKey = 'bilinote-mobile-session-v1'
const tabs = ['刷卡', '听学', '笔记', '搜索'] as const
type Tab = typeof tabs[number]
type Api = ReturnType<typeof mobileApi>
type Row = Record<string, unknown>
const row = (v: unknown): Row => v && typeof v === 'object' && !Array.isArray(v) ? v as Row : {}
const list = (v: unknown): unknown[] => Array.isArray(v) ? v : []
const text = (v: unknown): string => {
  if (typeof v === 'string') return v
  if (Array.isArray(v)) return v.map(text).join('')
  const item = row(v)
  return typeof item.text === 'string' ? item.text : list(item.spans).map(text).join('')
}
const label = (item: Row) => text(item.note_title) || text(item.title) || text(row(item.audioMeta).title) || '未命名笔记'
const hint = '本段在手机端缺少内容，请在桌面端查看。'

function NoteBlock({ item, token, task }: { item: Row; token: string; task: string }) {
  if (item.type === 'table') {
    const cols = list(item.columns)
    const rows = list(item.rows)
    return rows.length ? <div className="table-wrap"><table>
      {cols.length ? <thead><tr>{cols.map((c, i) => <th key={i}>{text(c)}</th>)}</tr></thead> : <caption>当前未提供表头</caption>}
      <tbody>{rows.map((cells, i) => <tr key={i}>{list(cells).map((cell, j) => <td key={j}>{text(cell)}</td>)}</tr>)}</tbody>
    </table></div> : <small>{hint}</small>
  }
  if (item.type === 'flow_chain') return <p>{list(item.steps).map(text).join(' → ') || hint}</p>
  if (item.type === 'code_block') return <pre><code>{text(item.code) || text(item.content) || hint}</code></pre>
  if (item.type === 'screenshot') {
    const src = image(text(item.image_url), task, token)
    return src ? <figure><img src={src} referrerPolicy="no-referrer" alt={text(item.caption) || '笔记截图'} loading="lazy" />
      <figcaption>{text(item.caption) || text(item.label)}</figcaption></figure> : <small>{hint}</small>
  }
  if (list(item.items).length) return <ul>{list(item.items).map((v, i) => <li key={i}>{text(v) || text(row(v).label) || hint}</li>)}</ul>
  return <p>{text(item) || text(item.content) || hint}</p>
}

function image(raw: string, task: string, token: string) {
  const relative = raw.startsWith('../images/') ? raw.slice(3) : raw
  const src = relative.startsWith('images/') ? '/api/notes/' + task + '/assets/' + relative : relative
  return companionAssetUrl(src, token)
}

function Reader({ note, token, task }: { note: Row; token: string; task: string }) {
  const version = row(list(note.markdown)[0])
  const doc = row(version.structured ?? note.structured)
  const sections = list(doc.sections)
  return <article className="surface"><h2>{text(doc.title) || label(note)}</h2>
    {sections.length ? sections.map((value, index) => {
      const section = row(value)
      return <section key={index}>
        <h3>{text(section.title)}</h3>
        {list(section.core_takeaways).map((v, i) => <blockquote key={i}>{text(v)}</blockquote>)}
        {list(section.blocks).map((v, i) => <NoteBlock key={i} item={row(v)} token={token} task={task} />)}
        {list(section.annotations).map((value, i) => {
          const a = row(value)
          return <details key={i}><summary>{text(a.short_hint) || text(a.kind) || '批注'}</summary><p>{text(a.full_detail)}</p></details>
        })}
      </section>
    }) : <p>{text(version.content) || text(note.markdown) || hint}</p>}
  </article>
}

function Browse({ api, token, search }: { api: Api; token: string; search: boolean }) {
  const [input, setInput] = useState('')
  const [items, setItems] = useState<Row[]>([])
  const [opened, setOpened] = useState<{ id: string; note: Row } | null>(null)
  const [message, setMessage] = useState(search ? '输入关键词，查找笔记片段。' : '正在读取…')
  const seq = useRef(0)
  const find = useCallback(async (query = '') => {
    const id = ++seq.current
    setMessage('正在读取…')
    setItems([])
    setOpened(null)
    try {
      const data = search ? await api.search(query) : await api.notes()
      if (id !== seq.current) return
      const result = list(row(data).items ?? row(data).results ?? data).map(row)
      setItems(result)
      setMessage(result.length ? '' : search ? '没有找到相关笔记。' : '还没有可阅读的笔记。')
    } catch { if (id === seq.current) setMessage('读取失败，请检查桌面端连接。') }
  }, [api, search])
  useEffect(() => {
    if (!search) void find()
    return () => { seq.current++ }
  }, [find, search])
  const open = async (id: string) => {
    const order = ++seq.current
    setMessage('正在打开…')
    try {
      const note = row(await api.note(id))
      if (order === seq.current) { setOpened({ id, note }); setMessage(''); window.scrollTo(0, 0) }
    } catch { if (order === seq.current) setMessage('笔记暂时无法打开。') }
  }
  if (opened) return <><button onClick={() => setOpened(null)}>← 返回{search ? '搜索' : '笔记'}</button>
    <Reader task={opened.id} token={token} note={opened.note} /></>
  return <>
    {search && <form onSubmit={e => { e.preventDefault(); if (input.trim()) void find(input.trim()) }}>
      <input type="search" maxLength={500} placeholder="搜索笔记" aria-label="关键词" value={input} onChange={e => setInput(e.target.value)} />
      <button className="primary" disabled={!input.trim()}>搜索</button>
    </form>}
    {message && <p role="status">{message}</p>}
    {items.map((item, i) => {
      const id = text(item.note_id) || text(item.task_id) || text(item.id)
      return <button key={i} className="surface note" disabled={!id} onClick={() => void open(id)}>
        <strong>{label(item)}</strong><small>{text(item.section_title) || text(item.platform)}</small>
        {text(item.snippet) && <span>{text(item.snippet)}</span>}
      </button>
    })}
    {!search && <button onClick={() => void find()}>刷新列表</button>}
  </>
}

function Practice({ card, token, onRate }: { card: MobileCard; token: string; onRate: (value: Rating) => void }) {
  const [flipped, setFlipped] = useState(false)
  const [shown, setShown] = useState<string[]>([])
  const [selection, setSelection] = useState('')
  const src = image(card.image_url || '', card.task_id, token)
  const boxes = card.occlusions || []
  const rate = (rating: Rating['rating']) => {
    const { task_id, source_kind, section_id, annotation_id, card_id } = card
    onRate({ task_id, source_kind, section_id, annotation_id, card_id, rating, selected_key: selection || undefined })
  }
  return <article className="surface card">
    <small>{card.note_title} · {card.section_title}</small>
    <h2>{card.front || '尝试回忆被遮挡的内容'}</h2>
    {src ? <div className="image"><img src={src} alt="复习图片" referrerPolicy="no-referrer" />
      {!flipped && boxes.map((box, index) => !shown.includes(box.id) && <button key={box.id}
        aria-label={`揭开第 ${index + 1} 处`} style={{ left: box.x * 100 + '%', top: box.y * 100 + '%', width: box.w * 100 + '%', height: box.h * 100 + '%' }}
        onClick={() => { setShown([...shown, box.id]); if (shown.length + 1 === boxes.length) setFlipped(true) }}>{index + 1}</button>)}</div>
      : card.source_kind === 'image_occlusion' && <small>当前图片不可用，请回到桌面端查看。</small>}
    {card.options?.map(option => <button key={option.key} disabled={flipped} className="option"
      onClick={() => { setSelection(option.key); setFlipped(true) }}>
      {flipped && option.key === card.correct_key ? '正确 · ' : flipped && selection === option.key ? '你的选择 · ' : ''}{option.key} · {option.text}</button>)}
    {!flipped ? <button className="primary wide" onClick={() => setFlipped(true)}>查看答案</button> : <>
      <p>{card.back || '请按回忆情况评分'}</p>
      <div className="ratings">{([1, 2, 3, 4] as const).map((r, i) =>
        <button key={r} onClick={() => rate(r)}>{['重来', '困难', '良好', '简单'][i]}
          <small>{card.fsrs?.rating_previews?.[r]?.label || '—'}</small></button>)}</div>
    </>}
  </article>
}

type ListenItem = Pick<AudioTrack, 'track_id' | 'title' | 'script'> & { localOnly?: boolean }

function AudioDesk({ api }: { api: Api }) {
  const [items, setItems] = useState<ListenItem[]>([])
  const [saved, setSaved] = useState<string[]>([])
  const [status, setStatus] = useState('正在读取…')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [revision, setRevision] = useState(0)
  const [player, setPlayer] = useState<{ id: string; title: string; url: string } | null>(null)
  const current = useRef(0)
  const url = useRef('')
  useEffect(() => {
    const ticket = ++current.current
    const load = async () => {
      const ids = await listCachedAudioIds()
      if (ticket !== current.current) return
      setSaved(ids)
      try {
        const result = await api.tracks()
        if (ticket !== current.current) return
        const data = Array.isArray(result) ? result : result.items
        const rows = data.filter(t => validTrackId(t?.track_id) && typeof t.title === 'string')
        const known = new Set(rows.map(t => t.track_id))
        setItems([...rows, ...ids.filter(id => !known.has(id)).map(track_id => ({ track_id, localOnly: true, title: '本机音频 · ' + track_id }))])
        setStatus(rows.length || ids.length ? '' : '暂无听学内容')
      } catch {
        if (ticket !== current.current) return
        setItems(ids.map(track_id => ({ track_id, localOnly: true, title: '本机音频 · ' + track_id })))
        setStatus(ids.length ? '连接不可用，仅显示本机缓存。' : '连接不可用，暂无本机缓存。')
      }
    }
    void load()
    return () => {
      current.current++
      if (url.current) URL.revokeObjectURL(url.current)
      url.current = ''
    }
  }, [api, revision])
  const act = async (item: ListenItem, action: 'play' | 'save' | 'remove') => {
    const ticket = current.current
    const id = item.track_id
    setBusy(true)
    setError('')
    try {
      if (action === 'remove') {
        if (!await removeCachedAudio(id)) throw new Error()
        if (ticket !== current.current) return
        if (player?.id === id) {
          URL.revokeObjectURL(url.current)
          url.current = ''
          setPlayer(null)
        }
        setSaved(prev => prev.filter(key => key !== id))
        if (item.localOnly) setItems(prev => prev.filter(t => t.track_id !== id))
        return
      }
      const cached = await getCachedAudio(id)
      if (ticket !== current.current) return
      const blob = cached?.blob ?? await api.trackBlob(id)
      if (ticket !== current.current) return
      if (action === 'save') {
        if (!await saveCachedAudio(item, blob)) throw new Error()
        if (ticket === current.current) setSaved(prev => [...prev, id])
      } else {
        const next = URL.createObjectURL(blob)
        if (url.current) URL.revokeObjectURL(url.current)
        url.current = next
        setPlayer({ id, url: next, title: cached?.title || item.title })
      }
    } catch {
      if (ticket === current.current) setError(action === 'play' ? '音频不可用，请检查连接。' : '缓存操作失败，请检查网络和存储空间。')
    } finally {
      if (ticket === current.current) setBusy(false)
    }
  }
  return <section aria-label="听学">
    <button disabled={busy} onClick={() => {
      setPlayer(null)
      setItems([])
      setStatus('正在读取…')
      setError('')
      setRevision(n => n + 1)
    }}>刷新列表</button>
    <small>仅本次配对可用，断开前可移除本机缓存。</small>
    {status && <p role="status">{status}</p>}
    {error && <p role="alert">{error}</p>}
    {items.map(item => {
      const cached = saved.includes(item.track_id)
      return <article key={item.track_id} className="surface" style={{
        background: 'var(--glass-bg)', borderColor: 'var(--glass-border)', overflowWrap: 'anywhere',
        backdropFilter: 'var(--glass-blur)', WebkitBackdropFilter: 'var(--glass-blur)',
      }}>
        <h2>{item.title}</h2>
        {player?.id === item.track_id && <div className="surface"><strong>{player.title}</strong>
          <audio controls autoPlay key={player.url} src={player.url} style={{ width: '100%', minHeight: 48 }}
            onError={() => setError('无法播放此音频。')} /></div>}
        <button className="primary" style={{ minHeight: 44, backgroundColor: 'var(--reading-accent)' }}
          disabled={busy} onClick={() => void act(item, 'play')}>播放</button>
        <button style={{ minHeight: 44 }} disabled={busy} onClick={() => void act(item, cached ? 'remove' : 'save')}>
          {cached ? '移除离线' : '离线缓存'}
        </button>
        {typeof item.script === 'string' && item.script && <details><summary>朗读稿</summary>
          <p style={{ whiteSpace: 'pre-wrap' }}>{item.script}</p></details>}
      </article>
    })}
  </section>
}

function Desk({ token, disconnect }: { token: string; disconnect: () => void }) {
  const api = useMemo(() => mobileApi(token, disconnect), [token, disconnect])
  const [tab, setTab] = useState<Tab>('刷卡')
  const [cards, setCards] = useState<MobileCard[]>([])
  const [message, setMessage] = useState('正在读取…')
  const [queue, setQueue] = useState(() => readPendingRatings())
  const [syncing, setSyncing] = useState(false)
  const [notice, setNotice] = useState('')
  const active = useRef(true)
  const version = useRef(0)
  const load = useCallback(async () => {
    const id = ++version.current
    setMessage('正在读取…')
    try {
      const data = await api.deck()
      if (id !== version.current || !active.current) return
      const rows = readPendingRatings()
      const due = data.cards.filter(c => !rows.some(({ payload: p }) => p.task_id === c.task_id &&
        p.source_kind === c.source_kind && (p.section_id || '') === (c.section_id || '') &&
        (p.card_id || '') === (c.card_id || '') && (p.annotation_id || '') === (c.annotation_id || '')))
      setCards(due)
      setMessage(due.length ? '' : '本轮已完成')
    } catch { if (id === version.current) setMessage('未能读取卡片，请联网后重试。') }
  }, [api])
  const sync = useCallback(async () => {
    if (!active.current || !navigator.onLine) return
    setSyncing(true)
    try {
      const result = await flushPendingRatings(async payload => {
        const response = await api.rate(payload)
        if (!response?.card_key) throw new Error('评分结果未确认')
      })
      if (!active.current) return
      setQueue(readPendingRatings())
      if (result.dropped) setNotice(`${result.dropped} 条评分不再有效，请刷新卡片。`)
    } catch { setNotice('无法更新本机记录，请检查会话存储。') }
    finally { if (active.current) setSyncing(false) }
  }, [api])
  useEffect(() => {
    active.current = true
    void load()
    const resume = () => { void sync() }
    window.addEventListener('focus', resume)
    window.addEventListener('online', resume)
    return () => {
      active.current = false
      window.removeEventListener('focus', resume)
      window.removeEventListener('online', resume)
    }
  }, [load, sync])
  useEffect(() => { void sync() }, [tab, sync])
  const grade = (payload: Rating) => {
    try {
      if (!enqueuePendingRating(payload)) { setNotice('本卡已有待同步评分。'); return }
      version.current++
      setQueue(readPendingRatings())
      setCards(prev => prev.slice(1))
      setMessage('本轮已完成')
      void sync()
    } catch { setNotice('评分未保存，请检查浏览器会话存储。') }
  }
  return <>
    <header><div><small>BiliNote · 手机伴侣</small><h1>{tab}</h1></div>
      <button onClick={() => { if (window.confirm('断开配对将清除本页待同步的评分，确定断开？')) disconnect() }}>断开</button></header>
    {queue.length > 0 && <aside className="surface" role="status">
      <strong>待同步 {queue.length} 条</strong><small>仅保存在当前标签页，请勿关闭。</small>
      {queue[0].uncertain && !syncing ? <>
        <p>上次提交结果未知，请先在桌面端核对，再决定是否重试。</p>
        <button onClick={() => { resolveUncertainRating(false); setQueue(readPendingRatings()); void sync() }}>已记录，移除</button>
        <button onClick={() => { resolveUncertainRating(true); setQueue(readPendingRatings()); void sync() }}>未记录，重试</button>
      </> : <button disabled={syncing} onClick={() => void sync()}>{syncing ? '同步中…' : '同步'}</button>}
    </aside>}
    {notice && <p role="status">{notice}</p>}
    {tab === '刷卡' ? <>
      {cards.length ? <><p>剩余 {cards.length} 张</p><Practice key={cards[0].card_key} card={cards[0]} token={token} onRate={grade} /></>
        : <div className="surface"><p>{message}</p><button disabled={syncing} onClick={() => void load()}>刷新卡片</button></div>}
    </> : tab === '听学' ? <AudioDesk api={api} /> : <Browse key={tab} search={tab === '搜索'} api={api} token={token} />}
    <nav style={{ gridTemplateColumns: 'repeat(4, minmax(0, 1fr))' }} aria-label="手机伴侣">{tabs.map(t => <button key={t} aria-pressed={t === tab}
      onClick={() => { setTab(t); window.scrollTo(0, 0) }}>{t}</button>)}</nav>
  </>
}

export default function MobileApp({ initialToken }: { initialToken: string }) {
  const [credential, setCredential] = useState('')
  const [typed, setTyped] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const attempt = useRef(0)
  const disconnect = useCallback(() => {
    attempt.current++
    setCredential('')
    setTyped('')
    setBusy(false)
    setError('连接已断开，请重新配对。')
    try { sessionStorage.removeItem(tokenKey); clearPendingRatings(); forgetAudioSession() }
    catch { setError('请清除站点会话数据后重新配对。') }
  }, [])
  const pair = useCallback(async (raw: string) => {
    const id = ++attempt.current
    setBusy(true)
    setTyped('')
    setError('')
    try {
      let secret = raw.trim()
      if (!validToken(secret)) {
        const url = new URL(secret)
        if (url.origin !== location.origin || url.pathname !== '/mobile.html' || url.username || url.password) throw new Error()
        secret = extractAndCleanPairingToken(url.href, () => undefined)
      }
      if (!validToken(secret)) throw new Error()
      if (sessionStorage.getItem(tokenKey) !== secret) {
        forgetAudioSession()
        sessionStorage.removeItem(tokenKey)
        clearPendingRatings()
      }
      const reply = await mobileApi(secret, () => { if (attempt.current === id) disconnect() }).ping()
      if (attempt.current !== id) return
      if (reply.ok !== true) throw new Error()
      readPendingRatings()
      sessionStorage.setItem(tokenKey, secret)
      setCredential(secret)
    } catch {
      if (attempt.current === id) setError('无法连接，请检查本页地址、网络和令牌。')
    } finally { if (attempt.current === id) setBusy(false) }
  }, [disconnect])
  useEffect(() => {
    try {
      const secret = initialToken || sessionStorage.getItem(tokenKey)
      if (secret) void pair(secret)
    } catch { setError('请允许此站点使用会话存储。') }
    return () => { attempt.current++ }
  }, [initialToken, pair])
  return <main>{credential ? <Desk token={credential} disconnect={disconnect} /> :
    <article className="surface gate"><small>BiliNote · 手机伴侣</small><h1>连接桌面端</h1>
      <p>扫描设置中的二维码，或在同一地址粘贴配对链接或令牌。只在可信网络使用。</p>
      <form onSubmit={e => { e.preventDefault(); void pair(typed) }}>
        <input type="password" autoComplete="off" aria-label="配对链接或令牌" placeholder="配对链接或令牌" value={typed}
          onChange={e => setTyped(e.target.value)} disabled={busy} />
        <button className="primary" disabled={busy || !typed.trim()}>{busy ? '连接中' : '连接'}</button>
      </form>{error && <p role="alert">{error}</p>}
    </article>}</main>
}
