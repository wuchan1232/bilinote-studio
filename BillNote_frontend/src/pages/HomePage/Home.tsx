import { useInterfaceStore } from '@/store/interfaceStore'
import { FC, lazy, useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import HomeLayout from '@/layouts/HomeLayout.tsx'
import MarkdownViewer, { type ReaderDockTab } from '@/pages/HomePage/components/MarkdownViewer.tsx'

const NoteForm = lazy(() => import('@/pages/HomePage/components/NoteForm.tsx'))
import { useTaskStore } from '@/store/taskStore'
import History from '@/pages/HomePage/components/History.tsx'
import { useLocation, useNavigate } from 'react-router-dom'
import { hasReadableContent } from '@/utils/readingStatus'
import { resolveReadableNote } from '@/utils/recentNote'
import { generationTitle } from '@/utils/taskProgress'
import { useNotesReadyStore } from '@/store/notesReadyStore'
import { ReaderSkeleton } from '@/components/skeletons'
const RECENT_NOTE_KEY = 'bilinote-recent-note-v1'
function readRecentNote() {
  try { return localStorage.getItem(RECENT_NOTE_KEY) } catch { return null }
}

type ViewStatus = 'idle' | 'loading' | 'success' | 'failed'
export const HomePage: FC = () => {
  const location = useLocation()
  const navigate = useNavigate()
  const submitted = () => {
    setView('notes')
    const search = new URLSearchParams(location.search)
    search.set('view', 'read')
    navigate({ pathname: '/', search: `?${search}` }, { replace: true })
  }
  const tasks = useTaskStore(state => state.tasks)
  const currentTaskId = useTaskStore(state => state.currentTaskId)
  const setCurrentTask = useTaskStore(state => state.setCurrentTask)
  const recentNoteId = useRef<string | null>(readRecentNote())
  // 本机记录还没读出来时，凭上次读过的笔记先停在阅读界面，避免先闪一下新建页
  const [view, setView] = useState<'create' | 'notes' | 'configure'>(() => useInterfaceStore.getState().startPage === 'create' ? 'create'
    : currentTaskId || (recentNoteId.current && !useTaskStore.persist.hasHydrated()) ? 'notes' : 'create')
  const readerDock = useRef<ReaderDockTab>(null)
  const initialSearch = useRef(location.search)
  const syncedRouteTokenRef = useRef<string>('')
  const routeToken = `${location.pathname}|${location.search}|${location.key}`
  const requestedRouteView = location.pathname === '/' && syncedRouteTokenRef.current !== routeToken
    ? new URLSearchParams(location.search).get('view')
    : null
  const effectiveView: 'create' | 'notes' | 'configure' = requestedRouteView === 'create'
    ? 'create'
    : requestedRouteView === 'read'
      ? 'notes'
      : view
  const [composeMounted, setComposeMounted] = useState(() => effectiveView !== 'notes')
  const showCompose = composeMounted || effectiveView !== 'notes'

  useEffect(() => {
    if (effectiveView !== 'notes') setComposeMounted(true)
  }, [effectiveView])

  useEffect(() => {
    const restoreStartup = () => {
      if (new URLSearchParams(initialSearch.current).has('view')) return
      if (useInterfaceStore.getState().startPage === 'create') { setView('create'); return }
      const state = useTaskStore.getState()
      const note = state.tasks.find(task => task.id === state.currentTaskId && !task.archived_at) || resolveReadableNote(state.tasks, null, recentNoteId.current)
      if (note) { setCurrentTask(note.id); setView('notes') }
      else setView('create')
    }
    if (useTaskStore.persist.hasHydrated()) restoreStartup()
    return useTaskStore.persist.onFinishHydration(restoreStartup)
  }, [setCurrentTask])

  const currentTask = tasks.find(t => t.id === currentTaskId)
  const syncRouteView = useCallback((nextView: 'create' | 'read') => {
    const search = new URLSearchParams(location.search)
    if (search.get('view') === nextView) return
    search.set('view', nextView)
    navigate({ pathname: '/', search: `?${search}` }, { replace: true })
  }, [location.search, navigate])
  const createNote = () => {
    setView('create')
    syncRouteView('create')
  }
  const findRecentNote = useCallback(() => resolveReadableNote(tasks, null, recentNoteId.current), [tasks])
  const openNotes = () => {
    const note = tasks.find(task => task.id === currentTaskId) || resolveReadableNote(tasks, null, recentNoteId.current)
    setCurrentTask(note?.id || null)
    setView('notes')
    syncRouteView('read')
    window.dispatchEvent(new Event('bilinote-refresh-task'))
  }

  useEffect(() => {
    if (!currentTask || !hasReadableContent(currentTask) || view !== 'notes') return
    recentNoteId.current = currentTask.id
    try { localStorage.setItem(RECENT_NOTE_KEY, currentTask.id) } catch { /* Reading remains available without storage. */ }
  }, [currentTask, view])

  useLayoutEffect(() => {
    syncedRouteTokenRef.current = routeToken
    if (location.pathname !== '/') return
    const requested = new URLSearchParams(location.search).get('view')
    if (requested === 'create') setView('create')
    if (requested === 'read') {
      const state = useTaskStore.getState()
      const target = state.tasks.find(task => task.id === state.currentTaskId) || resolveReadableNote(state.tasks, null, recentNoteId.current)
      setCurrentTask(target?.id || null)
      setView('notes')
      window.dispatchEvent(new Event('bilinote-refresh-task'))
    }
  }, [location.key, location.pathname, location.search, routeToken, setCurrentTask])

  // A pending sync or a deleted note must not send the user into the creation view.
  useEffect(() => {
    if (view === 'notes' && !currentTask && tasks.length) setCurrentTask(findRecentNote()?.id || null)
  }, [view, currentTask, tasks, setCurrentTask, findRecentNote])

  const syncNotes = useTaskStore(state => state.syncNotes)
  const loadTask = useTaskStore(state => state.loadTask)

  useEffect(() => {
    const unsubscribe = useTaskStore.persist.onFinishHydration(() => { void syncNotes() })
    if (useTaskStore.persist.hasHydrated()) void syncNotes()
    return unsubscribe
  }, [syncNotes])

  useEffect(() => {
    if (currentTaskId) void loadTask(currentTaskId)
  }, [currentTaskId, loadTask])

  const notesPending = !useNotesReadyStore(state => state.ready) && !tasks.length

  // Derive on this render: switching tasks must never briefly show the previous task's view.
  const status: ViewStatus = !currentTask ? 'idle' : currentTask.status === 'SUCCESS' ? 'success'
    : currentTask.status === 'FAILED' ? hasReadableContent(currentTask) ? 'success' : 'failed' : 'loading'

  return (
    <HomeLayout
      composing={effectiveView !== 'notes'}
      hasTask={effectiveView !== 'create' && Boolean(currentTask)}
      title={currentTask ? generationTitle(currentTask) : '笔记'}
      onCreate={createNote}
      onRead={openNotes}
      onConfigure={() => setView('configure')}
      NoteForm={showCompose ? <><div hidden={effectiveView === 'configure'}><NoteForm creating onSubmitted={submitted} /></div>{null}</> : null}
      ConfigureForm={effectiveView === 'configure' ? <NoteForm onSubmitted={submitted} /> : null}
      Preview={currentTask ? <MarkdownViewer key={currentTask.id} status={status} dock={readerDock} /> : notesPending ? <ReaderSkeleton /> : <div className="workspace-empty">
        <h1>暂时没有笔记</h1>
        <p>点击左上角的新建笔记图标，整理你的第一篇视频笔记。</p>
        <button type="button" className="workspace-toolbar-button" onClick={createNote}>创建第一篇笔记</button>
      </div>}
      History={onCollapse => <History onCollapse={onCollapse} onSelectNote={() => { setView('notes'); syncRouteView('read'); window.dispatchEvent(new Event('bilinote-refresh-task')) }} />}
    />
  )
}
