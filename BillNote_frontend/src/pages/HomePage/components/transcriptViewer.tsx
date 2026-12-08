'use client'

import { useTaskStore } from '@/store/taskStore'
import { usePlaybackClockStore } from '@/store/playbackClockStore'
import {
  findSegmentIndexForTime,
  formatMediaTime,
  hasTranslatedCaptions,
  hasUntranslatedCaptions,
  isForeignTranscript,
} from '@/utils/mediaTranscriptSync'
import { useVirtualizer } from '@tanstack/react-virtual'
import { memo, useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { ChevronDown, ChevronUp, Languages, Loader2, Play, RefreshCw, ScrollText, Search, X } from 'lucide-react'
import { cn } from '@/lib/utils'

interface Segment {
  start: number
  end: number
  text: string
  translated_text?: string
  speaker?: string
}

const EMPTY_SEGMENTS: Segment[] = []

function renderHighlightedText(text: string, normalizedQuery: string): ReactNode {
  if (!normalizedQuery || !text) return text
  const lower = text.toLowerCase()
  const qLen = normalizedQuery.length
  const parts: ReactNode[] = []
  let cursor = 0
  let hit = lower.indexOf(normalizedQuery, cursor)
  if (hit < 0) return text
  while (hit >= 0) {
    if (hit > cursor) {
      parts.push(text.slice(cursor, hit))
    }
    parts.push(
      <mark
        key={hit}
        className="rounded-[3px] bg-[color-mix(in_oklab,var(--reading-accent,var(--primary))_24%,transparent)] px-[2px] text-inherit"
      >
        {text.slice(hit, hit + qLen)}
      </mark>,
    )
    cursor = hit + qLen
    hit = lower.indexOf(normalizedQuery, cursor)
  }
  if (cursor < text.length) {
    parts.push(text.slice(cursor))
  }
  return parts
}

interface TranscriptSegmentRowProps {
  index: number
  segment: Segment
  isActive: boolean
  isFocusedMatch: boolean
  showTranslation: boolean
  normalizedQuery: string
  onSelect: (index: number, start: number) => void
}

const TranscriptSegmentRow = memo(function TranscriptSegmentRow({
  index,
  segment,
  isActive,
  isFocusedMatch,
  showTranslation,
  normalizedQuery,
  onSelect,
}: TranscriptSegmentRowProps) {
  return (
    <button
      type="button"
      data-transcript-start={segment.start}
      data-transcript-end={segment.end}
      data-transcript-active={isActive ? 'true' : undefined}
      aria-pressed={isActive}
      className={cn(
        'group flex w-full items-start gap-2.5 rounded-lg px-2.5 py-2 text-left transition-colors hover:bg-[var(--surface-hover)] focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-[var(--primary)]',
        (isActive || isFocusedMatch) && 'bg-[color-mix(in_oklab,var(--reading-accent,var(--primary))_11%,transparent)] ring-1 ring-[color-mix(in_oklab,var(--reading-accent,var(--primary))_24%,transparent)]',
      )}
      onClick={() => onSelect(index, segment.start)}
    >
      <span className={cn(
        'mt-0.5 w-11 shrink-0 font-mono text-[11px] tabular-nums text-muted-foreground',
        (isActive || isFocusedMatch) && 'font-semibold text-[var(--reading-accent,var(--primary))]',
      )}>
        {formatMediaTime(segment.start)}
      </span>
      <span className="min-w-0 flex-1 text-[13px] leading-relaxed text-foreground">
        {segment.speaker && (
          <span className="mr-1.5 rounded bg-muted px-1.5 py-0.5 text-[11px] font-medium text-foreground">
            {renderHighlightedText(segment.speaker, normalizedQuery)}
          </span>
        )}
        {showTranslation && segment.translated_text ? (
          <>
            <span className="block">{renderHighlightedText(segment.translated_text, normalizedQuery)}</span>
            <span className="mt-0.5 block text-[11.5px] leading-snug text-muted-foreground">
              {renderHighlightedText(segment.text, normalizedQuery)}
            </span>
          </>
        ) : (
          renderHighlightedText(segment.text, normalizedQuery)
        )}
      </span>
    </button>
  )
})

const TranscriptViewer = ({
  onClose,
  highlightTime,
  taskId,
  mediaAvailable = false,
  playerOpen = false,
  translatingCaptions = false,
  onTranslateCaptions,
  onSeekTime,
  onTogglePlayer,
}: {
  onClose?: () => void
  highlightTime?: number | null
  taskId?: string
  baseURL?: string
  mediaAvailable?: boolean
  playerOpen?: boolean
  translatingCaptions?: boolean
  onTranslateCaptions?: (options?: { force?: boolean }) => void | Promise<void>
  onSeekTime?: (seconds: number) => void
  onTogglePlayer?: () => void
}) => {
  const currentTaskId = useTaskStore(state => state.currentTaskId)
  const resolvedTaskId = taskId || currentTaskId
  const task = useTaskStore(state => state.tasks.find(item => item.id === resolvedTaskId) || null)
  const [activeSegment, setActiveSegment] = useState<number | null>(null)
  const [showTranslation, setShowTranslation] = useState(true)
  const [query, setQuery] = useState('')
  const [matchCursor, setMatchCursor] = useState(0)
  const scrollContainerRef = useRef<HTMLDivElement | null>(null)
  const searchInputRef = useRef<HTMLInputElement | null>(null)
  const lastScrolledIdxRef = useRef<number | null>(null)

  useEffect(() => {
    setActiveSegment(null)
    setQuery('')
    setMatchCursor(0)
    lastScrolledIdxRef.current = null
  }, [resolvedTaskId])

  const segments: Segment[] = task?.transcript?.segments ?? EMPTY_SEGMENTS
  const hasTranslation = useMemo(() => hasTranslatedCaptions(segments), [segments])
  const hasUntranslated = useMemo(() => hasUntranslatedCaptions(segments), [segments])
  const needsTranslation = useMemo(() => !hasTranslation && isForeignTranscript(segments), [hasTranslation, segments])

  const normalizedQuery = query.trim().toLowerCase()
  const matchedIndices = useMemo(() => {
    if (!normalizedQuery) return []
    const hits: number[] = []
    for (let i = 0; i < segments.length; i += 1) {
      const seg = segments[i]
      if (
        (seg.text && seg.text.toLowerCase().includes(normalizedQuery))
        || (seg.translated_text && seg.translated_text.toLowerCase().includes(normalizedQuery))
        || (seg.speaker && seg.speaker.toLowerCase().includes(normalizedQuery))
      ) {
        hits.push(i)
      }
    }
    return hits
  }, [segments, normalizedQuery])

  useEffect(() => {
    setMatchCursor(0)
  }, [normalizedQuery])

  const visibleIndices = useMemo(
    () => (normalizedQuery ? matchedIndices : segments.map((_, idx) => idx)),
    [normalizedQuery, matchedIndices, segments],
  )

  const rowVirtualizer = useVirtualizer({
    count: visibleIndices.length,
    getScrollElement: () => scrollContainerRef.current,
    estimateSize: () => (showTranslation && hasTranslation ? 68 : 44),
    overscan: 8,
    gap: 4,
    initialRect: { width: 320, height: 640 },
    getItemKey: (virtualIndex) => visibleIndices[virtualIndex] ?? virtualIndex,
  })

  const scrollToSegmentIndex = useCallback((segIdx: number, align: 'auto' | 'center' = 'auto') => {
    const visiblePos = normalizedQuery ? visibleIndices.indexOf(segIdx) : segIdx
    if (visiblePos < 0 || visiblePos >= visibleIndices.length) return
    rowVirtualizer.scrollToIndex(visiblePos, { align })
  }, [normalizedQuery, visibleIndices, rowVirtualizer])

  const focusMatchAt = useCallback((nextCursor: number) => {
    if (!matchedIndices.length) return
    const wrapped = ((nextCursor % matchedIndices.length) + matchedIndices.length) % matchedIndices.length
    setMatchCursor(wrapped)
    const segIdx = matchedIndices[wrapped]
    setActiveSegment(segIdx)
    lastScrolledIdxRef.current = segIdx
    requestAnimationFrame(() => {
      scrollToSegmentIndex(segIdx, 'center')
    })
  }, [matchedIndices, scrollToSegmentIndex])

  // 响应外部显式跳转时间点（点击笔记时间戳或引用跳转）
  useEffect(() => {
    if (highlightTime == null) return
    const matchedIndex = findSegmentIndexForTime(segments, highlightTime)
    if (matchedIndex >= 0) {
      setActiveSegment(matchedIndex)
      lastScrolledIdxRef.current = matchedIndex
      scrollToSegmentIndex(matchedIndex, 'center')
    }
  }, [highlightTime, segments, scrollToSegmentIndex])

  // 使用瞬态订阅监听播放时钟，仅在命中段落真正切换时触发状态更新与滚动，避免播放期每秒全量重渲染
  useEffect(() => {
    const syncPlayback = (seconds: number | null) => {
      if (seconds == null) return
      const matchedIndex = findSegmentIndexForTime(segments, seconds)
      if (matchedIndex >= 0 && matchedIndex !== lastScrolledIdxRef.current) {
        setActiveSegment(matchedIndex)
        lastScrolledIdxRef.current = matchedIndex
        if (!normalizedQuery) {
          scrollToSegmentIndex(matchedIndex, 'auto')
        }
      }
    }
    syncPlayback(usePlaybackClockStore.getState().seconds)
    return usePlaybackClockStore.subscribe((state, prevState) => {
      if (state.seconds !== prevState.seconds) {
        syncPlayback(state.seconds)
      }
    })
  }, [segments, normalizedQuery, scrollToSegmentIndex])

  const handleSegmentClick = useCallback((index: number, start: number) => {
    setActiveSegment(index)
    lastScrolledIdxRef.current = index
    scrollToSegmentIndex(index, 'auto')
    onSeekTime?.(start)
  }, [scrollToSegmentIndex, onSeekTime])

  const totalDuration = segments.length > 0 ? formatMediaTime(segments[segments.length - 1]?.end || 0) : ''

  return (
    <aside className="transcript-viewer select-text flex h-full min-h-0 w-full flex-col bg-[var(--surface-page)]" aria-label="原文参照">
      <header className="reading-chat-header">
        <ScrollText size={14} strokeWidth={1.6} aria-hidden="true" />
        <strong className="text-[13px]">原文参照</strong>
        {segments.length > 0 && (
          <span className="ml-1 text-[11px] text-muted-foreground tabular-nums">
            {segments.length} 段 · {totalDuration}
          </span>
        )}
        <div className="flex-1" />
        {(hasTranslation || (needsTranslation && onTranslateCaptions)) && (
          <button
            type="button"
            disabled={translatingCaptions}
            aria-pressed={hasTranslation ? showTranslation : undefined}
            title={
              translatingCaptions
                ? '正在翻译字幕…'
                : hasTranslation
                  ? (showTranslation ? '隐藏中文译文' : '显示中文译文')
                  : '翻译外语字幕为中文'
            }
            aria-label={
              translatingCaptions
                ? '正在翻译字幕'
                : hasTranslation
                  ? (showTranslation ? '隐藏中文译文' : '显示中文译文')
                  : '翻译外语字幕为中文'
            }
            onClick={(event) => {
              if (event.shiftKey && onTranslateCaptions) {
                void onTranslateCaptions({ force: true })
                return
              }
              if (hasTranslation) {
                setShowTranslation(prev => !prev)
              } else if (onTranslateCaptions) {
                void onTranslateCaptions()
              }
            }}
          >
            {translatingCaptions ? (
              <Loader2 size={13} className="animate-spin" aria-hidden="true" />
            ) : (
              <Languages size={13} strokeWidth={1.7} aria-hidden="true" />
            )}
          </button>
        )}
        {hasTranslation && onTranslateCaptions && (
          <button
            type="button"
            disabled={translatingCaptions}
            title={
              translatingCaptions
                ? '正在重新翻译字幕…'
                : hasUntranslated
                  ? '补译缺失字幕（Shift+点击强制重译全部）'
                  : '重新翻译全部字幕'
            }
            aria-label={hasUntranslated ? '补译缺失字幕' : '重新翻译全部字幕'}
            onClick={(event) => {
              if (hasUntranslated && !event.shiftKey) {
                void onTranslateCaptions({ force: false })
              } else {
                void onTranslateCaptions({ force: true })
              }
            }}
          >
            <RefreshCw size={12.5} strokeWidth={1.7} className={translatingCaptions ? 'animate-spin' : ''} aria-hidden="true" />
          </button>
        )}
        {mediaAvailable && onTogglePlayer && (
          <button
            type="button"
            aria-pressed={playerOpen}
            title={playerOpen ? '收起原声回看条' : '展开原声回看条'}
            aria-label={playerOpen ? '收起原声回看条' : '展开原声回看条'}
            onClick={onTogglePlayer}
          >
            <Play size={13} strokeWidth={1.7} aria-hidden="true" />
          </button>
        )}
        {onClose && (
          <button type="button" onClick={onClose} title="关闭原文参照" aria-label="关闭原文参照">
            <X size={15} strokeWidth={1.6} aria-hidden="true" />
          </button>
        )}
      </header>
      {!segments.length ? (
        <div className="flex flex-1 items-center justify-center p-4 text-xs text-muted-foreground">暂无转写内容</div>
      ) : (
        <>
          <div className="flex items-center gap-1.5 border-b border-[var(--surface-hairline)] px-2.5 py-2">
            <div className="relative flex min-w-0 flex-1 items-center">
              <Search size={13} strokeWidth={1.7} className="pointer-events-none absolute left-2.5 text-muted-foreground" aria-hidden="true" />
              <input
                ref={searchInputRef}
                type="search"
                value={query}
                onChange={event => setQuery(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === 'Escape' && query) {
                    event.preventDefault()
                    setQuery('')
                    return
                  }
                  if (event.key === 'Enter' && matchedIndices.length > 0) {
                    event.preventDefault()
                    focusMatchAt(event.shiftKey ? matchCursor - 1 : matchCursor + 1)
                  }
                }}
                aria-label="搜索原文或译文"
                placeholder="搜索原文或译文…"
                className="h-7 w-full rounded-md border border-[var(--surface-border)] bg-[var(--surface-raised)] pl-7 pr-7 text-[12px] text-foreground placeholder:text-muted-foreground/80 focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-[var(--primary)]"
              />
              {query && (
                <button
                  type="button"
                  aria-label="清空搜索"
                  title="清空"
                  onClick={() => {
                    setQuery('')
                    searchInputRef.current?.focus()
                  }}
                  className="absolute right-1.5 inline-flex h-5 w-5 items-center justify-center rounded text-muted-foreground hover:bg-[var(--surface-hover)] hover:text-foreground"
                >
                  <X size={12} strokeWidth={1.7} aria-hidden="true" />
                </button>
              )}
            </div>
            {normalizedQuery && (
              <div className="flex shrink-0 items-center gap-0.5">
                <span className="px-1 text-[11px] tabular-nums text-muted-foreground" aria-live="polite">
                  {matchedIndices.length > 0 ? `${Math.min(matchCursor + 1, matchedIndices.length)} / ${matchedIndices.length}` : '0 / 0'}
                </span>
                <button
                  type="button"
                  disabled={matchedIndices.length === 0}
                  aria-label="上一条匹配"
                  title="上一条（Shift+Enter）"
                  onClick={() => focusMatchAt(matchCursor - 1)}
                  className="inline-flex h-6 w-6 items-center justify-center rounded text-muted-foreground hover:bg-[var(--surface-hover)] hover:text-foreground disabled:opacity-35"
                >
                  <ChevronUp size={13} strokeWidth={1.7} aria-hidden="true" />
                </button>
                <button
                  type="button"
                  disabled={matchedIndices.length === 0}
                  aria-label="下一条匹配"
                  title="下一条（Enter）"
                  onClick={() => focusMatchAt(matchCursor + 1)}
                  className="inline-flex h-6 w-6 items-center justify-center rounded text-muted-foreground hover:bg-[var(--surface-hover)] hover:text-foreground disabled:opacity-35"
                >
                  <ChevronDown size={13} strokeWidth={1.7} aria-hidden="true" />
                </button>
              </div>
            )}
          </div>
          <div ref={scrollContainerRef} className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-2 py-2">
            {normalizedQuery && visibleIndices.length === 0 ? (
              <div className="flex h-32 items-center justify-center text-xs text-muted-foreground">未找到匹配语句</div>
            ) : (
              <div
                className="relative w-full"
                style={{ height: `${rowVirtualizer.getTotalSize()}px` }}
              >
                {rowVirtualizer.getVirtualItems().map((virtualRow) => {
                  const index = visibleIndices[virtualRow.index]
                  const segment = segments[index]
                  if (!segment) return null
                  const isActive = activeSegment === index
                  const isFocusedMatch = normalizedQuery !== '' && matchedIndices[matchCursor] === index
                  return (
                    <div
                      key={virtualRow.key}
                      data-index={virtualRow.index}
                      ref={rowVirtualizer.measureElement}
                      className="absolute left-0 top-0 w-full"
                      style={{ transform: `translateY(${virtualRow.start}px)` }}
                    >
                      <TranscriptSegmentRow
                        index={index}
                        segment={segment}
                        isActive={isActive}
                        isFocusedMatch={isFocusedMatch}
                        showTranslation={showTranslation}
                        normalizedQuery={normalizedQuery}
                        onSelect={handleSegmentClick}
                      />
                    </div>
                  )
                })}
              </div>
            )}
          </div>
        </>
      )}
    </aside>
  )
}

export default TranscriptViewer
