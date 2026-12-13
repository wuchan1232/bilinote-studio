import { useNavigate } from 'react-router-dom'
import { Check, Loader2, RotateCcw, X } from 'lucide-react'
import toast from 'react-hot-toast'
import { useTaskStore } from '@/store/taskStore'
import { useFolderStore } from '@/store/folderStore'
import { openNoteSource } from '@/utils/openNoteSource'
import type { OrganizerMessage } from '@/store/organizerStore'
import type { OrganizerOperation, OrganizerPlan, TagDiffItem } from '@/services/organizer'
import { noteTitle as displayNoteTitle } from '@/utils/noteTitle'

const actionNames: Record<OrganizerOperation['type'], string> = {
  create_folder: '创建文件夹',
  rename_folder: '重命名文件夹',
  move_notes: '移动笔记',
  set_tags: '设置标签',
  archive: '归档笔记',
  restore: '恢复笔记',
}

interface PlanActionCardProps {
  message: OrganizerMessage
  busy: boolean
  executing: boolean
  pendingExists: boolean
  onExecute: (message: OrganizerMessage) => void
  onUndo: (message: OrganizerMessage) => void
  onCancel: (messageId: string) => void
}

function buildTagDiffs(
  operation: OrganizerOperation,
  resolveTitle: (id: string) => string,
): TagDiffItem[] {
  if (Array.isArray(operation.tag_diffs) && operation.tag_diffs.length > 0) {
    return operation.tag_diffs
  }
  const nextTags = operation.tags || []
  const ids = operation.task_ids || []
  return ids.map(tid => {
    const before = operation.previous_tags?.[tid] || []
    return {
      task_id: tid,
      title: resolveTitle(tid),
      before,
      after: nextTags,
      added: nextTags.filter(t => !before.includes(t)),
      removed: before.filter(t => !nextTags.includes(t)),
    }
  })
}

export default function PlanActionCard({
  message,
  busy,
  executing,
  pendingExists,
  onExecute,
  onUndo,
  onCancel,
}: PlanActionCardProps) {
  const navigate = useNavigate()
  const tasks = useTaskStore(state => state.tasks)
  const folders = useFolderStore(state => state.folders)
  const plan = message.plan
  if (!plan || plan.operations.length === 0) return null

  const noteTitle = (id: string) =>
    plan.notes?.find(note => note.id === id)?.title
    || displayNoteTitle(tasks.find(task => task.id === id), '')
    || `笔记 ${id}`

  const folderTitle = (p: OrganizerPlan, id?: string) =>
    p.operations.find(operation => operation.type === 'create_folder' && operation.ref === id)?.name
    || p.folders?.find(folder => folder.id === id)?.name
    || folders.find(folder => folder.id === id)?.name
    || (id === 'default' ? '默认文件夹' : id || '未指定目标')

  const openNote = async (noteId: string) => {
    try {
      if (await openNoteSource({ note_id: noteId, source_type: 'note', text: '' })) navigate('/?view=read')
    } catch {
      toast.error('该笔记当前不可打开，请刷新笔记库后重试')
    }
  }

  const affectedCount = new Set(plan.operations.flatMap(operation => operation.task_ids || [])).size

  return (
    <section className="organizer-plan" id={`organizer-plan-${message.id}`} aria-label="整理计划">
      <div className="organizer-plan-heading">
        <span>整理计划</span>
        <span>
          {plan.operations.length} 项操作
          {affectedCount > 0 ? ` · 影响 ${affectedCount} 篇笔记` : ''}
        </span>
      </div>

      <ol>
        {plan.operations.map((operation, index) => {
          const isSetTags = operation.type === 'set_tags'
          const tagDiffs = isSetTags ? buildTagDiffs(operation, noteTitle) : []

          return (
            <li key={index}>
              <div className="organizer-operation-title">
                <span className="organizer-operation-number">{index + 1}</span>
                <span>{actionNames[operation.type]}</span>
              </div>

              {operation.type === 'create_folder' && <p>新文件夹：{operation.name}</p>}
              {operation.type === 'rename_folder' && <p>{folderTitle(plan, operation.folder_id)} → {operation.name}</p>}

              {!isSetTags && operation.task_ids?.length ? (
                <ul className="organizer-note-titles">
                  {operation.task_ids.map(id => (
                    <li key={id}>
                      <button type="button" className="plan-note-link" onClick={() => void openNote(id)}>
                        {noteTitle(id)}
                      </button>
                    </li>
                  ))}
                </ul>
              ) : null}

              {isSetTags && tagDiffs.length > 0 && (
                <div className="plan-tag-diffs">
                  {tagDiffs.map(diff => (
                    <div className="plan-tag-diff-row" key={diff.task_id}>
                      <button type="button" className="plan-note-link" onClick={() => void openNote(diff.task_id)}>
                        {diff.title || noteTitle(diff.task_id)}
                      </button>
                      <div className="plan-tag-diff-chips">
                        <span className="plan-tag-group">
                          {diff.before.length > 0 ? diff.before.map(tag => (
                            <span
                              key={`before-${tag}`}
                              className={`plan-tag-chip${diff.removed.includes(tag) ? ' is-removed' : ''}`}
                            >
                              {tag}
                            </span>
                          )) : <span className="plan-tag-empty">无原标签</span>}
                        </span>
                        <span className="plan-tag-arrow" aria-hidden="true">→</span>
                        <span className="plan-tag-group">
                          {diff.after.length > 0 ? diff.after.map(tag => (
                            <span
                              key={`after-${tag}`}
                              className={`plan-tag-chip${diff.added.includes(tag) ? ' is-added' : ''}`}
                            >
                              {tag}
                            </span>
                          )) : <span className="plan-tag-empty">清空标签</span>}
                        </span>
                      </div>
                    </div>
                  ))}
                </div>
              )}

              {operation.type === 'move_notes' && (
                <p className="organizer-operation-target">目标文件夹：{folderTitle(plan, operation.folder_id)}</p>
              )}
              {operation.type === 'archive' && <p className="organizer-operation-target">移入归档区，可随时恢复</p>}
              {operation.type === 'restore' && <p className="organizer-operation-target">从归档区恢复到笔记库</p>}
            </li>
          )
        })}
      </ol>

      {message.phase === 'pending' && (
        <div className="organizer-plan-footer">
          <span>仅变更逻辑文件夹、标签或归档状态，执行后可撤销</span>
          <div>
            <button type="button" disabled={busy} onClick={() => onCancel(message.id)}>
              <X size={13} aria-hidden="true" />取消计划
            </button>
            <button type="button" className="organizer-primary" disabled={busy} onClick={() => onExecute(message)}>
              {executing ? <Loader2 className="organizer-spin" size={13} aria-hidden="true" /> : <Check size={13} aria-hidden="true" />}
              确认执行
            </button>
          </div>
        </div>
      )}
      {message.phase === 'cancelled' && <div className="organizer-result">计划已取消，未执行。</div>}
      {message.phase === 'executed' && (
        <div className="organizer-result">
          <Check size={14} aria-hidden="true" />
          <span>已按这份计划完成修改。</span>
          {message.result?.undo_available && (
            <button type="button" disabled={busy || pendingExists} onClick={() => onUndo(message)}>
              <RotateCcw size={13} aria-hidden="true" />撤销这次操作
            </button>
          )}
        </div>
      )}
      {message.phase === 'undone' && (
        <div className="organizer-result">
          <RotateCcw size={14} aria-hidden="true" />已撤销这次修改，笔记库已恢复。
        </div>
      )}
    </section>
  )
}
