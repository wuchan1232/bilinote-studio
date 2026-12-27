import type { Task } from '@/store/taskStore'
import type { CaptionSettings, CaptionTranslationState } from '@/services/captionTranslation'

/** 字幕翻译的界面模拟：每次查询前进一批，不请求模型。 */
const settings: CaptionSettings = { auto: 'short', target_lang: 'zh-CN', short_limit: 260 }
const jobs = new Map<string, { status: CaptionTranslationState['status']; message: string; pending: number[]; rev: number; target: string }>()
const SAMPLE = [
  'Welcome back, today we look at connection pools.',
  'A pool keeps a few connections open and reuses them.',
  'If every request opens its own connection, the database spends its time on handshakes.',
  'So the first question is how large the pool should be.',
]
const TRANSLATED = ['欢迎回来，今天我们来看连接池。', '连接池会保持几个连接，反复使用。', '如果每个请求都新建连接，数据库的时间就都花在握手上了。', '所以第一个问题是：连接池应该设多大。']

export function captionPreviewEndpoint(url: string, method: string, body: Record<string, unknown>, params: { rev?: number } | undefined, tasks: Task[]): unknown {
  if (url === '/caption_translation/settings') {
    if (method === 'put') Object.assign(settings, body)
    return settings
  }
  if (url === '/preview/foreign-captions') {
    const task = tasks.find(item => item.id === body.task_id)!
    task.transcript = {
      full_text: '', language: 'en', raw: null,
      segments: Array.from({ length: Number(body.count) }, (_, index) => ({ start: index * 4, end: index * 4 + 4, text: SAMPLE[index % SAMPLE.length] })),
    }
    if (body.message) jobs.set(task.id, { status: 'skipped', message: String(body.message), pending: [], rev: 0, target: settings.target_lang })
    else jobs.delete(task.id)
    return null
  }
  const [, , rawId, , action] = url.split('/')
  const task = tasks.find(item => item.id === decodeURIComponent(rawId))
  if (!task) throw new Error('笔记不存在')
  const segments = task.transcript.segments
  const foreign = task.transcript.language === 'en'
  let job = jobs.get(task.id)
  const missing = () => segments.flatMap((item, index) => (item.translated_text ? [] : [index]))
  if (action === 'translate') {
    const pending = body.restart ? segments.map((_, index) => index) : job?.pending.length ? job.pending : missing()
    job = { status: 'running', message: '', pending, rev: (job?.rev || 0) + 1, target: body.restart || !job ? settings.target_lang : job.target }
    jobs.set(task.id, job)
  } else if (action === 'stop' && job?.status === 'running') {
    Object.assign(job, { status: 'paused', message: '已停止' })
  } else if (job?.status === 'running') {
    job.pending.splice(0, 60).forEach(index => { segments[index].translated_text = TRANSLATED[index % TRANSLATED.length] })
    job.rev += 1
    if (!job.pending.length) job.status = 'done'
  }
  const status = job?.status || 'idle'
  const state: CaptionTranslationState = {
    status, message: job?.message || '', total: segments.length,
    done: job && job.status !== 'skipped' ? segments.length - job.pending.length : segments.length - missing().length,
    target_lang: job?.target || settings.target_lang, next_target_lang: settings.target_lang,
    needed: foreign && (status === 'idle' || status === 'skipped'), rev: job?.rev || 0,
  }
  if (params?.rev !== state.rev) state.texts = Object.fromEntries(segments.flatMap((item, index) => (item.translated_text ? [[String(index), item.translated_text]] : [])))
  return state
}
