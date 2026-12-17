import { useEffect, useRef, useState } from 'react'
import { Pause, Play, X } from 'lucide-react'
import {
  deleteAudioStudyTrack, fetchAudioTrackBlobUrl, generateAudioStudyTrack,
  getAudioStudyConfig, listAudioStudyTracks,
  type AudioStudyConfig, type AudioStudyMode, type AudioStudyTrack, type StudyScope,
} from '@/services/audioStudy'

type Props = { open: boolean; scope: StudyScope; taskId?: string; title?: string; onClose: () => void }
const pill = 'rounded-full px-3 py-1.5 hover:bg-muted disabled:opacity-50'
const clock = (seconds: number) => Math.floor(seconds / 60) + ':' + String(Math.floor(seconds % 60)).padStart(2, '0')
const formatTrackSource = (track: AudioStudyTrack) => {
  if (track.provider === 'system') return '系统语音'
  if (track.provider === 'deepseek') {
    const voice = track.voice === 'tide' ? 'Tide' : track.voice === 'stella' ? 'Stella' : track.voice
    return voice ? `DeepSeek · ${voice}` : 'DeepSeek 官方语音'
  }
  return track.voice ? `云端语音 · ${track.voice}` : '云端语音'
}

function Playback({ track }: { track: AudioStudyTrack }) {
  const player = useRef<HTMLAudioElement>(null)
  const [playing, setPlaying] = useState(false)
  const [position, setPosition] = useState(0)
  const [duration, setDuration] = useState(0)
  const [speed, setSpeed] = useState(1)
  const [attempt, retry] = useState(0)
  const [state, setState] = useState<'loading' | 'ready' | 'error'>('loading')

  useEffect(() => {
    const el = player.current
    if (!el) return
    const controller = new AbortController()
    let owned: string | undefined
    void fetchAudioTrackBlobUrl(track.track_id, controller.signal).then(url => {
      if (controller.signal.aborted) { URL.revokeObjectURL(url); return }
      owned = url
      el.src = url
      setState('ready')
    }).catch(() => { if (!controller.signal.aborted) setState('error') })
    return () => {
      controller.abort()
      el.pause()
      el.removeAttribute('src')
      el.load()
      if (owned) URL.revokeObjectURL(owned)
    }
  }, [track.track_id, attempt])

  return <>
    <audio ref={player} preload="metadata" onPlay={() => setPlaying(true)}
      onPause={() => setPlaying(false)} onEnded={() => setPlaying(false)}
      onError={() => setState('error')}
      onTimeUpdate={e => setPosition(e.currentTarget.currentTime)}
      onDurationChange={e => {
        const length = e.currentTarget.duration
        setDuration(Number.isFinite(length) ? length : 0)
      }} />
    <div className="flex items-center gap-2 tabular-nums">
      {state === 'error' ?
        <button type="button" onClick={() => { setState('loading'); retry(n => n + 1) }}>重载音频</button> :
        <button type="button" className={pill} aria-label={playing ? '暂停' : '播放'} disabled={state !== 'ready'}
          onClick={() => {
            const el = player.current
            if (!el) return
            if (!el.paused) { el.pause(); return }
            el.playbackRate = speed
            void el.play().catch(() => { if (el.currentSrc) setState('error') })
          }}>{playing ? <Pause size={16} /> : <Play size={16} />}</button>}
      <span>{clock(position)}</span>
      <input type="range" className="min-w-0 flex-1" style={{ accentColor: 'var(--reading-accent)' }}
        aria-label="播放进度" min={0} max={duration} value={Math.min(position, duration)} step={0.1}
        disabled={!duration || state !== 'ready'} onChange={e => {
          if (player.current) player.current.currentTime = Number(e.target.value)
          setPosition(Number(e.target.value))
        }} />
      <span>{clock(duration)}</span>
      <select aria-label="播放倍速" className="bg-transparent" value={speed} onChange={e => {
        const value = Number(e.target.value)
        setSpeed(value)
        if (player.current) player.current.playbackRate = value
      }}>
        {[0.8, 1, 1.25, 1.5].map(v => <option key={v} value={v}>{v === 1 ? '1.0' : v}x</option>)}
      </select>
    </div>
    {track.script && <details>
      <summary className="cursor-pointer">查看朗读稿</summary>
      <p className="max-h-[25vh] overflow-auto whitespace-pre-wrap break-words py-2 leading-relaxed">{track.script}</p>
    </details>}
  </>
}

function Session({ scope, taskId, title, onClose }: Props) {
  const [config, setConfig] = useState<AudioStudyConfig>()
  const [mode, setMode] = useState<AudioStudyMode>('quick')
  const [tracks, setTracks] = useState<AudioStudyTrack[]>([])
  const [status, setStatus] = useState('正在检查缓存…')
  const [busy, setBusy] = useState(true)
  const [reload, setReload] = useState(0)
  const pending = useRef<AbortController | null>(null)
  const track = tracks.find(t => t.mode === mode)
  const note = scope === 'note' ? taskId : undefined

  useEffect(() => {
    const controller = new AbortController()
    const signal = controller.signal
    void Promise.all([
      getAudioStudyConfig(signal),
      listAudioStudyTracks({ scope, task_id: note }, signal),
    ]).then(([settings, items]) => {
      if (signal.aborted) return
      const rows = items.filter(t => t.scope === scope && (scope !== 'note' || t.task_id === note))
        .sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at))
      setConfig(settings)
      setTracks(rows)
      setMode(rows.find(t => t.mode === settings.default_mode)?.mode ?? rows[0]?.mode ?? settings.default_mode)
      setStatus('')
    }).catch(() => { if (!signal.aborted) setStatus('听学服务暂不可用') })
      .finally(() => { if (!signal.aborted) setBusy(false) })
    return () => { controller.abort(); pending.current?.abort() }
  }, [scope, note, reload])

  async function change(remove: boolean) {
    if (!config || busy || pending.current) return
    if (remove && (!track || !window.confirm('删除当前缓存音频？'))) return
    const controller = new AbortController()
    pending.current = controller
    setBusy(true)
    setStatus(remove ? '正在删除…' : '正在生成…')
    try {
      if (remove && track) {
        await deleteAudioStudyTrack(track.track_id, controller.signal)
        if (!controller.signal.aborted) setTracks(prev => prev.filter(t => t.track_id !== track.track_id))
      } else {
        const next = await generateAudioStudyTrack({ scope, ...(note ? { task_id: note } : {}), mode }, controller.signal)
        if (next.scope !== scope || next.mode !== mode || (note && next.task_id !== note) || !next.track_id) throw new Error()
        if (!controller.signal.aborted) setTracks(prev => [next, ...prev.filter(t => t.track_id !== next.track_id)])
      }
      if (!controller.signal.aborted) setStatus('')
    } catch {
      if (!controller.signal.aborted) setStatus(remove ? '删除失败，请重试' : '生成未确认，请先重新打开检查缓存')
    } finally {
      pending.current = null
      if (!controller.signal.aborted) setBusy(false)
    }
  }

  return <section aria-label="音频听学" className="fixed bottom-4 left-1/2 z-50 max-h-[70vh] -translate-x-1/2 space-y-2 overflow-auto rounded-[22px] p-4 text-xs"
    style={{ width: 'min(34rem, 94%)', background: 'var(--glass-bg-strong)', border: 'var(--glass-border)',
      boxShadow: 'var(--glass-shadow), var(--glass-highlight)', backdropFilter: 'blur(18px) saturate(180%)',
      WebkitBackdropFilter: 'blur(18px) saturate(180%)' }}>
    <div className="flex items-center justify-between gap-2">
      <div className="flex min-w-0 items-center gap-2">
        <strong className="truncate">{title || track?.title || '音频听学'}</strong>
        {track && <span className="shrink-0 rounded-full bg-muted px-2 py-0.5 text-[11px] text-muted-foreground">{formatTrackSource(track)}</span>}
      </div>
      <button type="button" className={pill} aria-label="关闭听学" onClick={onClose}><X size={16} /></button>
    </div>
    {config && <div className="flex flex-wrap items-center gap-1">
      {(['quick', 'podcast'] as const).map(value =>
        <button key={value} type="button" disabled={busy} aria-pressed={mode === value}
          className={pill + ' aria-pressed:bg-muted'} style={{ color: mode === value ? 'var(--reading-accent)' : undefined }}
          onClick={() => { setMode(value); setStatus('') }}>{value === 'quick' ? '极速朗读' : '复盘播客'}</button>)}
      <button type="button" className={pill + ' ml-auto'} disabled={busy} onClick={() => void change(false)}>
        {track ? '重新生成' : '生成音频'}
      </button>
      {track && <button type="button" className={pill} disabled={busy} onClick={() => void change(true)}>删除缓存</button>}
    </div>}
    {config && (config.provider_mode !== 'system' || mode === 'podcast') && <p className="text-muted-foreground">生成可能发送内容至云端并计费。仅本地请在设置中选系统语音，并用极速朗读。</p>}
    {track && <Playback key={track.track_id + ':' + track.created_at} track={track} />}
    <div role="status">{status}
      {!config && !busy && <button type="button" className={pill}
        onClick={() => { setBusy(true); setStatus('正在检查缓存…'); setReload(v => v + 1) }}>重试</button>}
    </div>
  </section>
}

export default function AudioStudyBar(props: Props) {
  if (!props.open || (props.scope === 'note' && !props.taskId?.trim())) return null
  return <Session key={JSON.stringify([props.scope, props.taskId])} {...props} />
}
