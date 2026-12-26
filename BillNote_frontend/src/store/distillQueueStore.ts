import { create } from 'zustand'
import toast from 'react-hot-toast'
import {
  cancelJob,
  clearFinishedJobs,
  dismissJob,
  listJobs,
  resumeInterruptedJobs,
  retryJob,
  subscribeJobEvents,
  type JobConnectionState,
  type JobSseEvent,
} from '@/services/jobs'
import {
  createInitialTrackerState,
  evaluateNotificationTransition,
  isJobActiveStatus,
  normalizeNotificationMode,
  readNotificationMode,
  requestDesktopNotificationPermissionIfNeeded,
  sendSystemDesktopNotification,
  writeNotificationMode,
  type DistillJobRecord,
  type DistillNotificationItem,
  type DistillNotificationMode,
  type NotificationTrackerState,
} from '@/utils/distillNotifications'
import { useTaskStore } from '@/store/taskStore'
import { useFolderStore } from '@/store/folderStore'

const MAX_RECENT_JOBS = 50
const MAX_VISIBLE_TOASTS = 3

interface DistillQueueState {
  activeJobs: DistillJobRecord[]
  recentJobs: DistillJobRecord[]
  activeCount: number
  connectionState: JobConnectionState
  notificationMode: DistillNotificationMode
  toasts: DistillNotificationItem[]
  panelOpen: boolean
  busyJobIds: Record<string, boolean>
  clearingFinished: boolean
  resumingInterrupted: boolean
  setNotificationMode: (mode: DistillNotificationMode) => void
  setPanelOpen: (open: boolean) => void
  togglePanel: () => void
  dismissToast: (id: string) => void
  clearToasts: () => void
  connect: () => () => void
  disconnect: () => void
  refresh: () => Promise<void>
  cancel: (jobId: string) => Promise<void>
  retry: (jobId: string) => Promise<void>
  dismiss: (jobId: string) => Promise<void>
  resumeInterrupted: (jobIds?: string[]) => Promise<void>
  clearFinished: () => Promise<void>
  hasActiveJobForTask: (taskId: string) => DistillJobRecord | undefined
}

let activeUnsubscribe: (() => void) | null = null
let activeSubscribers = 0
let trackerState: NotificationTrackerState = createInitialTrackerState()
let noteSyncTimer: number | null = null
const pendingNoteSyncIds = new Set<string>()

function sortByCreatedDesc(items: DistillJobRecord[]): DistillJobRecord[] {
  return [...items].sort((a, b) => (b.created_at || '').localeCompare(a.created_at || ''))
}

function normalizeRecentJobs(items: DistillJobRecord[]): DistillJobRecord[] {
  const ordered = sortByCreatedDesc(items)
  const interrupted = ordered.filter(item => item.interrupted && item.retryable)
  const others = ordered.filter(item => !(item.interrupted && item.retryable)).slice(0, MAX_RECENT_JOBS)
  return [...interrupted, ...others]
}

function upsertJobLists(
  activeJobs: DistillJobRecord[],
  recentJobs: DistillJobRecord[],
  job: DistillJobRecord,
): { activeJobs: DistillJobRecord[]; recentJobs: DistillJobRecord[] } {
  const nextActive = activeJobs.filter(item => item.job_id !== job.job_id)
  const nextRecent = recentJobs.filter(item => item.job_id !== job.job_id)
  if (isJobActiveStatus(job.status)) {
    nextActive.unshift(job)
    return {
      activeJobs: sortByCreatedDesc(nextActive),
      recentJobs: nextRecent,
    }
  }
  nextRecent.unshift(job)
  return {
    activeJobs: nextActive,
    recentJobs: normalizeRecentJobs(nextRecent),
  }
}

function scheduleNoteSync(taskId?: string): void {
  if (typeof window === 'undefined') return
  if (taskId) pendingNoteSyncIds.add(taskId)
  if (noteSyncTimer !== null) {
    window.clearTimeout(noteSyncTimer)
  }
  noteSyncTimer = window.setTimeout(() => {
    noteSyncTimer = null
    const taskIds = [...pendingNoteSyncIds]
    pendingNoteSyncIds.clear()
    const taskStore = useTaskStore.getState()
    void taskStore.syncNotes().catch(() => undefined)
    taskIds.forEach(id => { void taskStore.loadTask(id).catch(() => undefined) })
    // 课程总览等笔记由后端直接归入文件夹。
    if (useFolderStore.getState().loadState === 'ready') void useFolderStore.getState().refreshFolders().catch(() => undefined)
  }, 180)
}

function markTaskRequeued(taskId: string) {
  const taskStore = useTaskStore.getState()
  const existing = taskStore.tasks.find(item => item.id === taskId)
  if (existing) {
    taskStore.updateTaskContent(taskId, {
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
      attemptStartedAt: Date.now(),
      phaseStartedAt: Date.now(),
    })
  }
  scheduleNoteSync(taskId)
}

function createDistillQueueStore() {
  return create<DistillQueueState>((set, get) => {
  const dispatchNotifications = (items: DistillNotificationItem[]) => {
    if (!items.length) return
    items.forEach(item => sendSystemDesktopNotification(item))
    set(state => ({
      toasts: [...items, ...state.toasts].slice(0, MAX_VISIBLE_TOASTS),
    }))
  }

  const handleEvent = (event: JobSseEvent) => {
    const mode = get().notificationMode

    if (event.type === 'snapshot') {
      const active = sortByCreatedDesc(event.data.active || [])
      const recent = normalizeRecentJobs(event.data.recent || [])
      const { next, notifications } = evaluateNotificationTransition(
        trackerState,
        { type: 'snapshot', active, recent },
        mode,
      )
      trackerState = next
      set({
        activeJobs: active,
        recentJobs: recent,
        activeCount: typeof event.data.active_count === 'number' ? event.data.active_count : active.length,
      })
      dispatchNotifications(notifications)
      return
    }

    if (event.type === 'queue.drained') {
      return
    }

    const job = event.data?.job
    if (!job) return
    const { activeJobs, recentJobs } = upsertJobLists(get().activeJobs, get().recentJobs, job)
    const activeCount = typeof event.data.active_count === 'number'
      ? event.data.active_count
      : activeJobs.length

    const { next, notifications } = evaluateNotificationTransition(
      trackerState,
      {
        type: 'job_event',
        eventName: event.type,
        job,
        activeCount,
      },
      mode,
    )
    trackerState = next

    set({
      activeJobs,
      recentJobs,
      activeCount,
    })

    if (event.type === 'job.completed' || event.type === 'job.failed') {
      scheduleNoteSync(job.task_id)
    }

    dispatchNotifications(notifications)
  }

  return {
    activeJobs: [],
    recentJobs: [],
    activeCount: 0,
    connectionState: 'idle',
    notificationMode: readNotificationMode(),
    toasts: [],
    panelOpen: false,
    busyJobIds: {},
    clearingFinished: false,
    resumingInterrupted: false,

    setNotificationMode: (mode) => {
      const normalized = normalizeNotificationMode(mode)
      writeNotificationMode(normalized)
      if (normalized !== 'off') {
        requestDesktopNotificationPermissionIfNeeded()
      }
      set({ notificationMode: normalized })
    },

    setPanelOpen: (open) => set({ panelOpen: open }),
    togglePanel: () => set(state => ({ panelOpen: !state.panelOpen })),

    dismissToast: (id) => set(state => ({
      toasts: state.toasts.filter(item => item.id !== id),
    })),

    clearToasts: () => set({ toasts: [] }),

    connect: () => {
      activeSubscribers += 1
      if (!activeUnsubscribe) {
        trackerState = createInitialTrackerState()
        activeUnsubscribe = subscribeJobEvents(handleEvent, (connectionState) => {
          set({ connectionState })
        })
      }
      let released = false
      return () => {
        if (released) return
        released = true
        activeSubscribers = Math.max(0, activeSubscribers - 1)
        if (activeSubscribers === 0) {
          get().disconnect()
        }
      }
    },

    disconnect: () => {
      if (activeUnsubscribe) {
        activeUnsubscribe()
        activeUnsubscribe = null
      }
      activeSubscribers = 0
      set({ connectionState: 'idle' })
    },

    refresh: async () => {
      try {
        const snapshot = await listJobs()
        handleEvent({ type: 'snapshot', data: snapshot })
      } catch {
        // 刷新失败静默保留现有快照
      }
    },

    cancel: async (jobId) => {
      if (get().busyJobIds[jobId]) return
      set(state => ({ busyJobIds: { ...state.busyJobIds, [jobId]: true } }))
      try {
        await cancelJob(jobId)
        toast.success('已请求取消任务')
      } catch (error) {
        const msg = (error as { msg?: string; message?: string })?.msg || '取消任务失败'
        toast.error(msg)
      } finally {
        set(state => {
          const next = { ...state.busyJobIds }
          delete next[jobId]
          return { busyJobIds: next }
        })
      }
    },

    retry: async (jobId) => {
      if (get().busyJobIds[jobId]) return
      set(state => ({ busyJobIds: { ...state.busyJobIds, [jobId]: true } }))
      try {
        const retried = await retryJob(jobId)
        const targetTaskId = retried?.task_id
          || get().recentJobs.find(item => item.job_id === jobId)?.task_id
          || get().activeJobs.find(item => item.job_id === jobId)?.task_id
        if (retried?.status === 'SUCCESS') {
          scheduleNoteSync(targetTaskId)
          await get().refresh()
          toast.success('已恢复保存已有正文，未重复调用模型')
        } else {
          if (targetTaskId) markTaskRequeued(targetTaskId)
          toast.success('已重新加入蒸馏队列')
        }
      } catch (error) {
        const msg = (error as { msg?: string; message?: string })?.msg || '重试任务失败'
        toast.error(msg)
      } finally {
        set(state => {
          const next = { ...state.busyJobIds }
          delete next[jobId]
          return { busyJobIds: next }
        })
      }
    },

    dismiss: async (jobId) => {
      if (get().busyJobIds[jobId]) return
      set(state => ({ busyJobIds: { ...state.busyJobIds, [jobId]: true } }))
      try {
        await dismissJob(jobId)
        set(state => ({
          recentJobs: state.recentJobs.filter(item => item.job_id !== jobId),
        }))
      } catch (error) {
        const msg = (error as { msg?: string; message?: string })?.msg || '移除队列记录失败'
        toast.error(msg)
      } finally {
        set(state => {
          const next = { ...state.busyJobIds }
          delete next[jobId]
          return { busyJobIds: next }
        })
      }
    },

    resumeInterrupted: async (jobIds) => {
      if (get().resumingInterrupted) return
      set({ resumingInterrupted: true })
      try {
        const result = await resumeInterruptedJobs(jobIds)
        let saved = 0
        let requeued = 0
        result.resumed.forEach(job => {
          if (job.status === 'SUCCESS') {
            saved += 1
            scheduleNoteSync(job.task_id)
          } else {
            requeued += 1
            markTaskRequeued(job.task_id)
          }
        })
        if (saved || requeued) {
          const summary = [
            saved ? `已恢复保存 ${saved} 个（未重复调用模型）` : '',
            requeued ? `已重新排队 ${requeued} 个` : '',
          ].filter(Boolean).join('，')
          if (result.failed.length) {
            toast(`${summary}，${result.failed.length} 个未能继续，请查看详情`)
          } else {
            toast.success(summary)
          }
        } else if (result.failed.length) {
          toast.error(result.failed[0].reason || '中断任务无法继续，请查看详情')
        }
        await get().refresh()
      } catch (error) {
        const msg = (error as { msg?: string; message?: string })?.msg || '继续中断任务失败'
        toast.error(msg)
      } finally {
        set({ resumingInterrupted: false })
      }
    },

    clearFinished: async () => {
      if (get().clearingFinished) return
      set({ clearingFinished: true })
      try {
        await clearFinishedJobs()
        set(state => ({
          recentJobs: state.recentJobs.filter(job => job.status !== 'SUCCESS'),
        }))
        await get().refresh()
      } catch (error) {
        const msg = (error as { msg?: string; message?: string })?.msg || '清空已完成记录失败'
        toast.error(msg)
      } finally {
        set({ clearingFinished: false })
      }
    },

    hasActiveJobForTask: (taskId) => get().activeJobs.find(job => job.task_id === taskId),
  }
  })
}

const DISTILL_STORE_GLOBAL_KEY = '__bilinote_distill_queue_store_v1__'
type DistillStoreGlobal = typeof globalThis & {
  [DISTILL_STORE_GLOBAL_KEY]?: ReturnType<typeof createDistillQueueStore>
}

export const useDistillQueueStore: ReturnType<typeof createDistillQueueStore> =
  (globalThis as DistillStoreGlobal)[DISTILL_STORE_GLOBAL_KEY]
  ?? ((globalThis as DistillStoreGlobal)[DISTILL_STORE_GLOBAL_KEY] = createDistillQueueStore())
