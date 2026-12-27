import { Fragment, memo, useContext, useMemo, type MouseEvent } from 'react'
import { RefreshCw } from 'lucide-react'
import NoteImage from '@/components/NoteImage'
import { NoteImageDimensionsContext } from '@/components/NoteImageChatContext'
import { noteImageMaxWidthCss, resolveNoteImageDimensions } from '@/utils/noteImageDimensions'
import type { UserAnnotationRecord } from '@/services/note'
import {
  sectionPlainSummary,
  spansPlainText,
  splitNumericUnits,
  type ColumnWrapMode,
  type InlineSpan,
  type StructuredAnnotation,
  type StructuredBlock,
  type StructuredSection,
  type StructuredShot,
} from '@/types/structuredNote'
import { AnnotationGlyph, UserNoteGlyph } from './AnnotationIcons'
import { localFlashcardPath } from '@/utils/imageOcclusion'
import { updateOutcome, type SavedFrame } from '@/utils/tutorialSteps'
import { KIND_LABELS } from './AnnotationPopover'
import BlockInlineEditor, { type InlineEditTarget } from './BlockInlineEditor'
import FieldsInlineEditor from './FieldsInlineEditor'
import { resolveImageSrc } from './noteImageSrc'
import NoteSteps, { type ApplyEdit } from './NoteSteps'
import MorphingQuizCapsule, { type QuizAnswerPayload, type QuizAskPayload } from './MorphingQuizCapsule'

const EMPTY_USER_ANNOS: readonly UserAnnotationRecord[] = []

function renderUnitAwareText(text: string, allowUnitNoWrap: boolean) {
  if (!allowUnitNoWrap) return text
  const tokens = splitNumericUnits(text)
  if (tokens.length <= 1 && (!tokens[0] || !tokens[0].nowrap)) return text
  return tokens.map((token, idx) =>
    token.nowrap ? (
      <span key={idx} className="unit-nowrap">
        {token.text}
      </span>
    ) : (
      <Fragment key={idx}>{token.text}</Fragment>
    ),
  )
}

function ReadingBlockPickIcon() {
  return (
    <svg
      viewBox="0 0 16 16"
      width={12}
      height={12}
      fill="none"
      stroke="currentColor"
      strokeWidth={1.75}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className="reading-block-pick-icon"
    >
      <path className="pick-plus" d="M8 3.5v9M3.5 8h9" />
      <path className="pick-check" d="M3.5 8.4 6.5 11.4 12.5 5" />
    </svg>
  )
}

export interface NoteSectionProps {
  onCreateImageOcclusion?: (payload: {
    sectionId: string; sectionTitle: string; imageUrl: string; resolvedImageUrl: string; caption?: string
  }) => void
  section: StructuredSection
  sectionIndex: number
  sectionId: string
  startBlockIndex: number
  instanceId: string
  baseURL: string
  resourceBase?: string
  activeAnnoKey: string | null
  quizExpanded: boolean
  initialQuizPickedKey: string | null
  sectionCheckedMap: Readonly<Record<string, boolean>>
  blockUserAnnos: ReadonlyMap<string, readonly UserAnnotationRecord[]>
  sectionUserAnnos: readonly UserAnnotationRecord[]
  onAnnoMouseDown: () => void
  onAnnoMouseUp: () => void
  onAnnoHoverShow: (dotEl: HTMLElement, hint: string, key: string) => void
  onAnnoHoverHide: () => void
  onAnnoSelect: (key: string, dotEl?: HTMLElement | null) => void
  onTriggerTimeJump: (seconds: number) => void
  onToggleChecklistItem: (sectionId: string, itemKey: string, currentChecked: boolean) => void
  onQuizExpandedChange: (sectionId: string, next: boolean) => void
  onAskAssistant: (payload: QuizAskPayload) => void
  onAnswerQuiz?: (payload: QuizAnswerPayload) => void
  onRefineSection?: (sectionId: string) => void
  canEdit?: boolean
  activeEditTarget?: InlineEditTarget | null
  savingEdit?: boolean
  onStartEdit?: (target: InlineEditTarget) => void
  onSaveEdit?: (result:
    | { kind: 'title'; title: string }
    | { kind: 'takeaway'; spans: InlineSpan[] }
    | { kind: 'block'; block: StructuredBlock }
    | { kind: 'insert_paragraph'; spans: InlineSpan[] },
  ) => Promise<void> | void
  onCancelEdit?: () => void
  onDeleteTakeaway?: (sectionIndex: number, takeawayIndex: number) => void
  onDeleteBlock?: (sectionIndex: number, blockIndex: number) => void
  stepNumbers: ReadonlyMap<string, number>
  frames: readonly SavedFrame[]
  onApplyEdit: ApplyEdit
}

function isInteractiveTarget(target: EventTarget | null): boolean {
  if (!(target instanceof Element)) return false
  return Boolean(target.closest('button, a, input, textarea, select, [role="button"], .anno-dot, .ts-pill-btn, .morph-quiz'))
}

function hasActiveTextSelection(): boolean {
  if (typeof window === 'undefined') return false
  return Boolean(window.getSelection()?.toString().trim())
}

function NoteSection({
  onCreateImageOcclusion,
  section,
  sectionIndex,
  sectionId,
  startBlockIndex,
  instanceId,
  baseURL,
  resourceBase,
  activeAnnoKey,
  quizExpanded,
  initialQuizPickedKey,
  sectionCheckedMap,
  blockUserAnnos,
  sectionUserAnnos,
  onAnnoMouseDown,
  onAnnoMouseUp,
  onAnnoHoverShow,
  onAnnoHoverHide,
  onAnnoSelect,
  onTriggerTimeJump,
  onToggleChecklistItem,
  onQuizExpandedChange,
  onAskAssistant,
  onAnswerQuiz,
  onRefineSection,
  canEdit = false,
  activeEditTarget: editTarget = null,
  savingEdit = false,
  onStartEdit,
  onSaveEdit,
  onCancelEdit,
  onDeleteTakeaway,
  onDeleteBlock,
  stepNumbers,
  frames,
  onApplyEdit,
}: NoteSectionProps) {
  const fieldsTarget = editTarget?.kind === 'step' || editTarget?.kind === 'outcome' ? editTarget : null
  const activeEditTarget = editTarget?.kind === 'step' || editTarget?.kind === 'outcome' ? null : editTarget
  const imageDimensions = useContext(NoteImageDimensionsContext)
  const annoById = useMemo(
    () => new Map((section.annotations || []).map(a => [a.id, a])),
    [section.annotations],
  )
  const summary = useMemo(() => sectionPlainSummary(section), [section])
  const times = useMemo(
    () => (section.time_ranges || []).map(r => r.start).filter(Number.isFinite),
    [section.time_ranges],
  )
  const annoTimes = useMemo(
    () =>
      (section.annotations || [])
        .map(a => a.timestamp)
        .filter((t): t is number => typeof t === 'number' && Number.isFinite(t)),
    [section.annotations],
  )

  const renderAnnoButton = (anno: StructuredAnnotation, keyPrefix: string) => {
    const annoKey = `${sectionId}:${anno.id}`
    const isOpen = activeAnnoKey === annoKey
    return (
      <button
        key={keyPrefix}
        type="button"
        className={`anno-dot${isOpen ? ' is-open' : ''}`}
        data-anno-id={annoKey}
        data-annotation-id={anno.id}
        aria-label={`查看${KIND_LABELS[anno.kind]}`}
        aria-expanded={isOpen}
        onMouseDown={onAnnoMouseDown}
        onMouseUp={onAnnoMouseUp}
        onMouseEnter={e => onAnnoHoverShow(e.currentTarget, anno.short_hint, annoKey)}
        onMouseLeave={onAnnoHoverHide}
        onFocus={e => onAnnoHoverShow(e.currentTarget, anno.short_hint, annoKey)}
        onBlur={onAnnoHoverHide}
        onClick={e => {
          e.stopPropagation()
          onAnnoSelect(annoKey, e.currentTarget)
        }}
      >
        <AnnotationGlyph kind={anno.kind} />
      </button>
    )
  }

  const renderUserAnnoButton = (anno: UserAnnotationRecord, keyPrefix: string) => {
    const annoKey = `user:${anno.id}`
    const isOpen = activeAnnoKey === annoKey
    const labelPrefix = anno.source === 'assistant' ? '助手沉淀批注' : '个人批注'
    return (
      <button
        key={keyPrefix}
        type="button"
        className={`anno-dot is-user${anno.source === 'assistant' ? ' is-assistant' : ''}${isOpen ? ' is-open' : ''}`}
        data-anno-id={annoKey}
        data-annotation-id={anno.id}
        aria-label={`查看${labelPrefix}：${anno.title}`}
        aria-expanded={isOpen}
        onMouseDown={onAnnoMouseDown}
        onMouseUp={onAnnoMouseUp}
        onMouseEnter={e => onAnnoHoverShow(e.currentTarget, `${labelPrefix} · ${anno.title}`, annoKey)}
        onMouseLeave={onAnnoHoverHide}
        onFocus={e => onAnnoHoverShow(e.currentTarget, `${labelPrefix} · ${anno.title}`, annoKey)}
        onBlur={onAnnoHoverHide}
        onClick={e => {
          e.stopPropagation()
          onAnnoSelect(annoKey, e.currentTarget)
        }}
      >
        <UserNoteGlyph source={anno.source} />
      </button>
    )
  }

  const renderSpans = (
    spans: readonly InlineSpan[] | undefined,
    allowUnitNoWrap = false,
    omitAnnotations = false,
  ) => {
    if (!Array.isArray(spans)) return null
    return spans.map((span, idx) => {
      const emp = span.emphasis || 'plain'
      let body: React.ReactNode = renderUnitAwareText(span.text || '', allowUnitNoWrap && emp !== 'code')
      if (emp === 'hl') {
        body = <span className="emp-hl">{body}</span>
      } else if (emp === 'ul') {
        body = <span className="emp-ul">{body}</span>
      } else if (emp === 'wave') {
        body = <span className="emp-wave">{body}</span>
      } else if (emp === 'code') {
        body = <code className="code-pill">{span.text}</code>
      }

      const anno = !omitAnnotations && span.annotation_id ? annoById.get(span.annotation_id) : undefined

      return (
        <Fragment key={idx}>
          {body}
          {anno && renderAnnoButton(anno, `${sectionId}-a-${idx}`)}
        </Fragment>
      )
    })
  }

  const renderShot = (shot: StructuredShot) => {
    const resolvedSrc = resolveImageSrc(shot.image_url, baseURL, resourceBase)
    const imageUrl = localFlashcardPath(resolvedSrc, baseURL || window.location.origin)
    const caption = shot.caption || `视频截图 ${shot.label || ''}`.trim()
    const dims = resolveNoteImageDimensions(resolvedSrc, imageDimensions)
    return (
      <div
        className="note-screenshot-frame"
        data-sized={dims ? 'true' : 'false'}
        style={dims ? { width: noteImageMaxWidthCss(dims) } : undefined}
      >
        <NoteImage src={resolvedSrc} alt={caption} intrinsicDimensions={dims} fillContainer={Boolean(dims)} />
        {imageUrl && onCreateImageOcclusion && (
          <button type="button" className="screenshot-occlusion-btn"
            onClick={e => {
              e.stopPropagation()
              onCreateImageOcclusion({ sectionId, sectionTitle: section.title, imageUrl, resolvedImageUrl: resolvedSrc, caption })
            }}>
            制作遮挡卡
          </button>
        )}
      </div>
    )
  }

  let blockCounter = startBlockIndex
  const headingId = `note-chapter-${sectionIndex + 1}`
  const HeadingTag = section.level === 3 ? 'h3' : 'h2'
  const headingBlockId = `note-block-s-${blockCounter++}`

  const renderBlock = (block: StructuredBlock, blockIndex: number) => {
    if (block.type === 'steps' && block.items.length) {
      const stepBlockIds = block.items.map(() => `note-block-s-${blockCounter++}`)
      return (
        <NoteSteps
          key={stepBlockIds[0]}
          block={block}
          blockIds={stepBlockIds}
          numbers={stepNumbers}
          sectionId={sectionId}
          checkedMap={sectionCheckedMap}
          frames={frames}
          canEdit={canEdit}
          editingStepId={fieldsTarget?.kind === 'step' ? fieldsTarget.stepId : null}
          saving={savingEdit}
          renderSpans={spans => renderSpans(spans, true)}
          renderPick={(id, label) => (
            <button type="button" className="reading-block-pick" data-block-pick={id} aria-label={label} title="选择步骤，可加入 AI 问答">
              <ReadingBlockPickIcon />
            </button>
          )}
          renderUserAnnos={id => {
            const annos = blockUserAnnos.get(id) || EMPTY_USER_ANNOS
            return annos.length > 0 && (
              <div className="section-user-annos">
                <span className="section-user-annos-label">批注</span>
                {annos.map(item => renderUserAnnoButton(item, `ua-${item.id}`))}
              </div>
            )
          }}
          renderShot={renderShot}
          resolveSrc={src => resolveImageSrc(src, baseURL, resourceBase)}
          onToggle={onToggleChecklistItem}
          onTimeJump={onTriggerTimeJump}
          onEdit={stepId => onStartEdit?.({ kind: 'step', sectionIndex, stepId })}
          onApply={onApplyEdit}
          onCancel={() => onCancelEdit?.()}
        />
      )
    }
    const blockId = `note-block-s-${blockCounter++}`
    let noteText = ''
    let node: React.ReactNode = null
    const isEditableBlock =
      block.type === 'paragraph'
      || block.type === 'table'
      || block.type === 'list'
      || block.type === 'flow_chain'
      || block.type === 'code_block'
    const isEditingThisBlock =
      activeEditTarget?.kind === 'block'
      && activeEditTarget.sectionIndex === sectionIndex
      && activeEditTarget.blockIndex === blockIndex
    const isInsertingAfterThisBlock =
      activeEditTarget?.kind === 'insert_paragraph'
      && activeEditTarget.sectionIndex === sectionIndex
      && activeEditTarget.afterBlockIndex === blockIndex

    if (block.type === 'paragraph') {
      noteText = spansPlainText(block.spans)
      node = <p className="note-p">{renderSpans(block.spans, true)}</p>
    } else if (block.type === 'table') {
      const cols = block.columns.slice(0, 4)
      const modes: ColumnWrapMode[] = block.column_modes?.slice(0, cols.length) || cols.map((_, idx) => (idx === 0 ? 'nowrap' : 'wrap'))
      noteText = [cols.join(' | '), ...block.rows.map(row => row.slice(0, cols.length).map(cell => spansPlainText(cell)).join(' | '))].join('\n')
      node = (
        <div className="note-table-wrap">
          <table className="clean-table">
            <thead>
              <tr>
                {cols.map((col, cIdx) => (
                  <th key={cIdx}>{col}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {block.rows.map((row, rIdx) => (
                <tr key={rIdx}>
                  {cols.map((_, cIdx) => {
                    const cellSpans = row[cIdx] || []
                    const cellMode = modes[cIdx] || 'wrap'
                    return (
                      <td key={cIdx} className={cellMode === 'nowrap' ? 'nowrap-cell' : 'wrap-cell'}>
                        {renderSpans(cellSpans, true)}
                      </td>
                    )
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )
    } else if (block.type === 'flow_chain') {
      noteText = block.steps.map(step => spansPlainText(step)).join(' → ')
      node = (
        <div className="flow-chain">
          {block.steps.map((step, sIdx) => (
            <Fragment key={sIdx}>
              {sIdx > 0 && <span className="chain-arrow" aria-hidden="true">→</span>}
              <span>{renderSpans(step, true)}</span>
            </Fragment>
          ))}
        </div>
      )
    } else if (block.type === 'list') {
      const Tag = block.ordered ? 'ol' : 'ul'
      noteText = block.items.map((item, idx) => `${block.ordered ? `${idx + 1}.` : '-'} ${spansPlainText(item)}`).join('\n')
      node = (
        <Tag className="note-list" style={{ listStyleType: block.ordered ? 'decimal' : 'disc' }}>
          {block.items.map((item, idx) => (
            <li key={idx}>{renderSpans(item, true)}</li>
          ))}
        </Tag>
      )
    } else if (block.type === 'checklist') {
      const items = block.items || []
      if (!items.length) return null
      const title = (block.title || '').trim() || '环境准备自查'
      const resolvedStates = items.map((item, idx) => {
        const key = `${sectionId}:${blockId}:${item.id || idx}`
        const isChecked = Object.prototype.hasOwnProperty.call(sectionCheckedMap, key)
          ? sectionCheckedMap[key]
          : Boolean(item.checked)
        return { item, key, isChecked }
      })
      const doneCount = resolvedStates.filter(entry => entry.isChecked).length
      const allDone = doneCount === items.length
      noteText = [
        title,
        ...resolvedStates.map(({ item, isChecked }) => `- [${isChecked ? 'x' : ' '}] ${spansPlainText(item.spans)}`),
      ].join('\n')
      node = (
        <div className={`note-checklist${allDone ? ' is-all-done' : ''}`} role="group" aria-label={title}>
          <div className="note-checklist-head">
            <span className="note-checklist-title">{title}</span>
            <span className={`note-checklist-count${allDone ? ' is-done' : ''}`} aria-live="polite">
              {doneCount}/{items.length}
            </span>
          </div>
          <ul className="note-checklist-list">
            {resolvedStates.map(({ item, key, isChecked }, idx) => {
              const inputId = `${instanceId}-${blockId}-${idx}`
              const trailingAnnos = (item.spans || [])
                .map(span => (span.annotation_id ? annoById.get(span.annotation_id) : undefined))
                .filter((anno): anno is StructuredAnnotation => Boolean(anno))
              return (
                <li key={key} className={`note-checklist-row${isChecked ? ' is-checked' : ''}`}>
                  <input
                    id={inputId}
                    type="checkbox"
                    className="note-checklist-input"
                    checked={isChecked}
                    onClick={e => e.stopPropagation()}
                    onChange={() => onToggleChecklistItem(sectionId, key, isChecked)}
                  />
                  <div className="note-checklist-content">
                    <label
                      htmlFor={inputId}
                      className="note-checklist-label"
                      onClick={e => e.stopPropagation()}
                    >
                      {renderSpans(item.spans, true, true)}
                    </label>
                    {trailingAnnos.map((anno, aIdx) => renderAnnoButton(anno, `${key}-a-${aIdx}`))}
                  </div>
                </li>
              )
            })}
          </ul>
        </div>
      )
    } else if (block.type === 'code_block') {
      noteText = `\`\`\`${block.language || ''}\n${block.code}\n\`\`\``
      node = (
        <pre className="note-code-block">
          <code>{block.code}</code>
        </pre>
      )
    } else if (block.type === 'screenshot') {
      if (!block.image_url) return null
      const caption = block.caption || `视频截图 ${block.label || ''}`.trim()
      noteText = `![${caption}](${block.image_url})`
      node = (
        <figure className="note-screenshot-figure">
          {renderShot(block)}
          {caption && <figcaption className="note-screenshot-caption">{caption}</figcaption>}
        </figure>
      )
    }

    if (!node) return null

    const blkUserAnnos = blockUserAnnos.get(blockId) || EMPTY_USER_ANNOS
    if (blkUserAnnos.length > 0 && block.type === 'paragraph') {
      node = (
        <p className="note-p">
          {renderSpans(block.spans, true)}
          <span className="user-anno-tray">
            {blkUserAnnos.map(item => renderUserAnnoButton(item, `ua-${item.id}`))}
          </span>
        </p>
      )
    }

    const handleBlockLaneClick = (event: MouseEvent<HTMLDivElement>) => {
      if (!canEdit || !isEditableBlock || isEditingThisBlock || !onStartEdit) return
      if (isInteractiveTarget(event.target) || hasActiveTextSelection()) return
      event.stopPropagation()
      onStartEdit({ kind: 'block', sectionIndex, blockIndex, block })
    }

    const isWideBlock = block.type === 'table' || block.type === 'code_block'
    const renderedBody = isEditingThisBlock && activeEditTarget && onSaveEdit && onCancelEdit ? (
      <BlockInlineEditor
        target={activeEditTarget}
        saving={savingEdit}
        onSave={onSaveEdit}
        onCancel={onCancelEdit}
        onDelete={onDeleteBlock ? () => onDeleteBlock(sectionIndex, blockIndex) : undefined}
      />
    ) : canEdit && isEditableBlock ? (
      <div
        className={`note-edit-lane${isWideBlock ? ' is-wide-lane' : ''}`}
        onClick={handleBlockLaneClick}
        title="点击编辑此栏"
      >
        {node}
      </div>
    ) : (
      node
    )

    return (
      <Fragment key={blockId}>
        <div
          id={blockId}
          className={`reading-block${isEditingThisBlock ? ' is-editing-lane' : ''}`}
          data-note-block={blockId}
          data-note-text={noteText}
        >
          {!canEdit && (
            <button
              type="button"
              className="reading-block-pick"
              data-block-pick={blockId}
              aria-label="选择段落"
              title="选择段落，可加入 AI 问答"
            >
              <ReadingBlockPickIcon />
            </button>
          )}
          {renderedBody}
          {blkUserAnnos.length > 0 && block.type !== 'paragraph' && (
            <div className="section-user-annos">
              <span className="section-user-annos-label">批注</span>
              {blkUserAnnos.map(item => renderUserAnnoButton(item, `ua-${item.id}`))}
            </div>
          )}
        </div>
        {isInsertingAfterThisBlock && activeEditTarget && onSaveEdit && onCancelEdit && (
          <BlockInlineEditor
            target={activeEditTarget}
            saving={savingEdit}
            onSave={onSaveEdit}
            onCancel={onCancelEdit}
          />
        )}
      </Fragment>
    )
  }

  const headingUserAnnos = blockUserAnnos.get(headingBlockId) || EMPTY_USER_ANNOS
  const isEditingTitle =
    activeEditTarget?.kind === 'title' && activeEditTarget.sectionIndex === sectionIndex
  const isInsertingAtSectionStart =
    activeEditTarget?.kind === 'insert_paragraph'
    && activeEditTarget.sectionIndex === sectionIndex
    && activeEditTarget.afterBlockIndex === -1

  return (
    <section className="note-section" data-section-id={sectionId}>
      <div
        id={headingBlockId}
        className={`reading-block${isEditingTitle ? ' is-editing-lane' : ''}`}
        data-note-block={headingBlockId}
        data-note-text={`${section.level === 3 ? '###' : '##'} ${section.title}`}
      >
        {!canEdit && (
          <button
            type="button"
            className="reading-block-pick"
            data-block-pick={headingBlockId}
            aria-label={`选择章节 ${section.title}`}
            title="选择章节，可加入 AI 问答"
          >
            <ReadingBlockPickIcon />
          </button>
        )}
        {isEditingTitle && activeEditTarget && onSaveEdit && onCancelEdit ? (
          <BlockInlineEditor
            target={activeEditTarget}
            saving={savingEdit}
            onSave={onSaveEdit}
            onCancel={onCancelEdit}
          />
        ) : (
        <div className="note-sec-head">
          {canEdit ? (
            <div
              className="note-edit-lane is-title-lane"
              onClick={event => {
                if (!onStartEdit || isInteractiveTarget(event.target) || hasActiveTextSelection()) return
                event.stopPropagation()
                onStartEdit({ kind: 'title', sectionIndex, initial: section.title })
              }}
              title="点击编辑标题"
            >
              <HeadingTag
                id={headingId}
                className="note-title"
                data-level={section.level || 2}
                data-note-heading="true"
                data-note-label={section.title}
                data-note-time={times[0] !== undefined ? String(times[0]) : undefined}
                data-note-times={times.length ? times.join(',') : undefined}
                data-note-ranges={section.time_ranges?.length ? JSON.stringify(section.time_ranges) : undefined}
                data-note-anno-times={annoTimes.length ? annoTimes.join(',') : undefined}
              >
                {section.title}
              </HeadingTag>
            </div>
          ) : (
            <HeadingTag
              id={headingId}
              className="note-title"
              data-level={section.level || 2}
              data-note-heading="true"
              data-note-label={section.title}
              data-note-time={times[0] !== undefined ? String(times[0]) : undefined}
              data-note-times={times.length ? times.join(',') : undefined}
              data-note-ranges={section.time_ranges?.length ? JSON.stringify(section.time_ranges) : undefined}
              data-note-anno-times={annoTimes.length ? annoTimes.join(',') : undefined}
            >
              {section.title}
            </HeadingTag>
          )}

          {(section.time_ranges?.length > 0 || onRefineSection) && (
            <div className="sec-head-actions">
              {section.time_ranges?.length > 0 && (
                <div className="ts-pill-group" aria-label="原片时间点">
                  {section.time_ranges.map((tr, tIdx) => (
                    <Fragment key={`${tr.start}-${tIdx}`}>
                      {tIdx > 0 && <span className="ts-pill-sep">·</span>}
                      <button
                        type="button"
                        className="ts-pill-btn"
                        title={`定位到原片 ${tr.label}`}
                        onClick={e => {
                          e.stopPropagation()
                          onTriggerTimeJump(tr.start)
                        }}
                      >
                        {tr.label}
                      </button>
                    </Fragment>
                  ))}
                </div>
              )}
              {onRefineSection && (
                <button
                  type="button"
                  className="sec-refine-btn"
                  aria-label={`重新蒸馏章节 ${section.title}`}
                  title="重新蒸馏本节"
                  onClick={e => {
                    e.stopPropagation()
                    onRefineSection(sectionId)
                  }}
                >
                  <RefreshCw size={13} strokeWidth={1.8} aria-hidden="true" />
                </button>
              )}
            </div>
          )}
        </div>
        )}
      </div>

      {fieldsTarget?.kind === 'outcome' ? (
        <FieldsInlineEditor label="编辑做完后的样子" fields={[{ key: 'outcome', label: '做完后' }]} initial={{ outcome: section.outcome || '' }} saving={savingEdit}
          onSave={values => onApplyEdit(doc => updateOutcome(doc, sectionIndex, values.outcome))} onCancel={() => onCancelEdit?.()} />
      ) : section.outcome && (
        <p className={`note-outcome${canEdit ? ' is-editable' : ''}`} title={canEdit ? '点击编辑' : undefined}
          onClick={canEdit ? event => { event.stopPropagation(); onStartEdit?.({ kind: 'outcome', sectionIndex }) } : undefined}>
          做完后：{section.outcome}
        </p>
      )}

      {(section.core_takeaways || []).map((tk, tkIdx) => {
        const tkBlockId = `note-block-s-${blockCounter++}`
        const tkText = spansPlainText(tk.spans)
        const tkUserAnnos = blockUserAnnos.get(tkBlockId) || EMPTY_USER_ANNOS
        const isEditingTakeaway =
          activeEditTarget?.kind === 'takeaway'
          && activeEditTarget.sectionIndex === sectionIndex
          && activeEditTarget.takeawayIndex === tkIdx
        const takeawayParagraph = (
          <p className="note-p is-takeaway">
            {renderSpans(tk.spans, true)}
            {tkUserAnnos.length > 0 && (
              <span className="user-anno-tray">
                {tkUserAnnos.map(item => renderUserAnnoButton(item, `ua-${item.id}`))}
              </span>
            )}
          </p>
        )
        return (
          <div
            key={`${sectionId}-tk-${tkIdx}`}
            id={tkBlockId}
            className={`reading-block${isEditingTakeaway ? ' is-editing-lane' : ''}`}
            data-note-block={tkBlockId}
            data-note-text={tkText}
          >
            {!canEdit && (
              <button
                type="button"
                className="reading-block-pick"
                data-block-pick={tkBlockId}
                aria-label="选择核心结论"
                title="选择段落，可加入 AI 问答"
              >
                <ReadingBlockPickIcon />
              </button>
            )}
            {isEditingTakeaway && activeEditTarget && onSaveEdit && onCancelEdit ? (
              <BlockInlineEditor
                target={activeEditTarget}
                saving={savingEdit}
                onSave={onSaveEdit}
                onCancel={onCancelEdit}
                onDelete={onDeleteTakeaway ? () => onDeleteTakeaway(sectionIndex, tkIdx) : undefined}
              />
            ) : canEdit ? (
              <div
                className="note-edit-lane"
                onClick={event => {
                  if (!onStartEdit || isInteractiveTarget(event.target) || hasActiveTextSelection()) return
                  event.stopPropagation()
                  onStartEdit({ kind: 'takeaway', sectionIndex, takeawayIndex: tkIdx, spans: tk.spans })
                }}
                title="点击编辑核心结论"
              >
                {takeawayParagraph}
              </div>
            ) : (
              takeawayParagraph
            )}
          </div>
        )
      })}

      {isInsertingAtSectionStart && activeEditTarget && onSaveEdit && onCancelEdit && (
        <BlockInlineEditor
          target={activeEditTarget}
          saving={savingEdit}
          onSave={onSaveEdit}
          onCancel={onCancelEdit}
        />
      )}

      {(section.blocks || []).map((block, bIdx) => renderBlock(block, bIdx))}

      {(headingUserAnnos.length > 0 || sectionUserAnnos.length > 0) && (
        <div className="section-user-annos" aria-label="本节个人批注">
          <span className="section-user-annos-label">本节批注</span>
          {[...headingUserAnnos, ...sectionUserAnnos].map(item => renderUserAnnoButton(item, `ua-sec-${item.id}`))}
        </div>
      )}

      {section.quiz && (
        <div className="note-quiz-anchor" data-quiz-id={sectionId}>
          <MorphingQuizCapsule
            quiz={section.quiz}
            sectionId={sectionId}
            sectionTitle={section.title}
            sectionSummary={summary}
            expanded={quizExpanded}
            initialPickedKey={initialQuizPickedKey}
            onExpandedChange={onQuizExpandedChange}
            onAskAssistant={onAskAssistant}
            onAnswer={onAnswerQuiz}
          />
        </div>
      )}
    </section>
  )
}

export default memo(NoteSection)
