import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { toast } from 'react-hot-toast'
import { fetchNoteConcepts, fetchRelatedNotes, type RelatedNoteItem, type ConceptBacklinkItem } from '@/services/note'
import { openNoteSource } from '@/utils/openNoteSource'

interface Props {
  taskId: string
}

export default function RelatedNotesSection({ taskId }: Props) {
  const navigate = useNavigate()
  const [items, setItems] = useState<RelatedNoteItem[]>([])
  const [concepts, setConcepts] = useState<ConceptBacklinkItem[]>([])
  const [expanded, setExpanded] = useState<string | null>(null)
  const selected = concepts.find(item => item.term_key === expanded)
  const open = async (id: string, sectionId?: string | null) => {
    try {
      await openNoteSource({ source_type: 'note', note_id: id, section_id: sectionId || undefined, metadata_only: !sectionId })
      navigate('/?view=read')
    } catch {
      toast.error('无法打开这篇笔记')
    }
  }

  useEffect(() => {
    if (!taskId) {
      setItems([])
      return
    }
    let active = true
    void fetchNoteConcepts(taskId).then(result => {
      if (!active || result.task_id !== taskId || !Array.isArray(result.concepts)) return
      setConcepts(result.concepts.map(concept => {
        const seen = new Set([taskId])
        const mentions = concept.mentions.filter(mention => {
          if (!mention.task_id || seen.has(mention.task_id)) return false
          seen.add(mention.task_id)
          return true
        }).slice(0, 4)
        return { ...concept, mentions }
      }).filter(item => item.mentions.length))
    }).catch(() => {
      if (active) setConcepts([])
    })
    void fetchRelatedNotes(taskId, 3)
      .then(list => {
        if (active) setItems(list)
      })
      .catch(() => {
        if (active) setItems([])
      })
    return () => {
      active = false
    }
  }, [taskId])

  if (!items.length && !concepts.length) return null

  return (
    <aside className="related-notes-strip" aria-label="库内相关笔记">
      {concepts.length > 0 && (
        <section className="reader-concepts" aria-label="概念关联"
          onBlur={event => {
            if (!event.currentTarget.contains(event.relatedTarget)) setExpanded(null)
          }}
          onKeyDown={event => {
            if (event.key === 'Escape' && selected) {
              event.stopPropagation()
              event.currentTarget.querySelector<HTMLButtonElement>('button[aria-expanded="true"]')?.focus()
              setExpanded(null)
            }
          }}>
          <h4 className="related-notes-heading">概念关联</h4>
          <div className="reader-concept-chips">
            {concepts.map(item => (
              <button key={item.term_key} type="button" className="reader-study-chip"
                aria-expanded={expanded === item.term_key}
                onClick={() => setExpanded(old => old === item.term_key ? null : item.term_key)}>
                {item.term}
              </button>
            ))}
          </div>
          {selected && (
            <div className="reader-concept-panel" role="group" aria-label={selected.term}>
              {selected.mentions.map(mention => (
                <button key={mention.task_id} className="related-note-card" type="button"
                  onClick={() => void open(mention.task_id, mention.section_id)}>
                  <span className="related-note-card-title">{mention.title || '未命名笔记'}</span>
                  <span className="related-note-card-meta">{[mention.section_title, mention.snippet].filter(Boolean).join(' · ')}</span>
                </button>
              ))}
            </div>
          )}
        </section>
      )}
      {items.length > 0 && <h4 className="related-notes-heading">库内相关笔记</h4>}
      {items.length > 0 && <div className="related-notes-grid">
        {items.map(item => (
          <button
            key={item.task_id}
            type="button"
            className="related-note-card"
            onClick={() => void open(item.task_id)}
          >
            <span className="related-note-card-title">{item.title}</span>
            <span className="related-note-card-meta">{item.reason}</span>
          </button>
        ))}
      </div>}
    </aside>
  )
}
