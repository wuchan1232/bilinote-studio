import { useEffect, useRef, useState } from 'react'
import { toast } from 'react-hot-toast'
import ChoiceSelect from '@/components/ChoiceSelect'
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
const pill = 'rounded-full border border-[var(--surface-border)] bg-[var(--surface-panel)]/70 px-3 py-1.5 text-xs transition-colors hover:bg-[var(--surface-hover)] disabled:opacity-50'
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
  const progressPct = phase === 'ready' && initialCount > 0
    ? Math.min(100, Math.round((session.completedCount / initialCount) * 100))
    : 0
  return (
    <Dialog open onOpenChange={open => { if (!open && !lock.current) onClose() }}>
      <DialogContent
        className="!flex max-h-[90vh] w-[min(94vw,46rem)] flex-col gap-2.5 overflow-hidden p-4 backdrop-blur-xl sm:max-h-[88vh] sm:max-w-[46rem] sm:gap-3 sm:p-5"
        style={{
          background: 'var(--glass-bg-strong)', boxShadow: 'var(--glass-shadow)', border: 'var(--glass-border)',
        }}
        onOpenAutoFocus={e => { e.preventDefault(); pane.current?.focus() }}
      >
        <div className="flex shrink-0 flex-wrap items-center gap-2 pr-8">
          <DialogTitle className="mr-auto text-base font-semibold">闪卡复习</DialogTitle>
          <ChoiceSelect
            label="复习范围"
            disabled={saving}
            value={status}
            className="h-8 min-w-[96px] rounded-full px-3 text-xs"
            onChange={next => { setPhase('loading'); setStatus(next as keyof typeof statusLabels) }}
            options={Object.entries(statusLabels).map(([value, label]) => ({ value, label }))}
          />
          <ChoiceSelect
            label="卡片来源"
            disabled={saving}
            value={source}
            className="h-8 min-w-[104px] rounded-full px-3 text-xs"
            onChange={next => { setPhase('loading'); setSource(next as 'all' | FlashcardSource) }}
            options={Object.entries(sourceLabels).map(([value, label]) => ({ value, label }))}
          />
        </div>
        <div className="flex shrink-0 flex-wrap items-center justify-between gap-2">
          <DialogDescription className="text-xs text-muted-foreground">空格翻面 · 数字 1–4 评分 · O 打开原笔记</DialogDescription>
          <span className="text-xs font-medium tabular-nums text-muted-foreground">
            {phase === 'ready' ? `${session.completedCount} / ${initialCount}` : '—'}
          </span>
        </div>
        <div
          className="h-1.5 w-full shrink-0 overflow-hidden rounded-full bg-[var(--surface-border)]"
          role="progressbar"
          aria-label="刷卡进度"
          aria-valuenow={phase === 'ready' ? session.completedCount : 0}
          aria-valuemin={0}
          aria-valuemax={Math.max(initialCount, 1)}
        >
          <div
            className="h-full rounded-full transition-[width] duration-300"
            style={{ width: `${progressPct}%`, backgroundColor: accent }}
          />
        </div>
        <div
          ref={pane}
          tabIndex={-1}
          className="min-h-0 flex-1 overflow-y-auto overscroll-contain rounded-2xl border border-[var(--surface-hairline)] bg-[var(--surface-raised)] p-4 outline-none sm:p-5"
          aria-live="polite"
        >
          {phase === 'loading' ? (
            <div className="grid min-h-[160px] place-content-center text-sm text-muted-foreground" role="status">
              正在读取卡片…
            </div>
          ) : phase === 'error' ? (
            <div className="grid min-h-[160px] place-content-center">
              <button type="button" className={pill} onClick={reload}>读取失败，重新加载</button>
            </div>
          ) : isFlashcardSessionDone(session) || !card ? (
            <div className="grid min-h-[160px] place-content-center gap-3 text-center">
              <strong className="text-base">{initialCount ? '本组已完成' : '当前没有卡片'}</strong>
              {initialCount > 0 && <p className="text-sm text-muted-foreground">完成 {session.completedCount} 张 · 重来 {session.againCount} 次</p>}
              <div>
                <button type="button" className={pill} onClick={reload}>重新读取卡组</button>
              </div>
            </div>
          ) : (
            <article key={session.index} className="space-y-3.5 break-words text-sm sm:space-y-4">
              <header className="flex flex-wrap items-center gap-2">
                <span
                  className="rounded-full px-2.5 py-1 text-xs font-medium"
                  style={{
                    color: accent,
                    background: 'color-mix(in srgb, var(--reading-accent, var(--primary)) 14%, transparent)',
                  }}
                >
                  {sourceLabels[card.source_kind]}
                </span>
                {card.timestamp_label && <span className={pill}>{card.timestamp_label}</span>}
                <button type="button" className={pill + ' ml-auto'} disabled={saving} onClick={() => onOpenNote(card)}>
                  原笔记 (O)
                </button>
              </header>
              {(card.note_title || card.section_title) && (
                <p className="text-xs leading-relaxed text-muted-foreground">
                  {[card.note_title, card.section_title].filter(Boolean).join(' · ')}
                </p>
              )}
              <h3 className="whitespace-pre-wrap text-base leading-snug font-semibold text-foreground sm:text-lg sm:leading-relaxed">
                {card.front}
              </h3>
              {card.source_kind === 'image_occlusion' && (image ? (
                <div className="flex justify-center">
                  <div className="relative inline-block max-w-full overflow-hidden rounded-xl border border-[var(--surface-hairline)] bg-[var(--surface-panel)]">
                    <img
                      src={image}
                      alt="遮挡卡截图"
                      className="block max-h-[min(38vh,340px)] w-auto max-w-full object-contain"
                      referrerPolicy="no-referrer"
                    />
                    {(card.occlusions ?? []).map((rect, i) => session.revealed[rect.id] === true ? null : (
                      <button
                        type="button"
                        key={rect.id}
                        aria-label={`揭开遮挡 ${i + 1}`}
                        onClick={() => setSession(prev => toggleSessionOcclusion(prev, rect.id))}
                        className="absolute grid place-content-center overflow-hidden rounded-sm bg-slate-800/95 text-xs font-medium text-white shadow-sm ring-1 ring-white/20 transition-transform hover:scale-[1.02]"
                        style={{ left: rect.x * 100 + '%', top: rect.y * 100 + '%', width: rect.w * 100 + '%', height: rect.h * 100 + '%' }}
                      >
                        {i + 1}
                      </button>
                    ))}
                  </div>
                </div>
              ) : <p className="text-xs text-muted-foreground">截图暂不可用，请查看原笔记。</p>)}
              {card.options && card.options.length > 0 && (
                <div className="space-y-2">
                  {card.options.map(option => {
                    const correct = session.flipped && option.key === card.correct_key
                    const wrong = session.flipped && !correct && option.key === session.picked
                    const dimmed = session.flipped && !correct && !wrong
                    return (
                      <button
                        type="button"
                        key={option.key}
                        disabled={session.flipped}
                        onClick={() => setSession(prev => pickSessionQuizOption(prev, option.key))}
                        className={`block w-full rounded-xl border px-3.5 py-2.5 text-left leading-relaxed transition-colors ${
                          correct
                            ? 'border-green-500/60 bg-green-500/12 font-medium text-foreground'
                            : wrong
                              ? 'border-red-500/60 bg-red-500/12 text-foreground'
                              : dimmed
                                ? 'border-[var(--surface-hairline)] opacity-55'
                                : 'border-[var(--surface-border)] hover:border-[var(--surface-border-strong)] hover:bg-[var(--surface-hover)]'
                        }`}
                      >
                        <span>{option.key} · {option.text}</span>
                        {correct && <span className="ml-2 text-xs text-green-600 dark:text-green-400">✓ 正确答案</span>}
                        {wrong && <span className="ml-2 text-xs text-red-600 dark:text-red-400">× 你的选择</span>}
                      </button>
                    )
                  })}
                </div>
              )}
              {session.flipped && (
                <div className="rounded-xl border border-[var(--surface-hairline)] bg-[var(--surface-panel)]/70 p-4 text-sm leading-relaxed">
                  <p className="whitespace-pre-wrap text-foreground">{card.back || '请根据回忆情况评分。'}</p>
                </div>
              )}
            </article>
          )}
        </div>
        {phase === 'ready' && card && (
          <div className={`grid shrink-0 gap-2 ${session.flipped ? 'grid-cols-2 sm:grid-cols-4' : 'grid-cols-1'}`}>
            {session.flipped ? ratings.map(rating => (
              <button
                type="button"
                key={rating}
                disabled={saving}
                className="flex flex-col items-center justify-center rounded-2xl border border-[var(--surface-border)] bg-[var(--surface-panel)]/80 px-3 py-2 text-xs transition-colors hover:border-[var(--surface-border-strong)] hover:bg-[var(--surface-hover)] disabled:opacity-50"
                style={rating === 3 ? {
                  borderColor: 'color-mix(in srgb, var(--reading-accent, var(--primary)) 45%, var(--surface-border))',
                  background: 'color-mix(in srgb, var(--reading-accent, var(--primary)) 12%, var(--surface-panel))',
                } : undefined}
                onClick={() => void submit(rating)}
              >
                <span className="block font-semibold text-foreground">{rating} · {names[rating - 1]}</span>
                <span className="mt-0.5 block text-[11px] text-muted-foreground">{card.fsrs?.rating_previews?.[String(rating)]?.label ?? '—'}</span>
              </button>
            )) : (
              <button
                type="button"
                onClick={() => setSession(flipFlashcardSession)}
                className="flex min-h-11 items-center justify-center rounded-2xl border px-4 py-2 text-sm font-medium transition-colors hover:brightness-105"
                style={{
                  color: accent,
                  borderColor: 'color-mix(in srgb, var(--reading-accent, var(--primary)) 45%, var(--surface-border))',
                  background: 'color-mix(in srgb, var(--reading-accent, var(--primary)) 12%, var(--surface-panel))',
                }}
              >
                翻面 · 空格
              </button>
            )}
          </div>
        )}
      </DialogContent>
    </Dialog>
  )
}
