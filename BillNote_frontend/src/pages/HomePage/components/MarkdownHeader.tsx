'use client'

import { AlignLeft, Clock3, Download, Info, Loader2, MessageSquare, SlidersHorizontal, TriangleAlert, Type } from 'lucide-react'
import { Select, SelectContent, SelectItem, SelectTrigger } from '@/components/ui/select'
import { Badge } from '@/components/ui/badge'
import Segmented from '@/components/ui/segmented'
import { formatVersionLabel } from '@/utils/versionLabel'
import { lazy, Suspense, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { useTaskStore } from '@/store/taskStore'
import { hasReadableContent } from '@/utils/readingStatus'
import { ReaderToolbarContext, useToolbarFocusGroup, useWorkspaceTopbar } from '@/layouts/WorkspaceTopbarContext'
import NoteActionsPopover, { type NoteAction } from './NoteActionsPopover'
import '@/layouts/topbar.css'

const GenerationDetailsDialog = lazy(() => import('./GenerationDetailsDialog'))
const NoteExportDialog = lazy(() => import('./NoteExportDialog'))
const RenameNoteDialog = lazy(() => import('./RenameNoteDialog'))

interface VersionNote {
  ver_id: string
  content?: string
  structured?: unknown
  model_name?: string
  style?: string
  created_at?: string
}

interface NoteHeaderProps {
  currentTask?: {
    id: string
    markdown: VersionNote[] | string
    archived_at?: string | null
  } | null
  isMultiVersion: boolean
  currentVerId: string
  setCurrentVerId: (id: string) => void
  modelName: string
  title?: string
  hasReadableBody?: boolean
  hasAnyReadableVersion?: boolean
  canUseMindmap?: boolean
  canUseTranscript?: boolean
  canUseChat?: boolean
  showTranscribe: boolean
  setShowTranscribe: (show: boolean) => void
  showChat?: false | 'half' | 'full'
  setShowChat?: (mode: false | 'half' | 'full') => void
  viewMode: 'map' | 'preview'
  setViewMode: (mode: 'map' | 'preview') => void
  /** 编辑时替换“正文 / 思维导图” */
  editControls?: ReactNode
  readerActions?: ReactNode
  /** 只在当前笔记适用时才出现的菜单项 */
  extraActions?: NoteAction[]
  children?: ReactNode
}

export function MarkdownHeader({
  currentTask,
  isMultiVersion,
  currentVerId,
  setCurrentVerId,
  modelName,
  title,
  hasReadableBody = true,
  hasAnyReadableVersion,
  canUseMindmap,
  canUseTranscript = true,
  canUseChat = true,
  showTranscribe,
  setShowTranscribe,
  showChat,
  setShowChat,
  viewMode,
  setViewMode,
  editControls,
  readerActions,
  extraActions = [],
  children,
}: NoteHeaderProps) {
  const workspaceTopbar = useWorkspaceTopbar()
  const task = useTaskStore(state => state.tasks.find(item => item.id === currentTask?.id))
  const [diagnosticsId, setDiagnosticsId] = useState<string | null>(null)
  const [menuOpen, setMenuOpen] = useState(false)
  const [menuDialog, setMenuDialog] = useState<'export' | 'rename' | null>(null)
  const [statusSlot, setStatusSlot] = useState<HTMLDivElement | null>(null)
  const [toolbarSlot, setToolbarSlot] = useState<HTMLDivElement | null>(null)
  const expectReaderToolbar = Boolean(hasReadableBody && viewMode === 'preview')
  const [hasReaderToolbar, setHasReaderToolbar] = useState(expectReaderToolbar)
  const toolbarRef = useRef<HTMLDivElement | null>(null)

  const effectiveHasAnyReadable = hasAnyReadableVersion ?? hasReadableContent(task ?? currentTask)
  const mindmapEnabled = canUseMindmap ?? hasReadableBody
  const failed = task?.status === 'FAILED'
  const submissionUnknown = task?.status === 'SUBMISSION_UNKNOWN'
  const needsRecovery = failed || submissionUnknown
  const runningInBackground = Boolean(task && task.status !== 'SUCCESS' && !failed && !submissionUnknown)
  const showCompactStatusPill = Boolean(effectiveHasAnyReadable && task && task.status !== 'SUCCESS')

  const portalActive = !workspaceTopbar || workspaceTopbar.active

  useLayoutEffect(() => {
    if (!workspaceTopbar) return
    workspaceTopbar.setHasTopbarOwner(portalActive)
    return () => workspaceTopbar.setHasTopbarOwner(false)
  }, [workspaceTopbar, portalActive])

  useToolbarFocusGroup(toolbarRef, Boolean(portalActive && (!workspaceTopbar || workspaceTopbar.rightSlot)))

  const readerToolbarCtx = useMemo(
    () => ({ statusSlot, toolbarSlot, setHasReaderToolbar }),
    [statusSlot, toolbarSlot],
  )

  const versions: VersionNote[] = Array.isArray(currentTask?.markdown)
    ? currentTask.markdown
    : []
  const versionIndex = Math.max(0, versions.findIndex(v => v.ver_id === currentVerId))
  // 第一次保存会让版本从一个变成两个。编辑中不插入版本选择，否则工具栏位移，按下“完成”再松开时已不在按钮上。
  const multipleVersions = isMultiVersion && versions.length > 1
  const editing = Boolean(editControls)
  const [versionsBeforeEdit, setVersionsBeforeEdit] = useState(multipleVersions)
  if (!editing && versionsBeforeEdit !== multipleVersions) setVersionsBeforeEdit(multipleVersions)
  const showVersions = multipleVersions && (!editing || versionsBeforeEdit)

  const leftControls = (
    <>
      {currentTask?.archived_at && <Badge variant="outline" className="shrink-0">已归档</Badge>}
      {showVersions && (
        <Select value={currentVerId} onValueChange={setCurrentVerId}>
          <SelectTrigger className="note-version-trigger" aria-label="笔记版本" title={formatVersionLabel(versions[versionIndex], versionIndex, versions.length)}>
            <span className="truncate">{formatVersionLabel(versions[versionIndex], versionIndex, versions.length)}</span>
          </SelectTrigger>
          <SelectContent>
            {versions.map((v, index) => (
              <SelectItem key={v.ver_id} value={v.ver_id}>
                <span className="flex flex-col gap-0.5">
                  <span>{formatVersionLabel(v, index, versions.length)}</span>
                  {v.model_name && <span className="text-[11px] text-muted-foreground">{v.model_name}</span>}
                </span>
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      )}
      <div ref={setStatusSlot} className="workspace-topbar-status" data-expect-status={expectReaderToolbar ? 'true' : undefined} />
      {showCompactStatusPill && task && (
        failed ? (
          <button
            type="button"
            className="workspace-topbar-status-pill is-failed"
            aria-label={task.cancelled ? '已取消生成，诊断与恢复' : '本次生成未完成，诊断与恢复'}
            title={task.cancelled ? '已取消生成 · 诊断与恢复' : '本次生成未完成 · 诊断与恢复'}
            onClick={() => setDiagnosticsId(task.id)}
          >
            <TriangleAlert className="h-3.5 w-3.5 shrink-0" strokeWidth={1.85} aria-hidden="true" />
            <span className="topbar-pill-label">
              <span className="topbar-pill-extra">{task.cancelled ? '已取消 · ' : '生成未完成 · '}</span>
              <span>恢复</span>
            </span>
          </button>
        ) : submissionUnknown ? (
          <button
            type="button"
            className="workspace-topbar-status-pill is-pending"
            aria-label="提交结果待确认，诊断与恢复"
            title="提交结果待确认 · 诊断与恢复"
            onClick={() => setDiagnosticsId(task.id)}
          >
            <Clock3 className="h-3.5 w-3.5 shrink-0" strokeWidth={1.85} aria-hidden="true" />
            <span className="topbar-pill-label">
              <span className="topbar-pill-extra">提交</span>
              <span>待确认</span>
            </span>
          </button>
        ) : (
          <button
            type="button"
            className="workspace-topbar-status-pill is-running"
            aria-label="正在后台重新生成，查看进度与详情"
            title="正在后台重新生成 · 查看进度或取消"
            onClick={() => setDiagnosticsId(task.id)}
          >
            <Loader2 className="h-3.5 w-3.5 shrink-0 generation-spin" strokeWidth={1.85} aria-hidden="true" />
            <span className="topbar-pill-label">生成中…</span>
          </button>
        )
      )}
    </>
  )

  const rightToolbar = (
    <div
      ref={toolbarRef}
      role="toolbar"
      {...({ focusgroup: 'toolbar wrap' } as Record<string, string>)}
      aria-label="阅读工具栏"
      className="workspace-topbar-toolbar"
    >
      {editControls || (
        <Segmented
          label="正文与思维导图"
          className="topbar-mode"
          value={viewMode}
          onChange={setViewMode}
          options={[
            { value: 'preview', label: '正文', disabled: !hasReadableBody },
            { value: 'map', label: <span><span className="topbar-mode-extra">思维</span>导图</span>, ariaLabel: '思维导图', title: mindmapEnabled ? undefined : '暂无可读正文', disabled: !mindmapEnabled },
          ]}
        />
      )}
      <span className="topbar-sep" aria-hidden="true" />
      <div role="group" aria-label="阅读控制" className="workspace-topbar-group">
        {readerActions}
        {/* 导图视图里没有字号设置，留一个禁用按钮占位，切换视图时其他按钮不移动 */}
        {!hasReaderToolbar && (
          <button type="button" disabled className="workspace-topbar-btn" aria-label="阅读显示设置" title="字号与宽度">
            <Type className="h-4 w-4" aria-hidden="true" />
          </button>
        )}
        <div ref={setToolbarSlot} className="topbar-display-slot" hidden={!hasReaderToolbar} />
      </div>
      <span className="topbar-sep" aria-hidden="true" />
      <div role="group" aria-label="侧边面板" className="workspace-topbar-group">
        <button
          type="button"
          disabled={!canUseTranscript}
          onClick={() => {
            if (!canUseTranscript) return
            setShowTranscribe(!showTranscribe)
          }}
          className="workspace-topbar-btn"
          aria-pressed={canUseTranscript && showTranscribe}
          title={canUseTranscript ? '原文参照' : '暂无可读原文'}
          aria-label="原文参照"
        >
          <AlignLeft className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
          <span className="topbar-btn-label">原文</span>
        </button>
        {setShowChat && (
          <button
            type="button"
            disabled={!canUseChat}
            onClick={() => {
              if (!canUseChat) return
              setShowChat(showChat ? false : 'half')
            }}
            className="workspace-topbar-btn"
            aria-pressed={canUseChat && Boolean(showChat)}
            title={canUseChat ? 'AI 问答（Ctrl+.）' : '暂无可用于问答的内容'}
            aria-label="AI 问答"
          >
            <MessageSquare className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
            <span className="topbar-btn-label">问答</span>
          </button>
        )}
      </div>
      <span className="topbar-sep" aria-hidden="true" />
      <NoteActionsPopover
        title={title || '笔记'}
        open={menuOpen}
        onOpenChange={setMenuOpen}
        triggerClassName="workspace-topbar-btn"
        singleColumn
        actions={[
          ...(workspaceTopbar?.onConfigure ? [{ label: '生成设置', icon: <SlidersHorizontal />, onSelect: workspaceTopbar.onConfigure }] : []),
          { label: needsRecovery ? '诊断与恢复' : '生成详情', icon: <Info />, disabled: !task, onSelect: () => setDiagnosticsId(task?.id ?? null) },
          { label: '导出', icon: <Download />, disabled: !effectiveHasAnyReadable, onSelect: () => setMenuDialog('export') },
          { label: '重命名', icon: <Type />, disabled: task?.status !== 'SUCCESS', onSelect: () => setMenuDialog('rename') },
          ...extraActions,
        ]}
      />
    </div>
  )

  return (
    <ReaderToolbarContext.Provider value={readerToolbarCtx}>
      {workspaceTopbar ? (
        portalActive ? (
          <>
            {workspaceTopbar.leftSlot && createPortal(leftControls, workspaceTopbar.leftSlot)}
            {workspaceTopbar.rightSlot && createPortal(rightToolbar, workspaceTopbar.rightSlot)}
          </>
        ) : null
      ) : (
        <header className="workspace-topbar workspace-topbar--standalone">
          {title && <div className="workspace-tab" title={title}><span>{title}</span></div>}
          <div className="workspace-topbar-left">{leftControls}</div>
          <div className="workspace-topbar-right">{rightToolbar}</div>
        </header>
      )}
      {children}
      {task && menuDialog && (
        <Suspense fallback={null}>
          {menuDialog === 'export'
            ? <NoteExportDialog task={task} initialVersionId={currentVerId} onClose={() => setMenuDialog(null)} />
            : <RenameNoteDialog task={task} onClose={() => setMenuDialog(null)} />}
        </Suspense>
      )}
      {task && diagnosticsId === task.id && (
        <Suspense fallback={<p role="status">读取诊断…</p>}>
          <GenerationDetailsDialog
            key={task.id}
            taskId={task.id}
            versionId={currentVerId}
            modelName={task.formData?.model_name || modelName}
            noteTitle={title}
            initialTab={needsRecovery ? 'diagnostics' : 'overview'}
            pollGenerationRuns={runningInBackground}
            allowComparison={task.status === 'SUCCESS'}
            onClose={() => setDiagnosticsId(null)}
          />
        </Suspense>
      )}
    </ReaderToolbarContext.Provider>
  )
}
