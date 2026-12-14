import { lazy, Suspense, memo, useCallback, useEffect, useId, useMemo, useRef, useState } from 'react'
import type { UserAnnotationRecord } from '@/services/note'
import {
  buildOriginTimeUrl,
  type InlineSpan,
  type StructuredBlock,
  type StructuredNoteDocument,
} from '@/types/structuredNote'
import {
  deleteBlock,
  deleteTakeaway,
  insertParagraphAfter,
  updateBlock,
  updateSectionTitle,
  updateTakeaway,
} from '@/utils/structuredNoteEdit'
import { UserNoteGlyph } from './AnnotationIcons'
import AnnotationPopover, { type PopoverEntry } from './AnnotationPopover'
import type { InlineEditTarget } from './BlockInlineEditor'
import HoverBubble, { type HoverBubbleHandle } from './HoverBubble'
import type { QuizAnswerPayload, QuizAskPayload } from './MorphingQuizCapsule'
import NoteSection from './NoteSection'
import './structured-note.css'
import type { OcclusionTarget } from '@/components/ImageOcclusionDialog'

const ImageOcclusionDialog = lazy(() => import('@/components/ImageOcclusionDialog'))

export interface StructuredFocusAnchor {
  sectionId?: string
  quizId?: string
  annotationId?: string
  nonce: number
}

interface Props {
  taskId?: string
  archived?: boolean
  doc: StructuredNoteDocument
  baseURL: string
  resourceBase?: string
  videoUrl?: string
  platform?: string
  videoId?: string
  checklistScopeKey?: string
  initialQuizAnswers?: Record<string, string>
  userAnnotations?: UserAnnotationRecord[]
  focusAnchor?: StructuredFocusAnchor | null
  onJumpTime?: (seconds: number, originUrl: string | null) => void
  onAskAssistant: (payload: QuizAskPayload) => void
  onAnswerQuiz?: (payload: QuizAnswerPayload) => void
  onRefineSection?: (sectionId: string) => void
  onEditUserAnnotation?: (annotationId: string, payload: { title: string; detail: string }) => Promise<void> | void
  onDeleteUserAnnotation?: (annotationId: string) => Promise<void> | void
  onSaveDocument?: (nextDoc: StructuredNoteDocument) => Promise<void> | void
  editMode?: boolean
}

const EMPTY_CHECKED_MAP: Readonly<Record<string, boolean>> = {}
const EMPTY_BLOCK_USER_ANNOS: ReadonlyMap<string, readonly UserAnnotationRecord[]> = new Map()
const EMPTY_USER_ANNOS: readonly UserAnnotationRecord[] = []

function readChecklistStorage(scopeKey?: string): Record<string, boolean> {
  if (!scopeKey || typeof window === 'undefined') return {}
  try {
    const raw = window.localStorage.getItem(`bilinote-checklist:${scopeKey}`)
    if (!raw) return {}
    const parsed = JSON.parse(raw)
    if (parsed && typeof parsed === 'object') return parsed as Record<string, boolean>
  } catch {
    // Ignore storage read failures in restricted contexts.
  }
  return {}
}

function partitionCheckedBySection(flat: Record<string, boolean>): Record<string, Record<string, boolean>> {
  const bySection: Record<string, Record<string, boolean>> = {}
  for (const [key, val] of Object.entries(flat)) {
    const colonIdx = key.indexOf(':')
    if (colonIdx <= 0) continue
    const secId = key.slice(0, colonIdx)
    if (!bySection[secId]) bySection[secId] = {}
    bySection[secId][key] = val
  }
  return bySection
}

function StructuredNoteReader({
  taskId,
  archived,
  doc,
  baseURL,
  resourceBase,
  videoUrl,
  platform,
  videoId,
  checklistScopeKey,
  initialQuizAnswers,
  userAnnotations = EMPTY_USER_ANNOS as UserAnnotationRecord[],
  focusAnchor,
  onJumpTime,
  onAskAssistant,
  onAnswerQuiz,
  onRefineSection,
  onEditUserAnnotation,
  onDeleteUserAnnotation,
  onSaveDocument,
  editMode = false,
}: Props) {
  const effectivePlatform = doc.platform || platform
  const effectiveVideoId = doc.video_id || videoId
  const effectiveSourceUrl = doc.source_url || videoUrl
  const instanceId = useId()
  const [occlusionTarget, setOcclusionTarget] = useState<OcclusionTarget | null>(null)
  const openOcclusion = useCallback((payload: Omit<OcclusionTarget, 'taskId'>) => {
    if (taskId && !archived) setOcclusionTarget({ ...payload, taskId })
  }, [taskId, archived])

  const [activeAnnoKey, setActiveAnnoKey] = useState<string | null>(null)
  const [expandedQuizId, setExpandedQuizId] = useState<string | null>(null)
  const [activeEditTarget, setActiveEditTarget] = useState<InlineEditTarget | null>(null)
  const [savingEdit, setSavingEdit] = useState(false)
  const [checkedBySection, setCheckedBySection] = useState<Record<string, Record<string, boolean>>>(() =>
    partitionCheckedBySection(readChecklistStorage(checklistScopeKey)),
  )

  const stageRef = useRef<HTMLDivElement>(null)
  const hoverBubbleRef = useRef<HoverBubbleHandle>(null)
  const activeDotRef = useRef<HTMLElement | null>(null)
  const pointerPressingAnnoRef = useRef(false)
  const activeAnnoKeyRef = useRef<string | null>(activeAnnoKey)
  activeAnnoKeyRef.current = activeAnnoKey

  const jumpMetaRef = useRef({ effectivePlatform, effectiveVideoId, effectiveSourceUrl, onJumpTime })
  jumpMetaRef.current = { effectivePlatform, effectiveVideoId, effectiveSourceUrl, onJumpTime }

  const onRefineSectionRef = useRef(onRefineSection)
  onRefineSectionRef.current = onRefineSection
  const hasRefineSection = Boolean(onRefineSection)

  const docRef = useRef(doc)
  docRef.current = doc
  const onSaveDocumentRef = useRef(onSaveDocument)
  onSaveDocumentRef.current = onSaveDocument
  const canEdit = Boolean(onSaveDocument && editMode)
  const activeEditTargetRef = useRef<InlineEditTarget | null>(activeEditTarget)
  activeEditTargetRef.current = activeEditTarget

  useEffect(() => {
    if (!editMode) setActiveEditTarget(null)
  }, [editMode])

  const onAskAssistantRef = useRef(onAskAssistant)
  onAskAssistantRef.current = onAskAssistant

  const onAnswerQuizRef = useRef(onAnswerQuiz)
  onAnswerQuizRef.current = onAnswerQuiz
  const hasAnswerQuiz = Boolean(onAnswerQuiz)

  useEffect(() => {
    setCheckedBySection(partitionCheckedBySection(readChecklistStorage(checklistScopeKey)))
  }, [checklistScopeKey])

  const toggleChecklistItem = useCallback(
    (sectionId: string, itemKey: string, currentChecked: boolean) => {
      setCheckedBySection(prev => {
        const nextSection = { ...(prev[sectionId] || {}), [itemKey]: !currentChecked }
        const nextAll = { ...prev, [sectionId]: nextSection }
        if (checklistScopeKey && typeof window !== 'undefined') {
          try {
            const flat: Record<string, boolean> = {}
            for (const secMap of Object.values(nextAll)) {
              Object.assign(flat, secMap)
            }
            window.localStorage.setItem(`bilinote-checklist:${checklistScopeKey}`, JSON.stringify(flat))
          } catch {
            // Keep in-memory state when storage quota is unavailable.
          }
        }
        return nextAll
      })
    },
    [checklistScopeKey],
  )

  // 预计算每节 blockCounter 起始序号与合法 blockId，保证拆分后生成的 note-block-s-N 与原逻辑逐字一致
  const sectionLayoutMeta = useMemo(() => {
    const startCounters: number[] = []
    const sectionIds: string[] = []
    const validSectionIds = new Set<string>()
    const blockToSection = new Map<string, string>()

    let counter = 0
    doc.sections.forEach((sec, idx) => {
      const secId = sec.id || `sec-${idx + 1}`
      sectionIds.push(secId)
      validSectionIds.add(secId)
      startCounters.push(counter)

      blockToSection.set(`note-block-s-${counter++}`, secId)
      ;(sec.core_takeaways || []).forEach(() => {
        blockToSection.set(`note-block-s-${counter++}`, secId)
      })
      ;(sec.blocks || []).forEach(blk => {
        const bid = `note-block-s-${counter++}`
        if (blk.type === 'checklist' && !(blk.items || []).length) return
        if (blk.type === 'screenshot' && !blk.image_url) return
        blockToSection.set(bid, secId)
      })
    })
    return { startCounters, sectionIds, validSectionIds, blockToSection }
  }, [doc.sections])

  const annotationMap = useMemo(() => {
    const map = new Map<string, PopoverEntry>()
    doc.sections.forEach((sec, sIdx) => {
      const secId = sec.id || `sec-${sIdx + 1}`
      ;(sec.annotations || []).forEach(item => {
        map.set(`${secId}:${item.id}`, { mode: 'ai', data: { sectionId: secId, sectionTitle: sec.title, item } })
      })
    })
    userAnnotations.forEach(item => {
      map.set(`user:${item.id}`, { mode: 'user', data: item })
    })
    return map
  }, [doc.sections, userAnnotations])

  const userAnnotationsByPlacement = useMemo(() => {
    const bySectionBlocks = new Map<string, Map<string, UserAnnotationRecord[]>>()
    const bySection = new Map<string, UserAnnotationRecord[]>()
    const userKeyToSection = new Map<string, string>()
    const orphan: UserAnnotationRecord[] = []

    for (const item of userAnnotations) {
      const blockSecId = item.block_id ? sectionLayoutMeta.blockToSection.get(item.block_id) : undefined
      if (item.block_id && blockSecId) {
        let blkMap = bySectionBlocks.get(blockSecId)
        if (!blkMap) {
          blkMap = new Map<string, UserAnnotationRecord[]>()
          bySectionBlocks.set(blockSecId, blkMap)
        }
        const list = blkMap.get(item.block_id) || []
        list.push(item)
        blkMap.set(item.block_id, list)
        userKeyToSection.set(`user:${item.id}`, blockSecId)
      } else if (item.section_id && sectionLayoutMeta.validSectionIds.has(item.section_id)) {
        const list = bySection.get(item.section_id) || []
        list.push(item)
        bySection.set(item.section_id, list)
        userKeyToSection.set(`user:${item.id}`, item.section_id)
      } else {
        orphan.push(item)
      }
    }
    return { bySectionBlocks, bySection, userKeyToSection, orphan }
  }, [sectionLayoutMeta, userAnnotations])

  const activeEntry = activeAnnoKey ? annotationMap.get(activeAnnoKey) || null : null

  useEffect(() => {
    activeDotRef.current = null
    setActiveAnnoKey(null)
    setExpandedQuizId(null)
    setActiveEditTarget(null)
    hoverBubbleRef.current?.reset()
  }, [doc])

  useEffect(() => {
    if (!activeAnnoKey && !expandedQuizId) return
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setActiveAnnoKey(null)
        setExpandedQuizId(null)
      }
    }
    const handleOutsidePointerDown = (event: PointerEvent) => {
      const target = event.target as Element | null
      if (!target) return
      if (activeAnnoKey && !target.closest('.apple-popover, .anno-dot')) {
        setActiveAnnoKey(null)
      }
      if (expandedQuizId && !target.closest('.morph-quiz')) {
        setExpandedQuizId(null)
      }
    }
    window.addEventListener('keydown', handleKeyDown)
    document.addEventListener('pointerdown', handleOutsidePointerDown, true)
    return () => {
      window.removeEventListener('keydown', handleKeyDown)
      document.removeEventListener('pointerdown', handleOutsidePointerDown, true)
    }
  }, [activeAnnoKey, expandedQuizId])

  const handleAnnoMouseDown = useCallback(() => {
    pointerPressingAnnoRef.current = true
    hoverBubbleRef.current?.hide()
  }, [])

  const handleAnnoMouseUp = useCallback(() => {
    pointerPressingAnnoRef.current = false
  }, [])

  const handleAnnoHoverShow = useCallback((dotEl: HTMLElement, hint: string, key: string) => {
    if (activeAnnoKeyRef.current === key || pointerPressingAnnoRef.current) return
    hoverBubbleRef.current?.show(dotEl, hint, key)
  }, [])

  const handleAnnoHoverHide = useCallback(() => {
    pointerPressingAnnoRef.current = false
    hoverBubbleRef.current?.hide()
  }, [])

  const handleAnnoSelect = useCallback((key: string, dotEl?: HTMLElement | null) => {
    pointerPressingAnnoRef.current = false
    setExpandedQuizId(null)
    hoverBubbleRef.current?.hide()
    if (activeAnnoKeyRef.current === key) {
      activeDotRef.current = null
      setActiveAnnoKey(null)
      return
    }
    activeDotRef.current = dotEl ?? null
    setActiveAnnoKey(key)
  }, [])

  const handleClosePopover = useCallback(() => {
    activeDotRef.current = null
    setActiveAnnoKey(null)
  }, [])

  const handleTriggerTimeJump = useCallback((seconds: number) => {
    const { effectivePlatform: p, effectiveVideoId: v, effectiveSourceUrl: u, onJumpTime: cb } = jumpMetaRef.current
    const url = buildOriginTimeUrl(p, v, u, seconds)
    if (cb) {
      cb(seconds, url)
    } else if (url) {
      window.open(url, '_blank', 'noopener,noreferrer')
    }
  }, [])

  const handleQuizExpandedChange = useCallback((sectionId: string, next: boolean) => {
    if (next) {
      activeDotRef.current = null
      setActiveAnnoKey(null)
      setExpandedQuizId(sectionId)
    } else {
      setExpandedQuizId(current => (current === sectionId ? null : current))
    }
  }, [])

  const handleAskAssistant = useCallback((payload: QuizAskPayload) => {
    onAskAssistantRef.current(payload)
  }, [])

  const handleAnswerQuiz = useCallback((payload: QuizAnswerPayload) => {
    onAnswerQuizRef.current?.(payload)
  }, [])

  const handleRefineSection = useCallback((sectionId: string) => {
    onRefineSectionRef.current?.(sectionId)
  }, [])

  const handleStartEdit = useCallback((target: InlineEditTarget) => {
    activeDotRef.current = null
    setActiveAnnoKey(null)
    setExpandedQuizId(null)
    setActiveEditTarget(target)
  }, [])

  const handleCancelEdit = useCallback(() => {
    setActiveEditTarget(null)
  }, [])

  const commitDocument = useCallback(async (nextDoc: StructuredNoteDocument) => {
    const save = onSaveDocumentRef.current
    if (!save) return
    setSavingEdit(true)
    try {
      await save(nextDoc)
      setActiveEditTarget(null)
    } finally {
      setSavingEdit(false)
    }
  }, [])

  const handleSaveEdit = useCallback(
    async (
      result:
        | { kind: 'title'; title: string }
        | { kind: 'takeaway'; spans: InlineSpan[] }
        | { kind: 'block'; block: StructuredBlock }
        | { kind: 'insert_paragraph'; spans: InlineSpan[] },
    ) => {
      const target = activeEditTargetRef.current
      if (!target) return
      const current = docRef.current
      let nextDoc = current
      if (target.kind === 'title' && result.kind === 'title') {
        nextDoc = updateSectionTitle(current, target.sectionIndex, result.title)
      } else if (target.kind === 'takeaway' && result.kind === 'takeaway') {
        nextDoc = updateTakeaway(current, target.sectionIndex, target.takeawayIndex, result.spans)
      } else if (target.kind === 'block' && result.kind === 'block') {
        nextDoc = updateBlock(current, target.sectionIndex, target.blockIndex, () => result.block)
      } else if (target.kind === 'insert_paragraph' && result.kind === 'insert_paragraph') {
        nextDoc = insertParagraphAfter(current, target.sectionIndex, target.afterBlockIndex, result.spans)
      }
      if (nextDoc === current) {
        setActiveEditTarget(null)
        return
      }
      await commitDocument(nextDoc)
    },
    [commitDocument],
  )

  const handleDeleteTakeaway = useCallback(
    (sectionIndex: number, takeawayIndex: number) => {
      const current = docRef.current
      const nextDoc = deleteTakeaway(current, sectionIndex, takeawayIndex)
      if (nextDoc !== current) void commitDocument(nextDoc)
    },
    [commitDocument],
  )

  const handleDeleteBlock = useCallback(
    (sectionIndex: number, blockIndex: number) => {
      const current = docRef.current
      const nextDoc = deleteBlock(current, sectionIndex, blockIndex)
      if (nextDoc !== current) void commitDocument(nextDoc)
    },
    [commitDocument],
  )

  // 响应复习本/全文搜索的跨路由精准锚点定位，自动滚动并触发 1.6s 动态强调色柔光脉冲
  useEffect(() => {
    if (!focusAnchor) return
    const stage = stageRef.current
    if (!stage) return

    const timer = window.setTimeout(() => {
      let targetEl: HTMLElement | null = null
      const annoKey = focusAnchor.sectionId && focusAnchor.annotationId
        ? `${focusAnchor.sectionId}:${focusAnchor.annotationId}`
        : null

      if (annoKey) {
        targetEl = stage.querySelector<HTMLElement>(`[data-anno-id="${CSS.escape(annoKey)}"]`)
      } else if (focusAnchor.annotationId) {
        targetEl = stage.querySelector<HTMLElement>(`[data-annotation-id="${CSS.escape(focusAnchor.annotationId)}"]`)
      } else if (focusAnchor.quizId) {
        targetEl = stage.querySelector<HTMLElement>(`[data-quiz-id="${CSS.escape(focusAnchor.quizId)}"]`)
      } else if (focusAnchor.sectionId) {
        targetEl = stage.querySelector<HTMLElement>(`[data-section-id="${CSS.escape(focusAnchor.sectionId)}"]`)
      }

      if (!targetEl) return
      const reduced = document.documentElement.dataset.reducedMotion === 'true'
        || window.matchMedia('(prefers-reduced-motion: reduce)').matches
      targetEl.scrollIntoView({ behavior: reduced ? 'auto' : 'smooth', block: 'center' })

      const highlightNode = targetEl.closest<HTMLElement>('.reading-block, .note-quiz-anchor, .note-section') || targetEl
      highlightNode.classList.remove('anchor-pulse-highlight')
      void highlightNode.offsetWidth
      highlightNode.classList.add('anchor-pulse-highlight')
      window.setTimeout(() => highlightNode.classList.remove('anchor-pulse-highlight'), 1650)

      if (focusAnchor.annotationId) {
        const key = targetEl.dataset.annoId || annoKey
        if (key && annotationMap.has(key)) {
          setExpandedQuizId(null)
          activeDotRef.current = targetEl
          setActiveAnnoKey(key)
        }
      } else if (focusAnchor.quizId) {
        activeDotRef.current = null
        setActiveAnnoKey(null)
        setExpandedQuizId(focusAnchor.quizId)
      }
    }, 80)

    return () => window.clearTimeout(timer)
  }, [focusAnchor, annotationMap])

  const activeUserAnnoSection = activeAnnoKey ? userAnnotationsByPlacement.userKeyToSection.get(activeAnnoKey) : undefined

  return (
    <div className={`structured-note-shell${canEdit ? ' is-edit-mode' : ''}`}>
      <div
        className="stage-wrap"
        ref={stageRef}
        onClick={() => {
          if (activeAnnoKeyRef.current) {
            activeDotRef.current = null
            setActiveAnnoKey(null)
          }
          setExpandedQuizId(null)
        }}
      >
        <div className="main-column">
          {doc.sections.map((section, sIdx) => {
            const sectionId = sectionLayoutMeta.sectionIds[sIdx]
            const sectionActiveAnnoKey =
              activeAnnoKey &&
              (activeAnnoKey.startsWith(`${sectionId}:`) || activeUserAnnoSection === sectionId)
                ? activeAnnoKey
                : null

            return (
              <NoteSection
                key={sectionId}
                onCreateImageOcclusion={taskId && !archived ? openOcclusion : undefined}
                section={section}
                sectionIndex={sIdx}
                sectionId={sectionId}
                startBlockIndex={sectionLayoutMeta.startCounters[sIdx]}
                instanceId={instanceId}
                baseURL={baseURL}
                resourceBase={resourceBase}
                activeAnnoKey={sectionActiveAnnoKey}
                quizExpanded={expandedQuizId === sectionId}
                initialQuizPickedKey={initialQuizAnswers?.[sectionId] ?? null}
                sectionCheckedMap={checkedBySection[sectionId] ?? EMPTY_CHECKED_MAP}
                blockUserAnnos={userAnnotationsByPlacement.bySectionBlocks.get(sectionId) ?? EMPTY_BLOCK_USER_ANNOS}
                sectionUserAnnos={userAnnotationsByPlacement.bySection.get(sectionId) ?? EMPTY_USER_ANNOS}
                onAnnoMouseDown={handleAnnoMouseDown}
                onAnnoMouseUp={handleAnnoMouseUp}
                onAnnoHoverShow={handleAnnoHoverShow}
                onAnnoHoverHide={handleAnnoHoverHide}
                onAnnoSelect={handleAnnoSelect}
                onTriggerTimeJump={handleTriggerTimeJump}
                onToggleChecklistItem={toggleChecklistItem}
                onQuizExpandedChange={handleQuizExpandedChange}
                onAskAssistant={handleAskAssistant}
                onAnswerQuiz={hasAnswerQuiz ? handleAnswerQuiz : undefined}
                onRefineSection={hasRefineSection ? handleRefineSection : undefined}
                canEdit={canEdit}
                activeEditTarget={activeEditTarget && activeEditTarget.sectionIndex === sIdx ? activeEditTarget : null}
                savingEdit={savingEdit}
                onStartEdit={canEdit ? handleStartEdit : undefined}
                onSaveEdit={canEdit ? handleSaveEdit : undefined}
                onCancelEdit={canEdit ? handleCancelEdit : undefined}
                onDeleteTakeaway={canEdit ? handleDeleteTakeaway : undefined}
                onDeleteBlock={canEdit ? handleDeleteBlock : undefined}
              />
            )
          })}
          {userAnnotationsByPlacement.orphan.length > 0 && (
            <div className="section-user-annos" aria-label="其他个人批注">
              <span className="section-user-annos-label">个人批注</span>
              {userAnnotationsByPlacement.orphan.map(anno => {
                const annoKey = `user:${anno.id}`
                const isOpen = activeAnnoKey === annoKey
                const labelPrefix = anno.source === 'assistant' ? '助手沉淀批注' : '个人批注'
                return (
                  <button
                    key={`ua-orphan-${anno.id}`}
                    type="button"
                    className={`anno-dot is-user${anno.source === 'assistant' ? ' is-assistant' : ''}${isOpen ? ' is-open' : ''}`}
                    data-anno-id={annoKey}
                    data-annotation-id={anno.id}
                    aria-label={`查看${labelPrefix}：${anno.title}`}
                    aria-expanded={isOpen}
                    onMouseDown={handleAnnoMouseDown}
                    onMouseUp={handleAnnoMouseUp}
                    onMouseEnter={e => handleAnnoHoverShow(e.currentTarget, `${labelPrefix} · ${anno.title}`, annoKey)}
                    onMouseLeave={handleAnnoHoverHide}
                    onFocus={e => handleAnnoHoverShow(e.currentTarget, `${labelPrefix} · ${anno.title}`, annoKey)}
                    onBlur={handleAnnoHoverHide}
                    onClick={e => {
                      e.stopPropagation()
                      handleAnnoSelect(annoKey, e.currentTarget)
                    }}
                  >
                    <UserNoteGlyph source={anno.source} />
                  </button>
                )
              })}
            </div>
          )}
        </div>

        {occlusionTarget && occlusionTarget.taskId === taskId && !archived && (
          <Suspense fallback={null}>
            <ImageOcclusionDialog target={occlusionTarget} onClose={() => setOcclusionTarget(null)} />
          </Suspense>
        )}
        <HoverBubble ref={hoverBubbleRef} stageRef={stageRef} />

        <AnnotationPopover
          stageRef={stageRef}
          activeAnnoKey={activeAnnoKey}
          activeEntry={activeEntry}
          activeDotRef={activeDotRef}
          docIdentity={doc}
          onClose={handleClosePopover}
          onTriggerTimeJump={handleTriggerTimeJump}
          onEditUserAnnotation={onEditUserAnnotation}
          onDeleteUserAnnotation={onDeleteUserAnnotation}
        />
      </div>
    </div>
  )
}

export default memo(StructuredNoteReader)
