import {
  buildOriginTimeUrl,
  formatSeconds,
  spansPlainText,
  STEP_FIELDS,
  stepNumbers,
  type AnnotationKind,
  type InlineSpan,
  type StructuredNoteDocument,
  type StructuredShot,
  type StructuredStepsBlock,
} from '../types/structuredNote.ts'

import { encodeRelativeMediaPath, inlineImage, isWindowsReservedName, prepareExportMedia, type AssetInventory, type ExportMedia } from './exportMedia.ts'

export interface ExportRenderOptions {
  media?: ExportMedia
  /** For sync only. ZIP instead uses local relative links. */
  obsidianAttachments?: ReadonlyMap<string,string>
  meta?: ExportNoteMetadata
}

function shotTitle(block: StructuredShot): string {
  return [block.label || formatSeconds(block.timestamp), block.caption].filter(Boolean).join(' · ').replace(/\s+/g, ' ').trim()
}

function markdownShot(block: StructuredShot, options: ExportRenderOptions, sync = false): string {
  const rawTitle = shotTitle(block)
  const alt = rawTitle.replace(/[[\]\r\n]/g, ' ').trim()
  const asset = options.media?.assets.get(block.image_url)
  const token = sync && options.obsidianAttachments?.get(block.image_url)
  const href = token && /^bilinote-asset:(0|[1-9]\d*)$/.test(token) ? token : asset && encodeRelativeMediaPath(asset.path)
  if (!href) return `> 【截图缺失】${rawTitle}`
  const captionLine = block.caption ? `\n*${block.caption.replace(/\s+/g, ' ').trim()}*` : ''
  return `![${alt}](${href})${captionLine}`
}

export interface ExportNoteMetadata {
  title?: string
  sourceUrl?: string
  platform?: string
  videoId?: string
  modelName?: string
  createdAt?: string
  tags?: string[]
}

export interface AnkiExportResult {
  content: string
  cardCount: number
}

export interface AnkiCard {
  /** 已转义的 HTML，换行为 <br> */
  front: string
  back: string
  tags: string[]
}

const KIND_LABELS: Record<AnnotationKind, string> = {
  why: '底层原理',
  case: '原片实测案例',
  pit: '高频避坑细节',
}

const OBSIDIAN_CALLOUTS: Record<AnnotationKind, string> = {
  why: 'tip',
  case: 'example',
  pit: 'warning',
}

function escapeHtml(raw: string): string {
  return raw
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#39;')
}

function escapeYamlScalar(raw: string): string {
  return JSON.stringify((raw || '').replace(/\r?\n/g, ' ').trim())
}

function renderSpansMd(spans: readonly InlineSpan[] | undefined): string {
  if (!Array.isArray(spans)) return ''
  return spans
    .map(span => {
      const t = span.text
      if (!t) return ''
      const emp = span.emphasis
      if (emp === 'hl') return `==${t}==`
      if (emp === 'ul') return `**${t}**`
      if (emp === 'wave') return `**${t}**`
      if (emp === 'code') return `\`${t}\``
      return t
    })
    .join('')
}

function renderSpansHtml(spans: readonly InlineSpan[] | undefined): string {
  if (!Array.isArray(spans)) return ''
  return spans
    .map(span => {
      const safe = escapeHtml(span.text || '')
      if (!safe) return ''
      const emp = span.emphasis
      if (emp === 'hl') return `<mark class="emp-hl">${safe}</mark>`
      if (emp === 'ul') return `<strong class="emp-ul">${safe}</strong>`
      if (emp === 'wave') return `<span class="emp-wave">${safe}</span>`
      if (emp === 'code') return `<code>${safe}</code>`
      return safe
    })
    .join('')
}

interface StepMarkdown {
  time: (seconds: number) => string
  shot: (shot: StructuredShot) => string
}

function taskMarkdown({ task }: StructuredNoteDocument, render: StepMarkdown): string[] {
  const lines: string[] = []
  if (task?.goal) lines.push(`**做出来**：${task.goal}`, '')
  if (task?.needs?.length) lines.push('**要准备**：', '', ...task.needs.map(item => `- ${item}`), '')
  if (task?.image?.image_url) lines.push(render.shot(task.image), '')
  return lines
}

function stepsMarkdown(block: StructuredStepsBlock, numbers: ReadonlyMap<string, number>, render: StepMarkdown): string[] {
  const lines: string[] = block.variant ? [`**${block.variant}**`, ''] : []
  for (const step of block.items) {
    const marker = `${numbers.get(step.id)}. `
    const pad = ' '.repeat(marker.length)
    // 续行缩进到编号之后，代码和截图才留在这一步里
    const nested = (text: string) => lines.push('', ...text.split('\n').map(line => line && pad + line))
    lines.push(`${marker}${step.optional ? '（可选）' : ''}${renderSpansMd(step.action).trim()}${step.start == null ? '' : render.time(step.start)}`)
    const details = STEP_FIELDS.flatMap(([field, label]) => {
      const text = renderSpansMd(step[field]).trim()
      return text ? [{ field, text: `${field === 'caution' ? `**${label}**` : label}：${text}` }] : []
    })
    const params = (step.params || []).map(({ name, value }) => `${name ? `${name}：` : ''}\`${value}\``)
    for (const text of [
      ...details.filter(item => item.field === 'caution').map(item => item.text),
      ...params,
      ...details.filter(item => item.field !== 'caution').map(item => item.text),
      ...(step.unclear ? [`待核对：${step.unclear}`] : []),
    ]) lines.push(`${pad}- ${text}`)
    if (step.code?.code) nested(`\`\`\`${step.code.language || ''}\n${step.code.code}\n\`\`\``)
    if (step.screenshot?.image_url) nested(render.shot(step.screenshot))
    lines.push('')
  }
  return lines
}

function gapsMarkdown({ gaps }: StructuredNoteDocument, render: StepMarkdown): string[] {
  if (!gaps?.length) return []
  return ['> **可能漏了这些操作**', ...gaps.map(gap => `> -${render.time(gap.start)} ${gap.text}`.trimEnd()), '']
}

function sanitizeAnkiField(raw: string): string {
  // 先转义 HTML 特殊字符，再把制表符归一为空格、换行转为 <br>，确保单卡严格 1 行 3 列
  return escapeHtml(raw || '')
    .replace(/\t+/g, ' ')
    .replace(/\r\n|\r|\n/g, '<br>')
    .trim()
}

function sanitizeAnkiTag(raw: string): string {
  const cleaned = (raw || '')
    .replace(/\s+/g, '_')
    .replace(/[^\p{L}\p{N}_:-]/gu, '')
    .slice(0, 48)
  return cleaned || 'Note'
}

export function renderEnhancedMarkdown(doc: StructuredNoteDocument, titleFallback: string, options: ExportRenderOptions = {}): string {
  const steps: StepMarkdown = { time: seconds => `（${formatSeconds(seconds)}）`, shot: shot => markdownShot(shot, options) }
  const numbers = stepNumbers(doc.sections || [])
  const lines: string[] = [`# ${doc.title || titleFallback}`, '', ...taskMarkdown(doc, steps)]
  for (const section of doc.sections || []) {
    const heading = section.level === 3 ? '###' : '##'
    const ts = (section.time_ranges || []).map(tr => tr.label || formatSeconds(tr.start)).filter(Boolean).join(' · ')
    lines.push(`${heading} ${section.title}${ts ? `（${ts}）` : ''}`, '')
    if (section.outcome) lines.push(`做完后：${section.outcome}`, '')

    for (const tk of section.core_takeaways || []) {
      const text = renderSpansMd(tk.spans).trim()
      if (text) lines.push(`- ${text}`)
    }
    if (section.core_takeaways?.length) lines.push('')

    for (const block of section.blocks || []) {
      if (block.type === 'screenshot') {
        lines.push(markdownShot(block, options), '')
      } else if (block.type === 'steps') {
        lines.push(...stepsMarkdown(block, numbers, steps))
      } else if (block.type === 'paragraph') {
        lines.push(renderSpansMd(block.spans), '')
      } else if (block.type === 'table') {
        const headers = block.columns || []
        if (headers.length) {
          lines.push(`| ${headers.join(' | ')} |`)
          lines.push(`| ${headers.map(() => '---').join(' | ')} |`)
          for (const row of block.rows || []) {
            lines.push(`| ${row.map(cell => renderSpansMd(cell).replace(/\|/g, '\\|')).join(' | ')} |`)
          }
          lines.push('')
        }
      } else if (block.type === 'flow_chain') {
        const chain = (block.steps || []).map(step => renderSpansMd(step).trim()).filter(Boolean).join(' → ')
        if (chain) lines.push(chain, '')
      } else if (block.type === 'list') {
        ;(block.items || []).forEach((item, idx) => {
          const text = renderSpansMd(item).trim()
          if (text) lines.push(`${block.ordered ? `${idx + 1}.` : '-'} ${text}`)
        })
        if (block.items?.length) lines.push('')
      } else if (block.type === 'checklist') {
        if (block.title) lines.push(`**${block.title}**`, '')
        for (const item of block.items || []) {
          lines.push(`- [${item.checked ? 'x' : ' '}] ${spansPlainText(item.spans)}`)
        }
        lines.push('')
      } else if (block.type === 'code_block') {
        lines.push(`\`\`\`${block.language || ''}`, block.code, '```', '')
      }
    }

    for (const anno of section.annotations || []) {
      const label = KIND_LABELS[anno.kind] || anno.kind
      const tsTag = anno.timestamp_label ? ` [${anno.timestamp_label}]` : ''
      lines.push(`> **${label}${tsTag} · ${anno.short_hint}**：${anno.full_detail}`)
    }
    if (section.annotations?.length) lines.push('')

    if (section.quiz) {
      lines.push(`> **自测题**：${section.quiz.full_question}`)
      for (const opt of section.quiz.options || []) {
        lines.push(`> - ${opt.key}. ${opt.text}`)
      }
      lines.push(`> - **答案**：${section.quiz.correct_key} — ${section.quiz.explanation}`, '')
    }
  }
  lines.push(...gapsMarkdown(doc, steps))
  return lines.join('\n').trim() + '\n'
}

export function renderObsidianMarkdown(
  doc: StructuredNoteDocument | null,
  markdownFallback: string,
  meta: ExportNoteMetadata = {},
  options: ExportRenderOptions = {},
): string {
  const title = (doc?.title || meta.title || 'BiliNote 导出笔记').trim()
  const sourceUrl = (doc?.source_url || meta.sourceUrl || '').trim()
  const platform = doc?.platform || meta.platform
  const videoId = doc?.video_id || meta.videoId
  const createdAt = (meta.createdAt || new Date().toISOString()).trim()
  const tags = Array.from(
    new Set(
      [
        'BiliNote',
        doc?.note_style === 'knowledge' ? '知识笔记' : doc?.note_style === 'tutorial' ? '教程笔记' : null,
        ...(meta.tags || []),
      ]
        .filter((item): item is string => Boolean(item && item.trim()))
        .map(item => item.trim().replace(/^#/, '')),
    ),
  )

  const frontmatter: string[] = [
    '---',
    `title: ${escapeYamlScalar(title)}`,
  ]
  if (sourceUrl) frontmatter.push(`source: ${escapeYamlScalar(sourceUrl)}`)
  if (meta.modelName?.trim()) frontmatter.push(`model: ${escapeYamlScalar(meta.modelName)}`)
  frontmatter.push(`created: ${escapeYamlScalar(createdAt)}`)
  frontmatter.push('tags:')
  for (const tag of tags) {
    frontmatter.push(`  - ${tag}`)
  }
  frontmatter.push('---', '')

  if (!doc) {
    return `${frontmatter.join('\n')}\n${(markdownFallback || '').trim()}\n`
  }

  const steps: StepMarkdown = {
    time: seconds => {
      const jumpUrl = buildOriginTimeUrl(platform, videoId, sourceUrl, seconds)
      return jumpUrl ? ` [${formatSeconds(seconds)}](${jumpUrl})` : ` \`${formatSeconds(seconds)}\``
    },
    shot: shot => markdownShot(shot, options, true),
  }
  const numbers = stepNumbers(doc.sections || [])
  const lines: string[] = [...frontmatter, `# ${title}`, '', ...taskMarkdown(doc, steps)]

  for (const section of doc.sections || []) {
    const heading = section.level === 3 ? '###' : '##'
    const tsLinks = (section.time_ranges || [])
      .map(tr => {
        const label = tr.label || formatSeconds(tr.start)
        const jumpUrl = buildOriginTimeUrl(platform, videoId, sourceUrl, tr.start)
        return jumpUrl ? `[${label}](${jumpUrl})` : `\`${label}\``
      })
      .filter(Boolean)
    lines.push(`${heading} ${section.title}${tsLinks.length ? ` · ${tsLinks.join(' / ')}` : ''}`, '')
    if (section.outcome) lines.push(`做完后：${section.outcome}`, '')

    for (const tk of section.core_takeaways || []) {
      const text = renderSpansMd(tk.spans).trim()
      if (text) lines.push(`- ${text}`)
    }
    if (section.core_takeaways?.length) lines.push('')

    for (const block of section.blocks || []) {
      if (block.type === 'screenshot') {
        lines.push(markdownShot(block, options, true), '')
      } else if (block.type === 'steps') {
        lines.push(...stepsMarkdown(block, numbers, steps))
      } else if (block.type === 'paragraph') {
        lines.push(renderSpansMd(block.spans), '')
      } else if (block.type === 'flow_chain') {
        const chain = (block.steps || []).map(step => renderSpansMd(step).trim()).filter(Boolean).join(' → ')
        if (chain) lines.push(`> [!abstract] 因果链`, `> ${chain}`, '')
      } else if (block.type === 'table') {
        const headers = block.columns || []
        if (headers.length) {
          lines.push(`| ${headers.join(' | ')} |`)
          lines.push(`| ${headers.map(() => '---').join(' | ')} |`)
          for (const row of block.rows || []) {
            lines.push(`| ${row.map(cell => renderSpansMd(cell).replace(/\|/g, '\\|')).join(' | ')} |`)
          }
          lines.push('')
        }
      } else if (block.type === 'list') {
        ;(block.items || []).forEach((item, idx) => {
          const text = renderSpansMd(item).trim()
          if (text) lines.push(`${block.ordered ? `${idx + 1}.` : '-'} ${text}`)
        })
        if (block.items?.length) lines.push('')
      } else if (block.type === 'checklist') {
        if (block.title) lines.push(`**${block.title}**`, '')
        for (const item of block.items || []) {
          lines.push(`- [${item.checked ? 'x' : ' '}] ${spansPlainText(item.spans)}`)
        }
        lines.push('')
      } else if (block.type === 'code_block') {
        lines.push(`\`\`\`${block.language || ''}`, block.code, '```', '')
      }
    }

    for (const anno of section.annotations || []) {
      const calloutType = OBSIDIAN_CALLOUTS[anno.kind] || 'note'
      const kindLabel = KIND_LABELS[anno.kind] || anno.kind
      const tsSuffix = anno.timestamp_label
        ? (() => {
            const jumpUrl = typeof anno.timestamp === 'number'
              ? buildOriginTimeUrl(platform, videoId, sourceUrl, anno.timestamp)
              : null
            return jumpUrl ? ` ([${anno.timestamp_label}](${jumpUrl}))` : ` (${anno.timestamp_label})`
          })()
        : ''
      const cleanHint = (anno.short_hint || '').replace(/\r?\n/g, ' ').trim()
      lines.push(`> [!${calloutType}]- ${kindLabel}：${cleanHint}${tsSuffix}`)
      for (const detailLine of (anno.full_detail || '').split(/\r?\n/)) {
        lines.push(`> ${detailLine}`)
      }
      lines.push('')
    }

    if (section.quiz) {
      const cleanPrompt = (section.quiz.short_prompt || '章节自测').replace(/\r?\n/g, ' ').trim()
      lines.push(`> [!question]- 自测：${cleanPrompt}`)
      lines.push(`> ${section.quiz.full_question.replace(/\r?\n/g, ' ')}`)
      for (const opt of section.quiz.options || []) {
        lines.push(`> - **${opt.key}.** ${opt.text}`)
      }
      lines.push(`>> [!success]- 查看答案（${section.quiz.correct_key}）`)
      lines.push(`>> ${section.quiz.explanation.replace(/\r?\n/g, ' ')}`)
      lines.push('')
    }
  }
  lines.push(...gapsMarkdown(doc, steps))

  return lines.join('\n').trim() + '\n'
}

/** 从自测题与高频避坑生成闪卡；TSV 导出与 AnkiConnect 推送共用。 */
export function buildAnkiCards(
  doc: StructuredNoteDocument | null,
  titleFallback: string,
): AnkiCard[] {
  if (!doc || !Array.isArray(doc.sections) || doc.sections.length === 0) {
    return []
  }

  const deckTag = `BiliNote::${sanitizeAnkiTag(doc.title || titleFallback)}`
  const cards: AnkiCard[] = []

  for (const section of doc.sections) {
    const secTitle = (section.title || '未命名章节').trim()

    if (section.quiz && section.quiz.full_question?.trim()) {
      const optLines = (section.quiz.options || [])
        .map(opt => `${opt.key}. ${opt.text}`)
        .join('\n')
      const frontRaw = optLines
        ? `[${secTitle}]\n${section.quiz.full_question}\n\n${optLines}`
        : `[${secTitle}]\n${section.quiz.full_question}`
      const backRaw = `正确答案：${section.quiz.correct_key}\n${section.quiz.explanation || ''}`
      cards.push({
        front: sanitizeAnkiField(frontRaw),
        back: sanitizeAnkiField(backRaw),
        tags: [deckTag, 'BiliNote::Quiz'],
      })
    }

    for (const anno of section.annotations || []) {
      if (anno.kind !== 'pit') continue
      const hint = (anno.short_hint || '').trim()
      const detail = (anno.full_detail || '').trim()
      if (!hint && !detail) continue
      const frontRaw = `[避坑 · ${secTitle}]\n${hint || detail}`
      const tsNote = anno.timestamp_label ? `\n原片时间点：${anno.timestamp_label}` : ''
      const backRaw = `${detail || hint}${tsNote}`
      cards.push({
        front: sanitizeAnkiField(frontRaw),
        back: sanitizeAnkiField(backRaw),
        tags: [deckTag, 'BiliNote::Pit'],
      })
    }
  }

  return cards
}

export function renderAnkiTsv(
  doc: StructuredNoteDocument | null,
  titleFallback: string,
): AnkiExportResult {
  const cards = buildAnkiCards(doc, titleFallback)
  if (cards.length === 0) {
    return { content: '', cardCount: 0 }
  }
  const rows = cards.map(card => [card.front, card.back, card.tags.join(' ')].join('\t'))
  return {
    content: `\uFEFF${rows.join('\n')}\n`,
    cardCount: rows.length,
  }
}

function sanitizeZipMarkdownStem(raw: string): string {
  const cleaned = Array.from(raw, ch => (ch.charCodeAt(0) <= 0x1f ? '_' : ch))
    .join('')
    .replace(/[<>:"/\\|?*]/g, '_')
    .replace(/\s+/g, ' ')
    .replace(/^[. ]+|[. ]+$/g, '')
    .slice(0, 80)
    .replace(/[. ]+$/g, '') || 'note'
  return isWindowsReservedName(cleaned) ? `_${cleaned}` : cleaned
}

/** The archive member names are generated, never derived from a title or source path. */
export async function buildMarkdownZip(
  doc: StructuredNoteDocument,
  titleFallback: string,
  format: 'markdown' | 'obsidian',
  inventory: AssetInventory,
  meta: ExportNoteMetadata = {},
  filenameBase?: string,
  preparedMedia?: ExportMedia,
) {
  const media = preparedMedia || await prepareExportMedia(doc, inventory)
  const { default: JSZip } = await import('jszip')
  const zip = new JSZip()
  const markdown = format === 'obsidian'
    ? renderObsidianMarkdown(doc, '', meta, { media })
    : renderEnhancedMarkdown(doc, titleFallback, { media })
  const safeStem = sanitizeZipMarkdownStem(filenameBase || doc.title || titleFallback || 'note')
  zip.file(`${safeStem}.md`, markdown)
  for (const asset of media.assets.values()) zip.file(asset.path, asset.bytes)
  return { blob: await zip.generateAsync({ type: 'blob' }), missing: media.missing, media }
}

export function renderInteractiveHtml(
  doc: StructuredNoteDocument | null,
  markdownFallback: string,
  titleFallback: string,
  options: ExportRenderOptions = {},
): string {
  const title = escapeHtml(doc?.title || titleFallback || 'BiliNote 导出笔记')
  const sourceUrl = (doc?.source_url || options.meta?.sourceUrl || '').trim()
  const platform = doc?.platform || options.meta?.platform
  const videoId = doc?.video_id || options.meta?.videoId
  const numbers = stepNumbers(doc?.sections || [])
  const timeHtml = (seconds: number, text = formatSeconds(seconds)) => {
    const label = escapeHtml(text)
    const jumpUrl = buildOriginTimeUrl(platform, videoId, sourceUrl, seconds)
    return jumpUrl
      ? `<a class="ts-pill" href="${escapeHtml(jumpUrl)}" target="_blank" rel="noopener noreferrer">${label}</a>`
      : `<span class="ts-pill">${label}</span>`
  }
  const shotHtml = (shot: StructuredShot) => {
    const title = escapeHtml(shotTitle(shot))
    const capText = shot.caption ? escapeHtml(shot.caption.replace(/\s+/g, ' ').trim()) : title
    const asset = options.media?.assets.get(shot.image_url)
    if (!asset) return '<p class="missing-shot">【截图缺失】' + title + '</p>'
    return '<figure><img loading="eager" src="' + escapeHtml(inlineImage(asset)) +
      '" alt="' + title + '"><figcaption>' + capText + '</figcaption></figure>'
  }
  const stepsHtml = (block: StructuredStepsBlock) => {
    const items = block.items.map(step => {
      const number = numbers.get(step.id)
      const line = (label: string, body: string, kind = '') => body ? `<div class="step-line ${kind}"><b>${label}</b><span>${body}</span></div>` : ''
      const params = (step.params || []).map(({ name, value }) => `<span>${escapeHtml(name || '')}<b>${escapeHtml(value)}</b></span>`).join('')
      return `<li class="step"><button type="button" class="step-num" aria-pressed="false" aria-label="第 ${number} 步">${number}</button><div class="step-body">
        <div class="step-action">${step.optional ? '<small>可选</small> ' : ''}${renderSpansHtml(step.action)} ${step.start == null ? '' : timeHtml(step.start)}</div>
        ${line('注意', renderSpansHtml(step.caution), 'is-caution')}${params ? `<div class="step-params">${params}</div>` : ''}
        ${step.code?.code ? `<pre><code>${escapeHtml(step.code.code)}</code></pre>` : ''}
        ${line('应看到', renderSpansHtml(step.expect))}${line('没成功', renderSpansHtml(step.fallback))}${line('待核对', escapeHtml(step.unclear || ''))}
        ${step.screenshot?.image_url ? shotHtml(step.screenshot) : ''}</div></li>`
    }).join('')
    return `${block.variant ? `<h4>${escapeHtml(block.variant)}</h4>` : ''}<ol class="steps">${items}</ol>`
  }
  const task = doc?.task
  const taskHtml = task ? `<div class="task-card">${task.goal ? `<p><b>做出来</b> ${escapeHtml(task.goal)}</p>` : ''}${
    task.needs?.length ? `<p><b>要准备</b> ${escapeHtml(task.needs.join('；'))}</p>` : ''}${task.image?.image_url ? shotHtml(task.image) : ''}</div>` : ''
  const gapsHtml = doc?.gaps?.length
    ? `<div class="gaps"><b>可能漏了这些操作</b>${doc.gaps.map(gap => `<p>${timeHtml(gap.start)} ${escapeHtml(gap.text)}</p>`).join('')}</div>` : ''
  const sectionsHtml = doc
    ? (doc.sections || [])
        .map((section, secIdx) => {
          const tsBadges = (section.time_ranges || [])
            .map(tr => timeHtml(tr.start, tr.label || undefined))
            .join('')
          const takeaways = (section.core_takeaways || [])
            .map(tk => `<li><div class="takeaway-line">${renderSpansHtml(tk.spans)}</div></li>`)
            .join('')

          const blocks = (section.blocks || [])
            .map(block => {
              if (block.type === 'screenshot') return shotHtml(block)
              if (block.type === 'steps') return stepsHtml(block)
              if (block.type === 'paragraph') {
                return `<p>${renderSpansHtml(block.spans)}</p>`
              }
              if (block.type === 'flow_chain') {
                return `<div class="flow-chain">${(block.steps || []).map(step => `<span class="flow-node">${renderSpansHtml(step)}</span>`).join('<span class="flow-arrow">→</span>')}</div>`
              }
              if (block.type === 'table') {
                const head = (block.columns || []).map(col => `<th>${escapeHtml(col)}</th>`).join('')
                const rows = (block.rows || [])
                  .map(row => `<tr>${row.map(cell => `<td>${renderSpansHtml(cell)}</td>`).join('')}</tr>`)
                  .join('')
                return `<div class="table-wrap"><table><thead><tr>${head}</tr></thead><tbody>${rows}</tbody></table></div>`
              }
              if (block.type === 'list') {
                const tag = block.ordered ? 'ol' : 'ul'
                const items = (block.items || []).map(item => `<li>${renderSpansHtml(item)}</li>`).join('')
                return `<${tag}>${items}</${tag}>`
              }
              if (block.type === 'checklist') {
                const items = (block.items || [])
                  .map(item => `<label class="check-row"><input type="checkbox"${item.checked ? ' checked' : ''} /><span>${renderSpansHtml(item.spans)}</span></label>`)
                  .join('')
                return `<div class="checklist">${block.title ? `<h4>${escapeHtml(block.title)}</h4>` : ''}${items}</div>`
              }
              if (block.type === 'code_block') {
                return `<pre><code>${escapeHtml(block.code)}</code></pre>`
              }
              return ''
            })
            .join('')

          const annosHtml = (section.annotations || [])
            .map(
              anno => `<details class="anno-card"><summary><span class="anno-tag">${escapeHtml(KIND_LABELS[anno.kind] || anno.kind)}</span> ${escapeHtml(anno.short_hint)}</summary><p>${escapeHtml(anno.full_detail)}</p></details>`,
            )
            .join('')

          const quizHtml = section.quiz
            ? `<div class="quiz-box" data-correct="${escapeHtml(section.quiz.correct_key)}">
                <div class="quiz-head">自测 · ${escapeHtml(section.quiz.short_prompt || '检验掌握度')}</div>
                <p class="quiz-q">${escapeHtml(section.quiz.full_question)}</p>
                <div class="quiz-opts">${section.quiz.options
                  .map(
                    opt => `<button type="button" class="quiz-opt" data-key="${escapeHtml(opt.key)}"><strong>${escapeHtml(opt.key)}</strong><span>${escapeHtml(opt.text)}</span></button>`,
                  )
                  .join('')}</div>
                <div class="quiz-ans" hidden><strong>正确答案 ${escapeHtml(section.quiz.correct_key)}</strong>：${escapeHtml(section.quiz.explanation)}</div>
              </div>`
            : ''

          return `<section class="note-sec" id="sec-${secIdx}">
            <div class="sec-head"><h2>${escapeHtml(section.title)}</h2><div class="ts-group">${tsBadges}</div></div>
            ${section.outcome ? `<p class="outcome">做完后：${escapeHtml(section.outcome)}</p>` : ''}
            ${takeaways ? `<ul class="takeaways">${takeaways}</ul>` : ''}
            ${blocks}
            ${annosHtml}
            ${quizHtml}
          </section>`
        })
        .join('\n')
    : `<article class="plain-md"><pre>${escapeHtml(markdownFallback)}</pre></article>`

  return `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>${title}</title>
<style>
:root { color-scheme: light dark; --accent: #1a62d6; --bg: #ffffff; --shell: #f5f5f7; --ink: #1d1d1f; --muted: #6e6e73; --hairline: rgba(15,23,42,0.09); --ok: #1b7f4b; --err: #d12f5d; }
@media (prefers-color-scheme: dark) { :root { --accent: #6cb6ff; --bg: #191a1d; --shell: #131416; --ink: #eceef2; --muted: #a3a9b5; --hairline: rgba(255,255,255,0.10); --ok: #5cd68d; --err: #ff7aa2; } }
* { box-sizing: border-box; }
body { margin: 0; font: 15px/1.75 system-ui,-apple-system,"Segoe UI","Microsoft YaHei",sans-serif; background: var(--shell); color: var(--ink); padding: 32px 16px 64px; }
main { max-width: 780px; margin: 0 auto; background: var(--bg); border-radius: 20px; padding: 36px clamp(20px, 4vw, 48px); box-shadow: 0 12px 36px -14px rgba(0,0,0,0.18); }
h1 { margin: 0 0 18px; font-size: 26px; letter-spacing: -0.025em; line-height: 1.3; }
.note-sec { margin-top: 28px; padding-top: 22px; border-top: 1px solid var(--hairline); }
.note-sec:first-of-type { margin-top: 0; padding-top: 0; border-top: 0; }
.sec-head { display: flex; align-items: baseline; justify-content: space-between; gap: 12px; flex-wrap: wrap; margin-bottom: 12px; }
.sec-head h2 { margin: 0; font-size: 19px; font-weight: 600; }
.ts-group { display: flex; gap: 6px; flex-wrap: wrap; }
.ts-pill { font-size: 12px; padding: 2px 9px; border-radius: 999px; background: color-mix(in srgb, var(--accent) 12%, transparent); color: var(--accent); font-variant-numeric: tabular-nums; text-decoration: none; }
a.ts-pill:hover { text-decoration: underline; }
.takeaways { padding-left: 20px; margin: 0 0 14px; }
.takeaways li { margin: 8px 0; }
mark.emp-hl { background: color-mix(in srgb, var(--accent) 16%, transparent); color: inherit; border-radius: 4px; padding: 0 4px; }
.emp-ul { text-decoration: underline; text-decoration-color: var(--accent); text-underline-offset: 4px; }
.emp-wave { text-decoration: underline wavy var(--accent); text-underline-offset: 4px; }
code { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 0.9em; padding: 1px 5px; border-radius: 5px; background: color-mix(in srgb, var(--ink) 7%, transparent); }
pre { overflow: auto; padding: 14px; border-radius: 12px; background: color-mix(in srgb, var(--ink) 5%, transparent); }
.anno-card { margin: 6px 0 4px; padding: 8px 12px; border-radius: 12px; background: color-mix(in srgb, var(--ink) 4%, transparent); border: 1px solid var(--hairline); font-size: 13px; }
.anno-card summary { cursor: pointer; color: var(--muted); font-weight: 500; }
.anno-tag { display: inline-block; font-size: 11px; padding: 1px 7px; border-radius: 999px; background: color-mix(in srgb, var(--accent) 14%, transparent); color: var(--accent); margin-right: 4px; }
.anno-card p { margin: 8px 0 0; color: var(--ink); }
.table-wrap { overflow-x: auto; margin: 14px 0; }
table { width: 100%; border-collapse: collapse; font-size: 13.5px; }
th, td { text-align: left; padding: 9px 12px; border-bottom: 1px solid var(--hairline); }
th { color: var(--muted); font-weight: 600; }
.flow-chain { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin: 12px 0; font-size: 13.5px; }
.flow-node { padding: 3px 10px; border-radius: 999px; background: color-mix(in srgb, var(--ink) 6%, transparent); }
.flow-arrow { color: var(--muted); }
.checklist { display: flex; flex-direction: column; gap: 6px; margin: 12px 0; }
.check-row { display: flex; align-items: flex-start; gap: 8px; cursor: pointer; }
.check-row input:checked + span { text-decoration: line-through; opacity: 0.55; }
.task-card, .gaps { margin: 0 0 24px; padding: 14px 18px; border: 1px solid var(--hairline); border-radius: 14px; }
.task-card p, .gaps p { margin: 4px 0; }
.task-card b, .gaps b { font-weight: 600; margin-right: 8px; }
.gaps { margin: 28px 0 0; border-style: dashed; color: var(--muted); font-size: 13.5px; }
.outcome { margin: 0 0 8px; color: var(--muted); }
.steps { list-style: none; margin: 0 0 14px; padding: 0; }
.step { display: grid; grid-template-columns: 28px minmax(0, 1fr); gap: 0 14px; padding: 13px 0; border-top: 1px solid var(--hairline); }
.step-num { width: 28px; height: 28px; padding: 0; border: 1.5px solid color-mix(in srgb, var(--ink) 28%, transparent); border-radius: 50%; background: none; color: inherit; font: 600 13px/1 system-ui, sans-serif; cursor: pointer; }
.step-num[aria-pressed=true] { background: var(--accent); border-color: var(--accent); color: var(--bg); }
.step-num[aria-pressed=true] + .step-body .step-action { color: var(--muted); }
.step-action { font-weight: 500; }
.step-action small { padding: 1px 6px; border: 1px solid var(--hairline); border-radius: 6px; color: var(--muted); }
.step-params { display: flex; flex-wrap: wrap; gap: 6px 8px; margin-top: 6px; font-size: 13.5px; }
.step-params span { padding: 1px 9px; border: 1px solid var(--hairline); border-radius: 7px; color: var(--muted); }
.step-params b { margin-left: 6px; color: var(--ink); font-family: ui-monospace, Menlo, Consolas, monospace; }
.step-line { display: flex; gap: 8px; margin-top: 6px; color: var(--muted); font-size: 14px; }
.step-line b { flex: none; color: var(--ink); font-weight: 600; }
.step-line.is-caution { padding: 5px 10px; border-radius: 8px; background: color-mix(in srgb, #ff9f0a 14%, transparent); color: var(--ink); }
@media print { .step { break-inside: avoid; } }
.quiz-box { margin-top: 16px; padding: 16px; border-radius: 16px; border: 1px solid var(--hairline); background: color-mix(in srgb, var(--ink) 3%, transparent); }
.quiz-head { font-size: 12px; color: var(--accent); font-weight: 600; margin-bottom: 6px; }
.quiz-q { margin: 0 0 10px; font-weight: 500; }
.quiz-opts { display: flex; flex-direction: column; gap: 7px; }
.quiz-opt { display: flex; align-items: center; gap: 10px; text-align: left; padding: 9px 12px; border-radius: 11px; border: 1px solid var(--hairline); background: var(--bg); color: var(--ink); cursor: pointer; font: inherit; }
.quiz-opt:hover:not(:disabled) { border-color: var(--accent); }
.quiz-opt.is-right { background: color-mix(in srgb, var(--accent) 16%, transparent); border-color: var(--accent); }
.quiz-opt.is-wrong { background: color-mix(in srgb, var(--err) 14%, transparent); border-color: var(--err); }
.quiz-opt.is-dim { opacity: 0.4; text-decoration: line-through; }
.quiz-ans { margin-top: 10px; padding-top: 10px; border-top: 1px solid var(--hairline); font-size: 13.5px; color: var(--muted); }
.plain-md pre { white-space: pre-wrap; font: inherit; }
figure { margin: 1em 0; }
figure img { display: block; max-width: 100%; height: auto; border-radius: 8px; }
figcaption, .missing-shot { color: var(--muted); font-size: .9em; }
</style>
</head>
<body>
<main>
<h1>${title}</h1>
${taskHtml}
${sectionsHtml}
${gapsHtml}
</main>
<script>
document.querySelectorAll('.step-num').forEach(btn => {
  btn.addEventListener('click', () => btn.setAttribute('aria-pressed', String(btn.getAttribute('aria-pressed') !== 'true')));
});
document.querySelectorAll('.quiz-box').forEach(box => {
  const correct = box.dataset.correct;
  const opts = Array.from(box.querySelectorAll('.quiz-opt'));
  const ans = box.querySelector('.quiz-ans');
  opts.forEach(btn => {
    btn.addEventListener('click', () => {
      if (btn.disabled) return;
      const picked = btn.dataset.key;
      opts.forEach(o => {
        o.disabled = true;
        if (o.dataset.key === correct) o.classList.add('is-right');
        else if (o.dataset.key === picked) o.classList.add('is-wrong');
        else o.classList.add('is-dim');
      });
      if (ans) ans.hidden = false;
    });
  });
});
</script>
</body>
</html>`
}
