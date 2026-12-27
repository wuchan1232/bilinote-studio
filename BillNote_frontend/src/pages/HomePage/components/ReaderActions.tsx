import { Check, Headphones, Pencil, Redo2, Undo2 } from 'lucide-react'

/** 编辑时占用“正文 / 思维导图”的位置，工具栏其余按钮不移动。 */
export function ReaderEditHistory({ canUndo, canRedo, saving, onStep }: {
  canUndo: boolean; canRedo: boolean; saving: boolean; onStep: (delta: -1 | 1) => void
}) {
  return (
    <div className="topbar-mode topbar-edit-history" role="group" aria-label="编辑历史">
      <button type="button" className="workspace-topbar-btn" disabled={!canUndo || saving} aria-label="撤销" title="撤销（Ctrl+Z）" onClick={() => onStep(-1)}>
        <Undo2 className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
        <span className="topbar-btn-label">撤销</span>
      </button>
      <button type="button" className="workspace-topbar-btn" disabled={!canRedo || saving} aria-label="重做" title="重做（Ctrl+Y）" onClick={() => onStep(1)}>
        <Redo2 className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
        <span className="topbar-btn-label">重做</span>
      </button>
    </div>
  )
}

export function ReaderActions({ disabled, editable, editing, onEditing, studying, onStudying }: {
  disabled: boolean; editable: boolean; editing: boolean; onEditing: (editing: boolean) => void
  studying: boolean; onStudying: (studying: boolean) => void
}) {
  return (
    <>
      <button
        type="button"
        className={`workspace-topbar-btn ${editing ? 'is-primary' : ''}`}
        disabled={disabled || !editable}
        aria-pressed={editing}
        aria-label={editing ? '退出编辑模式' : '进入编辑模式'}
        title={disabled ? '编辑笔记' : !editable ? '当前版本不可编辑' : editing ? '完成编辑（Esc）' : '编辑笔记（点击任意段落修改）'}
        onClick={() => onEditing(!editing)}
      >
        {editing ? <Check className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" /> : <Pencil className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />}
        <span className="topbar-btn-label">{editing ? '完成' : '编辑'}</span>
      </button>
      <button type="button" className="workspace-topbar-btn" disabled={disabled} aria-label="听要点" aria-pressed={studying} title="听要点" onClick={() => onStudying(!studying)}>
        <Headphones className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
        <span className="topbar-btn-label">听要点</span>
      </button>
    </>
  )
}
