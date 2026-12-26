import { useTaskStore } from '@/store/taskStore'
import { useFolderStore, ALL_FOLDER_ID, DEFAULT_FOLDER_ID } from '@/store/folderStore'
import { useLibraryStore, defaultLibraryEntry } from '@/store/libraryStore'
import { cn } from '@/lib/utils.ts'
import { Archive, CheckSquare, FolderInput, FolderOpen, RotateCcw, Sparkles, Square, Trash2, Star, Pin, Pencil, X, Download, Info, Type } from 'lucide-react'
import { AnimatedFilterSlidersIcon } from '@/components/AnimatedRailIcons'
import { invoke, isTauri } from '@tauri-apps/api/core'
import { Button } from '@/components/ui/button.tsx'
import { FC, lazy, Suspense, useEffect, useId, useMemo, useRef, useState } from 'react'
import { useVirtualizer } from '@tanstack/react-virtual'
import toast from 'react-hot-toast'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { defaultLibraryFilters, filterAndSortLibraryTasks, type LibraryFilters } from '@/utils/libraryFilters'
import type { LearningStatus } from '@/services/noteLibrary'
import { hasReadableContent, readingLabels } from '@/utils/readingStatus'
import { generationStatusLabel, generationTitle } from '@/utils/taskProgress'
import { noteVersions } from '@/utils/noteActions'
import { batchUpgradeStructured } from '@/services/note'
import { useModelStore } from '@/store/modelStore'
import { usePurposeModelStore } from '@/store/purposeModelStore'
import { modelDisplayName } from '@/utils/modelDisplay'
import { defaultOverviewTitle, overviewSelectionProblem, overviewSourceNotes } from '@/utils/collectionOverview'
import NoteActionsPopover from './NoteActionsPopover'
import LibrarySearch from './LibrarySearch'
import { useLibrarySearchStore } from '@/store/librarySearchStore'
import { useDistillQueueStore } from '@/store/distillQueueStore'
import ChoiceSelect from '@/components/ChoiceSelect'
import { noteTitle } from '@/utils/noteTitle'

const CollectionOverviewDialog = lazy(() => import('@/components/CollectionOverviewDialog'))
const MoveNotesDialog = lazy(() => import('./MoveNotesDialog'))
const LibraryMetadataDialog = lazy(() => import('./LibraryMetadataDialog'))
const NoteExportDialog = lazy(() => import('./NoteExportDialog'))
const GenerationDetailsDialog = lazy(() => import('./GenerationDetailsDialog'))
const RenameNoteDialog = lazy(() => import('./RenameNoteDialog'))

// 生成中的笔记不能归档或删除
const isSettled = (task: { status: string }) => ['SUCCESS', 'FAILED'].includes(task.status)

interface NoteHistoryProps { onSelect: (taskId: string) => void; selectedId: string | null; archived: boolean; foldersReady: boolean }

const NoteHistory: FC<NoteHistoryProps> = ({ onSelect, selectedId: openedId, archived, foldersReady }) => {
  // 载入正文要占用几十到几百毫秒，先画出选中行再切换，点击才有即时反馈
  const [pendingId, setPendingId] = useState<string | null>(null)
  const selectedId = pendingId ?? openedId
  const openNote = useRef(onSelect)
  useEffect(() => { openNote.current = onSelect })
  useEffect(() => {
    if (!pendingId) return
    let timer = 0
    const frame = requestAnimationFrame(() => {
      timer = window.setTimeout(() => { openNote.current(pendingId); setPendingId(null) })
    })
    return () => { cancelAnimationFrame(frame); window.clearTimeout(timer) }
  }, [pendingId])
  const tasks = useTaskStore(state => state.tasks)
  const removeTasks = useTaskStore(state => state.removeTasks)
  const setTasksArchived = useTaskStore(state => state.setTasksArchived)
  const renameTask = useTaskStore(state => state.renameTask)
  const resetTaskName = useTaskStore(state => state.resetTaskName)
  const folders = useFolderStore(state => state.folders)
  const assignments = useFolderStore(state => state.assignments)
  const folderId = useFolderStore(state => state.selectedFolderId)
  const moveTasks = useFolderStore(state => state.moveTasks)
  const entries = useLibraryStore(state => state.entries)
  const libraryLoadState = useLibraryStore(state => state.loadState)
  const libraryError = useLibraryStore(state => state.errorMessage)
  const libraryMutating = useLibraryStore(state => state.isMutating)
  const loadLibrary = useLibraryStore(state => state.loadLibrary)
  const updateEntries = useLibraryStore(state => state.updateEntries)
  const [confirmIds, setConfirmIds] = useState<string[]>([])
  const [progress, setProgress] = useState<{ action: 'archive' | 'delete'; done: number; total: number } | null>(null)
  const [filters, setFilters] = useState<LibraryFilters>(defaultLibraryFilters)
  const [filtersOpen, setFiltersOpen] = useState(false)
  const [selectedIds, setSelectedIds] = useState<string[]>([])
  const [moveOpen, setMoveOpen] = useState(false)
  const [moveBusy, setMoveBusy] = useState(false)
  const [metadataId, setMetadataId] = useState<string | null>(null)
  const [metadataBusy, setMetadataBusy] = useState(false)
  const [renameId, setRenameId] = useState<string | null>(null)
  const [renameBusy, setRenameBusy] = useState(false)
  const [actionId, setActionId] = useState<string | null>(null)
  const [actionPoint, setActionPoint] = useState<{ x: number; y: number }>()
  const [detailsId, setDetailsId] = useState<string | null>(null)
  const [exportId, setExportId] = useState<string | null>(null)
  const [openingFolderId, setOpeningFolderId] = useState<string | null>(null)
  const [upgradeDialogOpen, setUpgradeDialogOpen] = useState(false)
  const [upgradeBusy, setUpgradeBusy] = useState(false)
  const [upgradeModelKey, setUpgradeModelKey] = useState('')
  const [overviewOpen, setOverviewOpen] = useState(false)
  const upgradeDialogRef = useRef<HTMLDialogElement | null>(null)
  const listScrollRef = useRef<HTMLDivElement | null>(null)
  const upgradeDialogTitleId = useId()
  const modelList = useModelStore(state => state.modelList)
  const loadEnabledModels = useModelStore(state => state.loadEnabledModels)
  const generationDefault = usePurposeModelStore(state => state.defaults.generation)
  const searching = useLibrarySearchStore(state => Boolean(state.query.trim()))
  const activeQueueJobs = useDistillQueueStore(state => state.activeJobs)
  const activeQueueTaskIds = useMemo(() => new Set(activeQueueJobs.map(job => job.task_id)), [activeQueueJobs])

  useEffect(() => { void loadLibrary().catch(() => undefined) }, [loadLibrary])
  const visibleTasks = useMemo(
    () => tasks.filter(task => {
      if (Boolean(task.archived_at) !== archived) return false
      if ((assignments[task.id] || DEFAULT_FOLDER_ID) !== (folderId === ALL_FOLDER_ID ? DEFAULT_FOLDER_ID : folderId)) return false
      // 书架保持纯粹：默认隐藏首次蒸馏中且尚无可读正文的占位任务（统一在导轨与蒸馏队列管理）
      const isInitialProducing = !hasReadableContent(task)
        && !['SUCCESS', 'FAILED', 'SUBMISSION_UNKNOWN'].includes(task.status)
      if (!archived && filters.taskStatus !== 'pending' && isInitialProducing) return false
      return true
    }),
    [tasks, archived, folderId, assignments, filters.taskStatus],
  )
  const filteredTasks = useMemo(() => filterAndSortLibraryTasks(visibleTasks, entries, filters), [visibleTasks, entries, filters])
  const selectedIdSet = useMemo(() => new Set(selectedIds), [selectedIds])
  const noteRowVirtualizer = useVirtualizer({
    count: filteredTasks.length,
    getScrollElement: () => listScrollRef.current,
    estimateSize: () => 50,
    overscan: 10,
    gap: 2,
    initialRect: { width: 260, height: 600 },
    getItemKey: (index) => filteredTasks[index]?.id ?? index,
  })
  const filteredIds = useMemo(() => new Set(filteredTasks.map(task => task.id)), [filteredTasks])
  const selectedReadableIds = useMemo(() => filteredTasks.filter(task => selectedIds.includes(task.id) && hasReadableContent(task)).map(task => task.id), [filteredTasks, selectedIds])
  const selectedUpgradeableIds = useMemo(() => {
    return filteredTasks
      .filter(task => {
        if (!selectedIds.includes(task.id) || task.archived_at) return false
        const latest = noteVersions(task)[0]
        const structured = latest?.structured as { schema_version?: number; sections?: unknown[] } | undefined
        if (structured?.schema_version === 1 && Array.isArray(structured.sections) && structured.sections.length > 0) {
          return false
        }
        const hasTranscript = Boolean(task.transcript?.segments?.length)
        return hasReadableContent(task) || hasTranscript
      })
      .map(task => task.id)
  }, [filteredTasks, selectedIds])
  const settledSelectedIds = useMemo(() => filteredTasks.filter(task => selectedIdSet.has(task.id) && isSettled(task)).map(task => task.id), [filteredTasks, selectedIdSet])
  const overviewSources = useMemo(() => overviewSourceNotes(filteredTasks, selectedIds), [filteredTasks, selectedIds])
  const overviewProblem = overviewSelectionProblem(overviewSources.length)
  const overviewFolderId = overviewSources[0] ? (assignments[overviewSources[0].id] || DEFAULT_FOLDER_ID) : DEFAULT_FOLDER_ID
  const overviewTitle = defaultOverviewTitle(folders.find(folder => folder.id === overviewFolderId)?.name, overviewFolderId === DEFAULT_FOLDER_ID)
  const selectedUpgradeSkippedCount = Math.max(0, selectedIds.length - selectedUpgradeableIds.length)

  useEffect(() => {
    const dialog = upgradeDialogRef.current
    if (!dialog) return
    if (upgradeDialogOpen) {
      void loadEnabledModels()
      if (!upgradeModelKey) {
        const preferred = generationDefault && modelList.some(m => m.provider_id === generationDefault.provider_id && m.model_name === generationDefault.model_name)
          ? generationDefault
          : modelList[0]
        if (preferred) {
          setUpgradeModelKey(JSON.stringify([preferred.provider_id, preferred.model_name]))
        }
      }
      if (!dialog.open) dialog.showModal()
    } else if (dialog.open) {
      dialog.close()
    }
  }, [generationDefault, loadEnabledModels, modelList, upgradeDialogOpen, upgradeModelKey])

  const confirmBatchUpgrade = async () => {
    if (upgradeBusy || !selectedUpgradeableIds.length) return
    let providerId = ''
    let modelName = ''
    try {
      const parsed = JSON.parse(upgradeModelKey) as [string, string]
      providerId = parsed[0] || ''
      modelName = parsed[1] || ''
    } catch {
      const fallback = modelList[0]
      if (fallback) {
        providerId = fallback.provider_id
        modelName = fallback.model_name
      }
    }
    if (!providerId || !modelName) {
      toast.error('请先选择可用模型')
      return
    }
    setUpgradeBusy(true)
    try {
      const result = await batchUpgradeStructured({
        task_ids: selectedIds,
        provider_id: providerId,
        model_name: modelName,
      })
      void useDistillQueueStore.getState().refresh()
      setUpgradeDialogOpen(false)
      setSelectedIds([])
      if (result.enqueued.length > 0) {
        const skipTip = result.skipped.length > 0 ? `，跳过 ${result.skipped.length} 篇` : ''
        toast.success(`已将 ${result.enqueued.length} 篇旧笔记加入结构化升级队列${skipTip}`)
      } else {
        toast('所选笔记无需升级或缺少正文与字幕')
      }
    } catch (error) {
      const msg = (error as { msg?: string; message?: string })?.msg || (error as { message?: string })?.message || '批量升级提交失败'
      toast.error(msg)
    } finally {
      setUpgradeBusy(false)
    }
  }
  useEffect(() => { setSelectedIds([]); setMoveOpen(false) }, [archived, folderId, filters])
  useEffect(() => { setActionId(null) }, [archived, folderId, filters])
  useEffect(() => { setSelectedIds(current => current.filter(id => filteredIds.has(id))) }, [filteredIds])
  useEffect(() => { if (actionId && !filteredIds.has(actionId)) setActionId(null) }, [actionId, filteredIds])

  const batch = async (action: 'archive' | 'delete', ids: string[]) => {
    if (progress || !ids.length) return
    const onProgress = (done: number) => setProgress({ action, done, total: ids.length })
    onProgress(0)
    const { failed, reason } = await (action === 'delete' ? removeTasks(ids, onProgress) : setTasksArchived(ids, !archived, onProgress))
    setProgress(null)
    setConfirmIds([])
    const verb = action === 'delete' ? '彻底删除' : archived ? '恢复' : '归档'
    const done = ids.length - failed.length
    if (done) toast.success(ids.length > 1 ? `已${verb} ${done} 篇笔记` : `笔记已${verb}`)
    if (failed.length) {
      const moved = action === 'delete' && !archived && useTaskStore.getState().tasks.some(task => failed.includes(task.id) && task.archived_at)
      toast.error(`${failed.length} 篇未${verb}${moved ? '，已移入归档区' : ''}：${reason || '请稍后重试'}`)
    }
  }
  const updateMetadata = async (taskIds: string[], changes: Parameters<typeof updateEntries>[1], success: string) => {
    try { await updateEntries(taskIds, changes); toast.success(success) } catch (error) { console.error('更新笔记库信息失败', error); toast.error('保存失败，请稍后重试') }
  }
  const toggleSelected = (id: string) => setSelectedIds(current => current.includes(id) ? current.filter(value => value !== id) : [...current, id])
  const moveSelected = async (targetFolderId: string) => {
    if (!selectedIds.length || !foldersReady) return
    setMoveBusy(true)
    try { await moveTasks(selectedIds, targetFolderId); setSelectedIds([]); setMoveOpen(false); toast.success('笔记已移动') } catch (error) { console.error('移动笔记失败', error) } finally { setMoveBusy(false) }
  }
  const metadataTask = tasks.find(task => task.id === metadataId)
  const renamingTask = tasks.find(task => task.id === renameId)
  const exportTask = tasks.find(task => task.id === exportId)
  const detailsTask = tasks.find(task => task.id === detailsId)
  const detailsVersion = detailsTask ? noteVersions(detailsTask)[0] : undefined
  const openFolder = async (id: string) => {
    if (!isTauri() || openingFolderId) return
    setOpeningFolderId(id)
    try { await invoke('open_note_folder', { taskId: id }) } catch (error) { toast.error(`无法打开教程文件夹：${String(error)}`) } finally { setOpeningFolderId(null) }
  }
  const settledTitle = settledSelectedIds.length < selectedIds.length ? `${selectedIds.length - settledSelectedIds.length} 篇正在生成，不会处理` : undefined
  const hasActiveFilters = Boolean(filters.search || filters.favoriteOnly || filters.learningStatus !== 'all' || filters.taskStatus !== 'all')
  const libraryReady = libraryLoadState === 'ready' && !libraryMutating

  return <div className="flex h-full min-h-0 flex-col gap-1.5">
    <LibrarySearch
      onSelect={onSelect}
      trailing={!searching ? (
        <button
          type="button"
          className={cn('library-filter-toggle', filtersOpen && 'is-open')}
          aria-expanded={filtersOpen}
          aria-controls="library-filter-drawer"
          aria-label="筛选与排序"
          title="筛选与排序"
          onClick={() => setFiltersOpen(open => !open)}
        >
          <AnimatedFilterSlidersIcon open={filtersOpen} className="h-3.5 w-3.5" />
          <span className="library-filter-dot" data-active={hasActiveFilters} aria-hidden={!hasActiveFilters} />
        </button>
      ) : undefined}
    />
    {!searching && <>
    <div
      id="library-filter-drawer"
      className={cn('library-filter-collapse shrink-0', filtersOpen && 'is-open')}
      aria-hidden={!filtersOpen}
      inert={!filtersOpen}
    >
      <div className="library-filter-clip">
        <div className="library-filter-panel">
          <ChoiceSelect label="阅读状态筛选" className="choice-compact" menuClassName="choice-menu-compact" disabled={!libraryReady} value={filters.learningStatus} onChange={value => setFilters(current => ({ ...current, learningStatus: value as LibraryFilters['learningStatus'] }))} options={[{ value: 'all', label: '全部阅读' }, { value: 'unread', label: readingLabels.unread }, { value: 'learning', label: readingLabels.learning }, { value: 'done', label: readingLabels.done }]} />
          <ChoiceSelect label="任务状态筛选" className="choice-compact" menuClassName="choice-menu-compact" value={filters.taskStatus} onChange={value => setFilters(current => ({ ...current, taskStatus: value as LibraryFilters['taskStatus'] }))} options={[{ value: 'all', label: '全部任务' }, { value: 'complete', label: '生成完成' }, { value: 'pending', label: '进行中' }, { value: 'failed', label: '失败' }]} />
          <ChoiceSelect label="排序" className="choice-compact" menuClassName="choice-menu-compact" value={filters.sort} onChange={value => setFilters(current => ({ ...current, sort: value as LibraryFilters['sort'] }))} options={[{ value: 'newest', label: '最新' }, { value: 'oldest', label: '最旧' }, { value: 'title', label: '标题' }]} />
          <Button type="button" size="sm" className="h-7 px-2 text-xs" variant={filters.favoriteOnly ? 'default' : 'outline'} disabled={!libraryReady} aria-pressed={filters.favoriteOnly} title="只看收藏" onClick={() => setFilters(current => ({ ...current, favoriteOnly: !current.favoriteOnly }))}><Star className={cn('library-filter-star h-3 w-3', filters.favoriteOnly && 'is-active')} />收藏</Button>
          {hasActiveFilters && <Button type="button" size="sm" className="h-7 w-7 p-0" variant="ghost" title="清空筛选" aria-label="清空筛选" onClick={() => setFilters(defaultLibraryFilters)}><X className="h-3.5 w-3.5" /></Button>}
        </div>
      </div>
    </div>
    <div className="flex shrink-0 flex-wrap items-center gap-1.5 px-1.5 text-[11px] text-muted-foreground">
      <span className="mr-auto">{filteredTasks.length} 篇{selectedIds.length > 0 && ` · 已选 ${selectedIds.length}`}</span>
      {libraryLoadState === 'error' && <span className="flex w-full items-center gap-1 text-destructive">{libraryError}<Button size="sm" className="h-6 px-2 text-xs" variant="outline" disabled={libraryMutating} onClick={() => void loadLibrary().catch(() => undefined)}>重试</Button></span>}
      {filteredTasks.length > 0 && <Button type="button" size="sm" className="h-7 px-2 text-[11px]" variant="ghost" onClick={selectedIds.length === filteredTasks.length ? () => setSelectedIds([]) : () => setSelectedIds(filteredTasks.map(task => task.id))}>{selectedIds.length === filteredTasks.length ? '取消全选' : '全选'}</Button>}
    </div>
    <div ref={listScrollRef} className="min-h-0 flex-1 overflow-y-auto overscroll-contain">
    {filteredTasks.length === 0 ? <div className="py-6 text-center"><p className="text-xs text-muted-foreground">{hasActiveFilters ? '没有匹配的笔记' : archived ? '归档区暂无笔记' : '此文件夹暂无笔记'}</p></div> : (
      <div className="relative w-full" style={{ height: `${noteRowVirtualizer.getTotalSize()}px` }}>
        {noteRowVirtualizer.getVirtualItems().map((virtualRow) => {
          const task = filteredTasks[virtualRow.index]
          if (!task) return null
          const entry = entries[task.id] || defaultLibraryEntry()
          const title = generationTitle(task)
          const isSelected = selectedIdSet.has(task.id)
          return (
            <div
              key={virtualRow.key}
              data-index={virtualRow.index}
              ref={noteRowVirtualizer.measureElement}
              className="absolute left-0 top-0 w-full"
              style={{ transform: `translateY(${virtualRow.start}px)` }}
            >
              <div data-note-current={selectedId === task.id} onContextMenu={event => { event.preventDefault(); setActionPoint({ x: event.clientX, y: event.clientY }); setActionId(task.id) }} className={cn('group relative rounded-[10px] px-2 py-1.5 transition-[background-color,box-shadow] duration-150 hover:bg-[var(--surface-hover)]', selectedId === task.id && 'note-row-current')}>
                <div className="flex min-w-0 items-center gap-1.5">
                  <button type="button" aria-label={`${isSelected ? '取消选择' : '选择'}：${title}`} aria-pressed={isSelected} className="relative z-[1] shrink-0 rounded p-0.5 text-muted-foreground opacity-0 group-hover:opacity-100 group-focus-within:opacity-100 focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring data-[selected=true]:opacity-100" data-selected={isSelected} onClick={() => toggleSelected(task.id)}>{isSelected ? <CheckSquare className="h-3.5 w-3.5 text-primary" /> : <Square className="h-3.5 w-3.5" />}</button>
                  <button type="button" data-note-select title={title} aria-current={selectedId === task.id ? 'true' : undefined} onClick={() => { setPendingId(task.id === openedId ? null : task.id); if (task.id === openedId) onSelect(task.id) }} className="min-w-0 flex-1 rounded py-0.5 pr-7 text-left after:absolute after:inset-0 after:rounded-[10px] after:content-[''] focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring">
                    <span className="flex items-center gap-1.5">
                      <span className="min-w-0 truncate text-xs font-medium text-foreground">{title}</span>
                      {activeQueueTaskIds.has(task.id) && (
                        <span className="note-row-distilling-dot" title="后台更新中" aria-label="后台更新中" />
                      )}
                    </span>
                    <span className="mt-0.5 flex items-center gap-1.5 text-[11px] text-muted-foreground">
                      <span className={cn(task.status === 'FAILED' && 'text-destructive', !['SUCCESS', 'FAILED'].includes(task.status) && 'text-primary font-medium')}>{generationStatusLabel(task)}</span>
                      {hasReadableContent(task) && <><span>·</span><span>{readingLabels[entry.learning_status]}</span></>}
                      {entry.favorite && <Star aria-label="已收藏" className="h-2.5 w-2.5 fill-current" />}
                      {entry.pinned && <Pin aria-label="已置顶" className="h-2.5 w-2.5" />}
                    </span>
                  </button>
                </div>
                <NoteActionsPopover title={title} open={actionId === task.id} point={actionPoint} onOpenChange={open => { setActionPoint(undefined); setActionId(open ? task.id : null) }} actions={[
                  { label: entry.favorite ? '取消收藏' : '收藏', icon: <Star />, pressed: entry.favorite, disabled: !libraryReady, onSelect: () => void updateMetadata([task.id], { favorite: !entry.favorite }, entry.favorite ? '已取消收藏' : '已收藏') },
                  { label: entry.pinned ? '取消置顶' : '置顶', icon: <Pin />, pressed: entry.pinned, disabled: !libraryReady, onSelect: () => void updateMetadata([task.id], { pinned: !entry.pinned }, entry.pinned ? '已取消置顶' : '已置顶') },
                  { label: '重命名', icon: <Type />, disabled: task.status !== 'SUCCESS', onSelect: () => setRenameId(task.id) },
                  { label: '标签备注', icon: <Pencil />, disabled: !libraryReady, onSelect: () => setMetadataId(task.id) },
                  { label: '移动', icon: <FolderInput />, disabled: !foldersReady, onSelect: () => { setSelectedIds([task.id]); setMoveOpen(true) } },
                  { label: '打开文件夹', icon: <FolderOpen />, disabled: !isTauri() || Boolean(openingFolderId), description: !isTauri() ? '仅桌面版可打开本地教程文件夹' : '在文件资源管理器中打开该笔记的教程目录', onSelect: () => void openFolder(task.id) },
                  { label: '导出', icon: <Download />, disabled: !hasReadableContent(task), description: !hasReadableContent(task) ? '暂无可导出的正文' : '选择该笔记的版本并导出 Markdown', onSelect: () => setExportId(task.id) },
                  { label: ['FAILED', 'SUBMISSION_UNKNOWN'].includes(task.status) ? '诊断与恢复' : '生成详情', icon: <Info />, onSelect: () => setDetailsId(task.id) },
                  { label: archived ? '恢复' : '归档', icon: archived ? <RotateCcw /> : <Archive />, disabled: Boolean(progress) || !isSettled(task), onSelect: () => void batch('archive', [task.id]) },
                ]} deleteAction={{ label: '彻底删除', icon: <Trash2 />, destructive: true, disabled: Boolean(progress) || !isSettled(task), onSelect: () => setConfirmIds([task.id]) }} />
              </div>
            </div>
          )
        })}
      </div>
    )}
    </div>
    {selectedIds.length > 0 && (
      // 放在列表下方：勾选第一篇时，上面的行不会跟着下移
      <div role="group" aria-label="批量操作" className="note-batch-bar">
        <Button type="button" size="sm" variant="outline" disabled={!foldersReady} onClick={() => setMoveOpen(true)}>移动</Button>
        <Button type="button" size="sm" variant="outline" disabled={Boolean(progress) || !settledSelectedIds.length} title={settledTitle} onClick={() => void batch('archive', settledSelectedIds)}>{progress?.action === 'archive' ? `${progress.done}/${progress.total}` : archived ? '恢复' : '归档'}</Button>
        <Button type="button" size="sm" variant="outline" className="is-destructive" disabled={Boolean(progress) || !settledSelectedIds.length} title={settledTitle} onClick={() => setConfirmIds(settledSelectedIds)}>彻底删除</Button>
        <ChoiceSelect label="批量阅读状态" className="choice-compact" menuClassName="choice-menu-compact" title={selectedReadableIds.length ? '仅更新选中且有正文的笔记' : '选中的任务暂无正文，不能设置阅读状态'} disabled={!libraryReady || !selectedReadableIds.length} value="" displayValue="阅读状态" onChange={value => { if (value && selectedReadableIds.length) void updateMetadata(selectedReadableIds, { learning_status: value as LearningStatus }, '阅读状态已更新') }} options={[{ value: 'unread', label: readingLabels.unread }, { value: 'learning', label: readingLabels.learning }, { value: 'done', label: readingLabels.done }]} />
        {!archived && <>
          <Button type="button" size="sm" variant="outline" disabled={!selectedUpgradeableIds.length} title={selectedUpgradeableIds.length ? `批量升级 ${selectedUpgradeableIds.length} 篇旧笔记为结构化版本` : '所选笔记已是结构化版本或暂无可用正文'} onClick={() => setUpgradeDialogOpen(true)}>升级结构化</Button>
          <Button type="button" size="sm" variant="outline" disabled={Boolean(overviewProblem)} title={overviewProblem || `用 ${overviewSources.length} 篇笔记生成一篇课程总览`} onClick={() => setOverviewOpen(true)}>课程总览</Button>
        </>}
        {selectedReadableIds.length !== selectedIds.length && <span className="note-batch-hint">{selectedReadableIds.length ? `阅读状态仅应用于 ${selectedReadableIds.length} 篇有正文笔记` : '选中的任务暂无正文，不能设置阅读状态'}</span>}
      </div>
    )}
    </>}
    {moveOpen && (
      <Suspense fallback={null}>
        <MoveNotesDialog open={moveOpen} folders={folders} count={selectedIds.length} busy={moveBusy} onOpenChange={open => { if (!moveBusy) setMoveOpen(open) }} onMove={target => void moveSelected(target)} />
      </Suspense>
    )}
    {overviewOpen && (
      <Suspense fallback={null}>
        <CollectionOverviewDialog open={overviewOpen} noteIds={overviewSources.map(task => task.id)} defaultTitle={overviewTitle} onOpenChange={setOverviewOpen} onSubmitted={() => { setOverviewOpen(false); setSelectedIds([]) }} />
      </Suspense>
    )}
    {exportTask && (
      <Suspense fallback={null}>
        <NoteExportDialog key={exportTask.id} task={exportTask} onClose={() => setExportId(null)} />
      </Suspense>
    )}
    {detailsTask && (
      <Suspense fallback={null}>
        <GenerationDetailsDialog key={`${detailsTask.id}:${detailsVersion?.ver_id || ''}`} taskId={detailsTask.id} noteTitle={generationTitle(detailsTask)} versionId={detailsVersion?.ver_id || ''} modelName={detailsVersion?.model_name || detailsTask.formData?.model_name || ''} initialTab={['FAILED', 'SUBMISSION_UNKNOWN'].includes(detailsTask.status) ? 'diagnostics' : 'overview'} allowComparison={detailsTask.status === 'SUCCESS' && Boolean(detailsVersion)} pollGenerationRuns={!['SUCCESS', 'FAILED'].includes(detailsTask.status)} onClose={() => setDetailsId(null)} />
      </Suspense>
    )}
    {renamingTask && (
      <Suspense fallback={null}>
        <RenameNoteDialog
          task={renamingTask}
          busy={renameBusy}
          onClose={() => setRenameId(null)}
          onRename={name => { setRenameBusy(true); void renameTask(renamingTask.id, name).then(() => { toast.success('已重命名'); setRenameId(null) }).catch(error => { console.error('重命名失败', error) }).finally(() => setRenameBusy(false)) }}
          onReset={() => { setRenameBusy(true); void resetTaskName(renamingTask.id).then(() => { toast.success('已恢复自动命名'); setRenameId(null) }).catch(error => { console.error('自动命名失败', error) }).finally(() => setRenameBusy(false)) }}
        />
      </Suspense>
    )}
    {metadataTask && (
      <Suspense fallback={null}>
        <LibraryMetadataDialog open={Boolean(metadataId)} title={noteTitle(metadataTask)} entry={entries[metadataTask.id] || defaultLibraryEntry()} busy={metadataBusy} showReadingStatus={hasReadableContent(metadataTask)} onOpenChange={open => { if (!open && !metadataBusy) setMetadataId(null) }} onSave={changes => { setMetadataBusy(true); void updateEntries([metadataTask.id], changes).then(() => { toast.success('笔记信息已保存'); setMetadataId(null) }).catch(error => { console.error('保存笔记信息失败', error); toast.error('保存失败，请稍后重试') }).finally(() => setMetadataBusy(false)) }} />
      </Suspense>
    )}
    <dialog
      ref={upgradeDialogRef}
      className="batch-upgrade-dialog"
      aria-labelledby={upgradeDialogTitleId}
      onCancel={event => {
        if (upgradeBusy) {
          event.preventDefault()
          return
        }
        setUpgradeDialogOpen(false)
      }}
      onClose={event => {
        event.currentTarget.returnValue = ''
        setUpgradeDialogOpen(false)
      }}
    >
      <div className="batch-upgrade-dialog-inner">
        <div className="batch-upgrade-dialog-head">
          <h2 id={upgradeDialogTitleId} className="batch-upgrade-dialog-title">
            <Sparkles className="h-4 w-4 text-primary" aria-hidden="true" />
            <span>批量升级结构化笔记</span>
          </h2>
          <button
            type="button"
            className="collection-close-btn"
            aria-label="关闭弹窗"
            disabled={upgradeBusy}
            onClick={() => setUpgradeDialogOpen(false)}
          >
            <X className="h-3.5 w-3.5" aria-hidden="true" />
          </button>
        </div>
        <p className="batch-upgrade-dialog-desc">
          将为选中的 <strong>{selectedUpgradeableIds.length}</strong> 篇旧笔记生成全新结构化版本（保留原有历史版本不覆盖）
          {selectedUpgradeSkippedCount > 0 ? `，自动跳过 ${selectedUpgradeSkippedCount} 篇已结构化或无正文的条目。` : '。'}
        </p>
        <div className="batch-upgrade-dialog-field">
          <label className="batch-upgrade-dialog-label" htmlFor="batch-upgrade-model-select">
            升级所用模型
          </label>
          <select
            id="batch-upgrade-model-select"
            className="batch-upgrade-dialog-select"
            disabled={upgradeBusy || !modelList.length}
            value={upgradeModelKey}
            onChange={event => setUpgradeModelKey(event.target.value)}
          >
            {modelList.length === 0 ? (
              <option value="">暂无可用模型</option>
            ) : (
              modelList.map(model => (
                <option
                  key={`${model.provider_id}:${model.model_name}`}
                  value={JSON.stringify([model.provider_id, model.model_name])}
                >
                  {modelDisplayName(model)}
                </option>
              ))
            )}
          </select>
        </div>
        <p className="batch-upgrade-dialog-notice">
          费用提示：本次操作将对 {selectedUpgradeableIds.length} 篇笔记分别发起模型调用并按实际用量计费；任务会进入后台蒸馏队列，单篇失败不影响其他笔记。
        </p>
        <div className="batch-upgrade-dialog-actions">
          <Button
            type="button"
            variant="outline"
            autoFocus
            disabled={upgradeBusy}
            onClick={() => setUpgradeDialogOpen(false)}
          >
            取消
          </Button>
          <Button
            type="button"
            disabled={upgradeBusy || !selectedUpgradeableIds.length || !modelList.length}
            onClick={() => void confirmBatchUpgrade()}
          >
            {upgradeBusy ? '正在入队…' : `确认升级 (${selectedUpgradeableIds.length} 篇)`}
          </Button>
        </div>
      </div>
    </dialog>
    <Dialog open={confirmIds.length > 0} onOpenChange={open => { if (!open && !progress) setConfirmIds([]) }}>
      <DialogContent onEscapeKeyDown={event => { if (progress) event.preventDefault() }} onPointerDownOutside={event => { if (progress) event.preventDefault() }}>
        <DialogHeader>
          <DialogTitle>彻底删除{confirmIds.length > 1 ? ` ${confirmIds.length} 篇` : ''}笔记？</DialogTitle>
          <DialogDescription>将永久删除{confirmIds.slice(0, 3).map(id => `《${noteTitle(tasks.find(task => task.id === id))}》`).join('')}{confirmIds.length > 3 ? `等 ${confirmIds.length} 篇` : ''}的笔记、历史版本、配图及关联记录，不可恢复。不会删除原始视频和共享音视频缓存。</DialogDescription>
        </DialogHeader>
        <DialogFooter>
          <Button variant="outline" disabled={Boolean(progress)} onClick={() => setConfirmIds([])}>取消</Button>
          <Button variant="destructive" disabled={Boolean(progress)} onClick={() => void batch('delete', confirmIds)}>{progress ? `删除中${progress.total > 1 ? ` ${progress.done}/${progress.total}` : ''}…` : '彻底删除'}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  </div>
}

export default NoteHistory
