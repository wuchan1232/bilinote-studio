import { useEffect, useRef, useState, type KeyboardEvent } from 'react'
import { Check, X } from 'lucide-react'
import type { InlineSpan, StructuredBlock } from '@/types/structuredNote'
import { inlineMarkupToSpans, spansToInlineMarkup } from '@/utils/structuredNoteEdit'

export type InlineEditTarget =
  | { kind: 'title'; sectionIndex: number; initial: string }
  | { kind: 'takeaway'; sectionIndex: number; takeawayIndex: number; spans: InlineSpan[] }
  | { kind: 'block'; sectionIndex: number; blockIndex: number; block: StructuredBlock }
  | { kind: 'insert_paragraph'; sectionIndex: number; afterBlockIndex: number }

interface Props {
  target: InlineEditTarget
  saving: boolean
  onSave: (result:
    | { kind: 'title'; title: string }
    | { kind: 'takeaway'; spans: InlineSpan[] }
    | { kind: 'block'; block: StructuredBlock }
    | { kind: 'insert_paragraph'; spans: InlineSpan[] },
  ) => Promise<void> | void
  onCancel: () => void
}

function initialTextForTarget(target: InlineEditTarget): string {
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

export default function BlockInlineEditor({ target, saving, onSave, onCancel }: Props) {
  const isTable = target.kind === 'block' && target.block.type === 'table'
  const [text, setText] = useState(() => initialTextForTarget(target))
  const [tableRows, setTableRows] = useState<string[][]>(() => {
    if (target.kind === 'block' && target.block.type === 'table') {
      const colCount = target.block.columns.slice(0, 4).length
      return target.block.rows.map(row =>
        Array.from({ length: colCount }, (_, cIdx) => spansToInlineMarkup(row[cIdx])),
      )
    }
    return []
  })

  const inputRef = useRef<HTMLTextAreaElement | HTMLInputElement | null>(null)

  useEffect(() => {
    inputRef.current?.focus()
  }, [])

  const submit = async () => {
    if (saving) return
    if (target.kind === 'title') {
      const trimmed = text.trim()
      if (!trimmed) return
      await onSave({ kind: 'title', title: trimmed })
      return
    }
    if (target.kind === 'takeaway') {
      if (!text.trim()) return
      await onSave({ kind: 'takeaway', spans: inlineMarkupToSpans(text.trim(), target.spans) })
      return
    }
    if (target.kind === 'insert_paragraph') {
      if (!text.trim()) return
      await onSave({ kind: 'insert_paragraph', spans: inlineMarkupToSpans(text.trim()) })
      return
    }

    const blk = target.block
    if (blk.type === 'paragraph') {
      if (!text.trim()) return
      await onSave({
        kind: 'block',
        block: { ...blk, spans: inlineMarkupToSpans(text.trim(), blk.spans) },
      })
    } else if (blk.type === 'list') {
      const lines = text.split(/\r?\n/).map(line => line.trim()).filter(Boolean)
      if (!lines.length) return
      const items = lines.map((line, idx) => inlineMarkupToSpans(line, blk.items[idx]))
      await onSave({ kind: 'block', block: { ...blk, items } })
    } else if (blk.type === 'flow_chain') {
      const lines = text.split(/\r?\n/).map(line => line.trim()).filter(Boolean)
      if (!lines.length) return
      const steps = lines.map((line, idx) => inlineMarkupToSpans(line, blk.steps[idx]))
      await onSave({ kind: 'block', block: { ...blk, steps } })
    } else if (blk.type === 'code_block') {
      await onSave({ kind: 'block', block: { ...blk, code: text } })
    } else if (blk.type === 'table') {
      const nextRows = tableRows.map((row, rIdx) =>
        row.map((cellText, cIdx) => inlineMarkupToSpans(cellText.trim(), blk.rows[rIdx]?.[cIdx])),
      )
      await onSave({ kind: 'block', block: { ...blk, rows: nextRows } })
    }
  }

  const handleKeyDown = (event: KeyboardEvent) => {
    if (event.key === 'Escape') {
      event.preventDefault()
      event.stopPropagation()
      onCancel()
      return
    }
    if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') {
      event.preventDefault()
      event.stopPropagation()
      void submit()
      return
    }
    if (target.kind === 'title' && event.key === 'Enter') {
      event.preventDefault()
      event.stopPropagation()
      void submit()
    }
  }

  const placeholder = (() => {
    if (target.kind === 'title') return '输入章节标题'
    if (target.kind === 'insert_paragraph') return '输入新增笔记段落（支持 ==高亮==、`代码`）'
    if (target.kind === 'block' && target.block.type === 'list') return '每行一项（支持 ==高亮==、`代码`）'
    if (target.kind === 'block' && target.block.type === 'flow_chain') return '每行一个节点，将按 → 串联'
    if (target.kind === 'block' && target.block.type === 'code_block') return '输入代码内容'
    return '编辑正文（支持 ==高亮==、`代码`、__下划线__、~~波浪~~）'
  })()

  return (
    <div
      className="block-inline-editor glass-surface"
      onClick={e => e.stopPropagation()}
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
          placeholder={placeholder}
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
          rows={target.kind === 'block' && (target.block.type === 'list' || target.block.type === 'flow_chain' || target.block.type === 'code_block') ? 5 : 3}
          value={text}
          disabled={saving}
          placeholder={placeholder}
          onChange={e => setText(e.target.value)}
        />
      )}

      <div className="block-inline-actions">
        <span className="block-inline-hint">Ctrl+Enter 保存 · Esc 取消</span>
        <div className="block-inline-btns">
          <button
            type="button"
            className="block-inline-btn"
            disabled={saving}
            onClick={onCancel}
          >
            <X size={13} strokeWidth={1.8} aria-hidden="true" />
            <span>取消</span>
          </button>
          <button
            type="button"
            className="block-inline-btn is-primary"
            disabled={saving || (!isTable && target.kind !== 'block' && !text.trim())}
            onClick={() => void submit()}
          >
            <Check size={13} strokeWidth={1.9} aria-hidden="true" />
            <span>{saving ? '保存中…' : '保存'}</span>
          </button>
        </div>
      </div>
    </div>
  )
}
