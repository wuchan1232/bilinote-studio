export type NoteStyle = 'knowledge' | 'tutorial'
export type EmphasisType = 'plain' | 'hl' | 'ul' | 'wave' | 'code'
export type AnnotationKind = 'why' | 'case' | 'pit'
export type TableKind = 'comparison' | 'params' | 'troubleshooting'
export type ColumnWrapMode = 'nowrap' | 'wrap'

export interface TimeRange {
  start: number
  end: number
  label: string
}

export interface InlineSpan {
  text: string
  emphasis?: EmphasisType
  annotation_id?: string | null
}

export interface StructuredTakeaway {
  spans: InlineSpan[]
}

export interface StructuredAnnotation {
  id: string
  kind: AnnotationKind
  short_hint: string
  full_detail: string
  timestamp?: number | null
  timestamp_label?: string
}

export interface QuizOption {
  key: string
  text: string
}

export interface StructuredQuiz {
  short_prompt: string
  full_question: string
  options: QuizOption[]
  correct_key: string
  explanation: string
}

export interface StructuredChecklistItem {
  id: string
  spans: InlineSpan[]
  checked?: boolean
}

export interface StructuredShot {
  timestamp: number
  label?: string
  caption?: string
  image_url: string
}

/** 教程里的一步。除操作外都是选填，原片没有就不出现。 */
export interface StructuredStep {
  /** 全篇唯一，编辑和补写后不变；勾选进度按它保存 */
  id: string
  action: InlineSpan[]
  start: number | null
  end: number | null
  params?: { name: string; value: string }[]
  code?: { language?: string; code: string }
  caution?: InlineSpan[]
  expect?: InlineSpan[]
  fallback?: InlineSpan[]
  screenshot?: StructuredShot
  optional?: boolean
  /** 原片没说清，或数值在字幕里对不上 */
  unclear?: string
}

export interface StructuredStepsBlock {
  type: 'steps'
  /** 有几种做法时的名称，如“方案 A：…” */
  variant?: string
  items: StructuredStep[]
}

/** 开工卡 */
export interface StructuredTask {
  goal?: string
  needs?: string[]
  image?: StructuredShot
}

/** 字幕里有操作、但没有步骤覆盖的时间段 */
export interface StructuredGap {
  id: string
  start: number
  end: number
  text: string
}

export type StructuredBlock =
  | { type: 'paragraph'; spans: InlineSpan[] }
  | {
      type: 'table'
      table_kind?: TableKind
      columns: string[]
      column_modes?: ColumnWrapMode[]
      rows: InlineSpan[][][]
    }
  | { type: 'flow_chain'; steps: InlineSpan[][] }
  | { type: 'list'; ordered: boolean; items: InlineSpan[][] }
  | { type: 'checklist'; title?: string; items: StructuredChecklistItem[] }
  | { type: 'code_block'; language?: string; code: string }
  | ({ type: 'screenshot' } & StructuredShot)
  | StructuredStepsBlock

export interface StructuredSection {
  id: string
  title: string
  level: 2 | 3
  time_ranges: TimeRange[]
  /** 做完这一段后的样子 */
  outcome?: string
  core_takeaways: StructuredTakeaway[]
  blocks: StructuredBlock[]
  annotations: StructuredAnnotation[]
  quiz: StructuredQuiz | null
}

export interface StructuredNoteDocument {
  schema_version: 1
  note_style: NoteStyle
  title: string
  source_url?: string
  platform?: string
  video_id?: string
  task?: StructuredTask
  gaps?: StructuredGap[]
  sections: StructuredSection[]
}

export function formatSeconds(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds < 0) return '00:00'
  const total = Math.round(seconds)
  const hours = Math.floor(total / 3600)
  const minutes = Math.floor((total % 3600) / 60)
  const secs = total % 60
  if (hours > 0) {
    return `${String(hours).padStart(2, '0')}:${String(minutes).padStart(2, '0')}:${String(secs).padStart(2, '0')}`
  }
  return `${String(minutes).padStart(2, '0')}:${String(secs).padStart(2, '0')}`
}

export function parseTimeSearchQuery(query: string): number | null {
  const trimmed = query.trim()
  const match = trimmed.match(/^(?:(\d{1,2}):)?(\d{1,3}):(\d{2})$/)
  if (!match) return null
  const hours = match[1] !== undefined ? Number(match[1]) : 0
  const minutes = Number(match[2])
  const seconds = Number(match[3])
  if (!Number.isFinite(hours) || !Number.isFinite(minutes) || !Number.isFinite(seconds)) return null
  if (seconds >= 60 || (match[1] !== undefined && minutes >= 60)) return null
  return hours * 3600 + minutes * 60 + seconds
}

export function buildOriginTimeUrl(
  platform?: string,
  videoId?: string,
  videoUrl?: string,
  seconds?: number,
): string | null {
  if (seconds === undefined || !Number.isFinite(seconds) || seconds < 0) return null
  const sec = Math.floor(seconds)
  if (platform === 'bilibili' && videoId) {
    const part = videoId.match(/^(.+)_p([1-9]\d*)$/)
    const baseId = part ? part[1] : videoId
    let page = part?.[2]
    if (!page && videoUrl) {
      try {
        const url = new URL(videoUrl)
        const pages = url.searchParams.getAll('p')
        if (['http:', 'https:'].includes(url.protocol) &&
            ['bilibili.com', 'www.bilibili.com', 'm.bilibili.com'].includes(url.hostname) &&
            !url.username && !url.password && !url.port &&
            url.pathname.replace(/\/$/, '') === '/video/' + encodeURIComponent(baseId) &&
            pages.length === 1 && /^[1-9]\d*$/.test(pages[0])) page = pages[0]
      } catch { /* Fall back to the canonical video. */ }
    }
    const qs = new URLSearchParams(page ? { p: page, t: String(sec) } : { t: String(sec) })
    return `https://www.bilibili.com/video/${encodeURIComponent(baseId)}?${qs.toString()}`
  }
  if (platform === 'youtube' && videoId) {
    const qs = new URLSearchParams({ v: videoId, t: `${sec}s` })
    return `https://www.youtube.com/watch?${qs.toString()}`
  }
  if (platform === 'x') {
    if (videoUrl && /^https?:\/\//i.test(videoUrl)) return videoUrl
    if (videoId) return `https://x.com/i/status/${encodeURIComponent(videoId)}`
  }
  if (platform === 'xiaoyuzhou') {
    if (videoUrl && /^https?:\/\//i.test(videoUrl)) return videoUrl
    if (videoId) return `https://www.xiaoyuzhoufm.com/episode/${encodeURIComponent(videoId)}`
  }
  if (videoUrl && /^https?:\/\//i.test(videoUrl)) {
    return videoUrl
  }
  return null
}

const NUMERIC_UNIT_PATTERN = /(\b\d+(?:\.\d+)?\s*(?:ms|s|Hz|kHz|GB|MB|KB|px|pt|mm|cm|m|min|h|%)\b|CPU核数\s*[×x*]\s*\d+(?:\s*\+\s*\d+)?|\d+\s*(?:毫秒|秒|分钟|小时|核|倍|条|次|个))/gi

export interface UnitToken {
  text: string
  nowrap: boolean
}

export function splitNumericUnits(text: string): UnitToken[] {
  if (!text) return []
  const tokens: UnitToken[] = []
  let lastIndex = 0
  for (const match of text.matchAll(NUMERIC_UNIT_PATTERN)) {
    const index = match.index ?? 0
    if (index > lastIndex) {
      tokens.push({ text: text.slice(lastIndex, index), nowrap: false })
    }
    tokens.push({ text: match[0], nowrap: true })
    lastIndex = index + match[0].length
  }
  if (lastIndex < text.length) {
    tokens.push({ text: text.slice(lastIndex), nowrap: false })
  }
  return tokens
}

function isValidStructuredDoc(value: unknown): value is StructuredNoteDocument {
  if (!value || typeof value !== 'object') return false
  const obj = value as Partial<StructuredNoteDocument>
  return Array.isArray(obj.sections) && obj.sections.length > 0 && typeof obj.title === 'string'
}

export function resolveStructuredNote(
  version: { structured?: unknown } | null | undefined,
  rawContent: string,
): StructuredNoteDocument | null {
  if (version && isValidStructuredDoc(version.structured)) {
    return version.structured
  }
  const trimmed = (rawContent || '').trim()
  if (trimmed.startsWith('{')) {
    try {
      const parsed = JSON.parse(trimmed)
      if (isValidStructuredDoc(parsed)) {
        return parsed
      }
    } catch {
      // Plain markdown starting with '{' safely falls back to MarkdownContent.
    }
  }
  return null
}

export function spansPlainText(spans: readonly InlineSpan[] | undefined): string {
  if (!Array.isArray(spans)) return ''
  return spans.map(span => span.text || '').join('')
}

export const STEP_FIELDS = [['caution', '注意'], ['expect', '应看到'], ['fallback', '没成功']] as const

export function stepPlainText(step: StructuredStep, number?: number): string {
  const lines = [`${number ? `${number}. ` : ''}${step.optional ? '（可选）' : ''}${spansPlainText(step.action)}`]
  if (step.params?.length) lines.push(step.params.map(param => param.name ? `${param.name}：${param.value}` : param.value).join('；'))
  for (const [field, label] of STEP_FIELDS) {
    const text = spansPlainText(step[field]).trim()
    if (text) lines.push(`${label}：${text}`)
  }
  if (step.unclear) lines.push(`待核对：${step.unclear}`)
  if (step.code?.code) lines.push(`\`\`\`${step.code.language || ''}\n${step.code.code}\n\`\`\``)
  return lines.join('\n')
}

/** 全篇连续编号；同一处的方案 A、方案 B 从同一个数开始。规则与后端 step_numbers 相同。 */
export function stepNumbers(sections: readonly StructuredSection[]): Map<string, number> {
  const numbers = new Map<string, number>()
  let last = 0
  for (const section of sections) {
    let base: number | null = null
    for (const block of section.blocks || []) {
      if (block.type !== 'steps') continue
      let current = last
      if (block.variant) current = base = base ?? last
      else base = null
      for (const step of block.items) numbers.set(step.id, ++current)
      last = Math.max(last, current)
    }
  }
  return numbers
}

/** 笔记里所有配图：成品图、章节截图、步骤截图。 */
export function structuredShots(doc: StructuredNoteDocument | null): { shot: StructuredShot; sectionTitle: string }[] {
  const shots: { shot: StructuredShot; sectionTitle: string }[] = []
  if (doc?.task?.image?.image_url) shots.push({ shot: doc.task.image, sectionTitle: '成品图' })
  for (const section of doc?.sections || []) {
    const add = (shot?: StructuredShot) => {
      if (typeof shot?.image_url === 'string') shots.push({ shot, sectionTitle: section.title || '未命名章节' })
    }
    for (const block of section.blocks || []) {
      if (block.type === 'screenshot') add(block)
      else if (block.type === 'steps') block.items.forEach(step => add(step.screenshot))
    }
  }
  return shots
}

export function sectionPlainSummary(section: StructuredSection): string {
  const parts: string[] = []
  for (const tk of section.core_takeaways || []) {
    const txt = spansPlainText(tk.spans).trim()
    if (txt) parts.push(txt)
  }
  for (const block of section.blocks || []) {
    if (block.type === 'paragraph') {
      const txt = spansPlainText(block.spans).trim()
      if (txt) parts.push(txt)
    } else if (block.type === 'flow_chain') {
      const txt = block.steps.map(step => spansPlainText(step).trim()).filter(Boolean).join(' → ')
      if (txt) parts.push(txt)
    } else if (block.type === 'list') {
      const txt = block.items.map(item => spansPlainText(item).trim()).filter(Boolean).join('；')
      if (txt) parts.push(txt)
    } else if (block.type === 'checklist') {
      const txt = (block.items || []).map(item => spansPlainText(item.spans).trim()).filter(Boolean).join('；')
      if (txt) parts.push(block.title ? `${block.title}：${txt}` : txt)
    } else if (block.type === 'steps') {
      parts.push([block.variant, ...block.items.map(step => stepPlainText(step))].filter(Boolean).join('\n'))
    }
  }
  return parts.join('\n').slice(0, 1200)
}

export interface StructuredSectionIds {
  sectionId: string
  /** 本节标题的编号 */
  start: number
  takeawayIds: string[]
  /** 步骤块用第一步的编号 */
  blockIds: string[]
  /** 与 blocks 对应；步骤块里每一步各有编号，其他块只有一个 */
  stepIds: string[][]
}

/** 正文每一段的 data-note-block 编号，按渲染顺序连续递增；阅读页和思维导图共用。 */
export function structuredBlockIds(doc: Pick<StructuredNoteDocument, 'sections'>): StructuredSectionIds[] {
  let counter = 0
  const next = () => `note-block-s-${counter++}`
  return doc.sections.map((section, index) => {
    const start = counter++
    const takeawayIds = (section.core_takeaways || []).map(next)
    const stepIds = (section.blocks || []).map(block => block.type === 'steps' && block.items.length ? block.items.map(next) : [next()])
    return { sectionId: section.id || `sec-${index + 1}`, start, takeawayIds, blockIds: stepIds.map(ids => ids[0]), stepIds }
  })
}
