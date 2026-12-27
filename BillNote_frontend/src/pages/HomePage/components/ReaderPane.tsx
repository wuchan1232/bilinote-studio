import { ReactNode, memo, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { ArrowUp, ChevronDown, ListTree, Minimize, RotateCcw, X } from 'lucide-react'
import ChoiceSelect from '@/components/ChoiceSelect'
import { useInterfaceStore } from '@/store/interfaceStore'
import { useLibraryStore } from '@/store/libraryStore'
import { readingLabels } from '@/utils/readingStatus'
import { scrollToChapter } from '@/utils/noteOutline'
import { findReadingAnchor, isTopReadingPosition, parseReadingPosition, trackReadingPosition, type ReadingPosition } from '@/utils/readingPosition'
import { prepareReadingRestore } from '@/utils/prepareReadingRestore'
import type { LearningStatus } from '@/services/noteLibrary'
import { useReaderToolbar, useToolbarFocusGroup, useWorkspaceTopbar } from '@/layouts/WorkspaceTopbarContext'
import '@/layouts/topbar.css'
import './reader.css'
import ReadingOutline from './ReadingOutline'
import ReadingOutlineRail from './ReadingOutlineRail'
import { attachReaderPan } from '@/utils/readerPan'
import { freezeReaderWidth } from '@/utils/freezeReaderWidth'
import ReaderDisplayMenu from './ReaderDisplayMenu'
import { ReaderSkeleton } from '@/components/skeletons'
import { READER_SETTINGS_KEY, savedReaderSettings } from '@/utils/readerSettings'

const MemoizedOutline = memo(ReadingOutline)
const MemoizedOutlineRail = memo(ReadingOutlineRail)

interface Props {
  taskId: string
  versionId: string
  content: string
  title: string
  /** 独立顶栏（专注阅读）里的编辑、听要点 */
  actions?: ReactNode
  /** 从思维导图切回来：不论是否开启自动恢复，都回到离开的位置 */
  resume?: boolean
  children: ReactNode
}

const RESUME_AUTO_DOCK_MS = 4500
const END_AUTO_DISMISS_MS = 4500
const END_LEAVE_ANIMATION_MS = 220
function readJSON(key: string) {
  try { return JSON.parse(localStorage.getItem(key) || 'null') } catch { return null }
}
function fingerprint(text: string) {
  let hash = 2166136261
  for (let i = 0; i < text.length; i++) hash = Math.imul(hash ^ text.charCodeAt(i), 16777619)
  return (hash >>> 0).toString(36)
}

function collectAnchorBlocks(root: HTMLElement): HTMLElement[] {
  const structured = root.querySelector('.structured-note-shell')
  if (structured) {
    return Array.from(
      structured.querySelectorAll<HTMLElement>(
        '.note-sec-head, .note-p, .note-table-wrap, .flow-chain, .note-screenshot-figure, .quiz-anchor-slot',
      ),
    )
  }
  return Array.from(root.querySelectorAll<HTMLElement>('.markdown-body > *'))
}

export default function ReaderPane({ taskId, versionId, content, title, actions, resume = false, children }: Props) {
  const readerToolbar = useReaderToolbar()
  const workspaceTopbar = useWorkspaceTopbar()
  const reducedMotion = useInterfaceStore(state => state.reducedMotion)
  const scrollBehavior = useCallback((): ScrollBehavior => reducedMotion || window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth', [reducedMotion])
  const readingStatus = useLibraryStore(state => state.entries[taskId]?.learning_status || 'unread')
  const libraryReady = useLibraryStore(state => state.loadState === 'ready')
  const libraryMutating = useLibraryStore(state => state.isMutating)
  const updateEntries = useLibraryStore(state => state.updateEntries)
  const startReading = useLibraryStore(state => state.startReading)
  const autoAttempted = useRef(false)
  const [statusBusy, setStatusBusy] = useState(false)
  const [statusError, setStatusError] = useState(false)
  const [reachedEnd, setReachedEnd] = useState(false)
  const [endDismissed, setEndDismissed] = useState(false)
  const [endLeaving, setEndLeaving] = useState(false)
  const [endPaused, setEndPaused] = useState(false)
  const [showBackToTop, setShowBackToTop] = useState(false)
  const statusDisabled = !libraryReady || libraryMutating || statusBusy
  const changeReadingStatus = async (status: LearningStatus) => {
    if (statusDisabled) return
    autoAttempted.current = true
    setStatusBusy(true)
    setStatusError(false)
    try {
      await updateEntries([taskId], { learning_status: status })
      if (status === 'unread') {
        setEndLeaving(false)
        setEndDismissed(true)
      }
    } catch { setStatusError(true) } finally { setStatusBusy(false) }
  }

  const layoutRef = useRef<HTMLDivElement>(null)
  const viewport = useRef<HTMLDivElement>(null)
  const article = useRef<HTMLDivElement>(null)
  const fallbackToolbarRef = useRef<HTMLDivElement | null>(null)
  const [outlineOverlay, setOutlineOverlay] = useState(false)
  const anchorRef = useRef<{ element: HTMLElement; offset: number } | null>(null)
  const lastArticleWidthRef = useRef(0)
  const anchorTimerRef = useRef<number | undefined>(undefined)
  const [fontSize, setFontSize] = useState(() => savedReaderSettings().fontSize)
  const [wide, setWide] = useState(() => savedReaderSettings().wide)
  const [focus, setFocus] = useState(false)
  const [progress, setProgress] = useState(0)
  const [savedProgress, setSavedProgress] = useState(0)
  const [resumeDocked, setResumeDocked] = useState(false)
  const [resumePaused, setResumePaused] = useState(false)
  const savedPosition = useRef<ReadingPosition | null>(null)
  const positionTracker = useRef<ReturnType<typeof trackReadingPosition> | null>(null)
  const [storageError, setStorageError] = useState(false)
  const [headings, setHeadings] = useState<{
    id: string; text: string; level: number; time?: number
    times?: number[]; ranges?: { start: number; end: number }[]; annoTimes?: number[]
    element: HTMLElement
  }[]>([])
  const headingNodes = useRef<HTMLElement[]>([])
  const [outlineOpen, setOutlineOpen] = useState(false)
  const [outlineAnimate, setOutlineAnimate] = useState(false)
  const outlineTrigger = useRef<HTMLButtonElement>(null)
  const outlineShell = useRef<HTMLDivElement>(null)
  const outlineFocus = useRef(false)
  // 面板关闭时不随滚动重绘
  const outlineProgress = useRef(0)
  if (outlineOpen) outlineProgress.current = progress
  const toggleOutline = useCallback((open: boolean) => {
    outlineFocus.current = open || Boolean(outlineShell.current?.contains(document.activeElement))
    if (!outlineOverlay && open !== outlineOpen) {
      freezeReaderWidth({
        bodyEl: article.current,
        viewportEl: viewport.current,
        transitionEl: viewport.current,
        properties: ['padding-left'],
        fallbackMs: 270,
      })
    }
    setOutlineAnimate(true)
    if (open) workspaceTopbar?.closeSidebar?.()
    setOutlineOpen(open)
  }, [outlineOpen, outlineOverlay, workspaceTopbar])
  // 按钮在面板打开后不可用，焦点随之进出面板
  useLayoutEffect(() => {
    if (!outlineFocus.current) return
    outlineFocus.current = false
    const target = outlineOpen ? outlineShell.current?.querySelector<HTMLButtonElement>('.reading-outline-header button') : outlineTrigger.current
    target?.focus({ preventScroll: true })
  }, [outlineOpen])
  const closeOutline = useCallback(() => toggleOutline(false), [toggleOutline])
  useEffect(() => {
    const onCloseOutline = () => setOutlineOpen(false)
    window.addEventListener('bilinote-close-outline', onCloseOutline)
    return () => window.removeEventListener('bilinote-close-outline', onCloseOutline)
  }, [])
  const jumpToHeading = useCallback((id: string) => {
    const target = headingNodes.current.find(element => element.id === id)
    if (target) scrollToChapter(target, scrollBehavior())
  }, [scrollBehavior])
  const jumpFromOutline = useCallback((id: string) => {
    jumpToHeading(id)
    if (window.matchMedia('(max-width: 760px)').matches) toggleOutline(false)
  }, [jumpToHeading, toggleOutline])
  const [activeHeading, setActiveHeading] = useState('')
  const refreshActiveHeading = useCallback(() => {
    const element = viewport.current
    if (!element?.clientHeight) return
    const nodes = headingNodes.current
    if (!nodes.length) { setActiveHeading(''); return }
    const vpRect = element.getBoundingClientRect()
    const maxScroll = element.scrollHeight - element.clientHeight
    // When scrolled to the bottom of a note whose final section is shorter than the viewport,
    // activate the last visible heading instead of getting stuck on the previous one.
    if (maxScroll > 16 && maxScroll - element.scrollTop <= 16) {
      const last = nodes[nodes.length - 1]
      if (last.getBoundingClientRect().top < vpRect.bottom) {
        setActiveHeading(last.id || '')
        return
      }
    }
    const top = vpRect.top + Math.min(vpRect.height * 0.16, 84)
    const current = nodes[Math.max(0, findReadingAnchor(nodes, top))]?.id || ''
    setActiveHeading(current)
  }, [])
  const readingKey = useMemo(() => `bilinote-reader-v1:${taskId}:${versionId}:${fingerprint(content)}`, [taskId, versionId, content])
  const resumeRef = useRef(resume)
  const openingPosition = useMemo(() => {
    if (!resumeRef.current && !useInterfaceStore.getState().restoreReadingPosition) return null
    const saved = parseReadingPosition(readJSON(readingKey))
    return isTopReadingPosition(saved) ? null : saved
  }, [readingKey])
  const [readyKey, setReadyKey] = useState<string | null>(null)
  const opening = Boolean(openingPosition) && readyKey !== readingKey
  const characterCount = useMemo(() => content.replace(/!\[[^\]]*\]\([^)]*\)/g, '').replace(/\s/g, '').length, [content])
  const minutes = Math.max(1, Math.ceil(characterCount / 500))

  const useExternalToolbar = Boolean(readerToolbar) && !focus
  useLayoutEffect(() => {
    if (!readerToolbar) return
    readerToolbar.setHasReaderToolbar(!focus)
    return () => readerToolbar.setHasReaderToolbar(false)
  }, [readerToolbar, focus])
  useToolbarFocusGroup(fallbackToolbarRef, !useExternalToolbar)

  useEffect(() => {
    try { localStorage.setItem(READER_SETTINGS_KEY, JSON.stringify({ fontSize, wide })) } catch { setStorageError(true) }
  }, [fontSize, wide])

  const trackedKey = useRef('')
  useLayoutEffect(() => {
    const element = viewport.current
    const body = article.current
    if (!element || !body) return
    // 阅读页没有重建而键变了，说明刚保存过正文：停在原处，并把阅读位置带到新版本。
    const previousKey = trackedKey.current
    const continued = Boolean(previousKey) && previousKey !== readingKey
    trackedKey.current = readingKey
    const saved = parseReadingPosition(readJSON(continued ? previousKey : readingKey))
    if (continued) {
      if (saved) try { localStorage.setItem(readingKey, JSON.stringify(saved)) } catch { setStorageError(true) }
    }
    const autoRestore = !continued && (resumeRef.current || useInterfaceStore.getState().restoreReadingPosition)
    savedPosition.current = saved
    if (!continued) {
      setSavedProgress(autoRestore ? 0 : saved?.progress || 0)
      setResumeDocked(false)
      setResumePaused(false)
    }
    const tracker = trackReadingPosition(element, body, {
      saved, autoRestore, keepScroll: continued,
      onProgress: next => {
        setProgress(next)
        setShowBackToTop((element.scrollHeight - element.clientHeight) > 80 && element.scrollTop > 140)
      },
      onSave: position => { try { localStorage.setItem(readingKey, JSON.stringify(position)) } catch { setStorageError(true) } },
    })
    positionTracker.current = tracker
    const stopPreparing = openingPosition ? prepareReadingRestore(element, body, tracker.refresh, () => {
      refreshActiveHeading()
      setReadyKey(readingKey)
    }) : undefined
    return () => { stopPreparing?.(); tracker.dispose(); positionTracker.current = null }
  }, [readingKey, openingPosition, refreshActiveHeading])

  useLayoutEffect(() => {
    if (viewport.current) return attachReaderPan(viewport.current)
  }, [readingKey])

  const captureAnchor = useCallback(() => {
    const element = viewport.current
    const body = article.current
    if (!element || !body || !element.clientHeight) return
    if (element.scrollTop <= 4) {
      anchorRef.current = null
      return
    }
    const blocks = collectAnchorBlocks(body)
    if (!blocks.length) return
    const vpRect = element.getBoundingClientRect()
    const focusY = vpRect.top + Math.min(vpRect.height * 0.32, 220)
    const target = blocks[Math.max(0, findReadingAnchor(blocks, focusY))]
    if (!target) return
    anchorRef.current = {
      element: target,
      offset: target.getBoundingClientRect().top - vpRect.top,
    }
  }, [])

  const userInteractedRef = useRef(false)
  const handleViewportScroll = useCallback(() => {
    const element = viewport.current
    if (!element) return
    const max = element.scrollHeight - element.clientHeight
    setShowBackToTop(max > 80 && element.scrollTop > 140)
    // Only refresh the reading anchor when layout width is steady, never mid-reflow.
    const bodyWidth = article.current?.clientWidth || element.clientWidth
    if (Math.abs(bodyWidth - lastArticleWidthRef.current) <= 0.5) {
      window.clearTimeout(anchorTimerRef.current)
      anchorTimerRef.current = window.setTimeout(captureAnchor, 60)
    }
    if (element.clientHeight === 0 || max <= 0) return
    if (max > 40 && max - element.scrollTop <= 8) setReachedEnd(true)
    if (!userInteractedRef.current || element.scrollTop <= 0) return
    const state = useLibraryStore.getState()
    if (autoAttempted.current || state.loadState !== 'ready' || (state.entries[taskId]?.learning_status || 'unread') !== 'unread') return
    autoAttempted.current = true
    void startReading(taskId).catch(() => setStatusError(true))
  }, [taskId, startReading, captureAnchor])

  useLayoutEffect(() => {
    const element = viewport.current
    const body = article.current
    const layout = layoutRef.current
    if (!element || !body) return
    lastArticleWidthRef.current = body.clientWidth || element.clientWidth
    anchorRef.current = null

    const onResize = () => {
      if (layout) {
        if (window.matchMedia('(max-width: 760px)').matches) {
          setOutlineOverlay(true)
        } else if (layout.clientWidth >= 1040) {
          setOutlineOverlay(false)
        } else {
          const contentLeft = body.getBoundingClientRect().left + 20 - layout.getBoundingClientRect().left
          setOutlineOverlay(contentLeft < 10 + 268 + 8)
        }
      }
      const nextWidth = body.clientWidth || element.clientWidth
      if (!lastArticleWidthRef.current) {
        lastArticleWidthRef.current = nextWidth
        return
      }
      if (Math.abs(nextWidth - lastArticleWidthRef.current) <= 0.5) return
      lastArticleWidthRef.current = nextWidth
      const anchor = anchorRef.current
      if (opening || element.scrollTop <= 4 || !anchor?.element.isConnected) return
      const vpTop = element.getBoundingClientRect().top
      const delta = (anchor.element.getBoundingClientRect().top - vpTop) - anchor.offset
      if (Math.abs(delta) > 0.5) {
        const max = Math.max(0, element.scrollHeight - element.clientHeight)
        element.scrollTop = Math.max(0, Math.min(max, element.scrollTop + delta))
      }
    }

    onResize()
    const observer = new ResizeObserver(onResize)
    observer.observe(element)
    observer.observe(body)
    if (layout) observer.observe(layout)

    const snapshotBeforeAction = () => {
      const w = body.clientWidth || element.clientWidth
      if (Math.abs(w - lastArticleWidthRef.current) <= 0.5) captureAnchor()
    }
    // Fallback for external/unsized images loaded above the current reading block:
    // keep the visible paragraph pinned instead of jumping downward.
    const onMediaLoad = (event: Event) => {
      const target = event.target
      if (!(target instanceof HTMLImageElement)) return
      if (target.dataset.sized === 'true' || target.dataset.restoreIgnore === 'true') return
      const anchor = anchorRef.current
      if (opening || element.scrollTop <= 4 || !anchor?.element.isConnected) return
      const relation = target.compareDocumentPosition(anchor.element)
      if (!(relation & Node.DOCUMENT_POSITION_FOLLOWING)) return
      const vpTop = element.getBoundingClientRect().top
      const delta = (anchor.element.getBoundingClientRect().top - vpTop) - anchor.offset
      if (Math.abs(delta) > 0.5) {
        const max = Math.max(0, element.scrollHeight - element.clientHeight)
        element.scrollTop = Math.max(0, Math.min(max, element.scrollTop + delta))
      }
    }
    if (!opening && element.scrollTop > 4) captureAnchor()
    element.addEventListener('load', onMediaLoad, true)
    window.addEventListener('pointerdown', snapshotBeforeAction, true)
    window.addEventListener('keydown', snapshotBeforeAction, true)
    return () => {
      observer.disconnect()
      window.clearTimeout(anchorTimerRef.current)
      element.removeEventListener('load', onMediaLoad, true)
      window.removeEventListener('pointerdown', snapshotBeforeAction, true)
      window.removeEventListener('keydown', snapshotBeforeAction, true)
    }
  }, [readingKey, opening, headings.length, captureAnchor])

  useEffect(() => {
    if (!outlineOpen || !outlineOverlay) return
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') toggleOutline(false)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [outlineOpen, outlineOverlay, toggleOutline])

  useEffect(() => {
    const element = viewport.current
    if (!element) return
    autoAttempted.current = false
    userInteractedRef.current = false
    setReachedEnd(false)
    setEndDismissed(false)
    setEndLeaving(false)
    setEndPaused(false)
    setStatusError(false)
    setShowBackToTop(false)
    const markGesture = () => { userInteractedRef.current = true }
    element.addEventListener('wheel', markGesture, { passive: true })
    element.addEventListener('touchmove', markGesture, { passive: true })
    element.addEventListener('pointerdown', markGesture, { passive: true })
    element.addEventListener('keydown', markGesture)
    return () => {
      element.removeEventListener('wheel', markGesture)
      element.removeEventListener('touchmove', markGesture)
      element.removeEventListener('pointerdown', markGesture)
      element.removeEventListener('keydown', markGesture)
    }
  }, [taskId])

  useLayoutEffect(() => {
    setOutlineAnimate(false)
    headingNodes.current = Array.from(article.current?.querySelectorAll<HTMLElement>('.markdown-body [data-note-heading]') || [])
    const parseNums = (raw?: string) => raw ? raw.split(',').map(Number).filter(Number.isFinite) : undefined
    const parseRanges = (raw?: string) => {
      if (!raw) return undefined
      try {
        const parsed = JSON.parse(raw)
        return Array.isArray(parsed) ? parsed : undefined
      } catch {
        return undefined
      }
    }
    setHeadings(headingNodes.current.map(element => ({
      id: element.id, text: element.dataset.noteLabel || element.textContent || '未命名章节', level: Number(element.tagName.slice(1)),
      time: element.dataset.noteTime ? Number(element.dataset.noteTime) : undefined,
      times: parseNums(element.dataset.noteTimes),
      ranges: parseRanges(element.dataset.noteRanges),
      annoTimes: parseNums(element.dataset.noteAnnoTimes),
      element,
    })))
  }, [readingKey])

  useLayoutEffect(() => {
    // When heading discovery expands the left rail from 0px to 50px before first paint,
    // re-apply the saved anchor at the final article width so later image loads cannot shift scrollTop.
    if (headings.length > 0) positionTracker.current?.refresh()
  }, [readingKey, headings.length])

  useLayoutEffect(() => {
    const element = viewport.current
    if (!element) return
    let frame = 0
    let jumping = false
    let settleTimer: ReturnType<typeof setTimeout> | undefined
    const update = () => {
      frame = 0
      if (jumping) return
      refreshActiveHeading()
    }
    const finishJump = () => { jumping = false; clearTimeout(settleTimer) }
    const schedule = () => {
      if (jumping) {
        clearTimeout(settleTimer)
        settleTimer = setTimeout(finishJump, 180)
      } else if (!frame) frame = requestAnimationFrame(update)
    }
    const jump = (event: Event) => {
      const id = (event as CustomEvent<{ id?: string }>).detail?.id
      if (!id || !headings.some(heading => heading.id === id)) return
      jumping = true
      setActiveHeading(id)
      clearTimeout(settleTimer)
      settleTimer = setTimeout(finishJump, 180)
    }
    const interruptJump = () => { finishJump(); schedule() }
    const keyScroll = (event: KeyboardEvent) => {
      if (['ArrowUp', 'ArrowDown', 'PageUp', 'PageDown', 'Home', 'End', ' '].includes(event.key)) interruptJump()
    }
    update()
    const geometry = new ResizeObserver(update)
    geometry.observe(element)
    if (article.current) geometry.observe(article.current)
    element.addEventListener('scroll', schedule, { passive: true })
    element.addEventListener('note-chapter-jump', jump)
    element.addEventListener('scrollend', finishJump)
    element.addEventListener('wheel', interruptJump, { passive: true })
    element.addEventListener('touchmove', interruptJump, { passive: true })
    element.addEventListener('pointerdown', interruptJump)
    element.addEventListener('keydown', keyScroll)
    element.addEventListener('load', schedule, true)
    window.addEventListener('resize', schedule)
    return () => {
      geometry.disconnect()
      cancelAnimationFrame(frame); clearTimeout(settleTimer)
      element.removeEventListener('scroll', schedule); element.removeEventListener('note-chapter-jump', jump)
      element.removeEventListener('scrollend', finishJump); element.removeEventListener('wheel', interruptJump)
      element.removeEventListener('touchmove', interruptJump); element.removeEventListener('pointerdown', interruptJump)
      element.removeEventListener('keydown', keyScroll); element.removeEventListener('load', schedule, true)
      window.removeEventListener('resize', schedule)
    }
  }, [headings, outlineOpen, fontSize, wide, refreshActiveHeading])

  useEffect(() => {
    if (!focus) return
    const escape = (event: KeyboardEvent) => { if (event.key === 'Escape') setFocus(false) }
    window.addEventListener('keydown', escape)
    return () => window.removeEventListener('keydown', escape)
  }, [focus])

  const showResumePill = savedProgress > 0.02
  const showEndPill = reachedEnd && !endDismissed && readingStatus !== 'done'
  const resumePercent = Math.round(savedProgress * 100)

  const dismissResumePill = useCallback(() => {
    setSavedProgress(0)
    setResumeDocked(false)
    setResumePaused(false)
  }, [])

  const expandResumePill = useCallback(() => {
    setResumeDocked(false)
    setResumePaused(false)
  }, [])

  const dismissEndPill = useCallback(() => {
    setEndLeaving(false)
    setEndPaused(false)
    setEndDismissed(true)
  }, [])

  useEffect(() => {
    if (!showResumePill || resumeDocked || resumePaused) return
    const timer = window.setTimeout(() => setResumeDocked(true), RESUME_AUTO_DOCK_MS)
    return () => window.clearTimeout(timer)
  }, [showResumePill, resumeDocked, resumePaused])

  useEffect(() => {
    if (!showEndPill || endPaused || endLeaving) return
    const timer = window.setTimeout(() => {
      if (reducedMotion || window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
        setEndDismissed(true)
      } else {
        setEndLeaving(true)
      }
    }, END_AUTO_DISMISS_MS)
    return () => window.clearTimeout(timer)
  }, [showEndPill, endPaused, endLeaving, reducedMotion])

  useEffect(() => {
    if (!endLeaving) return
    const timer = window.setTimeout(() => {
      setEndLeaving(false)
      setEndDismissed(true)
    }, END_LEAVE_ANIMATION_MS)
    return () => window.clearTimeout(timer)
  }, [endLeaving])

  const statusChoice = (
    <ChoiceSelect
      label="阅读状态"
      disabled={statusDisabled}
      value={readingStatus}
      onChange={value => void changeReadingStatus(value as LearningStatus)}
      className="reader-status-choice"
      options={Object.entries(readingLabels).map(([value, label]) => ({ value, label }))}
    />
  )

  const displayMenu = <ReaderDisplayMenu fontSize={fontSize} onFontSize={setFontSize} wide={wide} onWide={setWide} onFocus={() => setFocus(true)} />

  return (
    <section
      aria-label="笔记阅读器"
      aria-busy={opening}
      data-reader-opening={opening}
      className={focus ? 'fixed inset-3 z-40 flex min-h-0 flex-col overflow-hidden rounded-2xl border border-border bg-background shadow-2xl' : 'relative flex min-h-0 min-w-0 flex-1 flex-col'}
    >
      {opening && <div className="reader-opening"><ReaderSkeleton source={false} /></div>}
      {useExternalToolbar ? (
        <>
          {readerToolbar?.statusSlot && createPortal(statusChoice, readerToolbar.statusSlot)}
          {readerToolbar?.toolbarSlot && createPortal(displayMenu, readerToolbar.toolbarSlot)}
        </>
      ) : (
        <header className="workspace-topbar workspace-topbar--standalone">
          <div className="workspace-tab" title={title}><span>{title}</span></div>
          <div className="workspace-topbar-left">{statusChoice}</div>
          <div
            ref={fallbackToolbarRef}
            role="toolbar"
            {...({ focusgroup: 'toolbar wrap' } as Record<string, string>)}
            aria-label="阅读工具栏"
            className="workspace-topbar-toolbar ml-auto"
          >
            {actions}
            {focus ? (
              <button type="button" className="workspace-topbar-btn" title="退出专注阅读（Esc）" aria-label="退出专注阅读" onClick={() => setFocus(false)}>
                <Minimize className="h-4 w-4" aria-hidden="true" />
                <span className="topbar-btn-label">退出专注</span>
              </button>
            ) : displayMenu}
          </div>
        </header>
      )}
      {statusError && <p role="alert" className="shrink-0 px-4 py-1.5 text-xs text-destructive">阅读状态保存失败，请重试</p>}
      {storageError && <p className="shrink-0 px-4 py-1 text-xs text-amber-600">本地存储不可用，阅读进度可能无法保留</p>}
      <div ref={layoutRef} className="reader-content-layout" data-reduced-motion={reducedMotion} aria-hidden={opening} inert={opening}>
        <div className={`reading-navigation ${outlineOpen ? 'is-open' : ''} ${headings.length ? '' : 'is-empty'}`} data-animate={outlineAnimate} data-outline-overlay={outlineOverlay ? 'true' : undefined}>
          <div className="reading-navigation-rail" aria-hidden={outlineOpen} inert={outlineOpen}>
            <button ref={outlineTrigger} type="button" className="reader-outline-button" aria-expanded={outlineOpen} title="目录" aria-label="目录" onClick={() => toggleOutline(true)}>
              <ListTree className="h-4 w-4" aria-hidden="true" />
            </button>
            <MemoizedOutlineRail key={readingKey} active={!outlineOpen && !opening} taskId={taskId} legacyKey={readingKey} headings={headings} activeId={outlineOpen ? '' : activeHeading} onJump={jumpToHeading} />
          </div>
          <div ref={outlineShell} className={`reading-outline-shell ${outlineOpen ? 'is-open' : ''}`} aria-hidden={!outlineOpen} inert={!outlineOpen}>
            <MemoizedOutline key={readingKey} headings={headings} activeId={outlineOpen ? activeHeading : ''} progress={outlineProgress.current} minutes={minutes} onClose={closeOutline} onJump={jumpFromOutline} />
          </div>
        </div>
        <div ref={viewport} data-testid="reader-viewport" tabIndex={0} aria-label="笔记正文" onScroll={handleViewportScroll} onPointerDown={() => { if (outlineOpen && outlineOverlay) toggleOutline(false) }} className="reader-viewport min-h-0 min-w-0 flex-1 overflow-auto overscroll-contain">
          <div ref={article} className={`reader-body mx-auto w-full px-4 pt-6 pb-16 ${wide ? '' : 'max-w-[860px]'}`} style={{ fontSize }}>{children}</div>
        </div>
        {showResumePill && (
          <div className={`reader-resume-dock ${resumeDocked ? 'is-docked' : 'is-expanded'}`}>
            <button
              type="button"
              className="reader-resume-tab"
              aria-label={`展开上次阅读进度（上次读到 ${resumePercent}%）`}
              aria-expanded={!resumeDocked}
              title={`上次读到 ${resumePercent}% · 点击展开`}
              aria-hidden={!resumeDocked}
              inert={!resumeDocked}
              onClick={expandResumePill}
            >
              <ChevronDown className="reader-resume-tab-icon" aria-hidden="true" />
            </button>
            <div
              className="reader-float-pill reader-float-pill--top reader-float-pill--resume"
              role="status"
              aria-hidden={resumeDocked}
              inert={resumeDocked}
              onPointerEnter={() => setResumePaused(true)}
              onPointerLeave={() => setResumePaused(false)}
              onFocus={() => setResumePaused(true)}
              onBlur={event => {
                if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setResumePaused(false)
              }}
            >
              <span className="reader-float-pill-text">上次读到 {resumePercent}%</span>
              <button
                type="button"
                className="reader-float-pill-action"
                onClick={() => {
                  if (savedPosition.current) positionTracker.current?.resume(savedPosition.current)
                  dismissResumePill()
                }}
              >
                继续阅读
              </button>
              <button
                type="button"
                className="reader-float-pill-icon"
                aria-label="清除阅读位置"
                title="清除阅读位置"
                onClick={() => {
                  try {
                    localStorage.removeItem(readingKey)
                    savedPosition.current = null
                    dismissResumePill()
                    positionTracker.current?.reset()
                  } catch {
                    setStorageError(true)
                  }
                }}
              >
                <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
              <button type="button" className="reader-float-pill-icon" aria-label="关闭提示" title="关闭" onClick={dismissResumePill}>
                <X className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
            </div>
          </div>
        )}
        {showEndPill && (
          <div
            className={`reader-float-pill reader-float-pill--bottom ${endLeaving ? 'is-leaving' : ''}`}
            role="status"
            onPointerEnter={() => { setEndPaused(true); setEndLeaving(false) }}
            onPointerLeave={() => setEndPaused(false)}
            onFocus={() => { setEndPaused(true); setEndLeaving(false) }}
            onBlur={event => {
              if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setEndPaused(false)
            }}
          >
            <span className="reader-float-pill-text">已到文末</span>
            <button type="button" className="reader-float-pill-action" disabled={statusDisabled} onClick={() => void changeReadingStatus('done')}>
              确认读完
            </button>
            <button type="button" className="reader-float-pill-icon" aria-label="暂不标记" title="暂不" onClick={dismissEndPill}>
              <X className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          </div>
        )}
        <button
          type="button"
          className={`reader-back-to-top ${showBackToTop ? 'is-visible' : ''}`}
          aria-label="回到顶部"
          title="回到顶部"
          tabIndex={showBackToTop ? 0 : -1}
          aria-hidden={!showBackToTop}
          onClick={() => {
            anchorRef.current = null
            viewport.current?.dispatchEvent(new Event('note-chapter-jump'))
            viewport.current?.scrollTo({ top: 0, behavior: scrollBehavior() })
          }}
        >
          <ArrowUp className="h-4 w-4" aria-hidden="true" />
        </button>
      </div>
    </section>
  )
}
