import { memo, useCallback, useEffect, useState } from 'react'
import { toast } from 'react-hot-toast'
import { createUserAnnotation, type UserAnnotationRecord } from '@/services/note'
import type { SelectionAnnotationDraft } from './ReadingSelection'

interface SelectionAnnotationDialogProps {
  draft: SelectionAnnotationDraft | null
  taskId: string | null
  defaultSectionId?: string
  defaultSectionTitle?: string
  onClose: () => void
  onCreated: (created: UserAnnotationRecord) => void
}

const SelectionAnnotationDialog = memo(function SelectionAnnotationDialog({
  draft,
  taskId,
  defaultSectionId = '',
  defaultSectionTitle = '',
  onClose,
  onCreated,
}: SelectionAnnotationDialogProps) {
  const [titleInput, setTitleInput] = useState('')
  const [detailInput, setDetailInput] = useState('')
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    if (!draft) {
      setTitleInput('')
      setDetailInput('')
      setSaving(false)
      return
    }
    const compact = draft.text.replace(/\s+/g, ' ').trim()
    setTitleInput(compact.slice(0, 24) + (compact.length > 24 ? '…' : ''))
    setDetailInput('')
  }, [draft])

  const submitManualAnnotation = useCallback(async () => {
    if (!taskId || !draft || !detailInput.trim() || saving) return
    setSaving(true)
    try {
      const created = await createUserAnnotation(taskId, {
        section_id: draft.sectionId || defaultSectionId,
        section_title: draft.sectionTitle || defaultSectionTitle,
        block_id: draft.blockId || '',
        anchor_text: draft.text.slice(0, 240),
        title: titleInput.trim(),
        detail: detailInput.trim(),
        source: 'manual',
      })
      onCreated(created)
      setTitleInput('')
      setDetailInput('')
      onClose()
      toast.success('已添加正文批注')
    } catch {
      toast.error('保存批注失败，请重试')
    } finally {
      setSaving(false)
    }
  }, [defaultSectionId, defaultSectionTitle, detailInput, draft, onClose, onCreated, saving, taskId, titleInput])

  if (!draft) return null

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/25 p-4 backdrop-blur-[2px]"
      onClick={() => !saving && onClose()}
    >
      <div
        role="dialog"
        aria-label="添加正文批注"
        className="w-full max-w-md rounded-2xl border border-[var(--glass-border)] bg-[var(--glass-bg-strong)] p-4 shadow-xl backdrop-blur-xl"
        onClick={e => e.stopPropagation()}
      >
        <div className="mb-2 flex items-center justify-between">
          <h3 className="text-sm font-semibold text-foreground">记批注</h3>
          {draft.sectionTitle && (
            <span className="max-w-[200px] truncate text-[11px] text-muted-foreground">{draft.sectionTitle}</span>
          )}
        </div>
        <blockquote className="mb-3 line-clamp-2 rounded-lg border-l-2 border-[var(--reading-accent,var(--primary))] bg-[color-mix(in_srgb,var(--reading-accent,var(--primary))_8%,transparent)] px-2.5 py-1.5 text-xs text-muted-foreground">
          “{draft.text}”
        </blockquote>
        <div className="space-y-2">
          <input
            type="text"
            maxLength={80}
            placeholder="批注短标题（悬停预览显示）"
            className="w-full rounded-xl border border-[var(--surface-hairline)] bg-[var(--surface-input)] px-3 py-1.5 text-xs text-foreground outline-none focus:border-[var(--reading-accent,var(--primary))]"
            value={titleInput}
            onChange={e => setTitleInput(e.target.value)}
          />
          <textarea
            autoFocus
            rows={4}
            maxLength={4000}
            placeholder="写下你的理解、反例或待查事项…（Ctrl+Enter 保存）"
            className="w-full resize-none rounded-xl border border-[var(--surface-hairline)] bg-[var(--surface-input)] px-3 py-2 text-xs leading-relaxed text-foreground outline-none focus:border-[var(--reading-accent,var(--primary))]"
            value={detailInput}
            onChange={e => setDetailInput(e.target.value)}
            onKeyDown={e => {
              if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
                e.preventDefault()
                void submitManualAnnotation()
              }
            }}
          />
        </div>
        <div className="mt-3 flex items-center justify-end gap-2">
          <button
            type="button"
            disabled={saving}
            className="rounded-full border border-[var(--surface-hairline)] px-3 py-1 text-xs text-muted-foreground hover:text-foreground"
            onClick={onClose}
          >
            取消
          </button>
          <button
            type="button"
            disabled={saving || !detailInput.trim()}
            className="rounded-full bg-[var(--action-primary-bg)] px-3.5 py-1 text-xs font-medium text-[var(--action-primary-fg)] hover:opacity-90 disabled:opacity-45"
            onClick={() => void submitManualAnnotation()}
          >
            {saving ? '保存中…' : '保存批注'}
          </button>
        </div>
      </div>
    </div>
  )
})

export default SelectionAnnotationDialog
