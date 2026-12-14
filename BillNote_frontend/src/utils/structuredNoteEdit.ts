import type {
  EmphasisType,
  InlineSpan,
  StructuredBlock,
  StructuredNoteDocument,
} from '@/types/structuredNote'

const INLINE_TOKEN_RE = /(==[^=\n]+==|__[^_\n]+__|~~[^~\n]+~~|`[^`\n]+`)/g

export function spansToInlineMarkup(spans: readonly InlineSpan[] | undefined): string {
  if (!Array.isArray(spans) || !spans.length) return ''
  return spans
    .map(span => {
      const text = span.text || ''
      if (!text) return ''
      const emp = span.emphasis || 'plain'
      if (emp === 'hl') return `==${text}==`
      if (emp === 'ul') return `__${text}__`
      if (emp === 'wave') return `~~${text}~~`
      if (emp === 'code') return `\`${text}\``
      return text
    })
    .join('')
}

function parseInlineSpans(markup: string): InlineSpan[] {
  const result: InlineSpan[] = []
  let lastIndex = 0
  for (const match of markup.matchAll(INLINE_TOKEN_RE)) {
    const idx = match.index ?? 0
    if (idx > lastIndex) {
      result.push({ text: markup.slice(lastIndex, idx), emphasis: 'plain' })
    }
    const token = match[0]
    let emphasis: EmphasisType = 'plain'
    let inner = token
    if (token.startsWith('==') && token.endsWith('==')) {
      emphasis = 'hl'
      inner = token.slice(2, -2)
    } else if (token.startsWith('__') && token.endsWith('__')) {
      emphasis = 'ul'
      inner = token.slice(2, -2)
    } else if (token.startsWith('~~') && token.endsWith('~~')) {
      emphasis = 'wave'
      inner = token.slice(2, -2)
    } else if (token.startsWith('`') && token.endsWith('`')) {
      emphasis = 'code'
      inner = token.slice(1, -1)
    }
    if (inner) {
      result.push({ text: inner, emphasis })
    }
    lastIndex = idx + token.length
  }
  if (lastIndex < markup.length) {
    result.push({ text: markup.slice(lastIndex), emphasis: 'plain' })
  }
  return result.length ? result : [{ text: '', emphasis: 'plain' }]
}

/**
 * 将轻量行内语法转回 InlineSpan[]，同时尽量保留原段落上的 annotation_id 锚点，
 * 避免用户改几个字就丢掉挂在句末或关键词上的 AI 详注圆点。
 */
export function inlineMarkupToSpans(
  raw: string,
  previousSpans?: readonly InlineSpan[],
): InlineSpan[] {
  const parsed = parseInlineSpans(raw)
  if (!previousSpans?.length) return parsed

  const anchored = previousSpans.filter(span => Boolean(span.annotation_id))
  if (!anchored.length) return parsed

  const claimedSpanIndices = new Set<number>()
  const unmatchedIds: string[] = []

  for (const prev of anchored) {
    const annoId = prev.annotation_id!
    const prevText = (prev.text || '').trim()
    let targetIdx = -1
    if (prevText) {
      targetIdx = parsed.findIndex(
        (span, idx) => !claimedSpanIndices.has(idx) && span.text.includes(prevText),
      )
    }
    if (targetIdx >= 0) {
      parsed[targetIdx] = { ...parsed[targetIdx], annotation_id: annoId }
      claimedSpanIndices.add(targetIdx)
    } else {
      unmatchedIds.push(annoId)
    }
  }

  for (const annoId of unmatchedIds) {
    // 附着到最后一个尚未挂批注的 span；若每个 span 均已挂批注，追加极小零宽尾 span 保住锚点
    let fallbackIdx = -1
    for (let i = parsed.length - 1; i >= 0; i -= 1) {
      if (!claimedSpanIndices.has(i)) {
        fallbackIdx = i
        break
      }
    }
    if (fallbackIdx >= 0) {
      parsed[fallbackIdx] = { ...parsed[fallbackIdx], annotation_id: annoId }
      claimedSpanIndices.add(fallbackIdx)
    } else {
      parsed.push({ text: '', emphasis: 'plain', annotation_id: annoId })
    }
  }

  return parsed
}

function cloneSection(doc: StructuredNoteDocument, sectionIndex: number): StructuredNoteDocument {
  return {
    ...doc,
    sections: doc.sections.map((sec, idx) => (idx === sectionIndex ? { ...sec } : sec)),
  }
}

export function updateSectionTitle(
  doc: StructuredNoteDocument,
  sectionIndex: number,
  nextTitle: string,
): StructuredNoteDocument {
  const trimmed = nextTitle.trim()
  if (!trimmed || !doc.sections[sectionIndex]) return doc
  const next = cloneSection(doc, sectionIndex)
  next.sections[sectionIndex].title = trimmed
  return next
}

export function updateTakeaway(
  doc: StructuredNoteDocument,
  sectionIndex: number,
  takeawayIndex: number,
  spans: InlineSpan[],
): StructuredNoteDocument {
  const sec = doc.sections[sectionIndex]
  if (!sec || !sec.core_takeaways?.[takeawayIndex]) return doc
  const next = cloneSection(doc, sectionIndex)
  next.sections[sectionIndex].core_takeaways = sec.core_takeaways.map((tk, idx) =>
    idx === takeawayIndex ? { ...tk, spans } : tk,
  )
  return next
}

export function deleteTakeaway(
  doc: StructuredNoteDocument,
  sectionIndex: number,
  takeawayIndex: number,
): StructuredNoteDocument {
  const sec = doc.sections[sectionIndex]
  if (!sec || !sec.core_takeaways?.[takeawayIndex]) return doc
  const next = cloneSection(doc, sectionIndex)
  next.sections[sectionIndex].core_takeaways = sec.core_takeaways.filter((_, idx) => idx !== takeawayIndex)
  return next
}

export function updateBlock(
  doc: StructuredNoteDocument,
  sectionIndex: number,
  blockIndex: number,
  updater: (block: StructuredBlock) => StructuredBlock,
): StructuredNoteDocument {
  const sec = doc.sections[sectionIndex]
  if (!sec || !sec.blocks?.[blockIndex]) return doc
  const next = cloneSection(doc, sectionIndex)
  next.sections[sectionIndex].blocks = sec.blocks.map((blk, idx) =>
    idx === blockIndex ? updater(blk) : blk,
  )
  return next
}

export function insertParagraphAfter(
  doc: StructuredNoteDocument,
  sectionIndex: number,
  afterBlockIndex: number,
  spans: InlineSpan[],
): StructuredNoteDocument {
  const sec = doc.sections[sectionIndex]
  if (!sec) return doc
  const next = cloneSection(doc, sectionIndex)
  const blocks = [...(sec.blocks || [])]
  const insertAt = Math.max(0, Math.min(blocks.length, afterBlockIndex + 1))
  blocks.splice(insertAt, 0, { type: 'paragraph', spans })
  next.sections[sectionIndex].blocks = blocks
  return next
}

export function deleteBlock(
  doc: StructuredNoteDocument,
  sectionIndex: number,
  blockIndex: number,
): StructuredNoteDocument {
  const sec = doc.sections[sectionIndex]
  if (!sec || !sec.blocks?.[blockIndex]) return doc
  const next = cloneSection(doc, sectionIndex)
  next.sections[sectionIndex].blocks = sec.blocks.filter((_, idx) => idx !== blockIndex)
  return next
}

export function isUserEditedVersion(version?: { source?: string } | null): boolean {
  return version?.source === 'user_edit'
}
