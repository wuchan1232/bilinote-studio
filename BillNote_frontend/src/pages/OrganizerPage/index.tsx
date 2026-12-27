import { shouldSendMessage, sendShortcutLabel } from '@/utils/sendShortcut'
import { scrollMotion } from '@/utils/motion'
import { useInterfaceStore } from '@/store/interfaceStore'
import { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { ArrowUp, BookmarkPlus, Check, ExternalLink, Loader2, Plus, RefreshCw, RotateCcw, X } from 'lucide-react'
import toast from 'react-hot-toast'
import PurposeModelPicker from '@/components/PurposeModelPicker'
import ChoiceSelect from '@/components/ChoiceSelect'
import OrganizerRetentionDialog from '@/components/OrganizerRetentionDialog'
import AIControls from '@/components/AIControls'
import { usePurposeModelStore } from '@/store/purposeModelStore'
import { hasRememberedSession, useOrganizerStore, type OrganizerMessage } from '@/store/organizerStore'
import { useTaskStore } from '@/store/taskStore'
import { useFolderStore } from '@/store/folderStore'
import { useLibraryStore } from '@/store/libraryStore'
import { getNoteFolders } from '@/services/noteFolders'
import { listNotes } from '@/services/note'
import { saveOrganizerNote, type OrganizerPlan, type OrganizerSession } from '@/services/organizer'
import { openNoteSource } from '@/utils/openNoteSource'
import './organizer.css'
import SlashCommandMenu from '@/components/SlashCommandMenu'
import { useCompactCommand } from '@/hooks/useCompactCommand'
import { settingsForModel, requestEffortChoices } from '@/utils/aiSettings'
import { useComposerTextarea } from '@/hooks/useComposerTextarea'
import SourceList from '@/components/SourceList'
import { useEffectiveProviderProtocol } from '@/hooks/useEffectiveProviderProtocol'
import { useModelCapabilities } from '@/hooks/useModelCapabilities'
import { webSearchState } from '@/utils/webSearch'
import { useModelWebSearchSettings } from '@/hooks/useModelWebSearchSettings'
import useModelContext from '@/hooks/useModelContext'
import WorkProgress from '@/components/WorkProgress'
import AssistantMarkdown from './AssistantMarkdown'
import VideoCandidatesCard from './VideoCandidatesCard'
import PlanActionCard from './PlanActionCard'
import { noteTitle } from '@/utils/noteTitle'
import { ChatSkeleton } from '@/components/skeletons'

const suggestions = [
  '对比我笔记里同一主题的不同观点与做法',
  '围绕我最近关注的主题，找几个值得延伸看的视频',
  '梳理我库里这个主题的学习顺序与核心要点',
  '读一下最近的笔记，帮我按主题整理文件夹和标签',
]

function formatSessionOption(session: OrganizerSession): string {
  const firstPrompt = session.history.find(item => item.role === 'user')?.content.replace(/\s+/g, ' ').trim().slice(0, 22) || '新对话'
  const stamp = new Date(session.updated_at * 1000).toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
  const badge = session.status === 'awaiting_approval'
    ? ' [待确认]'
    : session.status === 'interrupted'
      ? ' [已中断]'
      : session.status === 'planning'
        ? ' [处理中]'
        : ''
  return `${firstPrompt}${badge} · ${stamp}`
}

const statusNames = {
  idle: '可以开始对话',
  planning: '正在处理中',
  executing: '正在执行操作',
  undoing: '正在撤销操作',
  clarification: '需要补充信息',
  refused: '等待调整需求',
  awaiting_approval: '等待确认计划',
  completed: '本轮已完成',
  cancelled: '已停止，可继续对话',
  failed: '请求未完成',
  interrupted: '上次处理已中断',
} as const

// “已执行”“请指定文件夹”这类操作结果不值得存成笔记
const MIN_NOTE_LENGTH = 80
const isWorthSaving = (message: OrganizerMessage) =>
  !message.plan?.operations.length && message.text.replace(/[\s#*_`>|-]/g, '').length >= MIN_NOTE_LENGTH

interface OrganizerMessageItemProps {
  message: OrganizerMessage
  sessionId?: string
  busy: boolean
  executing: boolean
  pending: boolean
  saving: boolean
  resolveNoteTitle: (plan: OrganizerPlan, id: string) => string
  onExecute: (message: OrganizerMessage) => void
  onUndo: (message: OrganizerMessage) => void
  onCancel: (messageId: string) => void
  onSaveAsNote: (message: OrganizerMessage) => void
  onOpenSavedNote: (taskId: string) => void
}

const OrganizerMessageItem = memo(function OrganizerMessageItem({
  message,
  sessionId,
  busy,
  executing,
  pending,
  saving,
  resolveNoteTitle,
  onExecute,
  onUndo,
  onCancel,
  onSaveAsNote,
  onOpenSavedNote,
}: OrganizerMessageItemProps) {
  const showStreamingBody = Boolean(message.active && message.work_phase === 'generating' && message.text.trim())
  const showWorkText = Boolean(message.active && message.work_phase !== 'generating' && message.text.trim())
  const hasCandidates = Boolean((message.video_candidates && message.video_candidates.length > 0) || message.video_search_meta?.warnings?.length)
  const canSaveAsNote = Boolean(
    sessionId
    && message.role === 'assistant'
    && !message.active
    && (message.saved_note_id || isWorthSaving(message))
    && !['cancelled', 'superseded'].includes(message.phase || '')
    && !message.text.startsWith('模型请求未完成：')
    && !message.text.startsWith('当前任务已停止'),
  )

  return (
    <article className={`organizer-message organizer-message--${message.role}`} data-active={message.active || undefined}>
      {message.role === 'user' && <p className="organizer-message-text">{message.text}</p>}
      {message.role === 'assistant' && (
        <WorkProgress
          entries={message.work_log}
          text={showWorkText ? message.text : undefined}
          events={message.tool_events}
          active={message.active}
          phase={message.work_phase}
        />
      )}
      {message.role === 'assistant' && ((!message.active && message.text) || showStreamingBody) && (
        <AssistantMarkdown content={message.text} streaming={Boolean(message.active)} />
      )}
      {!!message.sources?.length && <SourceList sources={message.sources} />}

      {hasCandidates && sessionId && (
        <VideoCandidatesCard
          sessionId={sessionId}
          candidates={message.video_candidates || []}
          meta={message.video_search_meta}
          disabled={Boolean(message.active)}
        />
      )}

      {message.phase === 'superseded' && <div className="organizer-result">旧计划已被后续需求替代，不能再执行。</div>}
      {message.plan?.query_note_ids?.length ? (
        <ul className="organizer-query-results">
          {message.plan.query_note_ids.map(id => <li key={id}>{resolveNoteTitle(message.plan!, id)}</li>)}
        </ul>
      ) : null}

      {message.plan && message.plan.operations.length > 0 && (
        <PlanActionCard
          message={message}
          busy={busy}
          executing={executing}
          pendingExists={pending}
          onExecute={onExecute}
          onUndo={onUndo}
          onCancel={onCancel}
        />
      )}

      {canSaveAsNote && (
        <div className="organizer-message-actions">
          {message.saved_note_id ? (
            <button
              type="button"
              className="organizer-save-note-btn is-saved"
              onClick={() => onOpenSavedNote(message.saved_note_id!)}
            >
              <ExternalLink size={12} aria-hidden="true" />
              <span>打开已存笔记</span>
            </button>
          ) : (
            <button
              type="button"
              className="organizer-save-note-btn"
              disabled={saving}
              onClick={() => onSaveAsNote(message)}
            >
              {saving
                ? <Loader2 size={12} className="organizer-spin" aria-hidden="true" />
                : <BookmarkPlus size={12} aria-hidden="true" />}
              <span>存为新笔记</span>
            </button>
          )}
        </div>
      )}
    </article>
  )
})

interface OrganizerComposerProps {
  model: ReturnType<typeof useOrganizerStore.getState>['model']
  controls: ReturnType<typeof useModelWebSearchSettings>
  contextBudget: ReturnType<typeof useModelContext>['budget']
  session: OrganizerSession | null
  busyState: ReturnType<typeof useOrganizerStore.getState>['busy']
  busy: boolean
  pending: boolean
  catalogError: string | null
  catalogLoading: boolean
  onReloadCatalog: () => void
  onSend: (instruction: string) => void
}

const OrganizerComposer = memo(function OrganizerComposer({
  model,
  controls,
  contextBudget,
  session,
  busyState,
  busy,
  pending,
  catalogError,
  catalogLoading,
  onReloadCatalog,
  onSend,
}: OrganizerComposerProps) {
  const draft = useOrganizerStore(state => state.draft)
  const setDraft = useOrganizerStore(state => state.setDraft)
  const setModel = useOrganizerStore(state => state.setModel)
  const setControls = useOrganizerStore(state => state.setControls)
  const cancel = useOrganizerStore(state => state.cancel)
  const sendKey = useInterfaceStore(current => current.sendKey)
  const composer = useComposerTextarea(draft, 54)
  const slash = useCompactCommand(draft, busy || session?.status === 'planning', () => onSend('/compact'))
  const disabled = busy || session?.status === 'planning' || !model || !draft.trim()

  const triggerSend = (override?: string) => {
    const instruction = (override ?? draft).trim()
    if (!instruction || !model || busy || session?.status === 'planning') return
    onSend(instruction)
  }

  return (
    <div className="organizer-compose-area">
      <div className="organizer-compose-inner">
        {catalogError && (
          <div className="organizer-error" role="alert">
            {catalogError}
            <button disabled={busy || catalogLoading} onClick={onReloadCatalog}>重新读取</button>
          </div>
        )}
        {!model && <div className="organizer-config-hint">请在左侧「设置 · 模型与 API」中选择知识助手默认模型。</div>}
        <div className="organizer-composer">
          <SlashCommandMenu open={slash.open} id={slash.id} onSelect={slash.select} />
          <textarea
            ref={composer}
            aria-controls={slash.open ? slash.id : undefined}
            aria-activedescendant={slash.open ? `${slash.id}-compact` : undefined}
            onBlur={slash.dismiss}
            aria-label="向知识助手提问、搜索视频或整理笔记"
            maxLength={4000}
            placeholder={pending ? '继续补充或调整当前计划…' : '提问全库笔记、搜索 B 站 / YouTube 视频或自然语言整理资料…'}
            value={draft}
            onChange={event => setDraft(event.target.value)}
            onKeyDown={event => {
              if (slash.onKeyDown(event)) return
              if (shouldSendMessage(event, useInterfaceStore.getState().sendKey)) {
                event.preventDefault()
                triggerSend()
              }
            }}
            rows={1}
          />
          <div className="organizer-compose-toolbar">
            <AIControls
              contextBudget={contextBudget}
              modelPicker={
                <PurposeModelPicker
                  inline
                  value={model}
                  onChange={setModel}
                  label="知识助手模型"
                  disabled={busy}
                  controls={controls}
                  onControlsChange={setControls}
                />
              }
              modelName={model?.model_name}
              value={controls}
              context={session?.context || undefined}
              draft={draft}
            />
            {(busyState === 'planning' || busyState === 'compacting' || session?.status === 'planning') && session ? (
              <button className="organizer-send" aria-label="停止知识助手处理" title="停止当前处理" onClick={() => void cancel()}>
                <X size={17} aria-hidden="true" />
              </button>
            ) : (
              <button className="organizer-send" aria-label="发送消息给知识助手" title={sendShortcutLabel(sendKey)} disabled={disabled} onClick={() => triggerSend()}>
                {busy ? <Loader2 size={17} className="organizer-spin" aria-hidden="true" /> : <ArrowUp size={18} aria-hidden="true" />}
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  )
})

export default function OrganizerPage() {
  const navigate = useNavigate()
  const session = useOrganizerStore(state => state.session)
  const sessions = useOrganizerStore(state => state.sessions)
  const messages = useOrganizerStore(state => state.messages)
  const busyState = useOrganizerStore(state => state.busy)
  const initialized = useOrganizerStore(state => state.initialized)
  const error = useOrganizerStore(state => state.error)
  const errorDetails = useOrganizerStore(state => state.errorDetails)
  const compactNotice = useOrganizerStore(state => state.compactNotice)
  const storeControls = useOrganizerStore(state => state.controls)
  const storeModel = useOrganizerStore(state => state.model)
  const modelOverridden = useOrganizerStore(state => state.modelOverridden)
  const retentionPreview = useOrganizerStore(state => state.retentionPreview)
  const defaultModel = usePurposeModelStore(current => current.defaults.organizer)
  const model = modelOverridden ? storeModel : defaultModel
  const tasks = useTaskStore(current => current.tasks)
  const loadFolders = useFolderStore(current => current.loadFolders)
  const loadLibrary = useLibraryStore(current => current.loadLibrary)
  const [catalogError, setCatalogError] = useState<string | null>(null)
  const [catalogLoading, setCatalogLoading] = useState(true)
  const [savingMessageId, setSavingMessageId] = useState<string | null>(null)
  const protocol = useEffectiveProviderProtocol(model?.provider_id)
  const { capabilities } = useModelCapabilities(model?.provider_id, model?.model_name, protocol)
  const controls = useModelWebSearchSettings(model, storeControls, true, capabilities?.external_search_available, capabilities?.native_search_fallback)
  const { budget: contextBudget } = useModelContext(model?.provider_id, model?.model_name)
  const bottom = useRef<HTMLDivElement>(null)
  const busy = Boolean(busyState) || session?.status === 'executing' || session?.status === 'undoing'
  const pendingMessage = useMemo(() => messages.find(message => message.phase === 'pending'), [messages])
  const pending = Boolean(pendingMessage)
  const pendingId = pendingMessage?.id
  const [planVisible, setPlanVisible] = useState(true)
  useEffect(() => {
    setPlanVisible(true)
    const card = pendingId && document.getElementById(`organizer-plan-${pendingId}`)
    if (!card) return
    const observer = new IntersectionObserver(entries => setPlanVisible(entries[entries.length - 1].isIntersecting), { threshold: 0.05 })
    observer.observe(card)
    return () => observer.disconnect()
  }, [pendingId])
  const detachedPlanning = !busyState && session?.status === 'planning'

  const loadCatalog = useCallback(async () => {
    setCatalogLoading(true)
    setCatalogError(null)
    try {
      const [notes] = await Promise.all([listNotes(), loadFolders(), loadLibrary()])
      useTaskStore.setState({ tasks: notes })
    } catch {
      setCatalogError('笔记库读取失败，请重试后再提交指令。')
    } finally {
      setCatalogLoading(false)
    }
  }, [loadFolders, loadLibrary])

  useEffect(() => { void loadCatalog() }, [loadCatalog])

  useEffect(() => {
    const initialize = () => { void useOrganizerStore.getState().initialize() }
    initialize()
    window.addEventListener('focus', initialize)
    return () => window.removeEventListener('focus', initialize)
  }, [])

  // 只在内容真的变长时跟随到底；执行、撤销只改原计划卡片，滚动会让它从眼前跳走
  const last = messages[messages.length - 1]
  const contentMark = [session?.session_id, messages.length, last?.id, last?.text.length, last?.work_log?.length, last?.video_candidates?.length, busyState === 'planning', busyState === 'compacting', error].join('|')
  const followedMark = useRef('')
  const changingPlan = useRef(false)
  useEffect(() => {
    const changed = followedMark.current !== contentMark
    followedMark.current = contentMark
    const acting = busyState === 'executing' || busyState === 'undoing'
    const settled = changingPlan.current
    changingPlan.current = acting
    if (changed && !acting && !settled) bottom.current?.scrollIntoView({ block: 'end', behavior: scrollMotion() })
  }, [contentMark, busyState])

  const refreshAfterChange = useCallback(async () => {
    setCatalogLoading(true)
    try {
      const folderData = await getNoteFolders()
      useFolderStore.setState({ ...folderData, loadState: 'ready', errorMessage: null })
      const [notes] = await Promise.all([listNotes(), loadLibrary()])
      useTaskStore.setState({ tasks: notes })
      setCatalogError(null)
    } catch {
      setCatalogError('操作已由后端确认，但笔记库刷新失败。请重试刷新以核对当前状态。')
    } finally {
      setCatalogLoading(false)
    }
  }, [loadLibrary])

  const send = useCallback((instruction: string) => {
    if (!instruction || !model || busy || session?.status === 'planning') return
    void useOrganizerStore.getState().send({
      instruction,
      ...webSearchState(
        settingsForModel(controls, model.model_name, requestEffortChoices(model.model_name, protocol)),
        capabilities,
      ).settings,
      context_limit: contextBudget.user_limit,
      protocol,
      provider_id: model.provider_id,
      model_name: model.model_name,
      scope: { kind: 'all' },
    })
  }, [model, busy, session?.status, controls, protocol, capabilities, contextBudget.user_limit])

  const perform = useCallback(async (message: OrganizerMessage, undo = false) => {
    const store = useOrganizerStore.getState()
    if (await (undo ? store.undo(message.id) : store.execute(message.id))) await refreshAfterChange()
  }, [refreshAfterChange])

  const handleExecuteMessage = useCallback((message: OrganizerMessage) => {
    void perform(message, false)
  }, [perform])

  const handleUndoMessage = useCallback((message: OrganizerMessage) => {
    void perform(message, true)
  }, [perform])

  const handleCancelMessage = useCallback((messageId: string) => {
    void useOrganizerStore.getState().cancel(messageId)
  }, [])

  const handleSaveAsNote = useCallback(async (message: OrganizerMessage) => {
    const sessionId = useOrganizerStore.getState().session?.session_id
    if (!sessionId || savingMessageId || message.active) return
    setSavingMessageId(message.id)
    try {
      const saved = await saveOrganizerNote(sessionId, { message_id: message.id })
      useOrganizerStore.getState().markMessageSaved(message.id, saved.task_id, saved.title)
      try {
        const notes = await listNotes()
        useTaskStore.setState({ tasks: notes })
      } catch { /* Non-fatal library sync failure */ }
      toast.success(saved.already_saved ? '已关联到已保存的笔记' : `已保存为新笔记：${saved.title}`)
    } catch (err) {
      const msg = (err as { msg?: string; message?: string })?.msg || (err as Error)?.message || '保存为新笔记失败'
      toast.error(msg)
    } finally {
      setSavingMessageId(null)
    }
  }, [savingMessageId])

  const handleOpenSavedNote = useCallback(async (taskId: string) => {
    try {
      if (await openNoteSource({ note_id: taskId, source_type: 'note', text: '' })) navigate('/?view=read')
    } catch {
      toast.error('该笔记暂不可用，请刷新笔记库后重试')
    }
  }, [navigate])

  const taskTitleMap = useMemo(
    () => new Map(tasks.map(task => [task.id, noteTitle(task, '')])),
    [tasks],
  )
  const resolveNoteTitle = useCallback(
    (plan: OrganizerPlan, id: string) => plan.notes?.find(note => note.id === id)?.title || taskTitleMap.get(id) || `笔记 ${id}`,
    [taskTitleMap],
  )
  const sessionOptions = useMemo(
    () => [
      { value: '', label: '选择历史对话' },
      ...sessions.map(item => ({
        value: item.session_id,
        label: formatSessionOption(item),
      })),
    ],
    [sessions],
  )

  const restoring = !messages.length && !initialized && hasRememberedSession()

  return (
    <main className={`organizer-page ${!messages.length && !restoring ? 'organizer-page--empty' : ''}`}>
      <header className="organizer-topbar">
        <span className="organizer-title">知识助手</span>
        <ChoiceSelect
          className="organizer-session-select"
          label="历史对话"
          value={session?.session_id || ''}
          disabled={busy}
          onChange={id => { if (id) void useOrganizerStore.getState().restore(id) }}
          options={sessionOptions}
        />
        <button className="organizer-text-button" onClick={() => void useOrganizerStore.getState().clear()} disabled={busy || !messages.length}>
          <Plus size={14} aria-hidden="true" />
          新对话
        </button>
      </header>

      <div className="organizer-canvas">
        {(!!messages.length || restoring) && (
          <div className="organizer-current-target">
            <span>全库对话 · 自动检索与工具协作</span>
            <span>{busyState === 'compacting' ? '压缩中' : busyState === 'loading' ? '读取中' : session ? statusNames[session.status] : ''}</span>
          </div>
        )}
        {compactNotice && <div className="organizer-current-target" role="status">{compactNotice}</div>}
        {detachedPlanning && (
          <aside className="organizer-pending-summary" role="status">
            <span>后台仍在处理上一轮请求，可手动刷新同步或停止当前任务。</span>
            <div>
              <button type="button" onClick={() => void useOrganizerStore.getState().refresh()}><RefreshCw size={13} aria-hidden="true" />刷新状态</button>
              <button type="button" onClick={() => void useOrganizerStore.getState().cancel()}><X size={13} aria-hidden="true" />停止</button>
            </div>
          </aside>
        )}
        {session?.status === 'interrupted' && (
          <aside className="organizer-pending-summary" role="status">
            <span>上次处理已中断，恢复后可继续对话；不会自动执行计划。</span>
            <button disabled={busy} onClick={() => void useOrganizerStore.getState().recover()}><RotateCcw size={13} aria-hidden="true" />恢复对话</button>
          </aside>
        )}
        {pendingMessage && !planVisible && (
          <div className="organizer-pending-overlay">
            <aside className="organizer-pending-summary" aria-label="待确认计划">
              <div><strong title="核对计划后执行；输入新要求可修改计划">待确认 · {pendingMessage.plan!.operations.length} 项操作</strong></div>
              <div>
                <button onClick={() => document.getElementById(`organizer-plan-${pendingMessage.id}`)?.scrollIntoView({ block: 'start', behavior: scrollMotion() })}>详情</button>
                <button disabled={busy} onClick={() => void useOrganizerStore.getState().cancel(pendingMessage.id)}>取消</button>
                <button className="organizer-primary" disabled={busy} onClick={() => void perform(pendingMessage)}><Check size={13} aria-hidden="true" />确认执行</button>
              </div>
            </aside>
          </div>
        )}

        <section className="organizer-thread" aria-label="知识助手对话">
          <div className="organizer-thread-inner">
            {restoring && <ChatSkeleton />}
            {!messages.length && !restoring && (
              <div className="organizer-welcome">
                <h1>跨库问答、发现视频与整理笔记</h1>
                <div className="organizer-suggestions">
                  {suggestions.map(text => (
                    <button key={text} type="button" disabled={busy} onClick={() => useOrganizerStore.getState().setDraft(text)}>
                      <span>{text}</span>
                      <ArrowUp size={13} aria-hidden="true" />
                    </button>
                  ))}
                </div>
              </div>
            )}

            {messages.map(message => (
              <OrganizerMessageItem
                key={message.id}
                message={message}
                sessionId={session?.session_id}
                busy={busy}
                executing={busyState === 'executing'}
                pending={pending}
                saving={savingMessageId === message.id}
                resolveNoteTitle={resolveNoteTitle}
                onExecute={handleExecuteMessage}
                onUndo={handleUndoMessage}
                onCancel={handleCancelMessage}
                onSaveAsNote={handleSaveAsNote}
                onOpenSavedNote={handleOpenSavedNote}
              />
            ))}

            {busyState && busyState !== 'loading' && !messages.some(message => message.active) && <WorkProgress active phase={busyState} />}
            {error && (
              <div className="organizer-error" role="alert">
                {error}
                {errorDetails && (
                  <details className="organizer-error-details">
                    <summary>查看错误详情</summary>
                    <dl>
                      <dt>类别</dt><dd>{errorDetails.kind}</dd>
                      <dt>HTTP 状态</dt><dd>{errorDetails.http_status ?? '未提供'}</dd>
                      <dt>供应商代码</dt><dd>{errorDetails.upstream_code || '未提供'}</dd>
                      <dt>请求 ID</dt><dd>{errorDetails.request_id || '未提供'}</dd>
                      <dt>协议</dt><dd>{errorDetails.protocol}</dd>
                      <dt>时间</dt><dd>{errorDetails.occurred_at}</dd>
                    </dl>
                    <p>{errorDetails.detail}</p>
                  </details>
                )}
              </div>
            )}
            <div ref={bottom} />
          </div>
        </section>

        <OrganizerComposer
          model={model}
          controls={controls}
          contextBudget={contextBudget}
          session={session}
          busyState={busyState}
          busy={busy}
          pending={pending}
          catalogError={catalogError}
          catalogLoading={catalogLoading}
          onReloadCatalog={loadCatalog}
          onSend={send}
        />
      </div>

      <OrganizerRetentionDialog
        preview={retentionPreview}
        busy={Boolean(busyState)}
        error={error}
        onCancel={useOrganizerStore.getState().cancelCreation}
        onConfirm={() => void useOrganizerStore.getState().confirmCreation()}
      />
    </main>
  )
}
