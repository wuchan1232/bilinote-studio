import request from '@/utils/request'

export type CaptionStatus = 'idle' | 'skipped' | 'queued' | 'running' | 'paused' | 'done'

export interface CaptionTranslationState {
  status: CaptionStatus
  /** 停止、失败、跳过的原因，或正在等待的原因 */
  message: string
  /** 已请求停止，在等已发出的请求返回 */
  stopping?: boolean
  done: number
  total: number
  target_lang: string
  /** 设置里的译文语言，重译时使用 */
  next_target_lang: string
  /** 字幕是目标语言以外的语言，还没有译文 */
  needed: boolean
  rev: number
  /** 只在译文有变化时返回：序号 → 译文 */
  texts?: Record<string, string>
}

export type CaptionAutoMode = 'off' | 'short' | 'all'
export interface CaptionSettings { auto: CaptionAutoMode; target_lang: string; short_limit: number }

export const CAPTION_LANGUAGES = [
  { value: 'zh-CN', label: '简体中文' },
  { value: 'zh-TW', label: '繁体中文' },
  { value: 'en', label: '英语' },
  { value: 'ja', label: '日语' },
  { value: 'ko', label: '韩语' },
]
export const captionLanguage = (code: string) => CAPTION_LANGUAGES.find(item => item.value === code)?.label || code

const base = (taskId: string) => `/media/${encodeURIComponent(taskId)}/captions`

export const getCaptionTranslation = (taskId: string, rev?: number) =>
  request.get(base(taskId), { params: { rev }, suppressToast: true }) as unknown as Promise<CaptionTranslationState>
export const startCaptionTranslation = (taskId: string, restart = false) =>
  request.post(`${base(taskId)}/translate`, { restart }, { suppressToast: true }) as unknown as Promise<CaptionTranslationState>
export const stopCaptionTranslation = (taskId: string) =>
  request.post(`${base(taskId)}/stop`, {}, { suppressToast: true }) as unknown as Promise<CaptionTranslationState>

export const getCaptionSettings = () =>
  request.get('/caption_translation/settings', { suppressToast: true }) as unknown as Promise<CaptionSettings>
export const updateCaptionSettings = (changes: Partial<Pick<CaptionSettings, 'auto' | 'target_lang'>>) =>
  request.put('/caption_translation/settings', changes, { suppressToast: true }) as unknown as Promise<CaptionSettings>
