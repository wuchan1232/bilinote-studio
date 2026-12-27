import { useEffect, useState } from 'react'
import Segmented from '@/components/ui/segmented'
import { captionLanguage } from '@/services/captionTranslation'
import { isTranslating, useCaptionTranslationStore } from '@/store/captionTranslationStore'
import { CAPTION_MODES, type CaptionMode } from '@/utils/captionMode'
import './caption-translation.css'

interface Props {
  taskId: string
  hasTranslation: boolean
  mode: CaptionMode
  onModeChange: (mode: CaptionMode) => void
}

export default function CaptionTranslationBar({ taskId, hasTranslation, mode, onModeChange }: Props) {
  const state = useCaptionTranslationStore(store => (store.taskId === taskId ? store.state : null))
  const error = useCaptionTranslationStore(store => (store.taskId === taskId ? store.error : ''))
  const busy = useCaptionTranslationStore(store => store.busy)
  const translate = useCaptionTranslationStore(store => store.translate)
  const stop = useCaptionTranslationStore(store => store.stop)
  const [confirming, setConfirming] = useState(false)
  useEffect(() => setConfirming(false), [taskId, state?.status])

  const running = isTranslating(state)
  const offer = Boolean(state?.needed)
  if (!hasTranslation && !running && !offer && state?.status !== 'paused' && !error) return null

  const target = captionLanguage(state?.next_target_lang || 'zh-CN')
  const otherLanguage = state?.status === 'done' && state.next_target_lang !== state.target_lang
  const count = state ? `${state.done}/${state.total}` : ''
  const message = error
    || (running ? (state?.stopping ? `正在停止，等已发出的请求返回 · ${count}` : '') || state?.message || (state?.status === 'queued' ? '排队等待翻译' : `正在翻译 ${count}`)
      : state?.status === 'paused' ? `${state.message || '翻译没有完成'} · 已译 ${count}`
        : offer ? state?.message || '外语字幕' : '')

  return (
    <div className="caption-bar">
      {hasTranslation && <Segmented className="codex-segmented--compact" label="字幕显示" value={mode} options={CAPTION_MODES} onChange={onModeChange} />}
      {confirming ? (
        <div className="caption-bar-confirm" role="alertdialog" aria-label="重译字幕">
          <span>{otherLanguage ? `改译成${target}` : '重译'}全部 {state?.total} 句？会再次产生模型费用。</span>
          <button type="button" onClick={() => setConfirming(false)}>取消</button>
          <button type="button" className="is-primary" onClick={() => { setConfirming(false); void translate(true) }}>重译</button>
        </div>
      ) : (
        <>
          <span className={`caption-bar-message${error ? ' is-error' : ''}`} role={error ? 'alert' : 'status'} title={message}>{message}</span>
          {running && !state?.stopping && <button type="button" disabled={busy} onClick={() => void stop()}>停止</button>}
          {!running && state?.status === 'paused' && <button type="button" disabled={busy} onClick={() => void translate()}>继续翻译</button>}
          {!running && offer && <button type="button" className="is-primary" disabled={busy} onClick={() => void translate()}>译成{target}</button>}
          {state?.status === 'done' && <button type="button" disabled={busy} onClick={() => setConfirming(true)}>{otherLanguage ? `译成${target}` : '重译'}</button>}
        </>
      )}
      {running && state && <span className="caption-bar-progress" role="progressbar" aria-label="翻译进度" aria-valuemin={0} aria-valuemax={state.total} aria-valuenow={state.done} style={{ width: `${state.total ? (state.done / state.total) * 100 : 0}%` }} />}
    </div>
  )
}
