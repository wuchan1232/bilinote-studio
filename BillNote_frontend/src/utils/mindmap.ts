import { formatSeconds, spansPlainText, stepNumbers, stepPlainText, structuredBlockIds, type AnnotationKind, type InlineSpan, type StructuredNoteDocument, type TableKind } from '@/types/structuredNote'
import { chapterKey, chapterLabel } from '@/utils/noteOutline'

/** 节点对应的正文位置。结构化笔记按段落编号定位，旧版笔记按标题和原句查找。 */
export interface MindmapTarget {
  sectionId?: string
  blockId?: string
  annotationId?: string
  heading?: string
  /** 同名标题中的第几个 */
  headingIndex?: number
  text?: string
}

export interface MindmapItem {
  text: string
  /** 未缩短的原文，用于提示、复制和 XMind 备注 */
  full: string
  tag?: string
  code?: boolean
  /** 含 $…$ 公式，只出现在旧版笔记里 */
  math?: boolean
  chapter?: boolean
  target?: MindmapTarget
  children: MindmapItem[]
}

type Span = Pick<InlineSpan, 'text' | 'emphasis'>
export const MATH = /(\$(?!\s)[^$\n]*[^$\s]\$)/

/** 中日韩字符按 2 计，其余按 1 计；公式渲染后较短，按一半计。 */
const MAX_UNITS = 44
const WIDE = /[\u1100-\u115f\u2e80-\ua4cf\uac00-\ud7a3\uf900-\ufaff\ufe30-\ufe4f\uff00-\uff60\uffe0-\uffe6]/
const plainUnits = (text: string) => Array.from(text).reduce((sum, char) => sum + (WIDE.test(char) ? 2 : 1), 0)
export const textUnits = (text: string) => text.split(MATH).reduce((sum, part) => sum + (MATH.test(part) ? Math.ceil(part.length / 2) : plainUnits(part)), 0)

const tidy = (text: string) => text.replace(/\s+/g, ' ').trim()
const trimEnd = (text: string) => text.replace(/[\s。．.，,、；;：:]+$/, '').trim()
const LEAD_IN = /^(?:注意|提示|说明|例如|比如|举例|结论|总结|重点|关键|建议|原因|换句话说|也就是说|第[一二三四五六七八九十\d]+步)\s*[：:，,]\s*/

/** 把一段话缩成一个短句：优先在句子和冒号处断开，断不开时截断并加省略号。 */
export function shortPhrase(raw: string, max = MAX_UNITS): string {
  const whole = tidy(raw)
  if (textUnits(whole) <= max) return trimEnd(whole) || whole
  const text = whole.replace(LEAD_IN, '')
  if (textUnits(text) <= max) return trimEnd(text) || text
  const cutAt = (pattern: RegExp, min: number, last = false) => {
    let found = ''
    for (const match of text.matchAll(pattern)) {
      const head = text.slice(0, match.index)
      const units = textUnits(head)
      if (units > max) break
      // 断点落在公式里时跳过
      if (units < min || (head.split('$').length - 1) % 2) continue
      found = head
      if (!last) break
    }
    return trimEnd(found)
  }
  const sentence = cutAt(/[。！？；]|[.!?;](?=\s)/g, 12) || cutAt(/：|——|:(?=\s)/g, 4)
  if (sentence) return sentence
  const clause = cutAt(/[，、]|,(?=\s)/g, max / 2, true)
  if (clause) return `${clause}…`
  let head = ''
  for (const part of text.split(/(\$[^$]+\$|[\x21-\x7e]+)/)) {
    if (textUnits(head + part) > max - 1) {
      if (!/^[\x21-\x7e]/.test(part) || !head) for (const char of part) { if (textUnits(head + char) > max - 1) break; head += char }
      break
    }
    head += part
  }
  return `${trimEnd(head)}…`
}

/** 句子太长时，用作者标出的重点代替整句。 */
function spansPhrase(spans: readonly Span[], max = MAX_UNITS): string {
  const full = tidy(spans.map(span => span.text || '').join(''))
  if (textUnits(full) <= max) return trimEnd(full) || full
  const keys = spans.filter(span => span.emphasis && !['plain', 'code'].includes(span.emphasis))
    .map(span => trimEnd(tidy(span.text || ''))).filter(text => textUnits(text) >= 6)
  let joined = ''
  for (const key of new Set(keys)) {
    const next = joined ? `${joined} · ${key}` : key
    if (textUnits(next) > max) break
    joined = next
  }
  if (textUnits(joined) >= 10) return joined
  return shortPhrase(keys[0] && textUnits(keys[0]) > max ? keys[0] : full, max)
}

const node = (text: string, full: string, rest: Partial<MindmapItem> = {}): MindmapItem => ({ text, full: tidy(full), children: [], ...rest })
const KIND_TAGS: Record<AnnotationKind, string> = { why: '原理', case: '案例', pit: '避坑' }
const TABLE_TITLES: Record<TableKind, string> = { comparison: '对比', params: '参数', troubleshooting: '排查' }

function tableRows(columns: string[], rows: string[][], target?: MindmapTarget): MindmapItem[] {
  return rows.filter(row => row.some(Boolean)).map(row => {
    const lead = row[0] || columns[0] || '要点'
    return node(shortPhrase(lead), lead, {
      target,
      children: row.slice(1).flatMap((cell, index) => {
        if (!cell) return []
        const name = columns[index + 1]
        const full = name ? `${name}：${cell}` : cell
        const room = name ? Math.max(16, MAX_UNITS - textUnits(name) - 2) : MAX_UNITS
        return [node(name ? `${name}：${shortPhrase(cell, room)}` : shortPhrase(cell), full, { target })]
      }),
    })
  })
}

export function structuredMindmap(doc: StructuredNoteDocument, title = ''): MindmapItem {
  const ids = structuredBlockIds(doc)
  const numbers = stepNumbers(doc.sections)
  const root = node(title || doc.title || '笔记导图', title || doc.title || '')
  let chapter: MindmapItem | null = null
  doc.sections.forEach((section, sectionIndex) => {
    const { sectionId, takeawayIds, blockIds, stepIds } = ids[sectionIndex]
    const heading = tidy(section.title || '') || '未命名章节'
    const times = (section.time_ranges || []).map(range => range.label || formatSeconds(range.start)).join('、')
    const current = node(shortPhrase(heading), times ? `${heading}（${times}）` : heading, { chapter: true, target: { sectionId } })
    if (section.level === 3 && chapter) chapter.children.push(current)
    else { root.children.push(current); chapter = current }
    const add = (item: MindmapItem) => { if (item.text) current.children.push(item) }
    const spanItem = (spans: InlineSpan[], blockId: string) => node(spansPhrase(spans), spansPlainText(spans), { target: { sectionId, blockId } })

    ;(section.core_takeaways || []).forEach((item, index) => add(spanItem(item.spans, takeawayIds[index])))
    ;(section.blocks || []).forEach((block, index) => {
      const blockId = blockIds[index]
      const target = { sectionId, blockId }
      if (block.type === 'paragraph') add(spanItem(block.spans, blockId))
      else if (block.type === 'list') (block.items || []).forEach(item => add(spanItem(item, blockId)))
      else if (block.type === 'steps') {
        const steps = block.items.map((step, stepIndex) => {
          const number = numbers.get(step.id)
          const at = { sectionId, blockId: stepIds[index][stepIndex] }
          const params = (step.params || []).map(({ name, value }) => name ? `${name}：${value}` : value)
          const caution = tidy(spansPlainText(step.caution))
          return node(`${number}. ${spansPhrase(step.action, MAX_UNITS - 4)}`, stepPlainText(step, number), {
            target: at,
            children: [
              ...(caution ? [node(shortPhrase(caution), caution, { tag: '注意', target: at })] : []),
              ...params.map(text => node(shortPhrase(text), text, { target: at })),
            ],
          })
        })
        if (block.variant) add(node(shortPhrase(block.variant), block.variant, { target, children: steps }))
        else steps.forEach(add)
      } else if (block.type === 'flow_chain') {
        const steps = block.steps.map(step => tidy(spansPlainText(step))).filter(Boolean)
        const chain = steps.join(' → ')
        if (textUnits(chain) <= MAX_UNITS) add(node(chain, chain, { target }))
        else add(node(`过程 · ${steps.length} 步`, chain, { target, children: steps.map(step => node(shortPhrase(step), step, { target })) }))
      } else if (block.type === 'checklist') {
        const items = (block.items || []).map(item => spanItem(item.spans, blockId)).filter(item => item.text)
        if (items.length) add(node(shortPhrase(block.title || '自查清单'), block.title || '自查清单', { target, children: items }))
      } else if (block.type === 'table') {
        const rows = tableRows(block.columns || [], (block.rows || []).map(row => row.map(cell => tidy(spansPlainText(cell)))), target)
        if (rows.length) add(node(`${TABLE_TITLES[block.table_kind || 'comparison'] || '表格'} · ${rows.length} 项`, (block.columns || []).join(' / '), { target, children: rows }))
      } else if (block.type === 'code_block') {
        const line = (block.code || '').split(/\r?\n/).map(tidy).find(Boolean)
        if (line) add(node(shortPhrase(line), block.code.trim(), { target, code: true }))
      }
    })

    const notes = (section.annotations || []).map(anno => ({ anno, hint: tidy(anno.short_hint || anno.full_detail || '') })).filter(item => item.hint)
      .map(({ anno, hint }) => node(shortPhrase(hint), anno.full_detail || hint, { tag: KIND_TAGS[anno.kind], target: { sectionId, annotationId: anno.id } }))
    notes.filter(item => item.tag !== KIND_TAGS.pit).forEach(add)
    const pits = notes.filter(item => item.tag === KIND_TAGS.pit)
    if (pits.length > 2) add(node(`避坑 · ${pits.length} 条`, '避坑', { target: { sectionId }, children: pits.map(item => ({ ...item, tag: undefined })) }))
    else pits.forEach(add)
  })
  return root
}

const TOC_HEADING = /^(目录|内容目录|笔记目录|table of contents|contents)$/i
const SOURCE_SEGMENT = /^来源分段\s*\d+$/

function inlineSpans(markdown: string): Span[] {
  const text = chapterLabel(markdown)
    .replace(/!\[[^\]]*\]\([^)]*\)/g, '')
    .replace(/\[原片[^\]]*\]\([^)]*\)/g, '')
    .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
    .replace(/\[\^[^\]]+\]/g, '')
    .replace(/<\/?[a-z][^>]*>/gi, '')
    .replace(/\$\$([^$]+)\$\$/g, '$$$1$$')
  return text.split(/(\$(?!\s)[^$\n]*[^$\s]\$|`[^`]+`|\*\*[^*]+\*\*|__[^_]+__|~~[^~]+~~|\*[^*\s][^*]*\*)/).filter(Boolean).map(part => {
    if (/^(\*\*|__).+\1$/.test(part)) return { text: part.slice(2, -2), emphasis: 'hl' }
    if (/^~~.+~~$/.test(part)) return { text: part.slice(2, -2) }
    if (/^`.+`$/.test(part)) return { text: part.slice(1, -1), emphasis: 'code' }
    if (/^\*.+\*$/.test(part)) return { text: part.slice(1, -1) }
    return { text: part.replace(/\\([\\`*_{}[\]()#+\-.!|])/g, '$1') }
  })
}
const inlineText = (markdown: string) => tidy(inlineSpans(markdown).map(span => span.text).join(''))
const splitRow = (line: string) => line.trim().replace(/^\||\|$/g, '').split(/(?<!\\)\|/).map(inlineText)

/** 旧版纯文本笔记：标题作章节，段落、列表和表格作要点。 */
export function markdownMindmap(markdown: string, title = ''): MindmapItem {
  const lines = (markdown || '').replace(/\r\n?/g, '\n').split('\n')
  const root = node(title || '笔记导图', title)
  const headings: { level: number; item: MindmapItem }[] = []
  const labels = new Map<string, number>()
  let list: { indent: number; item: MindmapItem }[] = []
  let paragraph: string[] = []
  let skipping = false

  const parent = () => headings[headings.length - 1]?.item || root
  const here = (text?: string): MindmapTarget => ({ ...(parent() === root ? {} : parent().target), ...(text ? { text } : {}) })
  const textItem = (source: string) => {
    const spans = inlineSpans(source)
    const full = tidy(spans.map(span => span.text).join(''))
    return node(spansPhrase(spans), full, { target: here(full), ...(MATH.test(full) ? { math: true } : {}) })
  }
  const flush = () => {
    const item = paragraph.length ? textItem(paragraph.join(' ')) : null
    paragraph = []
    if (item?.text) parent().children.push(item)
  }

  for (let index = 0; index < lines.length; index += 1) {
    const line = lines[index]
    const fence = line.match(/^\s*(`{3,}|~{3,})\s*(\S*)/)
    if (fence) {
      flush()
      const code: string[] = []
      while (++index < lines.length && !lines[index].trim().startsWith(fence[1])) code.push(lines[index])
      const first = code.map(tidy).find(Boolean)
      if (first && !skipping && fence[2] !== 'mermaid') (list[list.length - 1]?.item || parent()).children.push(node(shortPhrase(first), code.join('\n').trim(), { code: true, target: here(first) }))
      continue
    }
    const heading = line.match(/^ {0,3}(#{1,6})\s+(.+?)\s*#*\s*$/)
    if (heading) {
      flush()
      list = []
      const label = inlineText(heading[2]) || '未命名章节'
      skipping = TOC_HEADING.test(label.replace(/[：:]$/, ''))
      if (skipping || SOURCE_SEGMENT.test(label)) continue
      const level = heading[1].length
      while (headings.length && headings[headings.length - 1].level >= level) headings.pop()
      const key = chapterKey(label)
      const headingIndex = labels.get(key) || 0
      labels.set(key, headingIndex + 1)
      const item = node(shortPhrase(label), label, { chapter: true, target: { heading: label, headingIndex }, ...(MATH.test(label) ? { math: true } : {}) })
      parent().children.push(item)
      headings.push({ level, item })
      continue
    }
    if (skipping) continue
    if (!line.trim()) { flush(); continue }
    if (/^\s*(?:>|(?:[-*_]\s*){3,}$)/.test(line)) { flush(); continue }
    if (line.includes('|') && /^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*$/.test(lines[index + 1] || '') && (lines[index + 1] || '').includes('-')) {
      flush()
      const columns = splitRow(line)
      const rows: string[][] = []
      index += 1
      while (index + 1 < lines.length && lines[index + 1].includes('|')) rows.push(splitRow(lines[++index]))
      const items = tableRows(columns, rows).map((item, row) => {
        const target = here(rows.filter(cells => cells.some(Boolean))[row]?.join(''))
        return { ...item, target, children: item.children.map(child => ({ ...child, target })) }
      })
      if (items.length) parent().children.push(node(`表格 · ${items.length} 项`, columns.join(' / '), { target: here(columns.join('')), children: items }))
      continue
    }
    const bullet = line.match(/^(\s*)(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?(.*)$/)
    if (bullet) {
      flush()
      const indent = bullet[1].replace(/\t/g, '    ').length
      while (list.length && list[list.length - 1].indent >= indent) list.pop()
      const item = textItem(bullet[2])
      if (!item.text) continue
      ;(list[list.length - 1]?.item || parent()).children.push(item)
      list.push({ indent, item })
      continue
    }
    if (!/^\s/.test(line)) list = []
    else if (list.length) continue
    paragraph.push(line.trim())
  }
  flush()

  // 开头唯一的一级标题就是笔记标题，不再单独占一层。
  const [first] = root.children
  if (root.children.length === 1 && first.chapter && first.children.some(item => item.chapter)) {
    return { ...root, text: title || first.text, full: title || first.full, children: first.children }
  }
  return root
}

/** 能在窗口里看清的最大展开层数，至少显示标题和章节。 */
export function readableDepth(root: MindmapItem, width: number, height: number, minScale: number): number {
  const rowHeight = 31
  const measure = (limit: number) => {
    const widths: number[] = []
    const rows = (item: MindmapItem, depth: number): number => {
      widths[depth] = Math.max(widths[depth] || 0, textUnits(item.text) * 7.4 + (item.tag ? 40 : 0) + 80)
      return depth >= limit || !item.children.length ? 1 : item.children.reduce((sum, child) => sum + rows(child, depth + 1), 0)
    }
    const count = rows(root, 1)
    return { height: count * rowHeight, width: widths.reduce((sum, value) => sum + (value || 0), 0) }
  }
  for (const depth of [5, 4, 3]) {
    const size = measure(depth)
    if (size.height * minScale <= height && size.width * minScale <= width) return depth
  }
  return 2
}

const textKey = (text: string) => text.normalize('NFKC').replace(/[\p{P}\p{S}\s]/gu, '').toLowerCase()

/** 在旧版笔记的正文里找节点对应的段落，找不到时退回所在标题。 */
export function findMindmapTarget(body: HTMLElement, target: MindmapTarget): HTMLElement | null {
  const headings = Array.from(body.querySelectorAll<HTMLElement>('[data-note-heading]'))
  const same = target.heading ? headings.filter(item => chapterKey(item.dataset.noteLabel || item.textContent || '') === chapterKey(target.heading!)) : []
  const heading = same[target.headingIndex || 0] || same[0] || null
  const key = textKey(target.text || '').slice(0, 48)
  if (!key) return heading
  const next = heading ? headings[headings.indexOf(heading) + 1] : null
  const follows = (from: HTMLElement, item: HTMLElement) => Boolean(from.compareDocumentPosition(item) & Node.DOCUMENT_POSITION_FOLLOWING)
  const hits = Array.from(body.querySelectorAll<HTMLElement>('.reading-block :is(p, li, tr, pre)'))
    .filter(item => (!heading || follows(heading, item)) && (!next || follows(item, next)) && textKey(item.textContent || '').includes(key))
  // 列表项可能嵌套，取最内层
  return hits.find(item => !hits.some(other => other !== item && item.contains(other))) || heading
}
