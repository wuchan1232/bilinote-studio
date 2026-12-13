import { useEffect, useId, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { Search, X, Loader2, ChevronLeft, ChevronRight } from 'lucide-react'
import { searchLibrary, type LibrarySearchHit } from '@/services/librarySearch'
import { useLibrarySearchStore } from '@/store/librarySearchStore'
import { DEFAULT_FOLDER_ID, ALL_FOLDER_ID, useFolderStore } from '@/store/folderStore'
import { openNoteSource } from '@/utils/openNoteSource'
import type { NavigationSource } from '@/store/sourceNavigationStore'
import {
  createAsyncRequestGuard,
  isImeComposing,
  libraryHitToNavigationSource,
  resolveActiveItemId,
  stepActiveItemId,
} from '@/utils/librarySearchNavigation'
import toast from 'react-hot-toast'
import ChoiceSelect from '@/components/ChoiceSelect'
import { plainExcerpt } from '@/utils/plainExcerpt'
import { getRelatedNotes } from '@/services/semanticSearch'
import { relatedNoteToNavigationSource, type RelatedNote } from '@/utils/semanticSearch'

function HitExcerpt({ hit }: { hit: LibrarySearchHit }) {
  const full = plainExcerpt(hit.excerpt || hit.text)
  const index = full.indexOf(hit.match_text)
  const start = Math.max(0, index - 35)
  const excerpt = full.slice(start, Math.max(start + 170, index + hit.match_text.length))
  const at = index - start
  return <span className="mt-1 break-words text-[11px] leading-relaxed text-muted-foreground" style={{ display: '-webkit-box', WebkitBoxOrient: 'vertical', WebkitLineClamp: 3, overflow: 'hidden' }}>
    {start > 0 && '…'}{index < 0 ? excerpt : <>{excerpt.slice(0, at)}<mark className="bg-primary/10 text-foreground">{hit.match_text}</mark>{excerpt.slice(at + hit.match_text.length)}</>}{start + excerpt.length < full.length && '…'}
  </span>
}

/** Notes close in meaning to the query, from the optional semantic index; hidden when it is off. */
function RelatedNotes({ query, scope, folderId, exclude, revision, disabled, onOpen }: {
  query: string; scope: 'all' | 'folder'; folderId: string; exclude: string; revision: number; disabled: boolean
  onOpen: (item: RelatedNote) => void
}) {
  const [items, setItems] = useState<RelatedNote[]>([])
  useEffect(() => {
    setItems([])
    const controller = new AbortController()
    const timer = window.setTimeout(() => {
      void getRelatedNotes({ query, scope, ...(scope === 'folder' ? { folder_id: folderId } : {}), exclude, limit: 5 }, controller.signal)
        .then(result => { if (!controller.signal.aborted) setItems(result.enabled ? result.results : []) })
        .catch(() => undefined)
    }, 150)
    return () => { clearTimeout(timer); controller.abort() }
  }, [query, scope, folderId, exclude, revision])
  if (!items.length) return null
  return <section aria-label="意思相近的笔记" data-related-notes className="mt-2 border-t border-border/60 pt-2">
    <h3 className="px-2 pb-1 text-[11px] font-medium text-muted-foreground">意思相近的笔记</h3>
    {items.map(item => <button key={item.source_id} type="button" disabled={disabled} data-related-note={item.note_id}
      onClick={() => onOpen(item)}
      className="mb-1 block w-full rounded-md px-2 py-2 text-left hover:bg-accent/60 focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring">
      <span className="block truncate text-xs font-medium">{item.title}</span>
      <span className="mt-1 block truncate text-[11px] text-muted-foreground">{item.folder_name}{item.archived ? ' · 已归档' : ''}{item.section_title ? ` · ${item.section_title}` : ''}</span>
      <span className="mt-1 break-words text-[11px] leading-relaxed text-muted-foreground" style={{ display: '-webkit-box', WebkitBoxOrient: 'vertical', WebkitLineClamp: 2, overflow: 'hidden' }}>{plainExcerpt(item.excerpt)}</span>
    </button>)}
  </section>
}

export default function LibrarySearch({ onSelect, trailing }: { onSelect: (id: string) => void; trailing?: ReactNode }) {
  const state = useLibrarySearchStore()
  const folderId = useFolderStore(s => s.selectedFolderId)
  const folders = useFolderStore(s => s.folders)
  const viewport = useRef<HTMLDivElement>(null)
  const hitButtonRefs = useRef(new Map<string, HTMLButtonElement>())
  const keyboardNavRef = useRef(false)
  const openGuardRef = useRef(createAsyncRequestGuard())
  const listId = useId()
  const [opening, setOpening] = useState<string | null>(null)
  const [activeSourceId, setActiveSourceId] = useState<string | null>(null)
  const query = state.query.trim()
  const active = Boolean(query)
  const scopeName = folders.find(folder => folder.id === state.folderId)?.name || '默认文件夹'
  const hits = state.page?.results ?? []
  const hitIds = useMemo(() => hits.map(hit => hit.source_id), [hits])
  const hitNoteIds = [...new Set(hits.map(hit => hit.note_id))].join(',')
  const resolvedActiveId = useMemo(
    () => resolveActiveItemId(hitIds, activeSourceId),
    [hitIds, activeSourceId],
  )
  const invalidatePendingOpen = () => {
    openGuardRef.current.invalidate()
    setOpening(null)
  }
  useEffect(() => () => { openGuardRef.current.invalidate() }, [])
  useEffect(() => {
    openGuardRef.current.invalidate()
    setOpening(null)
  }, [state.revision])

  useEffect(() => {
    setActiveSourceId(resolvedActiveId)
  }, [resolvedActiveId])

  useEffect(() => {
    if (!keyboardNavRef.current || !resolvedActiveId) return
    keyboardNavRef.current = false
    hitButtonRefs.current.get(resolvedActiveId)?.scrollIntoView({ block: 'nearest' })
  }, [resolvedActiveId])

  useEffect(() => {
    if (!query || useLibrarySearchStore.getState().page) return
    const controller = new AbortController()
    const revision = state.revision
    const timer = window.setTimeout(() => {
      useLibrarySearchStore.setState({ loading: true, error: '' })
      void searchLibrary({ query, scope: state.scope, ...(state.scope === 'folder' ? { folder_id: state.folderId } : {}), offset: state.offset, limit: 20 }, controller.signal)
        .then(page => { if (!controller.signal.aborted && useLibrarySearchStore.getState().revision === revision) useLibrarySearchStore.setState({ page, loading: false }) })
        .catch(error => { if (!controller.signal.aborted && useLibrarySearchStore.getState().revision === revision) useLibrarySearchStore.setState({ loading: false, error: error?.msg || error?.message || '查找失败，请重试' }) })
    }, 300)
    return () => { clearTimeout(timer); controller.abort() }
  }, [query, state.scope, state.folderId, state.offset, state.revision])
  useLayoutEffect(() => {
    if (viewport.current) viewport.current.scrollTop = useLibrarySearchStore.getState().scrollTop
  }, [state.page])

  const open = (hit: LibrarySearchHit) => openSource(hit.source_id, hit.note_id, libraryHitToNavigationSource(hit), true)
  const openSource = async (sourceId: string, noteId: string, source: NavigationSource, fromList: boolean) => {
    if (opening) return
    const openToken = openGuardRef.current.next()
    const revision = useLibrarySearchStore.getState().revision
    setOpening(sourceId)
    if (fromList) setActiveSourceId(sourceId)
    const valid = () => openGuardRef.current.isLatest(openToken) && useLibrarySearchStore.getState().revision === revision
    try {
      const opened = await openNoteSource(source, valid)
      if (opened) { useLibrarySearchStore.setState({ selectedId: noteId }); onSelect(noteId) }
    } catch (error) {
      const item = error as { msg?: string; message?: string }
      if (valid()) toast.error(item.msg || item.message || '来源已删除或不可读取，请重新查找')
    } finally {
      if (openGuardRef.current.isLatest(openToken)) setOpening(null)
    }
  }
  const activeOptionDomId = resolvedActiveId ? `${listId}-hit-${hitIds.indexOf(resolvedActiveId)}` : undefined
  return <div className={active ? 'flex min-h-0 flex-1 flex-col gap-2' : 'shrink-0'} data-library-search>
    <div className="flex shrink-0 items-center gap-1.5">
      <div className="workspace-search-pill min-w-0 flex-1">
        <Search className="h-3.5 w-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />
        {/* type="text": WebView2 adds its own clear button to type="search", duplicating ours. */}
        <input
          type="text"
          role="searchbox"
          enterKeyHint="search"
          aria-label="查找标题或正文"
          aria-controls={active ? listId : undefined}
          aria-activedescendant={active ? activeOptionDomId : undefined}
          placeholder="查找标题或正文…"
          maxLength={500}
          className="select-text h-8 min-w-0 flex-1 bg-transparent text-xs outline-none"
          value={state.query}
          onChange={event => { invalidatePendingOpen(); state.change({ query: event.target.value }) }}
          onKeyDown={event => {
            if (isImeComposing(event)) return
            if (event.key === 'Escape' && state.query) {
              event.preventDefault()
              event.stopPropagation()
              invalidatePendingOpen()
              state.change({ query: '' })
              return
            }
            if (!hits.length) return
            if (event.key === 'ArrowDown') {
              event.preventDefault()
              keyboardNavRef.current = true
              setActiveSourceId(prev => stepActiveItemId(hitIds, resolveActiveItemId(hitIds, prev), 1))
            } else if (event.key === 'ArrowUp') {
              event.preventDefault()
              keyboardNavRef.current = true
              setActiveSourceId(prev => stepActiveItemId(hitIds, resolveActiveItemId(hitIds, prev), -1))
            } else if (event.key === 'Enter' && resolvedActiveId) {
              const hit = hits.find(item => item.source_id === resolvedActiveId)
              if (hit) {
                event.preventDefault()
                void open(hit)
              }
            }
          }}
        />
        {state.query && <button type="button" className="rounded p-0.5 text-muted-foreground hover:text-foreground" title="清除查找（Esc）" aria-label="清除查找" onClick={() => { invalidatePendingOpen(); state.change({ query: '' }) }}><X size={13} aria-hidden="true" /></button>}
      </div>
      {trailing}
    </div>
    {active && <>
      <div className="flex shrink-0 items-center gap-2 text-xs">
        <ChoiceSelect label="查找范围" className="choice-compact" menuClassName="choice-menu-compact" value={state.scope} onChange={value => state.change({ scope: value as 'all' | 'folder', folderId: folderId === ALL_FOLDER_ID ? DEFAULT_FOLDER_ID : folderId })}
          options={[{ value: 'all', label: '全库（含归档）' }, { value: 'folder', label: `当前文件夹 · ${scopeName}` }]} displayValue={state.scope === 'folder' ? scopeName : '全库（含归档）'} />
        {state.error && <button type="button" className="ml-auto shrink-0 text-[11px] text-muted-foreground hover:text-foreground" onClick={() => state.change({})}>重试</button>}
      </div>
      <div role="status" className="shrink-0 text-[11px] text-muted-foreground">
        {state.loading || (!state.page && !state.error) ? '查找中…' : state.error || `${state.page?.total || 0} 篇`}
        {Boolean(state.page?.warning_count) && <span className="block">{state.page!.warning_count} 篇不可读取，已跳过</span>}
      </div>
      <div id={listId} ref={viewport} role="listbox" aria-label="搜索结果" data-search-results className="min-h-0 flex-1 overflow-y-auto overscroll-contain" onScroll={event => useLibrarySearchStore.setState({ scrollTop: event.currentTarget.scrollTop })}>
        {state.page?.total === 0 && <p className="py-5 text-center text-xs text-muted-foreground">没有匹配的笔记</p>}
        {hits.map((hit, idx) => {
          const isKeyboardActive = resolvedActiveId === hit.source_id
          return <button
            key={hit.source_id}
            id={`${listId}-hit-${idx}`}
            ref={el => {
              if (el) hitButtonRefs.current.set(hit.source_id, el)
              else hitButtonRefs.current.delete(hit.source_id)
            }}
            type="button"
            role="option"
            aria-selected={isKeyboardActive}
            data-search-hit={hit.note_id}
            data-search-active={isKeyboardActive ? 'true' : undefined}
            aria-current={state.selectedId === hit.note_id ? 'true' : undefined}
            disabled={Boolean(opening)}
            onMouseEnter={() => setActiveSourceId(hit.source_id)}
            onFocus={() => setActiveSourceId(hit.source_id)}
            onClick={() => void open(hit)}
            className={`mb-1 block w-full rounded-md px-2 py-2 text-left hover:bg-accent/60 focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring ${isKeyboardActive ? 'bg-accent/60 ring-1 ring-inset ring-ring/40' : ''} ${state.selectedId === hit.note_id ? 'note-row-current' : ''}`}
          >
            <span className="block truncate text-xs font-medium">{opening === hit.source_id && <Loader2 className="mr-1 inline h-3 w-3 animate-spin" />}{hit.title}</span>
            <span className="mt-1 block truncate text-[11px] text-muted-foreground">{hit.folder_name}{hit.archived ? ' · 已归档' : ''}{hit.match_kind === 'title' ? ' · 标题命中' : ''}</span>
            <HitExcerpt hit={hit} />
          </button>
        })}
        {state.page && !state.offset && !state.loading && <RelatedNotes query={query} scope={state.scope} folderId={state.folderId}
          exclude={hitNoteIds} revision={state.revision} disabled={Boolean(opening)}
          onOpen={item => void openSource(item.source_id, item.note_id, relatedNoteToNavigationSource(item), false)} />}
      </div>
      {state.page && (state.offset > 0 || state.page.has_more) && <div className="flex shrink-0 items-center justify-between text-xs">
        <button type="button" disabled={!state.offset} aria-label="上一页查找结果" onClick={() => state.change({ offset: Math.max(0, state.offset - 20) })}><ChevronLeft size={16} /></button>
        <span>{state.offset + 1}–{state.offset + state.page.returned} / {state.page.total}</span>
        <button type="button" disabled={!state.page.has_more} aria-label="下一页查找结果" onClick={() => state.change({ offset: state.page!.next_offset! })}><ChevronRight size={16} /></button>
      </div>}
    </>}
  </div>
}
