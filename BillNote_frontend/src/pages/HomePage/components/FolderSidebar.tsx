import { ChevronDown, Folder, FolderOpen, Layers, Pencil, Plus, Trash2 } from 'lucide-react'
import { lazy, Suspense, useEffect, useState } from 'react'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import { ALL_FOLDER_ID, DEFAULT_FOLDER_ID, useFolderStore } from '@/store/folderStore'
import { useLibrarySearchStore } from '@/store/librarySearchStore'
import type { Task } from '@/store/taskStore'
import { useNotesReadyStore } from '@/store/notesReadyStore'

const TopicQuizDialog = lazy(() => import('@/components/TopicQuizDialog'))

interface FolderSidebarProps {
  tasks: Task[]
  archived: boolean
  disabled: boolean
  onCreate: () => void
  onRename: (id: string) => void
  onDelete: (id: string) => void
}

const FolderSidebar = ({ tasks, archived, disabled, onCreate, onRename, onDelete }: FolderSidebarProps) => {
  const [collapsed, setCollapsed] = useState(() => {
    try { return localStorage.getItem('bilinote-folder-section-v1') === 'collapsed' } catch { return false }
  })
  const [quizFolderId, setQuizFolderId] = useState<string | null>(null)
  // A library-wide search folds folders away so results get the height; a click peeks without changing the saved state.
  // Folder-scoped search keeps them visible because switching folders changes the search scope.
  const searching = useLibrarySearchStore(state => Boolean(state.query.trim()) && state.scope === 'all')
  const [peek, setPeek] = useState(false)
  useEffect(() => { if (!searching) setPeek(false) }, [searching])
  const toggleCollapsed = () => {
    if (searching) { setPeek(value => !value); return }
    setCollapsed(value => {
      const next = !value
      try { localStorage.setItem('bilinote-folder-section-v1', next ? 'collapsed' : 'expanded') } catch { /* Keep session usability. */ }
      return next
    })
  }
  const folders = useFolderStore(state => state.folders)
  const assignments = useFolderStore(state => state.assignments)
  const selectedFolderId = useFolderStore(state => state.selectedFolderId)
  const selectFolder = useFolderStore(state => state.selectFolder)
  const notesPending = !useNotesReadyStore(state => state.ready) && !tasks.length
  const visibleTasks = tasks.filter(task => Boolean(task.archived_at) === archived)
  const count = (id: string) => id === ALL_FOLDER_ID
    ? visibleTasks.length
    : visibleTasks.filter(task => (assignments[task.id] || DEFAULT_FOLDER_ID) === id).length

  // Migrate an old virtual-folder selection without touching notes or assignments.
  useEffect(() => {
    if (selectedFolderId === ALL_FOLDER_ID) selectFolder(DEFAULT_FOLDER_ID)
  }, [selectedFolderId, selectFolder])
  const folderRows = folders
  const folded = searching ? !peek : collapsed
  const selectedFolderName = folderRows.find(folder => folder.id === selectedFolderId)?.name || '默认文件夹'
  return <aside aria-label="笔记文件夹" className="library-folders flex min-h-0 w-full shrink-0 flex-col border-b border-[var(--surface-hairline)] pb-1.5">
    <div className="flex items-center justify-between px-1 pb-1">
      <button type="button" className="library-folders-toggle" aria-label={folded ? '展开文件夹区域' : '收起文件夹区域'} aria-expanded={!folded} aria-controls="library-folder-rows" onClick={toggleCollapsed} title={folded ? `当前：${selectedFolderName}，点击展开文件夹` : '收起文件夹，为笔记列表腾出空间'}>
        <ChevronDown size={14} className={cn('library-folders-chevron', !folded && 'is-open')} aria-hidden="true" /><span>{folded ? selectedFolderName : '文件夹'}</span>{folded && <small>{count(selectedFolderId)}</small>}
      </button>
      <Button type="button" size="sm" variant="ghost" className="h-6 w-6 p-0" disabled={disabled} onClick={onCreate} title="新建文件夹" aria-label="新建文件夹">
        <Plus className="h-3.5 w-3.5" />
      </Button>
    </div>
    <div id="library-folder-rows" className={`library-folders-collapse ${folded ? 'is-collapsed' : ''}`} aria-hidden={folded} inert={folded}><div className="library-folders-clip">
    <div className="library-folder-list flex min-h-0 min-w-0 flex-col overflow-y-auto pb-1">
      {folderRows.map(folder => {
        const system = folder.id === DEFAULT_FOLDER_ID
        const selected = selectedFolderId === folder.id
        return <div key={folder.id} className={cn('group library-folder-row', selected && 'is-selected')} data-actions={disabled || folder.id === ALL_FOLDER_ID ? 0 : (count(folder.id) > 0 ? 1 : 0) + (system ? 0 : 2)}>
          <button type="button" disabled={disabled} aria-current={selected ? 'true' : undefined} onClick={() => {
            selectFolder(folder.id)
            const search = useLibrarySearchStore.getState()
            if (search.query.trim() && search.scope === 'folder') search.change({ folderId: folder.id })
          }}
            className="flex min-w-0 flex-1 items-center gap-1.5 rounded-[9px] px-2 py-1.5 text-left text-xs hover:bg-[var(--surface-hover)] focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring disabled:cursor-not-allowed">
            {selected ? <FolderOpen className="h-3.5 w-3.5 shrink-0 text-primary" strokeWidth={1.6} /> : <Folder className="h-3.5 w-3.5 shrink-0 text-muted-foreground" strokeWidth={1.6} />}
            <span className="min-w-0 flex-1 truncate">{folder.name}</span>
            <span className="library-folder-count">{notesPending ? '' : count(folder.id)}</span>
          </button>
          {!disabled && folder.id !== ALL_FOLDER_ID && <div className="library-folder-actions">
            {count(folder.id) > 0 && (
              <button type="button" className="library-folder-action" title="专题综合自测" aria-label={`${folder.name}专题综合自测`} onClick={() => setQuizFolderId(folder.id)}><Layers className="h-3 w-3" strokeWidth={1.55} /></button>
            )}
            {!system && (
              <>
                <button type="button" className="library-folder-action" title="重命名文件夹" aria-label={`重命名${folder.name}`} onClick={() => onRename(folder.id)}><Pencil className="h-3 w-3" strokeWidth={1.5} /></button>
                <button type="button" className="library-folder-action library-folder-action--danger" title="删除文件夹" aria-label={`删除${folder.name}`} onClick={() => onDelete(folder.id)}><Trash2 className="h-3 w-3" strokeWidth={1.5} /></button>
              </>
            )}
          </div>}
        </div>
      })}
    </div>
    </div></div>
    {quizFolderId && (
      <Suspense fallback={null}>
        <TopicQuizDialog
          open={Boolean(quizFolderId)}
          initialFolderId={quizFolderId}
          onOpenChange={open => { if (!open) setQuizFolderId(null) }}
        />
      </Suspense>
    )}
  </aside>
}

export default FolderSidebar
