import { lazy, useRef, Suspense, useState, useEffect, useMemo, useCallback, memo, FC, type RefObject } from 'react'
import { preloadable } from '@/utils/preloadable'
import { useSourceNavigationStore } from '@/store/sourceNavigationStore'
import { usePlaybackClockStore } from '@/store/playbackClockStore'
import { resolveQuoteTargets } from '@/utils/quoteSource'
import { resolveSearchTarget, scrollToSearchMatch } from '@/utils/searchLocation'
import { Play, Sparkles, Loader2, Link2, ListOrdered } from 'lucide-react'
import { toast } from 'react-hot-toast'
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import {
  createUserAnnotation,
  deleteUserAnnotation,
  fillNoteGap,
  getNoteLearningState,
  getNoteMediaInfo,
  noteMediaStreamUrl,
  relinkNoteMedia,
  updateNoteContent,
  updateNoteLearningState,
  updateUserAnnotation,
  upgradeNoteStructured,
  type NoteMediaInfo,
  type UserAnnotationRecord,
} from '@/services/note'
import { findSegmentIndexForTime, resolveOnlineVideoEmbed, resolveTimestampAction } from '@/utils/mediaTranscriptSync'
import type { MediaSeekCommand } from './MiniMediaPlayer'
import { RegenerateConfirmDialog } from '@/components/RegenerateConfirmDialog'
import { progressVersionId, savedFrames } from '@/utils/tutorialSteps'
import { usePurposeModelStore } from '@/store/purposeModelStore'
import { NoteImageChatContext, NoteImageDimensionsContext, type NoteImageChatTarget } from '@/components/NoteImageChatContext'
import ReadingChatLayout from './ReadingChatLayout'
import 'github-markdown-css/github-markdown-light.css'
import { useTaskStore, type Task } from '@/store/taskStore'
import { noteStyles } from '@/constant/note.ts'
import { noteStyleLabel } from '@/utils/noteGeneration'
import { isCollectionOverview } from '@/utils/collectionOverview'
import { MarkdownHeader } from '@/pages/HomePage/components/MarkdownHeader.tsx'
import { ReaderActions, ReaderEditHistory } from './ReaderActions'
import { scrollMotion } from '@/utils/motion'
import { freezeReaderWidth } from '@/utils/freezeReaderWidth'
import VideoBanner from '@/pages/HomePage/components/VideoBanner.tsx'
import ReaderPane from '@/pages/HomePage/components/ReaderPane'
import { scrollToChapter } from '@/utils/noteOutline'
import { useCaptionTranslationSync } from '@/hooks/useCaptionTranslationSync'
import { findMindmapTarget, markdownMindmap, structuredMindmap, type MindmapTarget } from '@/utils/mindmap'
import ReadingSelection, { type SelectionAnnotationDraft } from './ReadingSelection'
import type { AssistantAnnotationDraft } from './ChatPanel'
import { useReadingAssistantStore, permanentSessionKey, type ReadingAttachment } from '@/store/readingAssistantStore'
import { buildOriginTimeUrl, formatSeconds, resolveStructuredNote, type StructuredGap, type StructuredNoteDocument } from '@/types/structuredNote'
import {
  loadEditHistory,
  pushEditHistory,
  replaceHistoryEntry,
  stepEditHistory,
  type PersistedEditHistory,
} from '@/utils/noteEditHistory'
import { findPreferredReadableVersion, hasReadableContent, hasReadableTranscript, isReadableVersion } from '@/utils/readingStatus'
import { useWorkspaceTopbar } from '@/layouts/WorkspaceTopbarContext'
import StructuredNoteReader, { type StructuredFocusAnchor } from './StructuredNoteReader/StructuredNoteReader'
import type { QuizAnswerPayload, QuizAskPayload } from './StructuredNoteReader/MorphingQuizCapsule'
import { noteTitle } from '@/utils/noteTitle'
import { useUnchanged } from '@/hooks/useUnchanged'
import { PanelSkeleton, ReaderBodySkeleton } from '@/components/skeletons'

const Idle = lazy(() => import('@/components/Lottie/Idle.tsx'))
const GenerationProgress = lazy(() => import('./GenerationProgress'))
const MindmapView = lazy(() => import('@/pages/HomePage/components/MarkmapComponent.tsx'))
const RefineNoteDialog = lazy(() => import('./RefineNoteDialog'))
const GenerationDetailsDialog = lazy(() => import('./GenerationDetailsDialog'))
const ChatPanel = preloadable(() => import('@/pages/HomePage/components/ChatPanel.tsx'))
const TranscriptViewer = preloadable(() => import('@/pages/HomePage/components/transcriptViewer.tsx'))
const SelectionAnnotationDialog = lazy(() => import('./SelectionAnnotationDialog'))
const RelatedNotesSection = lazy(() => import('./RelatedNotesSection'))
const AudioStudyBar = lazy(() => import('@/components/AudioStudyBar'))
const LegacyMarkdownBody = preloadable(() => import('./LegacyMarkdownBody'))
const MiniMediaPlayer = lazy(() => import('./MiniMediaPlayer'))

export type ReaderDockTab = 'chat' | 'transcript' | null

interface MarkdownViewerProps {
  status: 'idle' | 'loading' | 'success' | 'failed'
  /** 每篇笔记各自挂载一个阅读区，由外层记住打开的面板，切换笔记时沿用。 */
  dock?: RefObject<ReaderDockTab>
}

const EMPTY_TRANSCRIPT_SEGMENTS: never[] = []

const MarkdownViewer: FC<MarkdownViewerProps> = memo(({ status, dock }) => {
  const source = useSourceNavigationStore(state => state.source)
  const [versionSelection, setVersionSelection] = useState({ taskId: '', versionId: '' })
  const [refinement, setRefinement] = useState<{ taskId: string; versionId: string; texts: string[]; sectionIds?: string[] } | null>(null)
  // 确保baseURL没有尾部斜杠
  const baseURL = (String(import.meta.env.VITE_API_BASE_URL || '').replace('/api','') || '').replace(/\/$/, '')
  const currentTask = useTaskStore(state => state.getCurrentTask())
  const currentTaskId = currentTask?.id || ''
  const currentVerId = source?.note_id === currentTaskId ? source.version_id || ''
    : versionSelection.taskId === currentTaskId ? versionSelection.versionId : ''
  const setCurrentVerId = useCallback((versionId: string) => {
    const activeSource = useSourceNavigationStore.getState().source
    if (activeSource?.note_id === currentTaskId && activeSource.version_id && activeSource.version_id !== versionId) {
      useSourceNavigationStore.getState().clear()
    }
    setVersionSelection(previous => previous.taskId === currentTaskId && previous.versionId === versionId
      ? previous : { taskId: currentTaskId, versionId })
  }, [currentTaskId])
  useEffect(() => { setRefinement(null) }, [currentTask?.id, currentVerId])
  const retryTask = useTaskStore.getState().retryTask
  const resumeSubmission = useTaskStore.getState().resumeSubmission
  const isMultiVersion = Array.isArray(currentTask?.markdown)
  const preferredReadableVersion = useMemo(
    () => (Array.isArray(currentTask?.markdown) ? findPreferredReadableVersion(currentTask.markdown) : null),
    [currentTask?.markdown],
  )
  const syncedVersion = useMemo(() => {
    if (!currentTask || !Array.isArray(currentTask.markdown)) return null
    if (currentVerId) {
      const explicit = currentTask.markdown.find(v => v.ver_id === currentVerId)
      if (explicit) return explicit
    }
    return preferredReadableVersion || currentTask.markdown[0] || null
  }, [currentTask, currentVerId, preferredReadableVersion])
  // 每次同步笔记库都会换成新对象；内容没变的版本不能让正在编辑的框重置。
  const selectedVersion = useUnchanged(syncedVersion)
  const activeVersionId = selectedVersion?.ver_id || ''
  const selectedContent = typeof currentTask?.markdown === 'string' ? currentTask.markdown : selectedVersion?.content || ''
  const structuredNote = useMemo(
    () => resolveStructuredNote(selectedVersion, selectedContent),
    [selectedVersion, selectedContent],
  )
  const hasReadableBody = useMemo(() => {
    if (!currentTask) return false
    if (Array.isArray(currentTask.markdown)) return isReadableVersion(selectedVersion)
    return hasReadableContent(currentTask)
  }, [currentTask, selectedVersion])
  const hasAnyReadableVersion = useMemo(() => hasReadableContent(currentTask), [currentTask])
  const hasTranscript = useMemo(() => hasReadableTranscript(currentTask), [currentTask])
  const canUseMindmap = hasReadableBody
  const canUseTranscript = hasTranscript
  const canUseChat = hasReadableBody || hasTranscript
  const [emptyDetailsOpen, setEmptyDetailsOpen] = useState(false)
  const workspaceTopbar = useWorkspaceTopbar()
  const viewerActive = !workspaceTopbar || workspaceTopbar.active
  const modelName = selectedVersion?.model_name || currentTask?.formData?.model_name || ''
  const refinementProvider = selectedVersion?.provider_id || currentTask?.formData?.provider_id || ''
  const style = selectedVersion?.style || currentTask?.formData?.style || ''
  const styleLabel = noteStyles.find(v => v.value === style)?.label || (style ? noteStyleLabel(style) : '')
  const createTime = selectedVersion?.created_at || currentTask?.createdAt || ''
  const resourceBase = selectedVersion?.resource_base || currentTask?.resource_base
  const [rightDockTab, setRightDockTab] = useState<ReaderDockTab>(() => {
    const previous = dock?.current ?? null
    // 窄窗口里面板会盖住正文，换笔记后应先看到正文
    if (document.querySelector('[data-chat-layout-narrow=true]')) return null
    return (previous === 'chat' ? canUseChat : canUseTranscript) ? previous : null
  })
  const recordedDockTab = useRef(rightDockTab)
  useEffect(() => {
    // 笔记缺少原文等原因没能沿用时不改记录，换到下一篇仍可恢复
    if (!dock || recordedDockTab.current === rightDockTab) return
    recordedDockTab.current = rightDockTab
    dock.current = rightDockTab
  }, [dock, rightDockTab])
  useEffect(() => {
    const timer = window.setTimeout(() => {
      void LegacyMarkdownBody.preload()
      void ChatPanel.preload()
      void TranscriptViewer.preload()
    }, 800)
    return () => window.clearTimeout(timer)
  }, [])
  const [chatLayoutMode, setChatLayoutMode] = useState<'half' | 'full'>('half')
  const [transcriptJumpTime, setTranscriptJumpTime] = useState<number | null>(null)
  const [mediaRecord, setMediaRecord] = useState<{ taskId: string; info: NoteMediaInfo } | null>(null)
  const mediaInfo = mediaRecord?.taskId === currentTaskId ? mediaRecord.info : null
  const setMediaInfo = useCallback((info: NoteMediaInfo | null) => {
    setMediaRecord(info ? { taskId: currentTaskId, info } : null)
  }, [currentTaskId])
  const [studyTask, setStudyTask] = useState('')
  const pendingSeek = useRef<{ taskId: string; seconds: number } | null>(null)
  const lastSeekSource = useRef<typeof source | null>(null)
  const [miniPlayerOpen, setMiniPlayerOpen] = useState(false)
  const [mediaSeekCommand, setMediaSeekCommand] = useState<MediaSeekCommand | null>(null)
  const [relinkOpen, setRelinkOpen] = useState(false)
  const [relinkPath, setRelinkPath] = useState('')
  const [relinkSubmitting, setRelinkSubmitting] = useState(false)
  const [relinkError, setRelinkError] = useState('')
  const [structuredAnchor, setStructuredAnchor] = useState<StructuredFocusAnchor | null>(null)
  const [upgradingStructured, setUpgradingStructured] = useState(false)
  const [noteEditMode, setNoteEditMode] = useState(false)
  const [savingNoteEdit, setSavingNoteEdit] = useState(false)
  const pendingEdit = useRef<Promise<boolean>>(Promise.resolve(true))
  const [structuredHistory, setStructuredHistory] = useState<PersistedEditHistory<StructuredNoteDocument> | null>(null)
  const [markdownHistory, setMarkdownHistory] = useState<PersistedEditHistory<string> | null>(null)
  const historyBusyRef = useRef(false)
  const skipHistoryReloadRef = useRef(false)
  const [quizAnswers, setQuizAnswers] = useState<Record<string, string>>({})
  const [userAnnotations, setUserAnnotations] = useState<UserAnnotationRecord[]>([])
  const [annoDraft, setAnnoDraft] = useState<SelectionAnnotationDraft | null>(null)
  const defaultGenerationModel = usePurposeModelStore(state => state.defaults.generation)

  useEffect(() => {
    setMiniPlayerOpen(false)
    setMediaSeekCommand(null)
    setRelinkOpen(false)
    setRelinkError('')
    setRelinkSubmitting(false)
    pendingSeek.current = null
    lastSeekSource.current = null
    setStudyTask('')
    usePlaybackClockStore.getState().setSeconds(null)
    setTranscriptJumpTime(null)
    if (!currentTaskId) {
      setMediaInfo(null)
      return
    }
    let active = true
    void getNoteMediaInfo(currentTaskId)
      .then(info => {
        if (active) setMediaInfo(info)
      })
      .catch(() => {
        if (active) setMediaInfo({ available: false, media_type: null, size: 0, url: null })
      })
    return () => { active = false }
  }, [currentTaskId, setMediaInfo])

  useEffect(() => {
    setAnnoDraft(null)
    if (!currentTaskId) {
      setQuizAnswers({})
      setUserAnnotations([])
      return
    }
    let active = true
    void getNoteLearningState(currentTaskId)
      .then(state => {
        if (!active) return
        const mapped: Record<string, string> = {}
        for (const [secId, record] of Object.entries(state?.quiz_attempts || {})) {
          const picked = record?.picked_key || record?.selected_key
          if (picked) mapped[secId] = picked
        }
        setQuizAnswers(mapped)
        setUserAnnotations(Array.isArray(state?.user_annotations) ? state.user_annotations : [])
      })
      .catch(() => {
        if (active) {
          setQuizAnswers({})
          setUserAnnotations([])
        }
      })
    return () => { active = false }
  }, [currentTaskId])

  const openSelectionAnnotator = useCallback((draft: SelectionAnnotationDraft) => {
    setAnnoDraft(draft)
  }, [])

  const handleCloseAnnoDraft = useCallback(() => {
    setAnnoDraft(null)
  }, [])

  const handleCreatedManualAnnotation = useCallback((created: UserAnnotationRecord) => {
    setUserAnnotations(prev => [...prev, created])
  }, [])

  const handleSaveAssistantAnnotation = useCallback(async (draft: AssistantAnnotationDraft) => {
    if (!currentTaskId) return
    let sectionId = structuredNote?.sections?.[0]?.id || ''
    let sectionTitle = structuredNote?.sections?.[0]?.title || ''
    if (draft.blockId) {
      const blockEl = document.getElementById(draft.blockId)
      const secEl = blockEl?.closest<HTMLElement>('[data-section-id]')
      if (secEl?.dataset.sectionId) {
        sectionId = secEl.dataset.sectionId
        sectionTitle = secEl.querySelector<HTMLElement>('[data-note-heading]')?.dataset.noteLabel
          || secEl.querySelector<HTMLElement>('[data-note-heading]')?.textContent?.trim()
          || sectionTitle
      }
    }
    try {
      const created = await createUserAnnotation(currentTaskId, {
        section_id: sectionId,
        section_title: sectionTitle,
        block_id: draft.blockId || '',
        anchor_text: draft.anchorText || '',
        title: draft.title,
        detail: draft.detail,
        source: 'assistant',
      })
      setUserAnnotations(prev => [...prev, created])
      toast.success('已沉淀为正文批注')
    } catch {
      toast.error('沉淀批注失败，请重试')
      throw new Error('save failed')
    }
  }, [currentTaskId, structuredNote])

  const handleEditUserAnnotation = useCallback(async (annotationId: string, payload: { title: string; detail: string }) => {
    if (!currentTaskId) return
    try {
      const updated = await updateUserAnnotation(currentTaskId, annotationId, payload)
      setUserAnnotations(prev => prev.map(item => (item.id === annotationId ? updated : item)))
      toast.success('批注已更新')
    } catch {
      toast.error('更新批注失败，请重试')
    }
  }, [currentTaskId])

  const handleDeleteUserAnnotation = useCallback(async (annotationId: string) => {
    if (!currentTaskId) return
    try {
      await deleteUserAnnotation(currentTaskId, annotationId)
      setUserAnnotations(prev => prev.filter(item => item.id !== annotationId))
      toast.success('批注已删除')
    } catch {
      toast.error('删除批注失败，请重试')
    }
  }, [currentTaskId])

  const handleAnswerQuiz = useCallback((payload: QuizAnswerPayload) => {
    if (!currentTaskId) return
    setQuizAnswers(prev => ({ ...prev, [payload.sectionId]: payload.pickedKey }))
    void updateNoteLearningState(currentTaskId, {
      quiz_attempts: {
        [payload.sectionId]: {
          picked_key: payload.pickedKey,
          correct_key: payload.correctKey,
          is_correct: payload.isCorrect,
          question: payload.question,
          section_title: payload.sectionTitle,
          explanation: payload.explanation,
        },
      },
    }).catch(() => undefined)
  }, [currentTaskId])

  const targetProvider = defaultGenerationModel?.provider_id || refinementProvider
  const targetModel = defaultGenerationModel?.model_name || modelName
  const [costAction, setCostAction] = useState<{ taskId: string; gap?: StructuredGap } | null>(null)
  const [fillingGap, setFillingGap] = useState<string | null>(null)
  const askFillGap = useCallback((gap: StructuredGap) => setCostAction({ taskId: currentTaskId, gap }), [currentTaskId])
  const taskVersions = currentTask?.markdown
  const evidenceFrames = useMemo(() => savedFrames(Array.isArray(taskVersions) ? taskVersions : []), [taskVersions])

  const applyNewVersion = (updated: Task) => {
    useTaskStore.setState(state => ({
      tasks: state.tasks.map(task => (task.id === updated.id ? updated : task)),
    }))
    if (Array.isArray(updated.markdown) && updated.markdown[0]?.ver_id) {
      setCurrentVerId(updated.markdown[0].ver_id)
    }
  }

  const handleFillGap = async (gap: StructuredGap) => {
    if (!currentTask || fillingGap) return
    setFillingGap(gap.id)
    try {
      const { task, added } = await fillNoteGap(currentTask.id, {
        version_id: activeVersionId, gap_id: gap.id, provider_id: targetProvider, model_name: targetModel,
      })
      applyNewVersion(task)
      toast.success(added ? `已补上 ${added} 步，存为新版本` : '这一段没有要补的步骤')
    } catch (error) {
      const e = error as { msg?: string; message?: string }
      toast.error(e?.msg || e?.message || '没有补上，原笔记没有修改')
    } finally {
      setFillingGap(null)
    }
  }

  const handleUpgradeStructured = async () => {
    if (!currentTask || upgradingStructured) return
    setUpgradingStructured(true)
    try {
      const updated = await upgradeNoteStructured(currentTask.id, {
        provider_id: targetProvider || undefined,
        model_name: targetModel || undefined,
        style: style === 'knowledge' ? 'knowledge' : 'tutorial',
      })
      applyNewVersion(updated)
      toast.success(structuredNote ? '已换成步骤版，原有版本已保留' : '已升级为结构化笔记新版本，原有版本已保留')
    } catch (error) {
      const e = error as { msg?: string; message?: string }
      toast.error(e?.msg || e?.message || '升级失败，请检查模型配置或缓存字幕')
    } finally {
      setUpgradingStructured(false)
    }
  }
  const showTranscribe = rightDockTab === 'transcript'
  const showChat: false | 'half' | 'full' = rightDockTab === 'chat' ? chatLayoutMode : false
  const layoutMode: 'closed' | 'half' | 'full' =
    rightDockTab === null ? 'closed' : rightDockTab === 'chat' ? chatLayoutMode : 'half'
  const freezeForRightDock = useCallback((closing = false) => {
    const readerPanel = document.querySelector<HTMLElement>('[data-reading-reader-panel]')
    freezeReaderWidth({
      transitionEl: readerPanel,
      properties: ['flex-grow', 'flex-basis', 'width'],
      fallbackMs: closing ? 230 : 310,
    })
  }, [])

  const setShowTranscribe = useCallback((open: boolean) => {
    if (open) {
      if (!canUseTranscript) return
      freezeForRightDock(false)
      setChatLayoutMode(prev => (prev === 'full' ? 'half' : prev))
      setRightDockTab('transcript')
    } else {
      freezeForRightDock(true)
      setRightDockTab(prev => (prev === 'transcript' ? null : prev))
    }
  }, [canUseTranscript, freezeForRightDock])
  const setShowChat = useCallback((next: false | 'half' | 'full') => {
    if (!next) {
      freezeForRightDock(true)
      setRightDockTab(prev => (prev === 'chat' ? null : prev))
      return
    }
    if (!canUseChat) return
    freezeForRightDock(false)
    setChatLayoutMode(next)
    setRightDockTab('chat')
  }, [canUseChat, freezeForRightDock])
  useEffect(() => {
    if (!viewerActive || !currentTask || !canUseChat) return
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.altKey || event.shiftKey) return
      if ((event.ctrlKey || event.metaKey) && event.key === '.') {
        if (document.querySelector('[role="dialog"], .fixed.z-40[aria-label="笔记阅读器"]')) return
        event.preventDefault()
        setRightDockTab(prev => {
          freezeForRightDock(prev === 'chat')
          return prev === 'chat' ? null : 'chat'
        })
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [viewerActive, currentTask, canUseChat, freezeForRightDock])
  const imageChatTarget = useMemo<NoteImageChatTarget | null>(() => {
    if (!currentTask) return null
    const taskId = currentTask.id
    const sessionKey = permanentSessionKey(taskId)
    return { identity: `${taskId}:${activeVersionId}:${sessionKey}`, taskId, versionId: activeVersionId,
      title: noteTitle(currentTask, '笔记'), attach: attachment => {
        if (useTaskStore.getState().currentTaskId !== taskId) throw new Error('已切换笔记，请重新选择图片')
        useReadingAssistantStore.getState().attach(sessionKey, [attachment])
        setRightDockTab('chat')
      } }
  }, [currentTask, activeVersionId])
  const addQuotes = useCallback((quotes: ReadingAttachment[], openChat = true) => {
    if (!currentTaskId) return false
    if (quotes.some(q => (q.text?.length || 0) > 50000)) { toast.error('单次引用最多 5 万字，请减少选中内容'); return false }
    const key = permanentSessionKey(currentTaskId)
    const current = useReadingAssistantStore.getState().sessions[key]?.attachments || []
    if (current.length + quotes.length > 8) { toast.error('每条消息最多 8 份引用或附件，每次选段合为 1 份'); return false }
    useReadingAssistantStore.getState().attach(key, quotes)
    if (openChat) {
      freezeForRightDock(false)
      setRightDockTab('chat')
      requestAnimationFrame(() => document.querySelector<HTMLTextAreaElement>('[data-reading-chat-panel] textarea')?.focus({ preventScroll: true }))
    } else {
      toast.success('已加入对话引用')
    }
    return true
  }, [currentTaskId, freezeForRightDock])
  const [viewMode, setViewMode] = useState<'map' | 'preview'>('preview')
  const mindmapTitle = noteTitle(currentTask, '')
  const mindmapRoot = useMemo(
    () => (viewMode !== 'map' || !hasReadableBody ? null : structuredNote ? structuredMindmap(structuredNote, mindmapTitle) : markdownMindmap(selectedContent, mindmapTitle)),
    [viewMode, hasReadableBody, structuredNote, selectedContent, mindmapTitle],
  )
  const [mindmapJump, setMindmapJump] = useState<MindmapTarget | null>(null)
  const openMindmapNode = useCallback((target: MindmapTarget) => {
    setViewMode('preview')
    if (target.sectionId) setStructuredAnchor({ sectionId: target.sectionId, blockId: target.blockId, annotationId: target.annotationId, instant: true, nonce: Date.now() })
    else setMindmapJump(target)
  }, [])
  // 旧版笔记的正文是延后载入的，等它出现再定位
  useEffect(() => {
    if (!mindmapJump || viewMode !== 'preview') return
    const started = performance.now()
    let frame = 0
    const locate = () => {
      const body = Array.from(document.querySelectorAll<HTMLElement>('[data-note-task]')).find(item => item.dataset.noteTask === currentTaskId)
      if (!body?.querySelector('[data-note-block]')) {
        if (performance.now() - started < 3000) frame = requestAnimationFrame(locate)
        else setMindmapJump(null)
        return
      }
      const target = findMindmapTarget(body, mindmapJump)
      if (target) {
        scrollToChapter(target, 'auto')
        const block = target.closest('.reading-block') || target
        block.classList.add('reading-block--flash')
        setTimeout(() => block.classList.remove('reading-block--flash'), 2400)
      }
      setMindmapJump(null)
    }
    frame = requestAnimationFrame(locate)
    return () => cancelAnimationFrame(frame)
  }, [mindmapJump, viewMode, currentTaskId])
  const [mountedDockTabs, setMountedDockTabs] = useState<{ chat: boolean; transcript: boolean }>({ chat: false, transcript: false })
  useEffect(() => {
    if (!canUseMindmap && viewMode === 'map') {
      setViewMode('preview')
    }
  }, [canUseMindmap, viewMode])
  useEffect(() => {
    if (!canUseTranscript && rightDockTab === 'transcript') {
      setRightDockTab(null)
    } else if (!canUseChat && rightDockTab === 'chat') {
      setRightDockTab(null)
      setChatLayoutMode('half')
    }
  }, [canUseTranscript, canUseChat, rightDockTab])
  useEffect(() => {
    if (rightDockTab === 'chat') {
      setMountedDockTabs(prev => (prev.chat ? prev : { ...prev, chat: true }))
    } else if (rightDockTab === 'transcript') {
      setMountedDockTabs(prev => (prev.transcript ? prev : { ...prev, transcript: true }))
    }
  }, [rightDockTab])
  // 保存会产生新的版本号：沿用已挂载的阅读页，保留滚动位置、播放和正在进行的回答。
  const savedReader = useRef({ identity: '', key: '' })
  const readerVersion = `${currentTaskId}:${activeVersionId}`
  const readerIdentity = savedReader.current.identity === readerVersion ? savedReader.current.key : readerVersion
  const [mindmapVisited, setMindmapVisited] = useState('')
  useEffect(() => { setMindmapVisited('') }, [currentTaskId])

  useEffect(() => {
    if (source?.note_id === currentTaskId && source.version_id) {
      // Commit a source-selected version before the navigation request clears.
      setCurrentVerId(source.version_id)
    }
  }, [currentTaskId, source?.note_id, source?.version_id, setCurrentVerId])
  useEffect(() => {
    if (!source) { lastSeekSource.current = null; return }
    if (source !== lastSeekSource.current) pendingSeek.current = null
    if (!currentTask || source.note_id !== currentTask.id) return
    const clear = useSourceNavigationStore.getState().clear
    if (source.version_id && Array.isArray(currentTask.markdown)) {
      if (!currentTask.markdown.some(version => version.ver_id === source.version_id)) { toast.error('来源版本已不可用，原引用片段仍保留在对话中'); clear(); return }
      if (currentVerId !== source.version_id) { setCurrentVerId(source.version_id); return }
    }
    if (source.metadata_only) { clear(); return }
    if (!hasReadableBody) {
      if (source.version_id && currentVerId === source.version_id) clear()
      return
    }
    setViewMode('preview')
    if (source.start_time != null && Number.isFinite(source.start_time) && source.start_time >= 0
        && lastSeekSource.current !== source) {
      pendingSeek.current = { taskId: currentTask.id, seconds: source.start_time }
      lastSeekSource.current = source
    }
    if ((source.section_id || source.quiz_id || source.annotation_id) && structuredNote) {
      if (rightDockTab === 'chat' && chatLayoutMode === 'full') {
        setChatLayoutMode('half')
      }
      setStructuredAnchor({
        sectionId: source.section_id,
        quizId: source.quiz_id,
        annotationId: source.annotation_id,
        nonce: Date.now(),
      })
      clear()
      return
    }
    if (source.start_time != null) {
      if (!canUseTranscript) { clear(); return }
      setTranscriptJumpTime(source.start_time)
      setChatLayoutMode(prev => (prev === 'full' ? 'half' : prev))
      setRightDockTab('transcript')
    } else if (rightDockTab === 'chat' && chatLayoutMode === 'full') {
      setChatLayoutMode('half')
    }
    let inner = 0
    const outer = requestAnimationFrame(() => { inner = requestAnimationFrame(() => {
      let target: HTMLElement | undefined
      let quoteTargets: HTMLElement[] = []
      let searchTarget: ReturnType<typeof resolveSearchTarget> = null
      if (source.start_time != null) {
        target = Array.from(document.querySelectorAll<HTMLElement>('[data-transcript-start]')).find(el => Number(el.dataset.transcriptEnd) >= source.start_time!)
      } else {
        const root = Array.from(document.querySelectorAll<HTMLElement>('[data-note-task]')).find(el => el.dataset.noteTask === source.note_id)
        const clean = (value = '') => value.replace(/[#*_`>]/g, '').replace(/\s+/g, ' ').trim()
        if (source.image_source) {
          const matches = Array.from(root?.querySelectorAll<HTMLElement>('[data-note-image]') || []).filter(element => {
            try { return new URL(element.dataset.noteImage || '', window.location.origin).pathname === source.image_source!.path }
            catch { return false }
          })
          target = matches.find(element => element.closest<HTMLElement>('[data-note-block]')?.dataset.noteBlock === source.image_source?.blockId) || matches[0]
        } else if (source.search_match) {
          if (root) searchTarget = resolveSearchTarget(root, selectedContent, source.search_match)
          target = searchTarget?.element
        } else if (source.quote_parts) {
          if (root && (!source.version_id || root.dataset.noteVersion === source.version_id)) quoteTargets = resolveQuoteTargets(root, source.quote_parts)
          target = quoteTargets[0]
        } else {
          target = Array.from(root?.querySelectorAll<HTMLElement>('[data-note-heading]') || []).find(el => clean(el.dataset.noteLabel || el.textContent || '') === clean(source.section_title))
          if (!target && source.text) target = Array.from(root?.querySelectorAll<HTMLElement>('[data-note-block]') || []).find(el => clean(el.textContent || '').includes(clean(source.text).slice(0, 60)))
        }
      }
      if (target) {
        if (searchTarget) scrollToSearchMatch(searchTarget, scrollMotion())
        else if (source.quote_parts || source.image_source) scrollToChapter(target, scrollMotion())
        else target.scrollIntoView({behavior:scrollMotion(),block:'center'})
        const highlights = quoteTargets.length ? quoteTargets : [target]
        highlights.forEach(el => el.classList.add('reading-block--flash'))
        setTimeout(()=>highlights.forEach(el=>el.classList.remove('reading-block--flash')),2400)
      }
      else toast(source.image_source ? '原图位置已变化，附件中的图片仍保留' : source.search_match ? '正文位置已变化，请重新查找' : source.quote_parts ? '原文位置可能已变化，请检查对应笔记版本' : '已打开来源笔记，片段位置可能已变化，请参照对话中的原文核对')
      clear()
    }) })
    return () => { cancelAnimationFrame(outer); cancelAnimationFrame(inner) }
  }, [source, currentTask, currentVerId, selectedContent, structuredNote, hasReadableBody, canUseTranscript, rightDockTab, chatLayoutMode, setCurrentVerId])

  const currentTaskTitle = noteTitle(currentTask, '笔记')
  const askQuizAssistant = useCallback((payload: QuizAskPayload) => {
    if (!currentTaskId) return
    const optionsText = payload.quiz.options.map(opt => `${opt.key}. ${opt.text}`).join('\n')
    const picked = payload.quiz.options.find(opt => opt.key === payload.pickedKey)
    const contextText = [
      `【章节自测：${payload.sectionTitle}】`,
      `题目：${payload.quiz.full_question}`,
      `选项：\n${optionsText}`,
      `我的选择：${payload.pickedKey}${picked ? `（${picked.text}）` : ''}（${payload.pickedKey === payload.quiz.correct_key ? '已答对' : `正确答案为 ${payload.quiz.correct_key}`}）`,
      `参考解析：${payload.quiz.explanation}`,
      payload.sectionSummary ? `所在章节核心内容：\n${payload.sectionSummary}` : '',
    ].filter(Boolean).join('\n\n')
    const attachment: ReadingAttachment = {
      id: crypto.randomUUID(),
      type: 'quote',
      name: `${currentTaskTitle} · ${payload.sectionTitle} 自测`,
      text: contextText,
      taskId: currentTaskId,
      versionId: activeVersionId,
    }
    addQuotes([attachment], true)
  }, [activeVersionId, addQuotes, currentTaskId, currentTaskTitle])

  useCaptionTranslationSync(currentTask?.status === 'SUCCESS' && currentTask.transcript?.segments?.length ? currentTaskId : null)

  const mediaSpliceSegments = useMemo(() => {
    if (Array.isArray(mediaInfo?.concat_segments) && mediaInfo.concat_segments.length >= 2) {
      return mediaInfo.concat_segments
    }
    const rawSegs = currentTask?.audioMeta?.raw_info?.concat_segments
    return Array.isArray(rawSegs) && rawSegs.length >= 2 ? rawSegs : []
  }, [mediaInfo, currentTask])

  const mediaAvailable = Boolean(mediaInfo?.available)
  const onlineEmbed = useMemo(() => {
    if (!currentTask) return null
    return resolveOnlineVideoEmbed({
      platform: currentTask.audioMeta?.platform || currentTask.formData?.platform,
      videoId: currentTask.audioMeta?.video_id,
      videoUrl: currentTask.formData?.video_url,
    })
  }, [currentTask])
  const playerAvailable = mediaAvailable || Boolean(onlineEmbed)
  const [miniPlayerMounted, setMiniPlayerMounted] = useState(false)
  useEffect(() => {
    if (miniPlayerOpen && playerAvailable) setMiniPlayerMounted(true)
  }, [miniPlayerOpen, playerAvailable])
  const mediaSrc = currentTaskId && mediaAvailable
    ? (mediaInfo?.synthetic ? 'preview-synthetic-video' : noteMediaStreamUrl(baseURL, currentTaskId))
    : ''

  const seekLocalMedia = useCallback((seconds: number, autoPlay = true) => {
    if (!playerAvailable) return
    const nextSec = Math.max(0, seconds)
    setMiniPlayerOpen(true)
    setMediaSeekCommand({ seconds: nextSec, autoPlay, nonce: Date.now() })
    usePlaybackClockStore.getState().setSeconds(nextSec)
  }, [playerAvailable])

  // The source may clear before the asynchronous media probe returns.
  useEffect(() => {
    const target = pendingSeek.current
    if (!target || target.taskId !== currentTaskId) return
    if (playerAvailable) {
      pendingSeek.current = null
      seekLocalMedia(target.seconds, false)
    } else if (mediaInfo) {
      pendingSeek.current = null
    }
  }, [source, currentTaskId, hasReadableBody, currentVerId, mediaInfo, playerAvailable, seekLocalMedia])

  const jumpNoteTime = useCallback((seconds: number, originUrl: string | null) => {
    if (!currentTask) return
    const segments = currentTask.transcript?.segments || []
    const hasTranscriptMatch = findSegmentIndexForTime(segments, seconds) >= 0
    const action = resolveTimestampAction({
      mediaAvailable,
      embedAvailable: Boolean(onlineEmbed),
      hasTranscriptMatch,
      originUrl,
    })

    if (action === 'play_local' || action === 'play_embed') {
      seekLocalMedia(seconds, true)
      if (hasTranscriptMatch) {
        setTranscriptJumpTime(seconds)
      }
      return
    }

    if (action === 'transcript_only') {
      setTranscriptJumpTime(seconds)
      setShowTranscribe(true)
      useSourceNavigationStore.getState().open({
        note_id: currentTask.id,
        version_id: activeVersionId,
        start_time: seconds,
      })
      return
    }

    if (action === 'open_external' && originUrl) {
      window.open(originUrl, '_blank', 'noopener,noreferrer')
    }
  }, [activeVersionId, currentTask, mediaAvailable, onlineEmbed, seekLocalMedia, setShowTranscribe])

  const taskPlatform = currentTask?.audioMeta?.platform || currentTask?.formData?.platform
  const taskVideoId = currentTask?.audioMeta?.video_id
  const taskVideoUrl = currentTask?.formData?.video_url
  const buildPlayerExternalUrl = useCallback((seconds: number) => {
    return buildOriginTimeUrl(taskPlatform, taskVideoId, taskVideoUrl, Math.floor(seconds))
  }, [taskPlatform, taskVideoId, taskVideoUrl])

  const handlePlayerTimeUpdate = useCallback((seconds: number) => {
    usePlaybackClockStore.getState().setSeconds(seconds)
  }, [])

  const handlePlayerUnavailable = useCallback(() => {
    setMediaInfo({ available: false, media_type: null, size: 0, url: null })
    if (!onlineEmbed) {
      setMiniPlayerOpen(false)
    }
  }, [onlineEmbed, setMediaInfo])

  const handlePlayerClose = useCallback(() => {
    setMiniPlayerOpen(false)
  }, [])

  const canRelinkLocalMedia = Boolean(
    currentTaskId
    && hasReadableBody
    && taskPlatform === 'local'
    && mediaInfo
    && !mediaAvailable
    && !onlineEmbed
    && !currentTask?.archived_at,
  )

  const openRelinkDialog = useCallback(() => {
    const audioMeta = currentTask?.audioMeta as (typeof currentTask extends { audioMeta: infer A } ? A & { video_path?: string | null } : { file_path?: string; video_path?: string | null }) | undefined
    const fallbackPath = audioMeta?.video_path || audioMeta?.file_path || currentTask?.formData?.video_url || ''
    setRelinkPath(typeof fallbackPath === 'string' && !/^https?:\/\//i.test(fallbackPath) ? fallbackPath : '')
    setRelinkError('')
    setRelinkOpen(true)
  }, [currentTask])

  const submitRelinkMedia = useCallback(async () => {
    if (!currentTaskId || relinkSubmitting) return
    const trimmed = relinkPath.trim()
    if (!trimmed) {
      setRelinkError('请填写本机音视频文件的完整路径')
      return
    }
    setRelinkSubmitting(true)
    setRelinkError('')
    try {
      const next = await relinkNoteMedia(currentTaskId, trimmed)
      setMediaInfo(next)
      setRelinkOpen(false)
      toast.success('已重新关联本地原片')
    } catch (error) {
      const msg = (error as { response?: { data?: { detail?: string; msg?: string } }; message?: string })
        ?.response?.data?.detail
        || (error as { response?: { data?: { msg?: string } } })?.response?.data?.msg
        || (error instanceof Error ? error.message : '关联失败，请检查路径后重试')
      setRelinkError(msg)
    } finally {
      setRelinkSubmitting(false)
    }
  }, [currentTaskId, relinkPath, relinkSubmitting, setMediaInfo])

  const handleCloseRightDock = useCallback(() => {
    freezeForRightDock(true)
    setRightDockTab(null)
  }, [freezeForRightDock])

  const handleChatModeChange = useCallback((next: 'half' | 'full') => {
    freezeForRightDock(false)
    setChatLayoutMode(next)
    setRightDockTab('chat')
  }, [freezeForRightDock])

  const handleRefineSelection = useCallback((texts: string[]) => {
    if (!currentTaskId) return
    setRefinement({ taskId: currentTaskId, versionId: activeVersionId, texts })
  }, [activeVersionId, currentTaskId])

  const handleRefineSection = useCallback((sectionId: string) => {
    if (!currentTaskId) return
    setRefinement({ taskId: currentTaskId, versionId: activeVersionId, texts: [], sectionIds: [sectionId] })
  }, [activeVersionId, currentTaskId])

  useEffect(() => {
    setNoteEditMode(false)
  }, [currentTaskId])

  const isLatestEditableVersion = Boolean(
    currentTask
    && !currentTask.archived_at
    && currentTask.status === 'SUCCESS'
    && (!Array.isArray(currentTask.markdown) || currentTask.markdown[0]?.ver_id === activeVersionId),
  )

  useEffect(() => {
    if (!isLatestEditableVersion) setNoteEditMode(false)
  }, [isLatestEditableVersion])

  const previousVersion = Array.isArray(currentTask?.markdown) && currentTask.markdown.length > 1
    ? currentTask.markdown[1]
    : null

  useEffect(() => {
    if (!currentTaskId || !isLatestEditableVersion) {
      setStructuredHistory(null)
      setMarkdownHistory(null)
      return
    }
    if (skipHistoryReloadRef.current) {
      skipHistoryReloadRef.current = false
      return
    }
    if (structuredNote) {
      const fallback = previousVersion
        ? resolveStructuredNote(previousVersion, previousVersion.content || '')
        : null
      setStructuredHistory(loadEditHistory(currentTaskId, 'structured', structuredNote, fallback))
      setMarkdownHistory(null)
    } else if (selectedContent) {
      const fallback = previousVersion?.content || null
      setMarkdownHistory(loadEditHistory(currentTaskId, 'markdown', selectedContent, fallback))
      setStructuredHistory(null)
    }
  }, [currentTaskId, isLatestEditableVersion, previousVersion, selectedContent, structuredNote])

  const activeEditHistory = structuredNote ? structuredHistory : markdownHistory
  const canUndoEdit = Boolean(activeEditHistory && activeEditHistory.index > 0)
  const canRedoEdit = Boolean(activeEditHistory && activeEditHistory.index < activeEditHistory.entries.length - 1)

  const applySavedTask = useCallback((updated: Awaited<ReturnType<typeof updateNoteContent>>) => {
    if (!updated?.id) return
    if (updated.id === currentTaskId && Array.isArray(updated.markdown) && updated.markdown[0]?.ver_id) {
      savedReader.current = { identity: `${updated.id}:${updated.markdown[0].ver_id}`, key: readerIdentity }
    }
    useTaskStore.getState().updateTaskContent(updated.id, updated)
    if (Array.isArray(updated.markdown) && updated.markdown[0]?.ver_id) {
      setCurrentVerId(updated.markdown[0].ver_id)
    }
  }, [currentTaskId, readerIdentity, setCurrentVerId])

  const persistStructuredUpdate = useCallback(async (
    nextDoc: StructuredNoteDocument,
    mode: 'edit' | 'undo' | 'redo',
  ): Promise<{ updated: Awaited<ReturnType<typeof updateNoteContent>>; savedDoc: StructuredNoteDocument } | null> => {
    if (!currentTask || !isLatestEditableVersion) return null
    setSavingNoteEdit(true)
    try {
      const updated = await updateNoteContent(currentTask.id, {
        structured: nextDoc as unknown as Record<string, unknown>,
        expected_version_id: activeVersionId || undefined,
        expected_updated_at: currentTask.updated_at || undefined,
      })
      const latestVer = Array.isArray(updated?.markdown) ? updated.markdown[0] : undefined
      const savedDoc = resolveStructuredNote(latestVer, latestVer?.content || '') ?? nextDoc
      return { updated, savedDoc }
    } catch (error) {
      const err = error as { code?: number; msg?: string; message?: string }
      if (err?.code === 409) {
        toast.error(err.msg || '笔记已被更新，请刷新后再编辑')
        // 编辑中先不载入新内容，否则输入框会关闭，未保存的文字就丢了。
        if (mode !== 'edit') void useTaskStore.getState().loadTask(currentTask.id)
      } else {
        toast.error(err?.msg || err?.message || (mode === 'edit' ? '保存修改失败' : '同步历史版本失败'))
      }
      if (mode === 'edit') throw error
      return null
    } finally {
      setSavingNoteEdit(false)
    }
  }, [activeVersionId, currentTask, isLatestEditableVersion])

  const persistMarkdownUpdate = useCallback(async (
    nextMarkdown: string,
    mode: 'edit' | 'undo' | 'redo',
  ): Promise<{ updated: Awaited<ReturnType<typeof updateNoteContent>>; savedMarkdown: string } | null> => {
    if (!currentTask || !isLatestEditableVersion) return null
    setSavingNoteEdit(true)
    try {
      const updated = await updateNoteContent(currentTask.id, {
        markdown: nextMarkdown,
        expected_version_id: activeVersionId || undefined,
        expected_updated_at: currentTask.updated_at || undefined,
      })
      const latestRaw = Array.isArray(updated?.markdown) ? updated.markdown[0]?.content : undefined
      const savedMarkdown = typeof latestRaw === 'string' ? latestRaw : nextMarkdown
      return { updated, savedMarkdown }
    } catch (error) {
      const err = error as { code?: number; msg?: string; message?: string }
      if (err?.code === 409) {
        toast.error(err.msg || '笔记已被更新，请刷新后再编辑')
        // 编辑中先不载入新内容，否则输入框会关闭，未保存的文字就丢了。
        if (mode !== 'edit') void useTaskStore.getState().loadTask(currentTask.id)
      } else {
        toast.error(err?.msg || err?.message || (mode === 'edit' ? '保存失败' : '同步历史版本失败'))
      }
      if (mode === 'edit') throw error
      return null
    } finally {
      setSavingNoteEdit(false)
    }
  }, [activeVersionId, currentTask, isLatestEditableVersion])

  const handleSaveStructuredDocument = useCallback(async (nextDoc: StructuredNoteDocument) => {
    if (!currentTask || !isLatestEditableVersion) return
    const request = persistStructuredUpdate(nextDoc, 'edit')
    pendingEdit.current = request.then(() => true, () => false)
    const result = await request
    if (!result) return
    const base = structuredHistory ?? loadEditHistory(currentTask.id, 'structured', structuredNote || result.savedDoc)
    const nextHistory = pushEditHistory(currentTask.id, 'structured', base, result.savedDoc)
    skipHistoryReloadRef.current = true
    setStructuredHistory(nextHistory)
    applySavedTask(result.updated)
  }, [applySavedTask, currentTask, isLatestEditableVersion, persistStructuredUpdate, structuredHistory, structuredNote])

  const handleSaveLegacyMarkdown = useCallback(async (nextMarkdown: string) => {
    if (!currentTask || !isLatestEditableVersion || savingNoteEdit) return
    const request = persistMarkdownUpdate(nextMarkdown, 'edit')
    pendingEdit.current = request.then(() => true, () => false)
    const result = await request
    if (!result) return
    const base = markdownHistory ?? loadEditHistory(currentTask.id, 'markdown', selectedContent)
    const nextHistory = pushEditHistory(currentTask.id, 'markdown', base, result.savedMarkdown)
    skipHistoryReloadRef.current = true
    setMarkdownHistory(nextHistory)
    applySavedTask(result.updated)
  }, [applySavedTask, currentTask, isLatestEditableVersion, markdownHistory, persistMarkdownUpdate, savingNoteEdit, selectedContent])

  // 点“完成”时正在编辑的一段会先保存；保存失败则留在编辑状态，文字不丢
  const handleEditing = useCallback(async (editing: boolean) => {
    if (!editing && !await pendingEdit.current) {
      pendingEdit.current = Promise.resolve(true)
      return
    }
    setNoteEditMode(editing)
  }, [])

  const handleStepEditHistory = useCallback(async (delta: -1 | 1) => {
    if (!currentTask || !isLatestEditableVersion || historyBusyRef.current || savingNoteEdit) return
    historyBusyRef.current = true
    try {
      if (structuredNote && structuredHistory) {
        const stepped = stepEditHistory(currentTask.id, 'structured', structuredHistory, delta)
        if (!stepped) return
        const result = await persistStructuredUpdate(stepped.value, delta < 0 ? 'undo' : 'redo')
        if (!result) {
          stepEditHistory(currentTask.id, 'structured', stepped.nextHistory, (delta * -1) as -1 | 1)
          setStructuredHistory(structuredHistory)
        } else {
          const synced = replaceHistoryEntry(currentTask.id, 'structured', stepped.nextHistory, result.savedDoc)
          skipHistoryReloadRef.current = true
          setStructuredHistory(synced)
          applySavedTask(result.updated)
        }
      } else if (!structuredNote && markdownHistory) {
        const stepped = stepEditHistory(currentTask.id, 'markdown', markdownHistory, delta)
        if (!stepped) return
        const result = await persistMarkdownUpdate(stepped.value, delta < 0 ? 'undo' : 'redo')
        if (!result) {
          stepEditHistory(currentTask.id, 'markdown', stepped.nextHistory, (delta * -1) as -1 | 1)
          setMarkdownHistory(markdownHistory)
        } else {
          const synced = replaceHistoryEntry(currentTask.id, 'markdown', stepped.nextHistory, result.savedMarkdown)
          skipHistoryReloadRef.current = true
          setMarkdownHistory(synced)
          applySavedTask(result.updated)
        }
      }
    } finally {
      historyBusyRef.current = false
    }
  }, [
    applySavedTask,
    currentTask,
    isLatestEditableVersion,
    markdownHistory,
    persistMarkdownUpdate,
    persistStructuredUpdate,
    savingNoteEdit,
    structuredHistory,
    structuredNote,
  ])

  useEffect(() => {
    if (!noteEditMode || !isLatestEditableVersion) return
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.isComposing) return
      const target = event.target
      const inEditable = target instanceof HTMLElement
        && (target.isContentEditable || Boolean(target.closest('input, textarea, select')))
      if (inEditable) return

      const mod = event.ctrlKey || event.metaKey
      const key = event.key.toLowerCase()
      if (mod && !event.altKey && key === 'z' && !event.shiftKey) {
        if (!canUndoEdit) return
        event.preventDefault()
        void handleStepEditHistory(-1)
      } else if (mod && !event.altKey && ((key === 'z' && event.shiftKey) || (key === 'y' && !event.shiftKey))) {
        if (!canRedoEdit) return
        event.preventDefault()
        void handleStepEditHistory(1)
      } else if (event.key === 'Escape') {
        event.preventDefault()
        setNoteEditMode(false)
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [canRedoEdit, canUndoEdit, handleStepEditHistory, isLatestEditableVersion, noteEditMode])

  const handleTranscriptSeekTime = useCallback((sec: number) => {
    if (playerAvailable) {
      seekLocalMedia(sec, true)
    }
  }, [playerAvailable, seekLocalMedia])

  const handleTranscriptTogglePlayer = useCallback(() => {
    if (!playerAvailable) return
    setMiniPlayerOpen(open => !open)
  }, [playerAvailable])

  if (status === 'idle' || !currentTask) {
    return (
      <div className="flex h-full min-h-0 w-full flex-col items-center justify-center space-y-3 text-muted-foreground">
        <Suspense fallback={<div className="h-[180px]" aria-hidden="true" />}>
          <Idle />
        </Suspense>
        <div className="text-center">
          <p className="text-base font-medium text-foreground">粘贴链接或拖入本地文件开始生成</p>
          <p className="mt-1.5 text-xs text-muted-foreground">支持视频、X 推文、播客、网页与本地文档</p>
        </div>
      </div>
    )
  }

  const effectiveViewMode = canUseMindmap ? viewMode : 'preview'
  const readingActive = hasReadableBody && effectiveViewMode === 'preview'
  const editControls = noteEditMode && isLatestEditableVersion && readingActive && (
    <ReaderEditHistory canUndo={canUndoEdit} canRedo={canRedoEdit} saving={savingNoteEdit} onStep={delta => void handleStepEditHistory(delta)} />
  )
  const readerActions = (
    <ReaderActions
      disabled={!readingActive}
      editable={isLatestEditableVersion}
      editing={noteEditMode && readingActive}
      onEditing={next => void handleEditing(next)}
      studying={readingActive && studyTask === currentTaskId}
      onStudying={next => setStudyTask(next ? currentTaskId || '' : '')}
    />
  )
  // 旧的教程笔记逐篇换成步骤版；显示不会自动改变
  const canConvertSteps = Boolean(structuredNote && structuredNote.note_style === 'tutorial' && isLatestEditableVersion && !isCollectionOverview(currentTask)
    && !structuredNote.sections.some(section => section.blocks?.some(block => block.type === 'steps')))
  const hasTimedTranscript = Boolean(currentTask.transcript?.segments?.some(segment => segment.end > 0))
  const extraActions = canConvertSteps ? [{
    label: upgradingStructured ? '正在换成步骤版…' : '换成步骤版',
    icon: <ListOrdered />,
    disabled: upgradingStructured || !hasTimedTranscript,
    description: hasTimedTranscript ? undefined : '这篇笔记没有带时间的字幕，不能换成步骤版',
    onSelect: () => setCostAction({ taskId: currentTask.id }),
  }] : []
  const canFillGap = isLatestEditableVersion && hasTimedTranscript
  const costGap = costAction?.gap
  const costRange = costGap ? `${formatSeconds(costGap.start)}–${formatSeconds(costGap.end)}` : ''
  const showProgressCanvas = !hasAnyReadableVersion && currentTask.status !== 'SUCCESS'

  return (
    <MarkdownHeader
      key={readerIdentity}
      currentTask={currentTask}
      isMultiVersion={isMultiVersion}
      currentVerId={activeVersionId}
      setCurrentVerId={setCurrentVerId}
      modelName={modelName}
      title={noteTitle(currentTask, '笔记')}
      hasReadableBody={hasReadableBody}
      hasAnyReadableVersion={hasAnyReadableVersion}
      canUseMindmap={canUseMindmap}
      canUseTranscript={canUseTranscript}
      canUseChat={canUseChat}
      showTranscribe={showTranscribe}
      setShowTranscribe={setShowTranscribe}
      showChat={showChat}
      setShowChat={setShowChat}
      viewMode={effectiveViewMode}
      setViewMode={next => {
        if (next === 'map' && !canUseMindmap) return
        // 再回到正文时停在离开的位置，不重复上一次定位
        if (next === 'map') { setStructuredAnchor(null); setMindmapVisited(readerIdentity) }
        setViewMode(next)
      }}
      editControls={editControls}
      readerActions={readerActions}
      extraActions={extraActions}
    >
      <ReadingChatLayout mode={layoutMode} dockKind={rightDockTab === 'transcript' ? 'transcript' : 'chat'} onCloseChat={handleCloseRightDock} reader={
        <div className="reading-note-column relative flex min-h-0 min-w-0 flex-1 flex-col">
        {hasReadableBody ? (
          effectiveViewMode === 'map' ? (
            <div className="flex w-full flex-1 overflow-hidden bg-background">
              <Suspense fallback={<PanelSkeleton label="正在加载思维导图" />}>
                {mindmapRoot && <MindmapView root={mindmapRoot} viewKey={currentTask.id} title={noteTitle(currentTask, '思维导图')} onOpenNode={openMindmapNode} />}
              </Suspense>
            </div>
          ) : (
            <div className="flex flex-1 overflow-hidden bg-background">
              <ReaderPane key={readerIdentity} resume={mindmapVisited === readerIdentity} taskId={currentTask.id} versionId={activeVersionId} content={selectedContent || structuredNote?.title || ''} title={noteTitle(currentTask, '笔记')} actions={<>{editControls}{readerActions}</>}>
                {studyTask === currentTaskId && (
                  <Suspense fallback={null}>
                    <AudioStudyBar open scope="note" taskId={currentTaskId} title={currentTaskTitle}
                      onClose={() => setStudyTask('')} />
                  </Suspense>
                )}
                <VideoBanner
                  audioMeta={currentTask.audioMeta}
                  videoUrl={currentTask.formData?.video_url}
                  modelName={modelName}
                  styleLabel={styleLabel}
                  createdAt={createTime}
                />
                {!structuredNote && !currentTask.archived_at && !isCollectionOverview(currentTask) && (
                  <div className="legacy-upgrade-bar">
                    <span>当前版本为旧版纯文本笔记，可基于已有缓存字幕免重跑升级。</span>
                    <button
                      type="button"
                      className="legacy-upgrade-btn"
                      disabled={upgradingStructured}
                      onClick={() => setCostAction({ taskId: currentTask.id })}
                    >
                      {upgradingStructured ? <Loader2 size={13} className="animate-spin" /> : <Sparkles size={13} strokeWidth={1.7} />}
                      <span>{upgradingStructured ? '正在升级结构化…' : '一键升级结构化笔记'}</span>
                    </button>
                  </div>
                )}
                <NoteImageDimensionsContext.Provider value={currentTask.image_dimensions ?? null}>
                <NoteImageChatContext.Provider value={imageChatTarget}>
                <ReadingSelection
                  key={readerIdentity}
                  taskId={currentTask.id}
                  versionId={activeVersionId}
                  title={noteTitle(currentTask, '笔记')}
                  onQuote={addQuotes}
                  onAnnotate={!currentTask.archived_at ? openSelectionAnnotator : undefined}
                  onRefine={!currentTask.archived_at ? handleRefineSelection : undefined}
                >
                <div className={'markdown-body select-text w-full px-2'}>
                  {structuredNote ? (
                    <StructuredNoteReader
                      doc={structuredNote}
                      taskId={currentTask.id}
                      archived={Boolean(currentTask.archived_at)}
                      baseURL={baseURL}
                      resourceBase={resourceBase}
                      videoUrl={currentTask.formData?.video_url}
                      platform={currentTask.audioMeta?.platform || currentTask.formData?.platform}
                      videoId={currentTask.audioMeta?.video_id}
                      checklistScopeKey={`${currentTask.id}:${progressVersionId(Array.isArray(taskVersions) ? taskVersions : [], activeVersionId)}`}
                      frames={evidenceFrames}
                      fillingGap={fillingGap}
                      onFillGap={canFillGap ? askFillGap : undefined}
                      initialQuizAnswers={quizAnswers}
                      userAnnotations={userAnnotations}
                      focusAnchor={structuredAnchor}
                      onJumpTime={jumpNoteTime}
                      onAskAssistant={askQuizAssistant}
                      onAnswerQuiz={handleAnswerQuiz}
                      onEditUserAnnotation={!currentTask.archived_at ? handleEditUserAnnotation : undefined}
                      onDeleteUserAnnotation={!currentTask.archived_at ? handleDeleteUserAnnotation : undefined}
                      onRefineSection={!currentTask.archived_at ? handleRefineSection : undefined}
                      onSaveDocument={isLatestEditableVersion ? handleSaveStructuredDocument : undefined}
                      editMode={noteEditMode}
                    />
                  ) : (
                    <>
                      <Suspense fallback={<ReaderBodySkeleton />}>
                        <LegacyMarkdownBody
                          content={selectedContent}
                          baseURL={baseURL}
                          resourceBase={resourceBase}
                          editMode={noteEditMode && isLatestEditableVersion}
                          savingEdit={savingNoteEdit}
                          onSaveMarkdown={isLatestEditableVersion ? handleSaveLegacyMarkdown : undefined}
                        />
                      </Suspense>
                      {userAnnotations.length > 0 && (
                        <section className="related-notes-strip" aria-label="个人批注">
                          <h4 className="related-notes-heading">个人批注 ({userAnnotations.length})</h4>
                          <div className="flex flex-col gap-2">
                            {userAnnotations.map(item => (
                              <div key={item.id} className="rounded-xl border border-[var(--surface-hairline)] bg-[var(--surface-raised)]/70 p-3 text-xs">
                                <div className="mb-1 flex items-center justify-between gap-2">
                                  <span className="font-medium text-foreground">
                                    {item.source === 'assistant' ? '助手沉淀 · ' : ''}{item.title}
                                  </span>
                                  {!currentTask.archived_at && (
                                    <button
                                      type="button"
                                      className="text-[11px] text-muted-foreground hover:text-destructive"
                                      onClick={() => void handleDeleteUserAnnotation(item.id)}
                                    >
                                      删除
                                    </button>
                                  )}
                                </div>
                                {item.anchor_text && <p className="mb-1 text-[11px] text-muted-foreground">“{item.anchor_text}”</p>}
                                <p className="whitespace-pre-wrap leading-relaxed text-foreground/90">{item.detail}</p>
                              </div>
                            ))}
                          </div>
                        </section>
                      )}
                    </>
                  )}
                </div>
                </ReadingSelection>
                {currentTaskId && (
                  <Suspense fallback={null}>
                    <RelatedNotesSection key={currentTaskId} taskId={currentTaskId} />
                  </Suspense>
                )}
                </NoteImageChatContext.Provider>
                </NoteImageDimensionsContext.Provider>
              </ReaderPane>
            </div>
          )
        ) : hasAnyReadableVersion && preferredReadableVersion ? (
          <div className="flex flex-1 flex-col items-center justify-center gap-3 bg-background px-6 text-center">
            <p className="text-sm font-medium text-foreground">该版本没有可读正文</p>
            <div className="flex flex-wrap items-center justify-center gap-2">
              <button
                type="button"
                className="rounded-full bg-[var(--action-primary-bg)] px-3.5 py-1.5 text-xs font-medium text-[var(--action-primary-fg)] transition-opacity hover:opacity-90"
                onClick={() => setCurrentVerId(preferredReadableVersion.ver_id)}
              >
                切回可读版本
              </button>
              <button
                type="button"
                className="rounded-full border border-[var(--surface-border)] bg-[var(--surface-raised)] px-3.5 py-1.5 text-xs text-foreground transition-colors hover:bg-[var(--surface-hover)]"
                onClick={() => setEmptyDetailsOpen(true)}
              >
                查看详情
              </button>
            </div>
          </div>
        ) : showProgressCanvas ? (
          <div className="flex flex-1 overflow-hidden bg-background">
            <Suspense fallback={<PanelSkeleton label="正在加载生成进度" />}>
              <GenerationProgress
                task={currentTask}
                onRetry={() => retryTask(currentTask.id)}
                onResume={() => resumeSubmission(currentTask.id)}
              />
            </Suspense>
          </div>
        ) : (
          <div className="flex flex-1 flex-col items-center justify-center gap-3 bg-background px-6 text-center">
            <p className="text-sm font-medium text-foreground">该版本没有可读正文</p>
            <button
              type="button"
              className="rounded-full border border-[var(--surface-border)] bg-[var(--surface-raised)] px-3.5 py-1.5 text-xs text-foreground transition-colors hover:bg-[var(--surface-hover)]"
              onClick={() => setEmptyDetailsOpen(true)}
            >
              查看详情
            </button>
          </div>
        )}
        {!miniPlayerOpen && playerAvailable && (() => {
          const isAudioOnly = Boolean(mediaInfo?.media_type?.toLowerCase().startsWith('audio/') && !onlineEmbed)
          const reopenLabel = isAudioOnly ? '打开音频播放器' : '打开视频播放器'
          return (
            <button
              type="button"
              className="apple-pip-reopen-fab"
              aria-label={reopenLabel}
              title={reopenLabel}
              onClick={() => setMiniPlayerOpen(true)}
            >
              <Play size={15} strokeWidth={1.9} fill="currentColor" className="translate-x-[1px]" aria-hidden="true" />
            </button>
          )
        })()}
        {canRelinkLocalMedia && (
          <button
            type="button"
            className="apple-pip-reopen-fab !w-auto !px-3.5 gap-1.5 text-xs font-medium"
            style={{
              background: 'var(--glass-bg)',
              backdropFilter: 'var(--glass-blur)',
              WebkitBackdropFilter: 'var(--glass-blur)',
              border: '1px solid var(--glass-border)',
              color: 'var(--reading-accent, var(--primary))',
            }}
            aria-label="重新关联原片"
            title="原片文件已移动或重命名，点击重新关联"
            onClick={openRelinkDialog}
          >
            <Link2 size={14} strokeWidth={1.85} aria-hidden="true" />
            <span>重新关联原片</span>
          </button>
        )}
        {(miniPlayerMounted || (miniPlayerOpen && playerAvailable)) && (
          <Suspense fallback={null}>
            <MiniMediaPlayer
              open={miniPlayerOpen && playerAvailable}
              src={mediaSrc}
              mediaType={mediaInfo?.media_type}
              synthetic={Boolean(mediaInfo?.synthetic)}
              onlineEmbed={mediaAvailable ? null : onlineEmbed}
              transcriptSegments={currentTask?.transcript?.segments || EMPTY_TRANSCRIPT_SEGMENTS}
              spliceSegments={mediaSpliceSegments}
              durationHint={currentTask?.audioMeta?.duration || 0}
              seekCommand={mediaSeekCommand}
              buildExternalUrl={buildPlayerExternalUrl}
              onTimeUpdate={handlePlayerTimeUpdate}
              onUnavailable={handlePlayerUnavailable}
              onClose={handlePlayerClose}
            />
          </Suspense>
        )}
        </div>}
        chat={currentTask && (
          <div className="reading-dock-panes">
            <div className="reading-dock-pane" hidden={rightDockTab !== 'chat'}>
              {(rightDockTab === 'chat' || mountedDockTabs.chat) && (
                <Suspense fallback={<PanelSkeleton label="正在加载阅读助手" />}>
                  <ChatPanel
                    key={currentTask.id}
                    taskId={currentTask.id}
                    active={rightDockTab === 'chat'}
                    mode={chatLayoutMode}
                    onModeChange={handleChatModeChange}
                    onSaveAssistantAnnotation={!currentTask.archived_at ? handleSaveAssistantAnnotation : undefined}
                    onClose={handleCloseRightDock}
                  />
                </Suspense>
              )}
            </div>
            <div className="reading-dock-pane" hidden={rightDockTab !== 'transcript'}>
              {(rightDockTab === 'transcript' || mountedDockTabs.transcript) && (
                <Suspense fallback={<PanelSkeleton label="正在加载原文参照" />}>
                  <TranscriptViewer
                    taskId={currentTask.id}
                    baseURL={baseURL}
                    highlightTime={transcriptJumpTime}
                    mediaAvailable={playerAvailable}
                    playerOpen={miniPlayerOpen}
                    onSeekTime={handleTranscriptSeekTime}
                    onTogglePlayer={handleTranscriptTogglePlayer}
                    onClose={handleCloseRightDock}
                  />
                </Suspense>
              )}
            </div>
          </div>
        )}>
        {annoDraft && (
          <Suspense fallback={null}>
            <SelectionAnnotationDialog
              draft={annoDraft}
              taskId={currentTaskId}
              defaultSectionId={structuredNote?.sections?.[0]?.id || ''}
              defaultSectionTitle={structuredNote?.sections?.[0]?.title || ''}
              onClose={handleCloseAnnoDraft}
              onCreated={handleCreatedManualAnnotation}
            />
          </Suspense>
        )}
        {refinement && currentTask && refinement.taskId === currentTask.id && refinement.versionId === (selectedVersion?.ver_id || currentVerId) && (
          <Suspense fallback={null}>
            <RefineNoteDialog key={`${refinement.taskId}:${refinement.versionId}:${(refinement.sectionIds || []).join(',')}`} task={currentTask} versionId={refinement.versionId} texts={refinement.texts} sectionIds={refinement.sectionIds} originalProtocol={selectedVersion?.protocol} originalModel={modelName && refinementProvider ? { provider_id: refinementProvider, model_name: modelName } : null} onClose={() => setRefinement(null)} onApplied={updated => {
              useTaskStore.setState(state => ({ tasks: state.tasks.map(task => task.id === updated.id ? updated : task) }))
              if (Array.isArray(updated.markdown)) setCurrentVerId(updated.markdown[0]?.ver_id || '')
              setRefinement(null)
              toast.success('已采纳修订稿并保存为新版本，原版本保留')
            }} />
          </Suspense>
        )}
        <RegenerateConfirmDialog
          open={costAction?.taskId === currentTask.id}
          onOpenChange={open => { if (!open) setCostAction(null) }}
          disabled={!targetProvider || !targetModel}
          title={costGap ? `补上 ${costRange}？` : structuredNote ? '换成步骤版？' : '升级为结构化笔记？'}
          description={!targetProvider || !targetModel ? '还没有可用的生成模型，请先在设置里选择。'
            : costGap ? `向 ${targetModel} 发送一次请求，会产生模型费用。只补这一段，已有步骤不变；结果存为新版本。`
              : `用 ${targetModel} 按已保存的字幕重新生成，会产生模型费用，长视频会分几次请求。结果存为新版本，原有版本保留。`}
          confirmLabel={costGap ? '补上' : '重新生成'}
          onConfirm={() => { void (costGap ? handleFillGap(costGap) : handleUpgradeStructured()) }}
        />
        {emptyDetailsOpen && (
          <Suspense fallback={null}>
            <GenerationDetailsDialog
              key={currentTask.id}
              taskId={currentTask.id}
              versionId={activeVersionId}
              modelName={modelName}
              noteTitle={noteTitle(currentTask, '')}
              allowComparison={false}
              initialTab="diagnostics"
              onClose={() => setEmptyDetailsOpen(false)}
            />
          </Suspense>
        )}
        <Dialog open={relinkOpen} onOpenChange={open => { if (!relinkSubmitting) setRelinkOpen(open) }}>
          <DialogContent className="sm:max-w-md">
            <DialogHeader>
              <DialogTitle>重新关联本地原片</DialogTitle>
            </DialogHeader>
            <form
              className="grid gap-3"
              onSubmit={event => {
                event.preventDefault()
                void submitRelinkMedia()
              }}
            >
              <Input
                value={relinkPath}
                onChange={event => {
                  setRelinkPath(event.target.value)
                  if (relinkError) setRelinkError('')
                }}
                placeholder="例如 D:\Videos\lesson.mp4"
                aria-label="本地原片文件路径"
                autoCorrect="off"
                autoCapitalize="none"
                spellCheck={false}
                disabled={relinkSubmitting}
              />
              {relinkError && (
                <p className="text-xs text-destructive" role="alert">{relinkError}</p>
              )}
              <DialogFooter>
                <button
                  type="button"
                  className="rounded-full border border-[var(--surface-border)] px-3.5 py-1.5 text-xs text-foreground transition-colors hover:bg-[var(--surface-hover)]"
                  disabled={relinkSubmitting}
                  onClick={() => setRelinkOpen(false)}
                >
                  取消
                </button>
                <button
                  type="submit"
                  className="inline-flex items-center gap-1.5 rounded-full bg-[var(--action-primary-bg)] px-3.5 py-1.5 text-xs font-medium text-[var(--action-primary-fg)] transition-opacity hover:opacity-90 disabled:opacity-50"
                  disabled={relinkSubmitting}
                >
                  {relinkSubmitting && <Loader2 size={12} className="generation-spin" aria-hidden="true" />}
                  确认关联
                </button>
              </DialogFooter>
            </form>
          </DialogContent>
        </Dialog>
      </ReadingChatLayout>
    </MarkdownHeader>
  )
})

MarkdownViewer.displayName = 'MarkdownViewer'

export default MarkdownViewer
