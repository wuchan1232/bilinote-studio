import { useEffect, useRef, useState } from 'react'
import { toast } from 'react-hot-toast'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import {
  fetchFlashcardDeck, rateFlashcard, resolveFlashcardImageUrl,
  type FlashcardDeckItem, type FlashcardSource, type Rating,
} from '@/services/flashcards'
import {
  createInitialFlashcardSession, currentSessionCard, flipFlashcardSession, toggleSessionOcclusion,
  pickSessionQuizOption, advanceSessionAfterRating, mapKeyToFlashcardAction, isFlashcardSessionDone,
} from '@/utils/flashcardSession'
import { notifyReviewChanged } from '@/utils/reviewReminder'

const sourceLabels = { all: '全部来源', wrong_quiz: '错题', pit: '避坑', qa: '问答', image_occlusion: '图片遮挡' }
const statusLabels = { due: '今日到期', pending: '待复习', all: '全部' }
const ratings = [1, 2, 3, 4] as const
const names = ['重来', '困难', '良好', '简单']
const pill = 'rounded-full border border-[var(--surface-border)] px-3 py-1.5 text-xs hover:bg-[var(--surface-hover)] disabled:opacity-50'
const accent = 'var(--reading-accent,var(--primary))'
type Props = { onClose: () => void; onOpenNote: (card: FlashcardDeckItem) => void }

export default function FlashcardSessionModal({ onClose, onOpenNote }: Props) {
  const [status, setStatus] = useState<keyof typeof statusLabels>('due')
  const [source, setSource] = useState<'all' | FlashcardSource>('all')
  const [session, setSession] = useState(() => createInitialFlashcardSession([]))
  const [phase, setPhase] = useState<'loading' | 'ready' | 'error'>('loading')
  const [retry, setRetry] = useState(0)
  const [saving, setSaving] = useState(false)
  const lock = useRef(false)
  const pane = useRef<HTMLDivElement>(null)
  const card = currentSessionCard(session)
  const image = card?.image_url ? resolveFlashcardImageUrl(card.image_url) : ''
  const initialCount = session.cards.length - Object.values(session.repeatCounts).reduce((a, b) => a + b, 0)
  useEffect(() => {
    let live = true
    void fetchFlashcardDeck({ status, source, limit: 100 }).then(data => {
      if (!live) return
      if (!Array.isArray(data?.cards)) throw new Error('卡组无效')
      setSession(createInitialFlashcardSession(data.cards))
      setPhase('ready')
    }).catch(() => { if (live) setPhase('error') })
    return () => { live = false }
  }, [status, source, retry])

  async function submit(rating: Rating) {
    if (!card || !session.flipped || lock.current || phase !== 'ready') return
    lock.current = true
    setSaving(true)
    try {
      const updated = await rateFlashcard({
        task_id: card.task_id, source_kind: card.source_kind, section_id: card.section_id,
        annotation_id: card.annotation_id, card_id: card.card_id, selected_key: session.picked, rating,
      })
      setSession(prev => advanceSessionAfterRating(prev, rating, updated))
      notifyReviewChanged()
      pane.current?.focus()
      pane.current?.scrollTo(0, 0)
    } catch { toast.error('评分未确认，请核对后重试') }
    finally { lock.current = false; setSaving(false) }
  }
  useEffect(() => {
    function keydown(event: KeyboardEvent) {
      if (event.defaultPrevented || event.repeat || event.isComposing || lock.current) return
      const target = event.target
      if (target instanceof HTMLElement && (target.isContentEditable || target.closest('input,textarea,select,[role=combobox]'))) return
      const action = mapKeyToFlashcardAction(event.key, {
        flipped: session.flipped, ctrlOrMeta: event.ctrlKey || event.metaKey, altKey: event.altKey,
      })
      if (!action || action === 'close' || !card || phase !== 'ready') return // Dialog owns Escape.
      if (action === 'flip' && target instanceof HTMLElement && target.closest('button,a')) return
      event.preventDefault()
      if (typeof action === 'number') void submit(action)
      else if (action === 'open_note') onOpenNote(card)
      else setSession(flipFlashcardSession)
    }
    window.addEventListener('keydown', keydown)
    return () => window.removeEventListener('keydown', keydown)
  })

  const reload = () => { setPhase('loading'); setRetry(n => n + 1) }
  return (
    <Dialog open onOpenChange={open => { if (!open && !lock.current) onClose() }}>
      <DialogContent className="sm:max-w-2xl backdrop-blur-xl overflow-hidden" style={{
        background: 'var(--glass-bg-strong)', boxShadow: 'var(--glass-shadow)', border: 'var(--glass-border)',
      }} onOpenAutoFocus={e => { e.preventDefault(); pane.current?.focus() }}>
        <div className="flex flex-wrap items-center gap-2 pr-7">
          <DialogTitle className="mr-auto text-base">刷卡</DialogTitle>
          <select aria-label="复习范围" className={pill} disabled={saving} value={status}
            onChange={e => { setPhase('loading'); setStatus(e.target.value as keyof typeof statusLabels) }}>
            {Object.entries(statusLabels).map(([k, label]) => <option key={k} value={k}>{label}</option>)}
          </select>
          <select aria-label="卡片来源" className={pill} disabled={saving} value={source}
            onChange={e => { setPhase('loading'); setSource(e.target.value as keyof typeof sourceLabels) }}>
            {Object.entries(sourceLabels).map(([k, label]) => <option key={k} value={k}>{label}</option>)}
          </select>
        </div>
        <DialogDescription className="text-xs">空格翻面 · 数字 1–4 评分 · O 打开原笔记</DialogDescription>
        <div className="flex items-center gap-3">
          <progress className="h-1.5 flex-1" style={{ accentColor: accent }} value={phase === 'ready' ? session.completedCount : 0} max={Math.max(initialCount, 1)} aria-label="刷卡进度" />
          <span className="text-xs tabular-nums">{phase === 'ready' ? `${session.completedCount} / ${initialCount}` : '—'}</span>
        </div>
        <div ref={pane} tabIndex={-1} className="h-[min(45vh,410px)] overflow-y-auto overscroll-contain rounded-2xl bg-[var(--surface-raised)] p-5 outline-none" aria-live="polite">
          {phase === 'loading' ? <p role="status">正在读取卡片…</p> : phase === 'error' ? (
            <button className={pill} onClick={reload}>读取失败，重新加载</button>
          ) : isFlashcardSessionDone(session) || !card ? (
            <div className="grid h-full place-content-center gap-3 text-center">
              <strong>{initialCount ? '本组已完成' : '当前没有卡片'}</strong>
              {initialCount > 0 && <p className="text-sm text-muted-foreground">完成 {session.completedCount} 张 · 重来 {session.againCount} 次</p>}
              <button className={pill} onClick={reload}>重新读取卡组</button>
            </div>
          ) : (
            <article key={session.index} className="space-y-4 break-words text-sm">
              <header className="flex flex-wrap items-center gap-2">
                <span className={pill} style={{ color: accent }}>{sourceLabels[card.source_kind]}</span>
                {card.timestamp_label && <span className={pill}>{card.timestamp_label}</span>}
                <button className={pill + ' ml-auto'} disabled={saving} onClick={() => onOpenNote(card)}>原笔记 (O)</button>
              </header>
              <p className="text-xs text-muted-foreground">{[card.note_title, card.section_title].filter(Boolean).join(' · ')}</p>
              <h3 className="whitespace-pre-wrap text-lg font-semibold">{card.front}</h3>
              {card.source_kind === 'image_occlusion' && (image ? (
                <div className="relative mx-auto w-fit max-w-full">
                  <img src={image} alt="遮挡卡截图" className="block h-auto max-w-full" referrerPolicy="no-referrer" />
                  {(card.occlusions ?? []).map((rect, i) => session.revealed[rect.id] === true ? null : (
                    <button key={rect.id} aria-label={`揭开遮挡 ${i + 1}`}
                      onClick={() => setSession(prev => toggleSessionOcclusion(prev, rect.id))}
                      className="absolute grid place-content-center overflow-hidden rounded-sm bg-slate-800 text-xs text-white"
                      style={{ left: rect.x * 100 + '%', top: rect.y * 100 + '%', width: rect.w * 100 + '%', height: rect.h * 100 + '%' }}>
                      {i + 1}
                    </button>
                  ))}
                </div>
              ) : <p>截图暂不可用，请查看原笔记。</p>)}
              {card.options?.map(option => {
                const correct = session.flipped && option.key === card.correct_key
                const wrong = session.flipped && !correct && option.key === session.picked
                return <button key={option.key} disabled={session.flipped}
                  onClick={() => setSession(prev => pickSessionQuizOption(prev, option.key))}
                  className={`block w-full rounded-xl border p-3 text-left ${correct ? 'border-green-600 bg-green-500/10' : wrong ? 'border-red-500 bg-red-500/10' : 'border-[var(--surface-border)]'}`}>
                  {option.key} · {option.text}{correct ? ' ✓ 正确答案' : wrong ? ' × 你的选择' : ''}
                </button>
              })}
              {session.flipped && <p className="whitespace-pre-wrap border-t pt-4">{card.back || '请根据回忆情况评分。'}</p>}
            </article>
          )}
        </div>
        <div className="grid min-h-14 grid-cols-4 gap-2">
          {phase === 'ready' && card && (session.flipped ? ratings.map(rating => (
            <button key={rating} disabled={saving} className={pill + ' rounded-2xl'} onClick={() => void submit(rating)}>
              <span className="block font-semibold">{rating} · {names[rating - 1]}</span>
              <span className="block text-[11px] text-muted-foreground">{card.fsrs?.rating_previews?.[String(rating)]?.label ?? '—'}</span>
            </button>
          )) : <button onClick={() => setSession(flipFlashcardSession)} className={pill + ' col-span-4'} style={{ color: accent }}>翻面 · 空格</button>)}
        </div>
      </DialogContent>
    </Dialog>
  )
}
