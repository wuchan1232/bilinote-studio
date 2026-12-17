import request from '@/utils/request'
import { getStudioAuthHeaders, isTauriRuntime, STUDIO_TOKEN_HEADER } from '@/utils/studioAuth'

export type AudioStudyProviderMode = 'auto' | 'deepseek' | 'openai_compatible' | 'system'
export type AudioStudyMode = 'quick' | 'podcast'
export type StudyScope = 'daily_review' | 'note'
export interface AudioStudyConfig {
  provider_mode: AudioStudyProviderMode
  provider_id: string | null
  tts_model: string
  voice: string
  speed: number
  default_mode: AudioStudyMode
}
export interface AudioStudyTrack {
  track_id: string
  scope: StudyScope
  task_id?: string | null
  title: string
  mode: AudioStudyMode
  provider: string
  voice: string
  duration_seconds: number
  size_bytes: number
  mime_type: string
  format: string
  script?: string
  item_count?: number
  created_at: string
}

function checkId(id: string) {
  if (typeof id !== 'string' || !/^[A-Za-z0-9_-]{1,128}$/.test(id)) throw new Error('无效音频编号')
}
const quiet = { suppressToast: true }
export const getAudioStudyConfig = (signal?: AbortSignal) =>
  request.get('/audio-study/config', { ...quiet, signal }) as unknown as Promise<AudioStudyConfig>
export const updateAudioStudyConfig = (config: AudioStudyConfig) =>
  request.put('/audio-study/config', config, quiet) as unknown as Promise<unknown>

export async function listAudioStudyTracks(params?: { scope?: StudyScope; task_id?: string }, signal?: AbortSignal) {
  const res = await request.get('/audio-study/tracks', { ...quiet, params, signal }) as unknown as
    AudioStudyTrack[] | { items: AudioStudyTrack[] }
  const rows = Array.isArray(res) ? res : res?.items
  if (!Array.isArray(rows)) throw new Error('音频列表不可用')
  return rows
}

export const generateAudioStudyTrack = (payload: {
  scope: StudyScope; task_id?: string; mode?: AudioStudyMode; limit?: number
}, signal?: AbortSignal) =>
  request.post('/audio-study/generate', payload, { ...quiet, signal, timeout: 180000 }) as unknown as Promise<AudioStudyTrack>

export async function deleteAudioStudyTrack(trackId: string, signal?: AbortSignal) {
  checkId(trackId)
  await request.delete(`/audio-study/tracks/${encodeURIComponent(trackId)}`, { ...quiet, signal })
}

// Only the configured application API may receive the desktop credential.
export async function fetchAudioTrackBlobUrl(trackId: string, signal?: AbortSignal): Promise<string> {
  checkId(trackId)
  const base = new URL(import.meta.env.VITE_API_BASE_URL || '/api', window.location.origin)
  const local = ['127.0.0.1', 'localhost', '[::1]'].includes(base.hostname)
  if (!['https:', 'http:'].includes(base.protocol) || (!local && base.origin !== window.location.origin) ||
      base.username || base.password || base.search || base.hash || !/^\/api\/?$/.test(base.pathname)) {
    throw new Error('音频来源无效')
  }
  const apiBase = base.origin + '/api'
  const headers = await getStudioAuthHeaders()
  if (isTauriRuntime() && !headers[STUDIO_TOKEN_HEADER]) throw new Error('桌面会话不可用')
  const response = await fetch(`${apiBase}/audio-study/tracks/${encodeURIComponent(trackId)}/stream`, {
    headers, signal, credentials: 'omit', redirect: 'error', cache: 'no-store', referrerPolicy: 'no-referrer',
  })
  if (!response.ok) throw new Error('音频获取失败')
  const blob = await response.blob()
  if (!blob.size || !/^(audio\/|application\/octet-stream$)/i.test(blob.type)) throw new Error('无效音频')
  signal?.throwIfAborted()
  return URL.createObjectURL(blob)
}
