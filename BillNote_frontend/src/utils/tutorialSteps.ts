import {
  formatSeconds,
  spansPlainText,
  type StructuredNoteDocument,
  type StructuredShot,
  type StructuredStep,
  type StructuredTask,
} from '@/types/structuredNote'
import { inlineMarkupToSpans, spansToInlineMarkup } from '@/utils/structuredNoteEdit'

export interface SavedFrame { time: number; path: string }

interface VersionLike {
  ver_id: string
  source?: string
  base_ver_id?: string
  filled_gap?: { parent_version?: string }
  evidence?: { frames?: { time?: number; path?: string }[] }
}

/** 手动编辑和补写都会换版本号；勾选进度跟着最初那一版走，否则改一个字就清零。 */
export function progressVersionId(versions: readonly VersionLike[], versionId: string): string {
  let current = versionId
  for (let hop = 0; hop < versions.length; hop += 1) {
    const version = versions.find(item => item.ver_id === current)
    const parent = version?.source === 'user_edit' ? version.base_ver_id : version?.filled_gap?.parent_version
    if (!parent) break
    current = parent
  }
  return current
}

/** 生成时保存的候选画面。编辑版自己不带，取同一篇笔记里最近一版的。 */
export function savedFrames(versions: readonly VersionLike[]): SavedFrame[] {
  for (const version of versions) {
    const frames = (version.evidence?.frames || [])
      .filter((frame): frame is SavedFrame => typeof frame.time === 'number' && Boolean(frame.path))
    if (frames.length) return frames.map(({ time, path }) => ({ time, path }))
  }
  return []
}

/** 换图时列出这一步前后的画面，当前用的图排第一。 */
export function stepShotChoices(step: StructuredStep, frames: readonly SavedFrame[], limit = 8): StructuredShot[] {
  const from = step.start ?? step.screenshot?.timestamp
  if (from == null) return step.screenshot ? [step.screenshot] : []
  const middle = ((step.end ?? from) + from) / 2
  const near = frames
    .filter(frame => frame.time >= from - 15 && frame.time <= (step.end ?? from) + 30)
    .sort((a, b) => Math.abs(a.time - middle) - Math.abs(b.time - middle)).slice(0, limit)
    .sort((a, b) => a.time - b.time)
    .map(frame => ({ timestamp: Math.round(frame.time), label: formatSeconds(frame.time), caption: '', image_url: frame.path }))
  const current = step.screenshot
  return current ? [current, ...near.filter(shot => shot.timestamp !== current.timestamp)] : near
}

const paramLine = ({ name, value }: { name: string; value: string }) => (name ? `${name}：${value}` : value)

export interface StepDraft { action: string; caution: string; params: string; expect: string; fallback: string; unclear: string }

export function stepToDraft(step: StructuredStep): StepDraft {
  return {
    action: spansToInlineMarkup(step.action),
    caution: spansToInlineMarkup(step.caution),
    params: (step.params || []).map(paramLine).join('\n'),
    expect: spansToInlineMarkup(step.expect),
    fallback: spansToInlineMarkup(step.fallback),
    unclear: step.unclear || '',
  }
}

export function draftToStep(step: StructuredStep, draft: StepDraft): StructuredStep {
  const next: StructuredStep = { ...step, action: inlineMarkupToSpans(draft.action.trim(), step.action) }
  for (const field of ['caution', 'expect', 'fallback'] as const) {
    const text = draft[field].trim()
    if (text) next[field] = inlineMarkupToSpans(text, step[field])
    else delete next[field]
  }
  const known = new Map((step.params || []).map(param => [paramLine(param), param]))
  const params = draft.params.split(/\r?\n/).map(line => line.trim()).filter(Boolean).map(line => {
    // “16:9”这类值本身带冒号，只有全角冒号或冒号加空格才当作名称和值的分隔
    const [, name = '', value = line] = line.match(/^(.+?)(?:：|:\s+)(.+)$/) || []
    return known.get(line) || { name: name.trim(), value: value.trim() }
  })
  if (params.length) next.params = params
  else delete next.params
  if (draft.unclear.trim()) next.unclear = draft.unclear.trim()
  else delete next.unclear
  return next
}

/** update 返回 null 时删掉这一步；一组步骤删空后整块去掉。 */
export function updateStep(
  doc: StructuredNoteDocument,
  stepId: string,
  update: (step: StructuredStep) => StructuredStep | null,
): StructuredNoteDocument {
  let changed = false
  const sections = doc.sections.map(section => {
    if (!section.blocks?.some(block => block.type === 'steps' && block.items.some(step => step.id === stepId))) return section
    changed = true
    return {
      ...section,
      blocks: section.blocks
        .map(block => block.type !== 'steps' ? block : {
          ...block,
          items: block.items.map(step => step.id === stepId ? update(step) : step).filter((step): step is StructuredStep => step !== null),
        })
        .filter(block => block.type !== 'steps' || block.items.length > 0),
    }
  })
  return changed ? { ...doc, sections } : doc
}

export function updateOutcome(doc: StructuredNoteDocument, sectionIndex: number, text: string): StructuredNoteDocument {
  const outcome = text.trim()
  return {
    ...doc,
    sections: doc.sections.map((section, index) => {
      if (index !== sectionIndex) return section
      const next = { ...section, outcome }
      if (!outcome) delete (next as { outcome?: string }).outcome
      return next
    }),
  }
}

export function updateTask(doc: StructuredNoteDocument, goal: string, needs: string): StructuredNoteDocument {
  const task: StructuredTask = { ...doc.task, goal: goal.trim(), needs: needs.split(/\r?\n/).map(line => line.trim()).filter(Boolean) }
  if (!task.goal) delete task.goal
  if (!task.needs?.length) delete task.needs
  const next = { ...doc, task }
  if (!Object.keys(task).length) delete (next as { task?: StructuredTask }).task
  return next
}

export function removeGap(doc: StructuredNoteDocument, gapId: string): StructuredNoteDocument {
  return { ...doc, gaps: (doc.gaps || []).filter(gap => gap.id !== gapId) }
}

export const stepTickKey = (sectionId: string, stepId: string) => `${sectionId}:step:${stepId}`
export const stepLabel = (step: StructuredStep) => spansPlainText(step.action).slice(0, 40)
