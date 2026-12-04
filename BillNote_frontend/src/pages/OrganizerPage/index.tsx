import { shouldSendMessage, sendShortcutLabel } from '@/utils/sendShortcut'
import { scrollMotion } from '@/utils/motion'
import { useInterfaceStore } from '@/store/interfaceStore'
import { useCallback, useEffect, useRef, useState } from 'react'
import { ArrowUp, Check, Loader2, Plus, RefreshCw, RotateCcw, X } from 'lucide-react'
import PurposeModelPicker from '@/components/PurposeModelPicker'
import ChoiceSelect from '@/components/ChoiceSelect'
import OrganizerRetentionDialog from '@/components/OrganizerRetentionDialog'
import AIControls from '@/components/AIControls'
import { usePurposeModelStore } from '@/store/purposeModelStore'
import { useOrganizerStore, type OrganizerMessage } from '@/store/organizerStore'
import { useTaskStore } from '@/store/taskStore'
import { useFolderStore } from '@/store/folderStore'
import { useLibraryStore } from '@/store/libraryStore'
import { getNoteFolders } from '@/services/noteFolders'
import { listNotes } from '@/services/note'
import type { OrganizerOperation, OrganizerPlan, OrganizerSession } from '@/services/organizer'
import './organizer.css'
import SlashCommandMenu from '@/components/SlashCommandMenu'
import { useCompactCommand } from '@/hooks/useCompactCommand'
import { settingsForModel, requestEffortChoices } from '@/utils/aiSettings'
import { useComposerTextarea } from '@/hooks/useComposerTextarea'
import SourceList from '@/components/SourceList'
import { useEffectiveProviderProtocol } from '@/hooks/useEffectiveProviderProtocol'
import { useModelCapabilities } from '@/hooks/useModelCapabilities'
import { webSearchState } from '@/utils/webSearch'
import { useModelWebSearchSettings } from '@/hooks/useModelWebSearchSettings'
import useModelContext from '@/hooks/useModelContext'
import WorkProgress from '@/components/WorkProgress'
import AssistantMarkdown from './AssistantMarkdown'

const actionNames: Record<OrganizerOperation['type'], string> = {
  create_folder: '创建文件夹',
  rename_folder: '重命名文件夹',
  move_notes: '移动笔记',
  set_tags: '设置标签',
  archive: '归档笔记',
  restore: '恢复笔记',
}

const suggestions = [
  '对比我笔记里同一主题的不同做法',
  '搜几个最新的 Python 异步编程实战视频',
  '梳理我库里这个主题的学习顺序与要点',
  '读一下最近的笔记，帮我按主题整理文件夹和标签',
]

function formatSessionOption(session: OrganizerSession): string {
  const firstPrompt = session.history.find(item => item.role === 'user')?.content.replace(/\s+/g, ' ').trim().slice(0, 22) || '新对话'
  const stamp = new Date(session.updated_at * 1000).toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
  const badge = session.status === 'awaiting_approval'
    ? ' [待确认]'
    : session.status === 'interrupted'
      ? ' [已中断]'
      : session.status === 'planning'
        ? ' [处理中]'
        : ''
  return `${firstPrompt}${badge} · ${stamp}`
}

export default function OrganizerPage() {
  const state = useOrganizerStore()
  const sendKey = useInterfaceStore(current => current.sendKey)
  const defaultModel = usePurposeModelStore(current => current.defaults.organizer)
  const model = state.modelOverridden ? state.model : defaultModel
  const tasks = useTaskStore(current => current.tasks)
  const folders = useFolderStore(current => current.folders)
  const loadFolders = useFolderStore(current => current.loadFolders)
  const loadLibrary = useLibraryStore(current => current.loadLibrary)
  const [catalogError, setCatalogError] = useState<string | null>(null)
  const [catalogLoading, setCatalogLoading] = useState(true)
  const { setControls } = state
  const protocol = useEffectiveProviderProtocol(model?.provider_id)
  const { capabilities } = useModelCapabilities(model?.provider_id, model?.model_name, protocol)
  const controls = useModelWebSearchSettings(model, state.controls, true, capabilities?.external_search_available)
  const { budget: contextBudget } = useModelContext(model?.provider_id, model?.model_name)
  const composer = useComposerTextarea(state.draft, 54)
  const bottom = useRef<HTMLDivElement>(null)
  const busy = Boolean(state.busy) || state.session?.status === 'executing' || state.session?.status === 'undoing'
  const pendingMessage = state.messages.find(message => message.phase === 'pending')
  const pending = Boolean(pendingMessage)
  const detachedPlanning = !state.busy && state.session?.status === 'planning'

  const statusNames = {
    idle: '可以开始对话',
    planning: '正在处理中',
    executing: '正在执行操作',
    undoing: '正在撤销操作',
    clarification: '需要补充信息',
    refused: '等待调整需求',
    awaiting_approval: '等待确认计划',
    completed: '本轮已完成',
    cancelled: '已停止，可继续对话',
    failed: '请求未完成',
    interrupted: '上次处理已中断',
  }

  const loadCatalog = useCallback(async () => {
    setCatalogLoading(true)
    setCatalogError(null)
    try {
      const [notes] = await Promise.all([listNotes(), loadFolders(), loadLibrary()])
      useTaskStore.setState({ tasks: notes })
    } catch {
      setCatalogError('笔记库读取失败，请重试后再提交指令。')
    } finally {
      setCatalogLoading(false)
    }
  }, [loadFolders, loadLibrary])

  useEffect(() => { void loadCatalog() }, [loadCatalog])

  useEffect(() => {
    const initialize = () => { void useOrganizerStore.getState().initialize() }
    initialize()
    window.addEventListener('focus', initialize)
    return () => window.removeEventListener('focus', initialize)
  }, [])

  useEffect(() => {
    bottom.current?.scrollIntoView({ block: 'end', behavior: scrollMotion() })
  }, [state.messages, state.busy, state.error])

  const refreshAfterChange = async () => {
    setCatalogLoading(true)
    try {
      const folderData = await getNoteFolders()
      useFolderStore.setState({ ...folderData, loadState: 'ready', errorMessage: null })
      const [notes] = await Promise.all([listNotes(), loadLibrary()])
      useTaskStore.setState({ tasks: notes })
      setCatalogError(null)
    } catch {
      setCatalogError('操作已由后端确认，但笔记库刷新失败。请重试刷新以核对当前状态。')
    } finally {
      setCatalogLoading(false)
    }
  }

  const send = (override?: string) => {
    const instruction = (override ?? state.draft).trim()
    if (!instruction || !model || busy || state.session?.status === 'planning') return
    void state.send({
      instruction,
      ...webSearchState(
        settingsForModel(controls, model.model_name, requestEffortChoices(model.model_name, protocol)),
        capabilities,
      ).settings,
      context_limit: contextBudget.user_limit,
      protocol,
      provider_id: model.provider_id,
      model_name: model.model_name,
      scope: { kind: 'all' },
    })
  }

  const slash = useCompactCommand(state.draft, busy || state.session?.status === 'planning', () => send('/compact'))
  const perform = async (message: OrganizerMessage, undo = false) => {
    if (await (undo ? state.undo(message.id) : state.execute(message.id))) await refreshAfterChange()
  }
  const noteTitle = (plan: OrganizerPlan, id: string) =>
    plan.notes?.find(note => note.id === id)?.title || tasks.find(task => task.id === id)?.audioMeta?.title || `笔记 ${id}`
  const folderTitle = (plan: OrganizerPlan, id?: string) =>
    plan.operations.find(operation => operation.type === 'create_folder' && operation.ref === id)?.name
    || plan.folders?.find(folder => folder.id === id)?.name
    || folders.find(folder => folder.id === id)?.name
    || (id === 'default' ? '默认文件夹' : id || '未指定目标')
  const disabled = busy || state.session?.status === 'planning' || !model || !state.draft.trim()

  return (
    <main className={`organizer-page ${!state.messages.length ? 'organizer-page--empty' : ''}`}>
      <header className="organizer-topbar">
        <span className="organizer-title">知识助手</span>
        <ChoiceSelect
          className="organizer-session-select"
          label="历史对话"
          value={state.session?.session_id || ''}
          disabled={busy}
          onChange={id => { if (id) void state.restore(id) }}
          options={[
            { value: '', label: '选择历史对话' },
            ...state.sessions.map(session => ({
              value: session.session_id,
              label: formatSessionOption(session),
            })),
          ]}
        />
        <button className="organizer-text-button" onClick={() => void state.clear()} disabled={busy || !state.messages.length}>
          <Plus size={14} aria-hidden="true" />
          新对话
        </button>
      </header>

      <div className="organizer-canvas">
        {!!state.messages.length && (
          <div className="organizer-current-target">
            <span>全库对话 · 自动检索与工具协作</span>
            <span>{state.busy === 'compacting' ? '压缩中' : state.busy === 'loading' ? '读取中' : state.session ? statusNames[state.session.status] : ''}</span>
          </div>
        )}
        {state.compactNotice && <div className="organizer-current-target" role="status">{state.compactNotice}</div>}
        {detachedPlanning && (
          <aside className="organizer-pending-summary" role="status">
            <span>后台仍在处理上一轮请求，可手动刷新同步或停止当前任务。</span>
            <div>
              <button type="button" onClick={() => void state.refresh()}><RefreshCw size={13} aria-hidden="true" />刷新状态</button>
              <button type="button" onClick={() => void state.cancel()}><X size={13} aria-hidden="true" />停止</button>
            </div>
          </aside>
        )}
        {state.session?.status === 'interrupted' && (
          <aside className="organizer-pending-summary" role="status">
            <span>上次处理已中断，恢复后可继续对话；不会自动执行计划。</span>
            <button disabled={busy} onClick={() => void state.recover()}><RotateCcw size={13} aria-hidden="true" />恢复对话</button>
          </aside>
        )}
        {pendingMessage && (
          <aside className="organizer-pending-summary" aria-label="待确认计划">
            <div><strong title="核对计划后执行；输入新要求可修改计划">待确认 · {pendingMessage.plan!.operations.length} 项操作</strong></div>
            <div>
              <button onClick={() => document.getElementById(`organizer-plan-${pendingMessage.id}`)?.scrollIntoView({ block: 'start', behavior: scrollMotion() })}>详情</button>
              <button disabled={busy} onClick={() => void state.cancel(pendingMessage.id)}>取消</button>
              <button className="organizer-primary" disabled={busy} onClick={() => void perform(pendingMessage)}><Check size={13} aria-hidden="true" />确认执行</button>
            </div>
          </aside>
        )}

        <section className="organizer-thread" aria-label="知识助手对话">
          <div className="organizer-thread-inner">
            {!state.messages.length && (
              <div className="organizer-welcome">
                <h1>跨库问答、发现视频与整理笔记</h1>
                <div className="organizer-suggestions">
                  {suggestions.map(text => (
                    <button key={text} type="button" disabled={busy} onClick={() => state.setDraft(text)}>
                      <span>{text}</span>
                      <ArrowUp size={13} aria-hidden="true" />
                    </button>
                  ))}
                </div>
              </div>
            )}

            {state.messages.map(message => {
              const showStreamingBody = Boolean(message.active && message.work_phase === 'generating' && message.text.trim())
              const showWorkText = Boolean(message.active && message.work_phase !== 'generating' && message.text.trim())
              return (
                <article className={`organizer-message organizer-message--${message.role}`} key={message.id}>
                  {message.role === 'user' && <p className="organizer-message-text">{message.text}</p>}
                  {message.role === 'assistant' && (
                    <WorkProgress
                      entries={message.work_log}
                      text={showWorkText ? message.text : undefined}
                      events={message.tool_events}
                      active={message.active}
                      phase={message.work_phase}
                    />
                  )}
                  {message.role === 'assistant' && ((!message.active && message.text) || showStreamingBody) && (
                    <AssistantMarkdown content={message.text} streaming={Boolean(message.active)} />
                  )}
                  {!!message.sources?.length && <SourceList sources={message.sources} />}
                  {message.phase === 'superseded' && <div className="organizer-result">旧计划已被后续需求替代，不能再执行。</div>}
                  {message.plan?.query_note_ids?.length ? (
                    <ul className="organizer-query-results">
                      {message.plan.query_note_ids.map(id => <li key={id}>{noteTitle(message.plan!, id)}</li>)}
                    </ul>
                  ) : null}
                  {message.plan && message.plan.operations.length > 0 && (
                    <div className="organizer-plan" id={`organizer-plan-${message.id}`}>
                      <div className="organizer-plan-heading">
                        <span>整理计划</span>
                        <span>{message.plan.operations.length} 项操作 · 影响 {new Set(message.plan.operations.flatMap(operation => operation.task_ids || [])).size} 篇笔记</span>
                      </div>
                      <ol>
                        {message.plan.operations.map((operation, index) => (
                          <li key={index}>
                            <div className="organizer-operation-title">
                              <span className="organizer-operation-number">{index + 1}</span>
                              {actionNames[operation.type]}
                            </div>
                            {operation.type === 'create_folder' && <p>新文件夹：{operation.name}</p>}
                            {operation.type === 'rename_folder' && <p>{folderTitle(message.plan!, operation.folder_id)} → {operation.name}</p>}
                            {operation.task_ids?.length ? (
                              <ul className="organizer-note-titles">
                                {operation.task_ids.map(id => <li key={id}>{noteTitle(message.plan!, id)}</li>)}
                              </ul>
                            ) : null}
                            {operation.type === 'move_notes' && <p className="organizer-operation-target">目标文件夹：{folderTitle(message.plan!, operation.folder_id)}</p>}
                            {operation.type === 'set_tags' && <p className="organizer-operation-target">新标签：{operation.tags?.length ? operation.tags.join('、') : '清空标签'}</p>}
                            {operation.type === 'archive' && <p className="organizer-operation-target">移入归档区，可恢复</p>}
                            {operation.type === 'restore' && <p className="organizer-operation-target">从归档区恢复到笔记库</p>}
                          </li>
                        ))}
                      </ol>
                      {message.phase === 'pending' && (
                        <div className="organizer-plan-footer">
                          <div>
                            <button disabled={busy} onClick={() => void state.cancel(message.id)}><X size={13} aria-hidden="true" />取消计划</button>
                            <button className="organizer-primary" disabled={busy} onClick={() => void perform(message)}>
                              {state.busy === 'executing' ? <Loader2 className="organizer-spin" size={13} aria-hidden="true" /> : <Check size={13} aria-hidden="true" />}
                              确认执行
                            </button>
                          </div>
                        </div>
                      )}
                      {message.phase === 'cancelled' && <div className="organizer-result">计划已取消，未执行。</div>}
                      {message.phase === 'executed' && (
                        <div className="organizer-result">
                          <Check size={14} aria-hidden="true" />
                          <span>已按这份计划完成修改。</span>
                          {message.result?.undo_available && (
                            <button disabled={busy || pending} onClick={() => void perform(message, true)}>
                              <RotateCcw size={13} aria-hidden="true" />撤销这次操作
                            </button>
                          )}
                        </div>
                      )}
                      {message.phase === 'undone' && <div className="organizer-result"><RotateCcw size={14} aria-hidden="true" />已撤销这次修改，笔记库已恢复。</div>}
                    </div>
                  )}
                </article>
              )
            })}

            {state.busy && !state.messages.some(message => message.active) && <WorkProgress active phase={state.busy} />}
            {state.error && (
              <div className="organizer-error" role="alert">
                {state.error}
                {state.errorDetails && (
                  <details className="organizer-error-details">
                    <summary>查看错误详情</summary>
                    <dl>
                      <dt>类别</dt><dd>{state.errorDetails.kind}</dd>
                      <dt>HTTP 状态</dt><dd>{state.errorDetails.http_status ?? '未提供'}</dd>
                      <dt>供应商代码</dt><dd>{state.errorDetails.upstream_code || '未提供'}</dd>
                      <dt>请求 ID</dt><dd>{state.errorDetails.request_id || '未提供'}</dd>
                      <dt>协议</dt><dd>{state.errorDetails.protocol}</dd>
                      <dt>时间</dt><dd>{state.errorDetails.occurred_at}</dd>
                    </dl>
                    <p>{state.errorDetails.detail}</p>
                  </details>
                )}
              </div>
            )}
            <div ref={bottom} />
          </div>
        </section>

        <div className="organizer-compose-area">
          <div className="organizer-compose-inner">
            {catalogError && (
              <div className="organizer-error" role="alert">
                {catalogError}
                <button disabled={busy || catalogLoading} onClick={() => void loadCatalog()}>重新读取</button>
              </div>
            )}
            {!model && <div className="organizer-config-hint">请在左侧「设置 · 模型与 API」中选择知识助手默认模型。</div>}
            <div className="organizer-composer">
              <SlashCommandMenu open={slash.open} id={slash.id} onSelect={slash.select} />
              <textarea
                ref={composer}
                aria-controls={slash.open ? slash.id : undefined}
                aria-activedescendant={slash.open ? `${slash.id}-compact` : undefined}
                onBlur={slash.dismiss}
                aria-label="向知识助手提问、搜索视频或整理笔记"
                maxLength={4000}
                placeholder={pending ? '继续补充或调整当前计划…' : '提问全库笔记、搜索 B 站 / YouTube 视频或自然语言整理资料…'}
                value={state.draft}
                onChange={event => state.setDraft(event.target.value)}
                onKeyDown={event => {
                  if (slash.onKeyDown(event)) return
                  if (shouldSendMessage(event, useInterfaceStore.getState().sendKey)) {
                    event.preventDefault()
                    send()
                  }
                }}
                rows={1}
              />
              <div className="organizer-compose-toolbar">
                <AIControls
                  contextBudget={contextBudget}
                  modelPicker={
                    <PurposeModelPicker
                      inline
                      value={model}
                      onChange={state.setModel}
                      label="知识助手模型"
                      disabled={busy}
                      controls={controls}
                      onControlsChange={setControls}
                    />
                  }
                  modelName={model?.model_name}
                  value={controls}
                  context={state.session?.context || undefined}
                  draft={state.draft}
                />
                {(state.busy === 'planning' || state.busy === 'compacting' || state.session?.status === 'planning') && state.session ? (
                  <button className="organizer-send" aria-label="停止知识助手处理" title="停止当前处理" onClick={() => void state.cancel()}>
                    <X size={17} aria-hidden="true" />
                  </button>
                ) : (
                  <button className="organizer-send" aria-label="发送消息给知识助手" title={sendShortcutLabel(sendKey)} disabled={disabled} onClick={() => send()}>
                    {busy ? <Loader2 size={17} className="organizer-spin" aria-hidden="true" /> : <ArrowUp size={18} aria-hidden="true" />}
                  </button>
                )}
              </div>
            </div>
          </div>
        </div>
      </div>

      <OrganizerRetentionDialog
        preview={state.retentionPreview}
        busy={Boolean(state.busy)}
        error={state.error}
        onCancel={state.cancelCreation}
        onConfirm={() => void state.confirmCreation()}
      />
    </main>
  )
}
