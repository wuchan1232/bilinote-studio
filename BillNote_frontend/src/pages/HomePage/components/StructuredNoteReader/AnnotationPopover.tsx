import { memo, useCallback, useEffect, useLayoutEffect, useRef, useState, type RefObject } from 'react'
import { Pencil, Trash2 } from 'lucide-react'
import type { UserAnnotationRecord } from '@/services/note'
import type { AnnotationKind, StructuredAnnotation } from '@/types/structuredNote'
import { HairlineCloseIcon } from './AnnotationIcons'

export const KIND_LABELS: Record<AnnotationKind, string> = {
  why: '底层原理',
  case: '原片实测案例',
  pit: '高频避坑细节',
}

export interface AnnotationEntry {
  sectionId: string
  sectionTitle: string
  item: StructuredAnnotation
}

export type PopoverEntry =
  | { mode: 'ai'; data: AnnotationEntry }
  | { mode: 'user'; data: UserAnnotationRecord }

interface AnnotationPopoverProps {
  stageRef: RefObject<HTMLDivElement | null>
  activeAnnoKey: string | null
  activeEntry: PopoverEntry | null
  activeDotRef: RefObject<HTMLElement | null>
  docIdentity: unknown
  onClose: () => void
  onTriggerTimeJump: (seconds: number) => void
  onEditUserAnnotation?: (annotationId: string, payload: { title: string; detail: string }) => Promise<void> | void
  onDeleteUserAnnotation?: (annotationId: string) => Promise<void> | void
}

const AnnotationPopover = memo(function AnnotationPopover({
  stageRef,
  activeAnnoKey,
  activeEntry,
  activeDotRef,
  docIdentity,
  onClose,
  onTriggerTimeJump,
  onEditUserAnnotation,
  onDeleteUserAnnotation,
}: AnnotationPopoverProps) {
  const [popoverPos, setPopoverPos] = useState<{ left: number; top: number }>({ left: 18, top: 64 })
  const [editingUserAnnoId, setEditingUserAnnoId] = useState<string | null>(null)
  const [editTitle, setEditTitle] = useState('')
  const [editDetail, setEditDetail] = useState('')
  const [savingUserAnno, setSavingUserAnno] = useState(false)
  const lastActiveEntryRef = useRef<PopoverEntry | null>(null)

  if (activeEntry) {
    lastActiveEntryRef.current = activeEntry
  }
  const displayPopoverEntry = activeEntry ?? lastActiveEntryRef.current

  useEffect(() => {
    lastActiveEntryRef.current = null
    setEditingUserAnnoId(null)
  }, [docIdentity])

  useEffect(() => {
    setEditingUserAnnoId(null)
  }, [activeAnnoKey])

  const positionPopoverNear = useCallback(
    (dotEl: HTMLElement) => {
      const stage = stageRef.current
      if (!stage) return
      const stageRect = stage.getBoundingClientRect()
      const dRect = dotEl.getBoundingClientRect()
      const fontPx = parseFloat(getComputedStyle(stage).fontSize) || 15
      const popWidth = Math.min(Math.round(fontPx * 24.5), Math.max(220, stageRect.width - 28))
      const rawLeft = dRect.left - stageRect.left + dRect.width / 2 - popWidth * 0.42
      const clampedLeft = Math.max(14, Math.min(rawLeft, stageRect.width - popWidth - 14))
      const topPos = dRect.bottom - stageRect.top + 10
      setPopoverPos(prev =>
        Math.abs(prev.left - clampedLeft) > 0.5 || Math.abs(prev.top - topPos) > 0.5
          ? { left: clampedLeft, top: topPos }
          : prev,
      )
    },
    [stageRef],
  )

  const syncPopoverPosition = useCallback(() => {
    if (!activeAnnoKey) return
    const stage = stageRef.current
    if (!stage) return
    const dotFromRef = activeDotRef.current
    if (dotFromRef && stage.contains(dotFromRef) && dotFromRef.dataset.annoId === activeAnnoKey) {
      positionPopoverNear(dotFromRef)
      return
    }
    const dotEl = Array.from(stage.querySelectorAll<HTMLElement>('[data-anno-id]')).find(
      el => el.dataset.annoId === activeAnnoKey,
    )
    if (dotEl) positionPopoverNear(dotEl)
  }, [activeAnnoKey, activeDotRef, positionPopoverNear, stageRef])

  useLayoutEffect(() => {
    if (!activeAnnoKey) return
    syncPopoverPosition()
  }, [activeAnnoKey, syncPopoverPosition])

  useEffect(() => {
    if (!activeAnnoKey) return
    const stage = stageRef.current
    if (!stage) return
    const resizeObserver =
      typeof ResizeObserver !== 'undefined' ? new ResizeObserver(syncPopoverPosition) : null
    resizeObserver?.observe(stage)
    const mutationObserver =
      typeof MutationObserver !== 'undefined' ? new MutationObserver(syncPopoverPosition) : null
    if (mutationObserver) {
      mutationObserver.observe(document.documentElement, {
        attributes: true,
        attributeFilter: ['style', 'class'],
      })
      const readerBody = stage.closest('.reader-body')
      if (readerBody) {
        mutationObserver.observe(readerBody, { attributes: true, attributeFilter: ['style'] })
      }
    }
    return () => {
      resizeObserver?.disconnect()
      mutationObserver?.disconnect()
    }
  }, [activeAnnoKey, stageRef, syncPopoverPosition])

  return (
    <div
      className={`apple-popover glass-surface${activeEntry ? ' is-open' : ''}`}
      aria-hidden={!activeEntry}
      style={{ left: `${popoverPos.left}px`, top: `${popoverPos.top}px` }}
      onClick={e => e.stopPropagation()}
    >
      {displayPopoverEntry && displayPopoverEntry.mode === 'ai' && (
        <>
          <div className="pop-header">
            <div className="pop-meta">
              <span className="pop-tag">{KIND_LABELS[displayPopoverEntry.data.item.kind]}</span>
              {displayPopoverEntry.data.item.timestamp_label && (
                <button
                  type="button"
                  className="pop-ts"
                  onClick={() => {
                    if (typeof displayPopoverEntry.data.item.timestamp === 'number') {
                      onTriggerTimeJump(displayPopoverEntry.data.item.timestamp)
                    }
                  }}
                >
                  {displayPopoverEntry.data.item.timestamp_label}
                </button>
              )}
            </div>
            <button
              type="button"
              className="close-circle"
              aria-label="关闭详注"
              onClick={e => {
                e.stopPropagation()
                onClose()
              }}
            >
              <HairlineCloseIcon />
            </button>
          </div>
          <p className="pop-content">{displayPopoverEntry.data.item.full_detail}</p>
        </>
      )}

      {displayPopoverEntry && displayPopoverEntry.mode === 'user' && (() => {
        const u = displayPopoverEntry.data
        const isEditing = editingUserAnnoId === u.id
        return (
          <>
            <div className="pop-header">
              <div className="pop-meta">
                <span className="pop-tag">{u.source === 'assistant' ? '助手沉淀' : '个人批注'}</span>
                {u.section_title && <span className="pop-ts" style={{ cursor: 'default' }}>{u.section_title}</span>}
              </div>
              <button
                type="button"
                className="close-circle"
                aria-label="关闭批注"
                onClick={e => {
                  e.stopPropagation()
                  setEditingUserAnnoId(null)
                  onClose()
                }}
              >
                <HairlineCloseIcon />
              </button>
            </div>

            {u.anchor_text && (
              <blockquote className="pop-anchor-quote">“{u.anchor_text}”</blockquote>
            )}

            {isEditing ? (
              <form
                className="pop-edit-form"
                onSubmit={async event => {
                  event.preventDefault()
                  if (!onEditUserAnnotation || !editDetail.trim() || savingUserAnno) return
                  setSavingUserAnno(true)
                  try {
                    await onEditUserAnnotation(u.id, {
                      title: editTitle.trim(),
                      detail: editDetail.trim(),
                    })
                    setEditingUserAnnoId(null)
                  } finally {
                    setSavingUserAnno(false)
                  }
                }}
              >
                <input
                  type="text"
                  className="pop-edit-input"
                  placeholder="批注标题"
                  maxLength={80}
                  value={editTitle}
                  onChange={e => setEditTitle(e.target.value)}
                />
                <textarea
                  className="pop-edit-textarea"
                  placeholder="批注内容"
                  maxLength={4000}
                  value={editDetail}
                  onChange={e => setEditDetail(e.target.value)}
                />
                <div className="pop-user-actions">
                  <button
                    type="button"
                    className="pop-action-btn"
                    disabled={savingUserAnno}
                    onClick={() => setEditingUserAnnoId(null)}
                  >
                    取消
                  </button>
                  <button
                    type="submit"
                    className="pop-action-btn is-primary"
                    disabled={savingUserAnno || !editDetail.trim()}
                  >
                    {savingUserAnno ? '保存中…' : '保存'}
                  </button>
                </div>
              </form>
            ) : (
              <>
                {u.title && <p className="pop-user-title">{u.title}</p>}
                <p className="pop-content" style={{ whiteSpace: 'pre-wrap' }}>{u.detail}</p>
                {(onEditUserAnnotation || onDeleteUserAnnotation) && (
                  <div className="pop-user-actions">
                    {onEditUserAnnotation && (
                      <button
                        type="button"
                        className="pop-action-btn"
                        onClick={() => {
                          setEditTitle(u.title || '')
                          setEditDetail(u.detail || '')
                          setEditingUserAnnoId(u.id)
                        }}
                      >
                        <Pencil size={11} strokeWidth={1.7} />
                        <span>编辑</span>
                      </button>
                    )}
                    {onDeleteUserAnnotation && (
                      <button
                        type="button"
                        className="pop-action-btn is-danger"
                        onClick={async () => {
                          if (savingUserAnno) return
                          setSavingUserAnno(true)
                          try {
                            await onDeleteUserAnnotation(u.id)
                            onClose()
                          } finally {
                            setSavingUserAnno(false)
                          }
                        }}
                      >
                        <Trash2 size={11} strokeWidth={1.7} />
                        <span>删除</span>
                      </button>
                    )}
                  </div>
                )}
              </>
            )}
          </>
        )
      })()}
    </div>
  )
})

AnnotationPopover.displayName = 'AnnotationPopover'

export default AnnotationPopover
