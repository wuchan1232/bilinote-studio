import request from '@/utils/request'
import { getStudioAuthHeaders } from '@/utils/studioAuth'
import { withProviderProtocol } from './providerProtocol'
import { readJsonEventStream } from '@/utils/eventStream'
import type { ChatErrorDetails, ChatSource, ToolEvent } from '@/services/chat'
import type { ProviderProtocol } from '@/store/providerProtocolStore'
import type { ReasoningEffort } from '@/utils/aiSettings'

export type OrganizerScope = { kind: 'all' | 'folder' | 'selected'; folder_id?: string; task_ids?: string[] }

export interface TagDiffItem {
  task_id: string
  title: string
  before: string[]
  after: string[]
  added: string[]
  removed: string[]
}

export type OrganizerOperation = {
  type: 'create_folder' | 'rename_folder' | 'move_notes' | 'set_tags' | 'archive' | 'restore'
  ref?: string
  name?: string
  folder_id?: string
  task_ids?: string[]
  tags?: string[]
  previous_tags?: Record<string, string[]>
  tag_diffs?: TagDiffItem[]
}

export interface VideoCandidate {
  candidate_id: string
  platform: 'bilibili' | 'youtube' | string
  video_id: string
  url: string
  title: string
  author: string
  duration_seconds: number | null
  published_at: string
  thumbnail: string
  summary: string
  already_imported: boolean
  existing_task_id: string | null
  enqueued_task_id?: string | null
  enqueued_job_id?: string | null
  enqueued_batch_id?: string | null
}

export interface VideoPlatformStatus {
  status: string
  code: string
  count: number
  message: string
}

export interface VideoSearchMeta {
  platform_status?: Record<string, VideoPlatformStatus>
  warnings?: string[]
}

export interface OrganizerPlan {
  plan_id: string
  status: 'planned' | 'answered'
  explanation: string
  operations: OrganizerOperation[]
  scope_count: number
  metadata_only: boolean
  notes?: { id: string; title: string }[]
  folders?: { id: string; name: string }[]
  query_note_ids?: string[]
  context?: OrganizerContext | null
}

export interface OrganizerResult {
  plan_id: string
  status: 'executed' | 'undone'
  operations?: OrganizerOperation[]
  explanation?: string
  undo_available: boolean
}

export interface OrganizerPlanRequest {
  instruction: string
  scope: OrganizerScope
  provider_id: string
  model_name: string
  reasoning_effort?: ReasoningEffort
  protocol?: ProviderProtocol
  web_search?: boolean
  web_search_mode?: 'native' | 'external'
  context_limit?: number
}

export interface OrganizerContext {
  input_tokens: number
  estimated: boolean
  limit: number
  warning?: boolean
  compacted?: boolean
  compacted_messages?: number
  web_search_mode?: 'native' | 'external' | null
  web_search_fallback?: boolean
  web_search_used?: boolean
}

// Model calls can take longer than the ordinary metadata endpoints.
const options = { timeout: 120000, suppressToast: true }

export const planOrganization = async (body: OrganizerPlanRequest) =>
  request.post('/organizer/plan', await withProviderProtocol(body), options) as unknown as Promise<OrganizerPlan>
export const executeOrganization = (planId: string) =>
  request.post('/organizer/execute', { plan_id: planId }, options) as unknown as Promise<OrganizerResult>
export const undoOrganization = (planId: string) =>
  request.post('/organizer/undo', { plan_id: planId }, options) as unknown as Promise<OrganizerResult>

export interface OrganizerHistoryEntry {
  id: string
  role: 'user' | 'assistant' | 'system'
  content: string
  created_at: number
  sources?: ChatSource[]
  tool_events?: ToolEvent[]
  work_log?: string[]
  video_candidates?: VideoCandidate[]
  video_search_meta?: VideoSearchMeta
  saved_note_id?: string
  saved_note_title?: string
  plan_id?: string
  phase?: 'pending' | 'superseded' | 'cancelled' | 'executed' | 'undone' | 'awaiting_approval' | 'completed' | 'failed' | 'confirmation_hint'
}

export interface OrganizerSession {
  folder_candidates?: { id: string; name: string }[]
  streaming_work_log?: string[]
  streaming_phase?: string
  streaming_tool_events?: ToolEvent[]
  streaming_reply?: string
  streaming_sources?: ChatSource[]
  streaming_candidates?: VideoCandidate[]
  video_candidates?: Record<string, VideoCandidate>
  protocol?: ProviderProtocol
  error_details?: ChatErrorDetails | null
  memory?: { summary: string; through_id: string | null; compacted_messages: number }
  context?: OrganizerContext | null
  session_id: string
  revision: number
  status: 'idle' | 'planning' | 'executing' | 'undoing' | 'clarification' | 'refused' | 'awaiting_approval' | 'completed' | 'cancelled' | 'failed' | 'interrupted'
  scope: OrganizerScope & { authorized: boolean; exclude_favorites: boolean; target_count: number; folder_name?: string }
  query_scope?: OrganizerScope
  history: OrganizerHistoryEntry[]
  plan: OrganizerPlan | null
  result: OrganizerResult | null
  error: string | null
  events: { sequence: number; type: string; message: string; created_at: number }[]
  target_summary?: { count: number; note_ids: string[]; folder_name?: string; exclude_favorites: boolean; authorized: boolean }
  pending_plan_id?: string | null
  updated_at: number
}

export interface OrganizerRetention {
  limit: number
  min_limit: number
  max_limit: number
  count: number
  over_limit: boolean
}

export interface OrganizerRetentionPreview {
  operation: 'create' | 'set_limit'
  limit: number
  current_limit: number
  count: number
  required_count: number
  evictions: {
    session_id: string
    title: string
    status: string
    updated_at: number
    created_at: number
    message_count: number
    revision: number
    has_pending_plan: boolean
    loses_undo: boolean
  }[]
  protected_count: number
  blocked: boolean
  confirmation_token: string | null
  warning: string
}

export interface OrganizerStreamEvent {
  type: 'meta' | 'work' | 'tool' | 'delta' | 'reset' | 'sources' | 'candidates' | 'plan' | 'done' | 'error'
  session_id?: string
  expected_revision?: number
  phase?: string
  tool?: string
  text?: string
  event?: ToolEvent
  sources?: ChatSource[]
  candidates?: VideoCandidate[]
  platform_status?: Record<string, VideoPlatformStatus>
  warnings?: string[]
  plan?: OrganizerPlan
  session?: OrganizerSession
  msg?: string
  code?: number
  data?: { error_details?: ChatErrorDetails }
}

export interface EnqueueCandidatesPayload {
  candidate_ids: string[]
  provider_id: string
  model_name: string
  style?: string
  output_language?: string
  folder_id?: string
  create_folder?: boolean
  folder_name?: string
}

export interface EnqueueCandidatesResult {
  batch_id: string
  folder: { id: string; name: string } | null
  enqueued: {
    candidate_id?: string
    task_id: string
    job_id: string
    title: string
    url: string
    platform: string
  }[]
  skipped: { index: number; reason: string }[]
}

export interface SaveAssistantNotePayload {
  message_id: string
  title?: string
  folder_id?: string
}

export interface SaveAssistantNoteResult {
  task_id: string
  title: string
  already_saved?: boolean
}

export const retentionFailure = (error: unknown): OrganizerRetentionPreview | null => {
  const value = error as { code?: number; data?: OrganizerRetentionPreview & { kind?: string } }
  return value?.code === 409 && ['retention_required', 'retention_stale', 'retention_blocked'].includes(value.data?.kind || '') ? value.data! : null
}

export const getOrganizerRetention = () =>
  request.get('/organizer/retention', options) as unknown as Promise<OrganizerRetention>
export const previewOrganizerRetention = (operation: 'create' | 'set_limit', limit?: number) =>
  request.post('/organizer/retention/preview', { operation, ...(limit !== undefined ? { limit } : {}) }, options) as unknown as Promise<OrganizerRetentionPreview>
export const setOrganizerRetention = (limit: number, confirmation_token?: string, request_id: string = crypto.randomUUID()) =>
  request.patch('/organizer/retention', { limit, confirmation_token, request_id }, options) as unknown as Promise<OrganizerRetention>
export const listOrganizerSessions = () =>
  request.get('/organizer/sessions', options) as unknown as Promise<{ sessions: OrganizerSession[]; retention: OrganizerRetention; runtime_id?: string }>
export const createOrganizerSession = (scope: OrganizerScope, confirmation_token?: string, request_id: string = crypto.randomUUID()) =>
  request.post('/organizer/sessions', { scope, confirmation_token, request_id }, options) as unknown as Promise<OrganizerSession>
export const getOrganizerSession = (id: string) =>
  request.get(`/organizer/sessions/${encodeURIComponent(id)}`, options) as unknown as Promise<OrganizerSession>
export const messageOrganizerSession = async (id: string, body: OrganizerPlanRequest & { expected_revision: number; request_id: string }) =>
  request.post(`/organizer/sessions/${encodeURIComponent(id)}/message`, await withProviderProtocol(body), options) as unknown as Promise<OrganizerSession>
export const compactOrganizerSession = async (id: string, body: { expected_revision: number; request_id: string; provider_id: string; model_name: string; protocol?: ProviderProtocol }) =>
  request.post(`/organizer/sessions/${encodeURIComponent(id)}/compact`, await withProviderProtocol(body), options) as unknown as Promise<OrganizerSession>
export const actOrganizerSession = (id: string, action: 'approve' | 'cancel' | 'undo' | 'recover' | 'cancel-compaction', body: { expected_revision: number; request_id: string; plan_id?: string }) =>
  request.post(`/organizer/sessions/${encodeURIComponent(id)}/${action}`, body, options) as unknown as Promise<OrganizerSession>

export const enqueueOrganizerCandidates = (id: string, body: EnqueueCandidatesPayload) =>
  request.post(`/organizer/sessions/${encodeURIComponent(id)}/enqueue-candidates`, body, options) as unknown as Promise<EnqueueCandidatesResult>

export const saveOrganizerNote = (id: string, body: SaveAssistantNotePayload) =>
  request.post(`/organizer/sessions/${encodeURIComponent(id)}/save-note`, body, options) as unknown as Promise<SaveAssistantNoteResult>

type OrganizerStreamTransport = (
  sessionId: string,
  payload: OrganizerPlanRequest & { expected_revision: number; request_id: string },
  signal: AbortSignal,
) => Promise<Response>

let organizerStreamTransport: OrganizerStreamTransport | undefined

export const setOrganizerStreamTransport = (transport?: OrganizerStreamTransport) => {
  organizerStreamTransport = transport
}

const ORGANIZER_EVENT_TYPES = ['meta', 'work', 'tool', 'delta', 'reset', 'sources', 'candidates', 'plan', 'done', 'error'] as const

export async function streamOrganizerSessionMessage(
  id: string,
  body: OrganizerPlanRequest & { expected_revision: number; request_id: string },
  onEvent: (event: OrganizerStreamEvent) => void,
  signal?: AbortSignal,
): Promise<OrganizerSession> {
  const abort = new AbortController()
  const cancel = () => abort.abort(signal?.reason)
  if (signal?.aborted) cancel()
  else signal?.addEventListener('abort', cancel, { once: true })

  let timedOut = false
  let timer: ReturnType<typeof setTimeout>
  const armTimeout = () => {
    clearTimeout(timer)
    timer = setTimeout(() => {
      timedOut = true
      abort.abort()
    }, 120000)
  }
  armTimeout()

  let finalSession: OrganizerSession | undefined
  const payload = await withProviderProtocol(body)
  try {
    const base = String(request.defaults.baseURL || '/api').replace(/\/$/, '')
    const authHeaders = organizerStreamTransport ? {} : await getStudioAuthHeaders()
    const response = await (organizerStreamTransport
      ? organizerStreamTransport(id, payload, abort.signal)
      : fetch(`${base}/organizer/sessions/${encodeURIComponent(id)}/messages/stream`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream', ...authHeaders },
          body: JSON.stringify(payload),
          signal: abort.signal,
        }))

    if (!response.ok) {
      let err: { msg?: string; detail?: unknown } = {}
      try { err = await response.json() } catch { /* Non-JSON HTTP response. */ }
      throw { ...err, code: response.status, msg: err.msg || (typeof err.detail === 'string' ? err.detail : `知识助手流式请求失败 · HTTP ${response.status}`) }
    }
    if (!response.headers.get('content-type')?.includes('text/event-stream')) {
      throw new Error('服务未返回流式响应，请检查后端版本')
    }

    await readJsonEventStream<OrganizerStreamEvent>(
      response,
      ORGANIZER_EVENT_TYPES,
      event => {
        armTimeout()
        if (event.type === 'error') throw event
        if (event.type === 'done' && event.session) {
          finalSession = event.session
        }
        onEvent(event)
        return event.type === 'done'
      },
      abort.signal,
    )

    if (!finalSession) {
      throw new Error('流式连接意外中断，未收到完整会话快照')
    }
    return finalSession
  } catch (error) {
    if (timedOut) {
      throw {
        msg: '回复等待超时，请刷新状态或停止当前处理',
        data: {
          error_details: {
            http_status: null,
            upstream_code: null,
            request_id: null,
            occurred_at: new Date().toISOString(),
            kind: 'client_timeout',
            detail: '连续 120 秒未收到知识助手流式数据，模型服务可能仍在处理。',
            protocol: payload.protocol || 'openai-chat',
          },
        },
      }
    }
    throw error
  } finally {
    clearTimeout(timer!)
    signal?.removeEventListener('abort', cancel)
  }
}
