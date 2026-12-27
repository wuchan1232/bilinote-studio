import { useLayoutEffect, useRef, useState, type FocusEvent, type KeyboardEvent, type ReactNode } from 'react'

export interface EditorField<K extends string> { key: K; label: string; placeholder?: string }

interface Props<K extends string> {
  label: string
  fields: readonly EditorField<K>[]
  initial: Record<K, string>
  saving: boolean
  /** 文字之外的内容（如截图）是否改过 */
  extraChanged?: boolean
  onSave: (values: Record<K, string>) => Promise<void> | void
  onCancel: () => void
  onDelete?: () => Promise<void> | void
  deleteLabel?: string
  children?: ReactNode
}

function Field({ label, placeholder, value, disabled, autoFocus, onChange }: {
  label: string; placeholder?: string; value: string; disabled: boolean; autoFocus: boolean; onChange: (value: string) => void
}) {
  const ref = useRef<HTMLTextAreaElement>(null)
  useLayoutEffect(() => {
    const node = ref.current
    if (!node) return
    node.style.height = 'auto'
    node.style.height = `${Math.max(node.scrollHeight + 2, 34)}px`
  }, [value])
  useLayoutEffect(() => {
    if (!autoFocus || !ref.current) return
    ref.current.focus()
    ref.current.setSelectionRange(ref.current.value.length, ref.current.value.length)
  }, [autoFocus])
  return (
    <label className="fields-editor-row">
      <span>{label}</span>
      <textarea ref={ref} rows={1} className="block-inline-textarea" value={value} placeholder={placeholder} disabled={disabled} onChange={event => onChange(event.target.value)} />
    </label>
  )
}

/** 一处内容有几栏时用的编辑框。离开编辑框即保存，和单段编辑一致。 */
export default function FieldsInlineEditor<K extends string>({
  label, fields, initial, saving, extraChanged = false, onSave, onCancel, onDelete, deleteLabel, children,
}: Props<K>) {
  const [values, setValues] = useState(initial)
  const settled = useRef(false)
  const container = useRef<HTMLDivElement>(null)

  const commit = async (save: () => Promise<void> | void) => {
    if (saving || settled.current) return
    settled.current = true
    try {
      await save()
    } catch {
      // 提示由保存方显示；留在编辑状态，文字不丢
      settled.current = false
    }
  }
  const changed = extraChanged || fields.some(field => values[field.key].trim() !== initial[field.key].trim())
  const finish = () => void commit(() => changed ? onSave(values) : onCancel())
  const cancel = () => { settled.current = true; onCancel() }

  const handleBlur = (event: FocusEvent<HTMLDivElement>) => {
    const next = event.relatedTarget as Node | null
    if (next && container.current?.contains(next)) return
    if (next instanceof Element && next.closest('.topbar-edit-history')) { cancel(); return }
    finish()
  }
  const handleKeyDown = (event: KeyboardEvent) => {
    const save = (event.ctrlKey || event.metaKey) && event.key === 'Enter'
    if (event.key !== 'Escape' && !save) return
    event.preventDefault()
    event.stopPropagation()
    if (save) finish()
    else cancel()
  }

  return (
    <div ref={container} className="fields-editor" role="group" aria-label={label} tabIndex={-1}
      onClick={event => event.stopPropagation()} onBlur={handleBlur} onKeyDown={handleKeyDown}>
      {fields.map((field, index) => (
        <Field key={field.key} label={field.label} placeholder={field.placeholder} value={values[field.key]} disabled={saving} autoFocus={index === 0}
          onChange={value => setValues(current => ({ ...current, [field.key]: value }))} />
      ))}
      {children}
      <div className="fields-editor-actions">
        {onDelete && <button type="button" className="is-delete" disabled={saving} onClick={() => void commit(onDelete)}>{deleteLabel || '删除'}</button>}
        <button type="button" disabled={saving} onClick={cancel}>取消</button>
        <button type="button" className="is-primary" disabled={saving} onClick={finish}>{saving ? '保存中…' : '保存'}</button>
      </div>
    </div>
  )
}
