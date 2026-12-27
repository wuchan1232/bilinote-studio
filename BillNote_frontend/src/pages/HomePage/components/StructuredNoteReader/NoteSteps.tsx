import { useState, type ReactNode } from 'react'
import { Check, Play } from 'lucide-react'
import {
  formatSeconds,
  spansPlainText,
  STEP_FIELDS,
  stepPlainText,
  type InlineSpan,
  type StructuredNoteDocument,
  type StructuredShot,
  type StructuredStep,
  type StructuredStepsBlock,
} from '@/types/structuredNote'
import { draftToStep, stepLabel, stepShotChoices, stepTickKey, stepToDraft, updateStep, type SavedFrame, type StepDraft } from '@/utils/tutorialSteps'
import FieldsInlineEditor, { type EditorField } from './FieldsInlineEditor'

export type ApplyEdit = (apply: (doc: StructuredNoteDocument) => StructuredNoteDocument) => Promise<void>

const STEP_EDITOR_FIELDS: readonly EditorField<keyof StepDraft>[] = [
  { key: 'action', label: '操作' },
  { key: 'caution', label: '注意' },
  { key: 'params', label: '参数', placeholder: '每行一个，如 半径：0.5 m' },
  { key: 'expect', label: '应看到' },
  { key: 'fallback', label: '没成功' },
  { key: 'unclear', label: '待核对' },
]

function StepEditor({ step, frames, saving, resolveSrc, onApply, onCancel }: {
  step: StructuredStep
  frames: readonly SavedFrame[]
  saving: boolean
  resolveSrc: (src: string) => string
  onApply: ApplyEdit
  onCancel: () => void
}) {
  const [shot, setShot] = useState(step.screenshot)
  const choices = stepShotChoices(step, frames)
  const save = (draft: StepDraft) => onApply(doc => updateStep(doc, step.id, current => {
    // 操作写空等于不要这一步，与删空一段文字的处理相同
    if (!draft.action.trim()) return null
    const next = draftToStep(current, draft)
    if (shot) next.screenshot = shot
    else delete next.screenshot
    return next
  }))
  return (
    <FieldsInlineEditor label={`编辑步骤 ${stepLabel(step)}`} fields={STEP_EDITOR_FIELDS} initial={stepToDraft(step)} saving={saving}
      extraChanged={shot?.image_url !== step.screenshot?.image_url} onSave={save} onCancel={onCancel}
      onDelete={() => onApply(doc => updateStep(doc, step.id, () => null))} deleteLabel="删除这一步">
      {choices.length > 0 && (
        <div className="fields-editor-row">
          <span>截图</span>
          <div className="step-shot-choices" role="group" aria-label="这一步的截图">
            <button type="button" className="is-none" aria-pressed={!shot} onClick={() => setShot(undefined)}>不配图</button>
            {choices.map(choice => (
              <button key={choice.image_url} type="button" aria-pressed={shot?.image_url === choice.image_url}
                aria-label={`用 ${choice.label || formatSeconds(choice.timestamp)} 的画面`} onClick={() => setShot(choice)}>
                <img src={resolveSrc(choice.image_url)} alt="" loading="lazy" />
                <span>{choice.label || formatSeconds(choice.timestamp)}</span>
              </button>
            ))}
          </div>
        </div>
      )}
    </FieldsInlineEditor>
  )
}

interface Props {
  block: StructuredStepsBlock
  /** 每一步的段落编号，与 block.items 对应 */
  blockIds: readonly string[]
  numbers: ReadonlyMap<string, number>
  sectionId: string
  checkedMap: Readonly<Record<string, boolean>>
  frames: readonly SavedFrame[]
  canEdit: boolean
  editingStepId: string | null
  saving: boolean
  renderSpans: (spans: readonly InlineSpan[] | undefined) => ReactNode
  renderPick: (blockId: string, label: string) => ReactNode
  renderUserAnnos: (blockId: string) => ReactNode
  renderShot: (shot: StructuredShot) => ReactNode
  resolveSrc: (src: string) => string
  onToggle: (sectionId: string, key: string, checked: boolean) => void
  onTimeJump: (seconds: number) => void
  onEdit: (stepId: string) => void
  onApply: ApplyEdit
  onCancel: () => void
}

export default function NoteSteps({
  block, blockIds, numbers, sectionId, checkedMap, frames, canEdit, editingStepId, saving,
  renderSpans, renderPick, renderUserAnnos, renderShot, resolveSrc, onToggle, onTimeJump, onEdit, onApply, onCancel,
}: Props) {
  return (
    <div className="note-steps" role="group" aria-label={block.variant || '步骤'}>
      {block.variant && <p className="note-step-variant">{block.variant}</p>}
      {block.items.map((step, index) => {
        const blockId = blockIds[index]
        const number = numbers.get(step.id) ?? index + 1
        const key = stepTickKey(sectionId, step.id)
        const done = Boolean(checkedMap[key])
        const editing = editingStepId === step.id
        const line = (field: typeof STEP_FIELDS[number][0], label: string) => spansPlainText(step[field]).trim() && (
          <p key={field} className={`note-step-line is-${field}`}><span className="note-step-label">{label}</span><span>{renderSpans(step[field])}</span></p>
        )
        const [caution, ...results] = STEP_FIELDS.map(([field, label]) => line(field, label))
        return (
          <div key={step.id} id={blockId} className={`reading-block${editing ? ' is-editing-lane' : ''}`} data-note-block={blockId} data-note-text={stepPlainText(step, number)}>
            {!canEdit && renderPick(blockId, `选择第 ${number} 步`)}
            {editing ? (
              <StepEditor step={step} frames={frames} saving={saving} resolveSrc={resolveSrc} onApply={onApply} onCancel={onCancel} />
            ) : (
              <div className={`note-step${done ? ' is-done' : ''}${step.screenshot?.image_url ? ' has-shot' : ''}${canEdit ? ' is-editable' : ''}`}
                title={canEdit ? '点击编辑这一步' : undefined}
                onClick={event => {
                  if (!canEdit || (event.target instanceof Element && event.target.closest('button, a, .note-step-shot')) || window.getSelection()?.toString().trim()) return
                  event.stopPropagation()
                  onEdit(step.id)
                }}>
                <button type="button" className="note-step-num" aria-pressed={done} aria-label={`第 ${number} 步${done ? '，已做完' : ''}`} title={done ? '取消勾选' : '做完后勾选'}
                  onClick={event => { event.stopPropagation(); onToggle(sectionId, key, done) }}>
                  {done ? <Check size={15} strokeWidth={2.6} aria-hidden="true" /> : number}
                </button>
                <div className="note-step-body">
                  <p className="note-step-action">
                    {step.optional && <span className="note-step-tag">可选</span>}
                    {renderSpans(step.action)}
                    {step.start != null && (
                      <button type="button" className="note-step-time" aria-label={`播放原片 ${formatSeconds(step.start)}`} title="播放这一段"
                        onClick={event => { event.stopPropagation(); onTimeJump(step.start!) }}>
                        <Play size={9} fill="currentColor" strokeWidth={0} aria-hidden="true" />{formatSeconds(step.start)}
                      </button>
                    )}
                  </p>
                  {caution}
                  {step.params && step.params.length > 0 && (
                    <ul className="note-step-params">
                      {step.params.map((param, paramIndex) => <li key={paramIndex}>{param.name && <span>{param.name}</span>}<span className="note-step-value">{param.value}</span></li>)}
                    </ul>
                  )}
                  {step.code?.code && <pre className="note-code-block"><code>{step.code.code}</code></pre>}
                  {results}
                  {step.unclear && <p className="note-step-line is-check"><span className="note-step-label">待核对</span><span>{step.unclear}</span></p>}
                  {renderUserAnnos(blockId)}
                </div>
                {step.screenshot?.image_url && <div className="note-step-shot">{renderShot(step.screenshot)}</div>}
              </div>
            )}
          </div>
        )
      })}
    </div>
  )
}
