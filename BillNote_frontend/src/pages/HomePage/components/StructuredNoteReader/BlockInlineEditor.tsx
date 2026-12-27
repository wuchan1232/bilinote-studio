import { useCallback, useEffect, useLayoutEffect, useRef, useState, type FocusEvent, type KeyboardEvent } from 'react'
import type { InlineSpan, StructuredBlock } from '@/types/structuredNote'
import { inlineMarkupToSpans, spansToInlineMarkup } from '@/utils/structuredNoteEdit'

/** 几栏一起改的内容，用 FieldsInlineEditor */
export type FieldsEditTarget =
  | { kind: 'step'; sectionIndex: number; stepId: string }
  | { kind: 'outcome'; sectionIndex: number }

export type InlineEditTarget = TextEditTarget | FieldsEditTarget

export type TextEditTarget =
  | { kind: 'title'; sectionIndex: number; initial: string }
  | { kind: 'takeaway'; sectionIndex: number; takeawayIndex: number; spans: InlineSpan[] }
  | { kind: 'block'; sectionIndex: number; blockIndex: number; block: StructuredBlock }
  | { kind: 'insert_paragraph'; sectionIndex: number; afterBlockIndex: number }

interface Props {
  target: TextEditTarget
  saving: boolean
  onSave: (result:
    | { kind: 'title'; title: string }
    | { kind: 'takeaway'; spans: InlineSpan[] }
    | { kind: 'block'; block: StructuredBlock }
    | { kind: 'insert_paragraph'; spans: InlineSpan[] },
  ) => Promise<void> | void
  onCancel: () => void
  onDelete?: () => void
}

function initialTextForTarget(target: TextEditTarget): string {
  if (target.kind === 'title') return target.initial
  if (target.kind === 'takeaway') return spansToInlineMarkup(target.spans)
  if (target.kind === 'insert_paragraph') return ''
  const blk = target.block
  if (blk.type === 'paragraph') return spansToInlineMarkup(blk.spans)
  if (blk.type === 'list') return blk.items.map(item => spansToInlineMarkup(item)).join('\n')
  if (blk.type === 'flow_chain') return blk.steps.map(step => spansToInlineMarkup(step)).join('\n')
  if (blk.type === 'code_block') return blk.code || ''
  return ''
}

function initialTableForTarget(target: TextEditTarget): string[][] {
  if (target.kind === 'block' && target.block.type === 'table') {
    const colCount = target.block.columns.slice(0, 4).length
    return target.block.rows.map(row =>
      Array.from({ length: colCount }, (_, cIdx) => spansToInlineMarkup(row[cIdx])),
    )
  }
  return []
}

export default function BlockInlineEditor({ target, saving, onSave, onCancel, onDelete }: Props) {
  const isTable = target.kind === 'block' && target.block.type === 'table'
  const initialText = initialTextForTarget(target)
  const [text, setText] = useState(initialText)
  const [tableRows, setTableRows] = useState<string[][]>(() => initialTableForTarget(target))

  const containerRef = useRef<HTMLDivElement | null>(null)
  const inputRef = useRef<HTMLTextAreaElement | HTMLInputElement | null>(null)
  const settledRef = useRef(false)

  useEffect(() => {
    const el = inputRef.current
    if (!el) return
    el.focus()
    if ('setSelectionRange' in el) {
      const end = el.value.length
      el.setSelectionRange(end, end)
    }
  }, [])

  // 多行编辑框按内容自动撑开高度，视觉无缝贴合原段落
  useLayoutEffect(() => {
    const el = inputRef.current
    if (el instanceof HTMLTextAreaElement) {
      el.style.height = 'auto'
      el.style.height = `${Math.max(el.scrollHeight, 36)}px`
    }
  }, [text])

  const commitAndExit = useCallback(async () => {
    if (saving || settledRef.current) return
    settledRef.current = true

    if (target.kind === 'title') {
      const trimmed = text.trim()
      if (!trimmed || trimmed === initialText.trim()) {
        onCancel()
        return
      }
      await onSave({ kind: 'title', title: trimmed })
      return
    }

    if (target.kind === 'takeaway') {
      const trimmed = text.trim()
      if (!trimmed) {
        if (onDelete) onDelete()
        else onCancel()
        return
      }
      if (trimmed === initialText.trim()) {
        onCancel()
        return
      }
      await onSave({ kind: 'takeaway', spans: inlineMarkupToSpans(trimmed, target.spans) })
      return
    }

    if (target.kind === 'insert_paragraph') {
      const trimmed = text.trim()
      if (!trimmed) {
        onCancel()
        return
      }
      await onSave({ kind: 'insert_paragraph', spans: inlineMarkupToSpans(trimmed) })
      return
    }

    const blk = target.block
    if (blk.type === 'table') {
      const hasAnyText = tableRows.some(row => row.some(cell => cell.trim().length > 0))
      if (!hasAnyText) {
        if (onDelete) onDelete()
        else onCancel()
        return
      }
      const orig = initialTableForTarget(target)
      const changed = tableRows.some((row, rIdx) =>
        row.some((cell, cIdx) => cell.trim() !== (orig[rIdx]?.[cIdx] ?? '').trim()),
      )
      if (!changed) {
        onCancel()
        return
      }
      const nextRows = tableRows.map((row, rIdx) =>
        row.map((cellText, cIdx) => inlineMarkupToSpans(cellText.trim(), blk.rows[rIdx]?.[cIdx])),
      )
      await onSave({ kind: 'block', block: { ...blk, rows: nextRows } })
      return
    }

    const trimmed = text.trim()
    if (!trimmed) {
      if (onDelete) onDelete()
      else onCancel()
      return
    }

    if (blk.type === 'paragraph') {
      if (trimmed === initialText.trim()) {
        onCancel()
        return
      }
      await onSave({
        kind: 'block',
        block: { ...blk, spans: inlineMarkupToSpans(trimmed, blk.spans) },
      })
    } else if (blk.type === 'list') {
      const lines = text.split(/\r?\n/).map(line => line.trim()).filter(Boolean)
      if (!lines.length) {
        if (onDelete) onDelete()
        else onCancel()
        return
      }
      if (lines.join('\n') === initialText.trim()) {
        onCancel()
        return
      }
      const items = lines.map((line, idx) => inlineMarkupToSpans(line, blk.items[idx]))
      await onSave({ kind: 'block', block: { ...blk, items } })
    } else if (blk.type === 'flow_chain') {
      const lines = text.split(/\r?\n/).map(line => line.trim()).filter(Boolean)
      if (!lines.length) {
        if (onDelete) onDelete()
        else onCancel()
        return
      }
      if (lines.join('\n') === initialText.trim()) {
        onCancel()
        return
      }
      const steps = lines.map((line, idx) => inlineMarkupToSpans(line, blk.steps[idx]))
      await onSave({ kind: 'block', block: { ...blk, steps } })
    } else if (blk.type === 'code_block') {
      if (text === initialText) {
        onCancel()
        return
      }
      await onSave({ kind: 'block', block: { ...blk, code: text } })
    }
  }, [initialText, onCancel, onDelete, onSave, saving, tableRows, target, text])

  const handleContainerBlur = (event: FocusEvent<HTMLDivElement>) => {
    const nextFocus = event.relatedTarget as Node | null
    if (nextFocus && containerRef.current?.contains(nextFocus)) return
    if (nextFocus instanceof Element && nextFocus.closest('.topbar-edit-history')) {
      settledRef.current = true
      onCancel()
      return
    }
    void commitAndExit()
  }

  const handleKeyDown = (event: KeyboardEvent) => {
    if (event.key === 'Escape') {
      event.preventDefault()
      event.stopPropagation()
      settledRef.current = true
      onCancel()
      return
    }
    if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') {
      event.preventDefault()
      event.stopPropagation()
      void commitAndExit()
      return
    }
    if (target.kind === 'title' && event.key === 'Enter') {
      event.preventDefault()
      event.stopPropagation()
      void commitAndExit()
    }
  }

  return (
    <div
      ref={containerRef}
      className="block-inline-editor"
      onClick={e => e.stopPropagation()}
      onBlur={handleContainerBlur}
      onKeyDown={handleKeyDown}
    >
      {target.kind === 'title' ? (
        <input
          ref={el => { inputRef.current = el }}
          type="text"
          className="block-inline-input"
          aria-label="编辑章节标题"
          value={text}
          disabled={saving}
          onChange={e => setText(e.target.value)}
        />
      ) : isTable && target.kind === 'block' && target.block.type === 'table' ? (
        <div className="block-table-editor-wrap">
          <table className="block-table-editor">
            <thead>
              <tr>
                {target.block.columns.slice(0, 4).map((col, cIdx) => (
                  <th key={cIdx}>{col}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {tableRows.map((row, rIdx) => (
                <tr key={rIdx}>
                  {row.map((cell, cIdx) => (
                    <td key={cIdx}>
                      <input
                        ref={rIdx === 0 && cIdx === 0 ? el => { inputRef.current = el } : undefined}
                        type="text"
                        className="block-table-cell-input"
                        aria-label={`${target.block.type === 'table' ? target.block.columns[cIdx] || `列 ${cIdx + 1}` : ''} 第 ${rIdx + 1} 行`}
                        value={cell}
                        disabled={saving}
                        onChange={e => {
                          const val = e.target.value
                          setTableRows(prev => prev.map((r, i) => (i === rIdx ? r.map((c, j) => (j === cIdx ? val : c)) : r)))
                        }}
                      />
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <textarea
          ref={el => { inputRef.current = el }}
          className={`block-inline-textarea${target.kind === 'block' && target.block.type === 'code_block' ? ' is-mono' : ''}`}
          aria-label={target.kind === 'insert_paragraph' ? '新增笔记段落' : '编辑正文块'}
          rows={1}
          value={text}
          disabled={saving}
          onChange={e => setText(e.target.value)}
        />
      )}
    </div>
  )
}
