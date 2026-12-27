import type { StructuredNoteDocument } from '@/types/structuredNote'
import { create } from 'zustand'
import { persist } from 'zustand/middleware'
import { archiveNote, deleteNote, generateNote, getNote, importNotes, listNotes, renameNote, resetNoteName, restoreNote, type GenerateNotePayload } from '@/services/note.ts'
import { useChatStore } from '@/store/chatStore'
import { useReadingAssistantStore, permanentSessionKey, temporarySessionKey } from '@/store/readingAssistantStore'
import { v4 as uuidv4 } from 'uuid'
import toast from 'react-hot-toast'
import { createTaskStorage } from '@/utils/taskStorage'
import { mergeListedTask, mergeTaskSnapshot } from '@/utils/taskProgress'
import { clearEditHistory } from '@/utils/noteEditHistory'
import { useNotesReadyStore } from '@/store/notesReadyStore'


export type TaskStatus = 'PENDING' | 'RUNNING' | 'SUCCESS' | 'FAILED' | string

export interface AudioMeta {
  cover_url: string
  duration: number
  file_path: string
  platform: string
  raw_info: Record<string, unknown> | null
  title: string
  video_id: string
}

export interface Segment {
  start: number
  end: number
  text: string
  translated_text?: string
}

export interface Transcript {
  full_text: string
  language: string
  raw: unknown
  segments: Segment[]
  /** 字幕翻译的版本号，变化时才需要取新译文 */
  translation?: { rev: number }
}
export interface Markdown {
  ver_id: string
  content: string
  structured?: StructuredNoteDocument
  style: string
  model_name: string
  provider_id?: string
  protocol?: 'openai-chat' | 'openai-responses' | 'anthropic' | 'gemini'
  source?: 'ai' | 'user_edit' | string
  base_ver_id?: string
  /** 由“补上这一段”生成的版本 */
  filled_gap?: { parent_version: string; start: number; end: number; added: number }
  evidence?: { frames?: { time?: number; path?: string }[] }
  created_at: string
  updated_at?: string
  resource_base?: string
}

export interface NoteTitle {
  text: string
  source: 'ai' | 'clean' | 'manual'
  updated_at?: string
}

export interface Task {
  id: string
  markdown: string|Markdown [] //为了兼容之前的笔记
  transcript: Transcript
  status: TaskStatus
  statusMessage?: string
  cancelled?: boolean
  last_active_status?: string
  started_at?: string | null
  finished_at?: string | null
  status_updated_at?: string | null
  pollingError?: string
  lastStatusAt?: number
  phaseStartedAt?: number
  attemptStartedAt?: number
  submissionError?: string
  submissionInFlight?: boolean
  audioMeta: AudioMeta
  /** Name shown in the library; audioMeta.title keeps the source title. */
  note_title?: NoteTitle | null
  createdAt: string
  updated_at?: string
  archived_at?: string | null
  resource_base?: string
  image_dimensions?: Record<string, [number, number]>
  formData: {
    request_id?: string
    video_url: string
    link: undefined | boolean
    screenshot: undefined | boolean
    platform: string
    quality: string
    model_name: string
    provider_id: string
    style?: string
    /** 'collection_overview' for a course overview note built from other notes. */
    kind?: string
    source_note_ids?: string[]
    collection_title?: string
  }
}

type TaskSubmissionPayload = Partial<Task['formData'] & GenerateNotePayload> & {
  title?: string
  resume_submission?: boolean
}

interface TaskStore {
  tasks: Task[]
  currentTaskId: string | null
  addPendingTask: (taskId: string, platform: string, formData: TaskSubmissionPayload) => void
  updateTaskContent: (id: string, data: Partial<Omit<Task, 'id' | 'createdAt'>>) => void
  setTasksArchived: (ids: string[], archived: boolean, onProgress?: (done: number) => void) => Promise<BatchResult>
  renameTask: (id: string, name: string) => Promise<void>
  resetTaskName: (id: string) => Promise<void>
  removeTasks: (ids: string[], onProgress?: (done: number) => void) => Promise<BatchResult>
  syncNotes: () => Promise<void>
  loadTask: (id: string) => Promise<void>
  clearTasks: () => void
  setCurrentTask: (taskId: string | null) => void
  getCurrentTask: () => Task | null
  retryTask: (id: string, payload?: TaskSubmissionPayload) => Promise<void>
  resumeSubmission: (id: string) => Promise<void>
}

const taskStorage = createTaskStorage<TaskStore>()
const submittingTasks = new Set<string>()
let syncNotesInFlight: Promise<void> | null = null

export interface BatchResult { failed: string[]; reason: string }
async function runEach(ids: string[], action: (id: string) => Promise<void>, onProgress?: (done: number) => void): Promise<BatchResult> {
  const result: BatchResult = { failed: [], reason: '' }
  for (const [index, id] of ids.entries()) {
    try { await action(id) } catch (error) {
      console.error('笔记操作失败', id, error)
      result.failed.push(id)
      result.reason ||= (error as { msg?: string })?.msg || ''
    }
    onProgress?.(index + 1)
  }
  return result
}
const mergeUpdatedTasks = (tasks: Task[], updated: Map<string, Task>) => tasks.map(task => {
  const next = updated.get(task.id)
  return next ? mergeTaskSnapshot(task, next) : task
})

export const useTaskStore = create<TaskStore>()(
  persist(
    (set, get) => ({
      tasks: [],
      currentTaskId: null,

      addPendingTask: (taskId: string, platform: string, formData: TaskSubmissionPayload) =>

        set(state => ({
          tasks: [
            {
              formData: formData as Task['formData'],
              id: taskId,
              status: 'PENDING',
              cancelled: false,
              last_active_status: 'PENDING',
              phaseStartedAt: Date.now(),
              attemptStartedAt: Date.now(),
              markdown: '',
              transcript: {
                full_text: '',
                language: '',
                raw: null,
                segments: [],
              },
              createdAt: new Date().toISOString(),
              audioMeta: {
                cover_url: '',
                duration: 0,
                file_path: '',
                platform: '',
                raw_info: null,
                title: platform === 'local' ? String(formData.video_url || '').split(/[\\/]/).pop() || '' : String(formData.title || ''),
                video_id: '',
              },
            },
            ...state.tasks,
          ],
          currentTaskId: taskId, // 默认设置为当前任务
        })),

      updateTaskContent: (id, data) =>
          set(state => ({
            tasks: state.tasks.map(task => {
              if (task.id !== id) return task

              // Repeated SUCCESS must not append duplicate versions, but still refresh progress.
              if (task.status === 'SUCCESS' && data.status === 'SUCCESS' && typeof data.markdown === 'string') {
                const metadata = { ...data }
                delete metadata.markdown
                return { ...task, ...metadata }
              }

              // 如果是 markdown 字符串，封装为版本
              if (typeof data.markdown === 'string') {
                const prev = task.markdown
                const newVersion: Markdown = {
                  ver_id: `${task.id}-${uuidv4()}`,
                  content: data.markdown,
                  style: task.formData.style || '',
                  model_name: task.formData.model_name || '',
                  created_at: new Date().toISOString(),
                  resource_base: data.resource_base,
                }

                let updatedMarkdown: Markdown[]
                if (Array.isArray(prev)) {
                  updatedMarkdown = [newVersion, ...prev]
                } else {
                  updatedMarkdown = [
                    newVersion,
                    ...(typeof prev === 'string' && prev
                        ? [{
                          ver_id: `${task.id}-${uuidv4()}`,
                          content: prev,
                          style: task.formData.style || '',
                          model_name: task.formData.model_name || '',
                          created_at: new Date().toISOString(),
                        }]
                        : []),
                  ]
                }

                return {
                  ...task,
                  ...data,
                  markdown: updatedMarkdown,
                }
              }

              return { ...task, ...data }
            }),
          })),


      getCurrentTask: () => {
        const currentTaskId = get().currentTaskId
        return get().tasks.find(task => task.id === currentTaskId) || null
      },
      retryTask: async (id: string, payload?: TaskSubmissionPayload) => {

        if (!id){
          toast.error('任务不存在')
          throw new Error('任务不存在')
        }
        const task = get().tasks.find(task => task.id === id)
        if (!task) throw new Error('任务不存在')
        const resuming = Boolean(payload?.resume_submission && task.status === 'SUBMISSION_UNKNOWN' && payload.request_id === task.formData.request_id)
        if (submittingTasks.has(id) || (!resuming && !['SUCCESS', 'FAILED'].includes(task.status))) throw new Error('当前请求尚未结束，请等待自动核对结果，避免重复提交')
        if (task.archived_at) {
          toast.error('请先恢复归档笔记再重新生成')
          throw new Error('请先恢复归档笔记再重新生成')
        }

        const submissionData: TaskSubmissionPayload = { ...(payload || task.formData) }
        delete submissionData.resume_submission
        const newFormData = {
          ...submissionData,
          request_id: typeof payload?.request_id === 'string' && payload.request_id ? payload.request_id : uuidv4(),
        } as Task['formData']
        submittingTasks.add(id)
        get().updateTaskContent(id, {
          formData: newFormData, status: 'SUBMISSION_UNKNOWN', submissionInFlight: true,
          cancelled: false,
          statusMessage: '提交结果尚未确认，正在自动核对同一请求；请勿重复提交。',
          ...(resuming ? {} : { last_active_status: undefined, started_at: undefined, finished_at: undefined, status_updated_at: undefined, lastStatusAt: undefined, pollingError: undefined, attemptStartedAt: Date.now() }),
        })
        try {
          // Save the idempotency key before network I/O so a crash cannot lose this attempt.
          await taskStorage.flush()
          await generateNote({
            ...(newFormData as unknown as Parameters<typeof generateNote>[0]),
            task_id: id,
          }, { suppressToast: true })
        } catch (err: unknown) {
          const e = err as { code?: number; msg?: string; message?: string }
          console.error('重试任务失败：', e)
          const uncertain = !e?.code || e.code === -1 || e.code >= 500
          const current = get().tasks.find(t => t.id === id)
          if (!uncertain && !resuming && current?.status === 'SUBMISSION_UNKNOWN' && current.formData.request_id === newFormData.request_id) {
            set(state => ({ tasks: state.tasks.map(t => t.id === id ? { ...task, submissionInFlight: false, submissionError: e?.msg || e?.message || '提交被拒绝' } : t) }))
            throw e
          }
          get().updateTaskContent(id, {
            submissionError: e?.msg || e?.message || '提交结果未知，请按任务编号核对后再决定是否重新提交',
            ...(uncertain && current?.status === 'SUBMISSION_UNKNOWN' ? {
              formData: newFormData,
              status: 'SUBMISSION_UNKNOWN',
              statusMessage: '提交结果尚未确认，正在自动核对同一请求；请勿重复提交。',
              last_active_status: undefined,
              started_at: undefined,
              finished_at: undefined,
              lastStatusAt: undefined,
              pollingError: undefined,
            } : {}),
          })
          throw e
        } finally {
          submittingTasks.delete(id)
          get().updateTaskContent(id, { submissionInFlight: false })
        }

        set(state => ({
          tasks: state.tasks.map(t =>
              t.id === id && t.status === 'SUBMISSION_UNKNOWN' && t.formData.request_id === newFormData.request_id
                  ? {
                    ...t,
                    formData: newFormData, // ✅ 显式更新 formData
                    status: 'PENDING',
                    cancelled: false,
                    last_active_status: 'PENDING',
                    started_at: undefined,
                    finished_at: undefined,
                    status_updated_at: undefined,
                    statusMessage: '',
                    pollingError: undefined,
                    submissionError: undefined,
                    lastStatusAt: undefined,
                    phaseStartedAt: Date.now(),
                    attemptStartedAt: t.attemptStartedAt,
                  }
                  : t
          ),
        }))
      },

      resumeSubmission: async id => {
        const task = get().tasks.find(t => t.id === id)
        if (!task || task.status !== 'SUBMISSION_UNKNOWN' || !task.formData.request_id) throw new Error('没有待核对的提交请求')
        await get().retryTask(id, { ...task.formData, resume_submission: true })
      },


      syncNotes: async () => {
        if (syncNotesInFlight) return syncNotesInFlight
        const run = (async () => {
          // Keep the old IndexedDB snapshot until the server confirms its import.
          const localTasks = get().tasks
          try {
            let remote = await listNotes()
            if (localTasks.length) {
              const remoteIds = new Set(remote.map(t => t.id))
              const legacyOnly = localTasks.filter(t => !remoteIds.has(t.id))
              if (legacyOnly.length) {
                await importNotes(legacyOnly)
                remote = await listNotes()
              }
            }
            set(state => {
              const localById = new Map(state.tasks.map(existing => [existing.id, existing]))
              const beforeById = new Map(localTasks.map(existing => [existing.id, existing]))
              const remoteIds = new Set(remote.map(t => t.id))
              const preservedInFlight = state.tasks.filter(local => {
                if (remoteIds.has(local.id)) return false
                const before = beforeById.get(local.id)
                const addedOrRetriedDuringSync = !before || (
                  Boolean(local.formData?.request_id) &&
                  local.formData?.request_id !== before.formData?.request_id
                )
                return addedOrRetriedDuringSync && !['SUCCESS', 'FAILED'].includes(local.status)
              })
              const mergedTasks = [
                ...preservedInFlight,
                ...remote.map(t => mergeListedTask(beforeById.get(t.id), localById.get(t.id), t)),
              ]
              return {
                tasks: mergedTasks,
                currentTaskId: state.currentTaskId && mergedTasks.some(t => t.id === state.currentTaskId)
                  ? state.currentTaskId : null,
              }
            })
          } catch (error) {
            console.error('笔记同步失败', error)
            toast.error('笔记同步失败，已保留本机记录，请稍后重试')
          }
        })().finally(() => {
          if (syncNotesInFlight === run) syncNotesInFlight = null
          useNotesReadyStore.setState({ ready: true })
        })
        syncNotesInFlight = run
        return run
      },
      loadTask: async id => {
        const before = get().tasks.find(t => t.id === id)
        try {
          const detail = await getNote(id)
          set(state => ({ tasks: state.tasks.map(t => t.id === id && t.formData?.request_id === before?.formData?.request_id && t.attemptStartedAt === before?.attemptStartedAt ? mergeTaskSnapshot(t, detail) : t) }))
        } catch (error) {
          console.error('加载笔记失败', error)
        }
      },
      // 逐篇请求，最后一次性更新列表，否则阅读区会跟着逐篇跳转
      setTasksArchived: async (ids, archived, onProgress) => {
        const updated = new Map<string, Task>()
        const result = await runEach(ids, async id => {
          updated.set(id, await (archived ? archiveNote(id) : restoreNote(id)))
        }, onProgress)
        set(state => ({ tasks: mergeUpdatedTasks(state.tasks, updated) }))
        return result
      },
      renameTask: async (id, name) => {
        const updated = await renameNote(id, name)
        set(state => ({ tasks: state.tasks.map(t => t.id === id ? mergeTaskSnapshot(t, updated) : t) }))
      },
      resetTaskName: async id => {
        const updated = await resetNoteName(id)
        set(state => ({ tasks: state.tasks.map(t => t.id === id ? mergeTaskSnapshot(t, updated) : t) }))
      },
      removeTasks: async (ids, onProgress) => {
        const removed = new Set<string>()
        const updated = new Map<string, Task>()
        const result = await runEach(ids, async id => {
          // 后端只删除已归档的笔记；归档后删除失败的会留在归档区
          if (!get().tasks.find(t => t.id === id)?.archived_at) updated.set(id, await archiveNote(id))
          await deleteNote(id)
          clearEditHistory(id)
          removed.add(id)
        }, onProgress)
        set(state => ({ tasks: mergeUpdatedTasks(state.tasks.filter(t => !removed.has(t.id)), updated),
          currentTaskId: state.currentTaskId && removed.has(state.currentTaskId) ? null : state.currentTaskId }))
        removed.forEach(id => {
          useChatStore.getState().clearChat(id)
          useReadingAssistantStore.getState().remove(permanentSessionKey(id))
          useReadingAssistantStore.getState().remove(temporarySessionKey(id))
        })
        return result
      },

      clearTasks: () => set({ tasks: [], currentTaskId: null }),

      setCurrentTask: taskId => set({ currentTaskId: taskId }),
    }),
    {
      name: 'task-storage',
      storage: taskStorage,
    }
  )
)
