import { useEffect, useState } from 'react'
import { Play } from 'lucide-react'
import NoteImage from '@/components/NoteImage'
import Segmented from '@/components/ui/segmented'
import { formatSeconds, type StructuredGap, type StructuredTask } from '@/types/structuredNote'
import { removeGap, updateTask } from '@/utils/tutorialSteps'
import FieldsInlineEditor from './FieldsInlineEditor'
import type { ApplyEdit } from './NoteSteps'

export type StepView = 'full' | 'brief'

export function TutorialOverview({ task, sectionCount, total, done, view, onView, resolveSrc, canEdit, saving, onApply }: {
  task?: StructuredTask
  sectionCount: number
  total: number
  done: number
  view: StepView
  onView: (view: StepView) => void
  resolveSrc: (src: string) => string
  canEdit: boolean
  saving: boolean
  onApply: ApplyEdit
}) {
  const [editing, setEditing] = useState(false)
  useEffect(() => { if (!canEdit) setEditing(false) }, [canEdit])
  const image = task?.image?.image_url ? task.image : null
  return (
    <>
      {editing && canEdit ? (
        <FieldsInlineEditor label="编辑开工卡" saving={saving}
          fields={[{ key: 'goal', label: '做出来' }, { key: 'needs', label: '要准备', placeholder: '每行一样' }]}
          initial={{ goal: task?.goal || '', needs: (task?.needs || []).join('\n') }}
          onSave={async values => { await onApply(doc => updateTask(doc, values.goal, values.needs)); setEditing(false) }}
          onCancel={() => setEditing(false)} />
      ) : (task || canEdit) && (
        <div className={`tutorial-card${image ? ' has-image' : ''}${canEdit ? ' is-editable' : ''}`} title={canEdit ? '点击编辑' : undefined}
          onClick={event => { if (canEdit && !(event.target as Element).closest('button')) setEditing(true) }}>
          <dl>
            {(task?.goal || canEdit) && <><dt>做出来</dt><dd>{task?.goal || '—'}</dd></>}
            {(task?.needs?.length || canEdit) && <><dt>要准备</dt><dd>{task?.needs?.join('；') || '—'}</dd></>}
            <dt>过程</dt><dd>{sectionCount > 1 ? `${sectionCount} 段 · ` : ''}{total} 步</dd>
          </dl>
          {image && <NoteImage src={resolveSrc(image.image_url)} alt={image.caption || '成品'} fillContainer />}
        </div>
      )}
      <div className="tutorial-bar">
        <span aria-live="polite">已做 {done} / {total}</span>
        <span className="tutorial-progress" aria-hidden="true"><i style={{ width: `${total ? done / total * 100 : 0}%` }} /></span>
        <Segmented label="步骤详略" className="tutorial-view" value={view} onChange={onView}
          options={[{ value: 'full', label: '详细' }, { value: 'brief', label: '精简', title: '只看操作、参数和注意' }]} />
      </div>
    </>
  )
}

export function TutorialGaps({ gaps, filling, onFill, onTimeJump, canEdit, saving, onApply }: {
  gaps: readonly StructuredGap[]
  filling: string | null
  onFill?: (gap: StructuredGap) => void
  onTimeJump: (seconds: number) => void
  canEdit: boolean
  saving: boolean
  onApply: ApplyEdit
}) {
  return (
    <div className="tutorial-gaps" role="group" aria-label="可能漏掉的操作">
      {gaps.map(gap => {
        const range = `${formatSeconds(gap.start)}–${formatSeconds(gap.end)}`
        return (
          <div key={gap.id} className="tutorial-gap">
            <button type="button" className="note-step-time" title={gap.text ? `播放这一段。字幕：${gap.text}` : '播放这一段'} aria-label={`播放原片 ${range}`} onClick={() => onTimeJump(gap.start)}>
              <Play size={9} fill="currentColor" strokeWidth={0} aria-hidden="true" />{range}
            </button>
            <span>有操作没整理成步骤</span>
            {canEdit
              ? <button type="button" className="tutorial-gap-action" disabled={saving} onClick={() => void onApply(doc => removeGap(doc, gap.id)).catch(() => undefined)}>不用补</button>
              : onFill && (
                <button type="button" className="tutorial-gap-action" disabled={filling !== null} onClick={() => onFill(gap)}>
                  {filling === gap.id ? '正在补写…' : '补上这一段'}
                </button>
              )}
          </div>
        )
      })}
    </div>
  )
}
