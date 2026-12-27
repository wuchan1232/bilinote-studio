import { create } from 'zustand'
import { createJSONStorage, persist } from 'zustand/middleware'
import { automaticSearchSettings, defaultAISettings, type AISettings } from '@/utils/aiSettings'
import {
  actOrganizerSession,
  compactOrganizerSession,
  createOrganizerSession,
  getOrganizerSession,
  listOrganizerSessions,
  previewOrganizerRetention,
  retentionFailure,
  streamOrganizerSessionMessage,
  type EnqueueCandidatesResult,
  type OrganizerPlan,
  type OrganizerPlanRequest,
  type OrganizerResult,
  type OrganizerRetentionPreview,
  type OrganizerScope,
  type OrganizerSession,
  type OrganizerStreamEvent,
  type VideoCandidate,
  type VideoSearchMeta,
} from '@/services/organizer'
import type { PurposeModelSelection } from '@/store/purposeModelStore'
import type { ChatErrorDetails, ChatSource, ToolEvent } from '@/services/chat'
import { useModelWebSearchStore } from '@/store/modelWebSearchStore'

export interface OrganizerMessage {
  id: string
  role: 'user' | 'assistant'
  text: string
  scopeLabel?: string
  plan?: OrganizerPlan
  result?: OrganizerResult
  phase?: 'pending' | 'executed' | 'undone' | 'cancelled' | 'superseded'
  sources?: ChatSource[]
  tool_events?: ToolEvent[]
  work_log?: string[]
  video_candidates?: VideoCandidate[]
  video_search_meta?: VideoSearchMeta
  saved_note_id?: string
  saved_note_title?: string
  active?: boolean
  work_phase?: string
}

interface OrganizerStore {
  messages: OrganizerMessage[]
  session: OrganizerSession | null
  sessions: OrganizerSession[]
  initialized: boolean
  draft: string
  scope: OrganizerScope['kind']
  folderId: string
  selectedIds: string[]
  model: PurposeModelSelection | null
  modelOverridden: boolean
  controls: AISettings
  setControls: (controls: AISettings) => void
  busy: 'planning' | 'executing' | 'undoing' | 'loading' | 'cancelling' | 'compacting' | null
  compactNotice: string | null
  error: string | null
  errorDetails: ChatErrorDetails | null
  retentionPreview: OrganizerRetentionPreview | null
  confirmCreation: () => Promise<void>
  cancelCreation: () => void
  setDraft: (draft: string) => void
  setScope: (scope: OrganizerScope['kind']) => void
  setFolderId: (folderId: string) => void
  toggleNote: (id: string) => void
  setSelectedIds: (ids: string[]) => void
  setModel: (model: PurposeModelSelection | null) => void
  initialize: () => Promise<void>
  restore: (id: string) => Promise<void>
  refresh: () => Promise<void>
  recover: () => Promise<void>
  send: (request: OrganizerPlanRequest, scopeLabel?: string) => Promise<void>
  execute: (messageId: string) => Promise<boolean>
  undo: (messageId: string) => Promise<boolean>
  cancel: (messageId?: string) => Promise<void>
  clear: () => Promise<void>
  markMessageSaved: (messageId: string, taskId: string, title: string) => void
  markCandidatesEnqueued: (enqueued: EnqueueCandidatesResult['enqueued'], batchId?: string) => void
}

const storageKey = 'bilinote-organizer-active-session-v1' + (typeof location !== 'undefined' && new URLSearchParams(location.search).get('engine') === 'graph' ? '-graph' : '')
const remember = (id: string) => { try { localStorage.setItem(storageKey, id) } catch { /* Storage is optional. */ } }
const remembered = () => { try { return localStorage.getItem(storageKey) } catch { return null } }
export const hasRememberedSession = () => Boolean(remembered())
const onNextFrame = (run: () => void) => {
  if (typeof requestAnimationFrame !== 'function') {
    const timer = setTimeout(run, 16)
    return () => clearTimeout(timer)
  }
  const frame = requestAnimationFrame(run)
  return () => cancelAnimationFrame(frame)
}
const errorText = (error: unknown) => {
  const detail = error as { msg?: string; message?: string }
  return detail?.msg || detail?.message || '请求未完成，请检查连接后重试。'
}
const errorDetails = (error: unknown): ChatErrorDetails | null =>
  (error as { data?: { error_details?: ChatErrorDetails } })?.data?.error_details || null
const missingSession = (error: unknown) => (error as { code?: number })?.code === 404
const isAbortError = (error: unknown) => (error as { name?: string })?.name === 'AbortError'
const supported = ['create_folder', 'rename_folder', 'move_notes', 'set_tags', 'archive', 'restore']

const snapshotMessages = (session: OrganizerSession): OrganizerMessage[] => {
  if (!session.session_id || !Number.isInteger(session.revision) || !Array.isArray(session.history)) {
    throw new Error('会话返回格式无效，请重新读取。')
  }
  if (
    session.plan
    && (
      !Array.isArray(session.plan.operations)
      || session.plan.operations.some(operation => !supported.includes(operation.type))
      || (session.plan.operations.length && (!session.plan.plan_id || session.plan.metadata_only !== true))
    )
  ) {
    throw new Error('计划缺少安全确认信息，未执行任何操作。')
  }
  const messages: OrganizerMessage[] = session.history
    .filter(item => item.role !== 'system')
    .map(item => ({
      id: item.id,
      role: item.role as 'user' | 'assistant',
      text: item.content,
      sources: item.sources?.map(source => ({ ...source })),
      tool_events: item.tool_events?.map(event => ({ ...event })),
      work_log: item.work_log ? [...item.work_log] : undefined,
      video_candidates: item.video_candidates?.map(cand => ({ ...cand })),
      video_search_meta: item.video_search_meta ? {
        platform_status: item.video_search_meta.platform_status ? { ...item.video_search_meta.platform_status } : undefined,
        warnings: item.video_search_meta.warnings ? [...item.video_search_meta.warnings] : undefined,
      } : undefined,
      saved_note_id: item.saved_note_id,
      saved_note_title: item.saved_note_title,
      phase: (['executed', 'undone', 'cancelled', 'superseded'].includes(item.phase || '')
        ? item.phase as OrganizerMessage['phase']
        : undefined),
    }))
  // 计划始终挂在提出它的那条回复下；执行、撤销会再追加回复，跟着最后一条走会让卡片跳位。
  // 旧会话的历史没有 plan_id，按待确认阶段回退。
  const findAssistant = (match: (item: OrganizerSession['history'][number]) => boolean) => {
    const id = [...session.history].reverse().find(item => item.role === 'assistant' && match(item))?.id
    return id === undefined ? -1 : messages.findIndex(item => item.id === id)
  }
  let owner = session.plan?.plan_id ? findAssistant(item => item.plan_id === session.plan!.plan_id) : -1
  if (owner < 0 && (session.status === 'awaiting_approval' || session.result)) owner = findAssistant(item => (item.phase as string) === 'awaiting_approval')
  if (owner < 0) owner = findAssistant(() => true)
  if (session.plan && owner >= 0) {
    messages[owner] = {
      ...messages[owner],
      plan: session.plan,
      result: session.result || undefined,
      phase: session.status === 'awaiting_approval'
        ? 'pending'
        : session.result?.status === 'undone'
          ? 'undone'
          : session.result?.status === 'executed'
            ? 'executed'
            : session.status === 'cancelled'
              ? 'cancelled'
              : undefined,
    }
  }
  if (session.status === 'planning') {
    messages.push({
      id: `${session.session_id}:${session.revision}:stream`,
      role: 'assistant',
      text: session.streaming_reply || '',
      sources: session.streaming_sources?.map(source => ({ ...source })),
      tool_events: session.streaming_tool_events?.map(event => ({ ...event })),
      work_log: session.streaming_work_log ? [...session.streaming_work_log] : [],
      video_candidates: session.streaming_candidates?.map(cand => ({ ...cand })),
      active: true,
      work_phase: session.streaming_phase || 'planning',
    })
  }
  return messages
}

let epoch = 0
let activeStreamAbort: AbortController | null = null

export const useOrganizerStore = create<OrganizerStore>()(persist((set, get) => {
  let trustedSnapshot = true
  let runtimeId: string | null = null

  const acceptRuntime = (next?: string) => {
    if (!next) return
    let previous = runtimeId
    try { previous ||= localStorage.getItem(storageKey + '-runtime') } catch { /* optional */ }
    runtimeId = next
    if (previous !== next) {
      ++epoch
      activeStreamAbort?.abort()
      activeStreamAbort = null
      pendingCreation = null
      try { localStorage.removeItem(storageKey) } catch { /* optional */ }
      set({ session: null, messages: [], error: null, errorDetails: null, retentionPreview: null, scope: 'all', folderId: 'default', selectedIds: [] })
    }
    try { localStorage.setItem(storageKey + '-runtime', next) } catch { /* optional */ }
  }

  let pendingCreation: { scope: OrganizerScope; request?: OrganizerPlanRequest; requestId: string } | null = null

  const forgetMissing = () => {
    const id = get().session?.session_id || remembered()
    try { localStorage.removeItem(storageKey) } catch { /* optional */ }
    set(state => ({
      session: null,
      messages: [],
      sessions: state.sessions.filter(item => item.session_id !== id),
      error: '当前知识助手对话已被清理。请选择历史对话，或直接输入需求继续。',
    }))
  }

  const handleRetention = (preview: OrganizerRetentionPreview) => {
    if (preview.blocked) {
      pendingCreation = null
      set({ retentionPreview: null, error: '运行中或已中断的知识助手会话受到保护，目前无法腾出位置。请先完成或恢复这些会话，再新建对话。' })
      return
    }
    set({ retentionPreview: preview, error: '会话列表可能已变化，请审阅当前清理名单后确认。' })
  }

  const apply = (session: OrganizerSession, token = epoch, restoreScope = false) => {
    if (token !== epoch) return
    const current = get().session
    if (current?.session_id === session.session_id && current.revision > session.revision) return
    if (current?.session_id === session.session_id && current.revision === session.revision) {
      const currentSequence = Math.max(0, ...current.events.map(event => event.sequence))
      const nextSequence = Math.max(0, ...session.events.map(event => event.sequence))
      if (session.updated_at < current.updated_at || nextSequence < currentSequence) return
      const active = ['planning', 'executing', 'undoing']
      if (active.includes(session.status) && !active.includes(current.status) && session.updated_at <= current.updated_at && nextSequence <= currentSequence) return
    }
    trustedSnapshot = false
    const messages = snapshotMessages(session)
    trustedSnapshot = true
    remember(session.session_id)
    set(state => ({
      session,
      messages,
      error: session.error,
      errorDetails: session.error_details || null,
      ...(restoreScope ? { scope: 'all' as const, folderId: 'default', selectedIds: [] } : {}),
      sessions: [session, ...state.sessions.filter(item => item.session_id !== session.session_id)],
    }))
  }

  const reloadAfterError = async (id: string, token: number, error: unknown) => {
    try {
      const latest = await getOrganizerSession(id)
      if (token === epoch) apply(latest, token)
    } catch (reloadError) {
      if (token === epoch && missingSession(reloadError)) {
        forgetMissing()
        return
      }
    }
    if (token === epoch) {
      const currentStatus = get().session?.status
      const baseMsg = errorText(error)
      const hint = currentStatus === 'planning'
        ? `${baseMsg}（已同步会话快照，可点击“刷新状态”或“停止”）`
        : baseMsg
      set({
        error: hint,
        errorDetails: errorDetails(error) || get().session?.error_details || null,
      })
    }
  }

  const streamTurn = async (id: string, baseSession: OrganizerSession, request: OrganizerPlanRequest, token: number) => {
    const controller = new AbortController()
    activeStreamAbort = controller
    const userPlaceholderId = `${id}:pending-user:${token}`
    const assistantPlaceholderId = `${id}:pending-assistant:${token}`

    // 立即呈现用户提问与流式占位项，待 done 收到权威快照后整体替换，杜绝重复消息
    set(state => {
      const cleanBase = state.messages.filter(m => !m.active)
      return {
        messages: [
          ...cleanBase,
          { id: userPlaceholderId, role: 'user', text: request.instruction },
          {
            id: assistantPlaceholderId,
            role: 'assistant',
            text: '',
            active: true,
            work_phase: 'preparing',
            work_log: [],
            tool_events: [],
          },
        ],
      }
    })

    const patchStreamAssistant = (updater: (prev: OrganizerMessage) => OrganizerMessage) => {
      if (token !== epoch) return
      set(state => ({
        messages: state.messages.map(m => (m.id === assistantPlaceholderId ? updater(m) : m)),
      }))
    }

    // 模型一帧内可能送来很多片段，每个都更新会让整页反复重绘；按帧合并。
    let pendingText = ''
    let cancelFlush: (() => void) | undefined
    const flushText = () => {
      cancelFlush?.()
      cancelFlush = undefined
      if (!pendingText) return
      const chunk = pendingText
      pendingText = ''
      patchStreamAssistant(prev => ({ ...prev, text: (prev.text || '') + chunk, work_phase: 'generating' }))
    }

    const onEvent = (event: OrganizerStreamEvent) => {
      if (token !== epoch) return
      if (event.type === 'delta') {
        pendingText += event.text || ''
        if (pendingText && !cancelFlush) cancelFlush = onNextFrame(flushText)
        return
      }
      flushText()
      if (event.type === 'reset') {
        patchStreamAssistant(prev => ({ ...prev, text: '' }))
      } else if (event.type === 'work') {
        patchStreamAssistant(prev => {
          const nextLog = [...(prev.work_log || [])]
          let nextText = prev.text
          if (event.text !== undefined) {
            const trimmed = event.text.trim()
            if (trimmed) nextLog.push(trimmed)
            nextText = ''
          }
          return {
            ...prev,
            text: nextText,
            work_log: nextLog,
            work_phase: event.phase || prev.work_phase,
          }
        })
      } else if (event.type === 'tool' && event.event) {
        const record = event.event
        patchStreamAssistant(prev => {
          const existing = prev.tool_events || []
          if (record.id && existing.some(old => old.id === record.id)) return prev
          return { ...prev, tool_events: [...existing, record] }
        })
      } else if (event.type === 'sources' && Array.isArray(event.sources)) {
        const incoming = event.sources.map(s => ({ ...s }))
        patchStreamAssistant(prev => ({ ...prev, sources: incoming }))
      } else if (event.type === 'candidates' && Array.isArray(event.candidates)) {
        const incoming = event.candidates.map(c => ({ ...c }))
        patchStreamAssistant(prev => ({
          ...prev,
          video_candidates: incoming,
          video_search_meta: {
            platform_status: event.platform_status ? { ...event.platform_status } : prev.video_search_meta?.platform_status,
            warnings: event.warnings ? [...event.warnings] : prev.video_search_meta?.warnings,
          },
        }))
      } else if (event.type === 'plan' && event.plan) {
        patchStreamAssistant(prev => ({ ...prev, plan: event.plan }))
      }
    }

    try {
      const finalSession = await streamOrganizerSessionMessage(
        id,
        { ...request, expected_revision: baseSession.revision, request_id: crypto.randomUUID() },
        onEvent,
        controller.signal,
      )
      if (finalSession.context?.web_search_fallback && finalSession.context?.web_search_mode === 'external') {
        useModelWebSearchStore.getState().setMode(request.provider_id, request.model_name, 'external')
        window.dispatchEvent(new Event('bilinote-capabilities-updated'))
      }
      apply(finalSession, token)
    } catch (error) {
      flushText()
      throw error
    } finally {
      cancelFlush?.()
      if (activeStreamAbort === controller) {
        activeStreamAbort = null
      }
    }
  }

  const createNew = async (confirmed = false) => {
    const pending = pendingCreation
    if (!pending || get().busy) return
    const token = ++epoch
    set({ busy: 'loading', error: null })
    let id: string | undefined
    try {
      if (!confirmed) {
        const preview = await previewOrganizerRetention('create')
        if (preview.blocked) { handleRetention(preview); return }
        if (preview.evictions.length) { set({ retentionPreview: preview }); return }
      }
      const session = await createOrganizerSession(
        pending.scope,
        confirmed ? get().retentionPreview?.confirmation_token || undefined : undefined,
        pending.requestId,
      )
      if (token !== epoch) return
      id = session.session_id
      const data = await listOrganizerSessions()
      set({ sessions: data.sessions, retentionPreview: null })
      apply(session, token)
      pendingCreation = null
      if (pending.request) {
        set({ busy: 'planning', draft: get().draft.trim() === pending.request.instruction ? '' : get().draft })
        await streamTurn(id, session, pending.request, token)
      } else {
        set({ draft: '' })
      }
    } catch (error) {
      if (isAbortError(error) || token !== epoch) return
      const preview = retentionFailure(error)
      if (preview) handleRetention(preview)
      else if (id) await reloadAfterError(id, token, error)
      else set({ error: errorText(error) })
      if (pending.request && token === epoch && !get().draft) {
        const hasPersisted = get().session?.history.some(m => m.role === 'user' && m.content === pending.request?.instruction)
        if (!hasPersisted) set({ draft: pending.request.instruction })
      }
    } finally {
      if (token === epoch) set({ busy: null })
    }
  }

  const action = async (kind: 'approve' | 'undo', messageId: string) => {
    const state = get()
    const session = state.session
    const message = state.messages.find(item => item.id === messageId)
    if (
      !trustedSnapshot
      || state.busy
      || !session
      || !message?.plan
      || message.plan.plan_id !== session.plan?.plan_id
      || (kind === 'approve' ? session.status !== 'awaiting_approval' : !session.result?.undo_available)
    ) {
      return false
    }
    const token = ++epoch
    set({ busy: kind === 'approve' ? 'executing' : 'undoing', error: null })
    try {
      const result = await actOrganizerSession(session.session_id, kind, {
        expected_revision: session.revision,
        plan_id: message.plan.plan_id,
        request_id: crypto.randomUUID(),
      })
      apply(result, token)
      if (
        result.status !== 'completed'
        || result.result?.plan_id !== message.plan.plan_id
        || result.result.status !== (kind === 'approve' ? 'executed' : 'undone')
      ) {
        throw new Error(kind === 'approve' ? '后端未确认执行成功，请重新读取会话与笔记库核查。' : '后端未确认撤销成功，请重新读取会话与笔记库核查。')
      }
      return token === epoch
    } catch (error) {
      await reloadAfterError(session.session_id, token, error)
      return false
    } finally {
      if (token === epoch) set({ busy: null })
    }
  }

  return {
    messages: [],
    session: null,
    sessions: [],
    initialized: false,
    draft: '',
    scope: 'all',
    folderId: 'default',
    selectedIds: [],
    model: null,
    modelOverridden: false,
    controls: defaultAISettings,
    busy: null,
    error: null,
    errorDetails: null,
    retentionPreview: null,
    compactNotice: null,
    setControls: controls => set({ controls: automaticSearchSettings({ ...controls, context_limit: 272000 }) }),
    confirmCreation: () => createNew(true),
    cancelCreation: () => { if (!get().busy) { pendingCreation = null; set({ retentionPreview: null, error: null }) } },
    setDraft: draft => set({ draft }),
    setScope: scope => set({ scope }),
    setFolderId: folderId => set({ folderId }),
    toggleNote: id => set(state => ({ selectedIds: state.selectedIds.includes(id) ? state.selectedIds.filter(value => value !== id) : [...state.selectedIds, id] })),
    setSelectedIds: selectedIds => set({ selectedIds }),
    setModel: model => set({ model, modelOverridden: true }),
    initialize: async () => {
      if (get().busy) return
      set({ busy: 'loading' })
      try {
        const data = await listOrganizerSessions()
        acceptRuntime(data.runtime_id)
        set({ sessions: data.sessions })
        const id = remembered()
        if (id && data.sessions.some(item => item.session_id === id)) apply(await getOrganizerSession(id), epoch, true)
        else if (id) forgetMissing()
      } catch (error) {
        if (missingSession(error)) forgetMissing()
        else set({ error: errorText(error) })
      } finally {
        set({ initialized: true, busy: null })
      }
    },
    restore: async id => {
      if (get().busy) return
      const token = ++epoch
      set({ busy: 'loading', error: null })
      try {
        apply(await getOrganizerSession(id), token, true)
        set({ draft: '' })
      } catch (error) {
        if (token === epoch) {
          if (missingSession(error)) forgetMissing()
          else set({ error: errorText(error) })
        }
      } finally {
        if (token === epoch) set({ busy: null })
      }
    },
    refresh: async () => {
      const id = get().session?.session_id
      if (!id) return
      const token = epoch
      try {
        const session = await getOrganizerSession(id)
        if (get().session?.session_id === id) apply(session, token)
      } catch (error) {
        if (token === epoch && get().session?.session_id === id) {
          if (missingSession(error)) {
            forgetMissing()
            try { set({ sessions: (await listOrganizerSessions()).sessions }) } catch { /* optional */ }
          } else {
            set({ error: errorText(error) })
          }
        }
      }
    },
    recover: async () => {
      const session = get().session
      if (!session || get().busy || session.status !== 'interrupted') return
      const token = ++epoch
      set({ busy: 'loading', error: null })
      try {
        apply(await actOrganizerSession(session.session_id, 'recover', { expected_revision: session.revision, request_id: crypto.randomUUID() }), token)
      } catch (error) {
        await reloadAfterError(session.session_id, token, error)
      } finally {
        if (token === epoch) set({ busy: null })
      }
    },
    send: async request => {
      if (get().busy || get().retentionPreview || ['planning', 'executing', 'undoing'].includes(get().session?.status || '')) return
      if (['/compact', '压缩上下文'].includes(request.instruction.trim().toLowerCase())) {
        const session = get().session
        if (!session) { set({ compactNotice: '当前没有对话上下文，无需压缩', draft: '' }); return }
        const token = ++epoch
        set({ busy: 'compacting', error: null, compactNotice: null, draft: '' })
        try {
          const result = await compactOrganizerSession(session.session_id, {
            expected_revision: session.revision,
            request_id: crypto.randomUUID(),
            provider_id: request.provider_id,
            model_name: request.model_name,
            protocol: request.protocol || 'openai-chat',
          })
          apply(result, token)
          if (token === epoch) {
            set({
              compactNotice: (result.memory?.compacted_messages || 0) > (session.memory?.compacted_messages || 0)
                ? '上下文压缩完成，完整记录与待确认计划已保留'
                : '当前上下文无需压缩',
            })
          }
        } catch (error) {
          await reloadAfterError(session.session_id, token, error)
          if (token === epoch) set({ draft: request.instruction })
        } finally {
          if (token === epoch) set({ busy: null })
        }
        return
      }
      set({ compactNotice: null })
      set({ busy: 'loading', error: null })
      try {
        const data = await listOrganizerSessions()
        acceptRuntime(data.runtime_id)
        set({ sessions: data.sessions })
      } catch (error) {
        set({ error: errorText(error) })
        return
      } finally {
        set({ busy: null })
      }
      const normalizedRequest: OrganizerPlanRequest = { ...request, scope: request.scope || { kind: 'all' } }
      if (!get().session) {
        pendingCreation = { scope: normalizedRequest.scope, request: normalizedRequest, requestId: crypto.randomUUID() }
        await createNew()
        return
      }
      const token = ++epoch
      set({ busy: 'planning', error: null, draft: '' })
      let id = get().session?.session_id
      try {
        if (!id) {
          const session = await createOrganizerSession(normalizedRequest.scope)
          apply(session, token)
          id = session.session_id
        }
        const session = get().session!
        await streamTurn(id, session, normalizedRequest, token)
      } catch (error) {
        if (isAbortError(error) || token !== epoch) return
        if (id) await reloadAfterError(id, token, error)
        else set({ error: errorText(error) })
        if (token === epoch && !get().draft) {
          const hasPersisted = get().session?.history.some(m => m.role === 'user' && m.content === normalizedRequest.instruction)
          if (!hasPersisted) set({ draft: normalizedRequest.instruction })
        }
      } finally {
        if (token === epoch) set({ busy: null })
      }
    },
    execute: id => action('approve', id),
    undo: id => action('undo', id),
    cancel: async () => {
      const session = get().session
      if (!session || get().busy === 'cancelling' || get().busy === 'executing' || get().busy === 'undoing') return
      const stoppingCompaction = get().busy === 'compacting'
      const token = ++epoch
      activeStreamAbort?.abort()
      activeStreamAbort = null
      set({ busy: 'cancelling', error: null })
      try {
        const latest = await getOrganizerSession(session.session_id)
        apply(
          await actOrganizerSession(
            session.session_id,
            stoppingCompaction ? 'cancel-compaction' : 'cancel',
            { expected_revision: latest.revision, request_id: crypto.randomUUID() },
          ),
          token,
        )
        if (stoppingCompaction && token === epoch) set({ compactNotice: '上下文压缩已停止，完整记录与待确认计划已保留' })
      } catch (error) {
        await reloadAfterError(session.session_id, token, error)
      } finally {
        if (token === epoch) set({ busy: null })
      }
    },
    clear: async () => {
      if (get().busy || get().retentionPreview || !get().messages.length) return
      pendingCreation = { scope: { kind: 'all' }, requestId: crypto.randomUUID() }
      await createNew()
    },
    markMessageSaved: (messageId, taskId, title) => {
      set(state => ({
        messages: state.messages.map(m => (m.id === messageId ? { ...m, saved_note_id: taskId, saved_note_title: title } : m)),
        session: state.session
          ? {
              ...state.session,
              history: state.session.history.map(h => (h.id === messageId ? { ...h, saved_note_id: taskId, saved_note_title: title } : h)),
            }
          : null,
      }))
    },
    markCandidatesEnqueued: (enqueued, batchId) => {
      const map = new Map<string, { task_id: string; job_id: string }>()
      for (const item of enqueued) {
        if (item.candidate_id) map.set(item.candidate_id, { task_id: item.task_id, job_id: item.job_id })
      }
      if (!map.size) return
      const patchList = (list?: VideoCandidate[]) =>
        list?.map(cand => {
          const hit = map.get(cand.candidate_id)
          return hit ? { ...cand, enqueued_task_id: hit.task_id, enqueued_job_id: hit.job_id, enqueued_batch_id: batchId || cand.enqueued_batch_id } : cand
        })
      set(state => ({
        messages: state.messages.map(m => (m.video_candidates ? { ...m, video_candidates: patchList(m.video_candidates) } : m)),
        session: state.session
          ? {
              ...state.session,
              history: state.session.history.map(h => (h.video_candidates ? { ...h, video_candidates: patchList(h.video_candidates) } : h)),
            }
          : null,
      }))
    },
  }
}, {
  name: storageKey + '-composer',
  storage: createJSONStorage(() => localStorage),
  merge: (persisted, current) => {
    const saved = persisted as Partial<OrganizerStore>
    return { ...current, ...saved, controls: automaticSearchSettings(saved?.controls) }
  },
  partialize: state => ({ model: state.model, modelOverridden: state.modelOverridden, controls: state.controls }),
}))
