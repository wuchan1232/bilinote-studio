import { create } from 'zustand'
import {
  getCaptionTranslation,
  startCaptionTranslation,
  stopCaptionTranslation,
  type CaptionTranslationState,
} from '@/services/captionTranslation'
import { useTaskStore } from '@/store/taskStore'

interface CaptionTranslationStore {
  taskId: string | null
  state: CaptionTranslationState | null
  error: string
  busy: boolean
  open: (taskId: string) => Promise<void>
  refresh: () => Promise<void>
  translate: (restart?: boolean) => Promise<void>
  stop: () => Promise<void>
}

export const isTranslating = (state: CaptionTranslationState | null) => state?.status === 'queued' || state?.status === 'running'

/** 把新译文写进笔记的字幕，播放器和原文区都从那里读取。 */
function applyTexts(taskId: string, { texts, rev }: CaptionTranslationState) {
  if (!texts) return
  useTaskStore.setState(store => ({
    tasks: store.tasks.map(task => {
      if (task.id !== taskId || !task.transcript?.segments) return task
      const segments = task.transcript.segments.map((segment, index) => {
        const text = texts[index]
        return text && text !== segment.translated_text ? { ...segment, translated_text: text } : segment
      })
      return { ...task, transcript: { ...task.transcript, segments, translation: { rev } } }
    }),
  }))
}

const knownRev = (taskId: string) => useTaskStore.getState().tasks.find(task => task.id === taskId)?.transcript?.translation?.rev

export const useCaptionTranslationStore = create<CaptionTranslationStore>((set, get) => {
  const receive = (taskId: string, state: CaptionTranslationState) => {
    applyTexts(taskId, state)
    if (get().taskId === taskId) set({ state, error: '' })
  }
  const act = async (request: (taskId: string) => Promise<CaptionTranslationState>, failure: string) => {
    const { taskId, busy } = get()
    if (!taskId || busy) return
    set({ busy: true, error: '' })
    try {
      receive(taskId, await request(taskId))
    } catch (error) {
      if (get().taskId === taskId) set({ error: (error as { msg?: string })?.msg || failure })
    } finally {
      set({ busy: false })
    }
  }
  return {
    taskId: null,
    state: null,
    error: '',
    busy: false,
    open: async taskId => {
      if (get().taskId !== taskId) set({ taskId, state: null, error: '' })
      await get().refresh()
    },
    refresh: async () => {
      const { taskId } = get()
      if (taskId) receive(taskId, await getCaptionTranslation(taskId, knownRev(taskId)))
    },
    translate: restart => act(taskId => startCaptionTranslation(taskId, restart), '没有开始翻译，请检查后端连接后重试'),
    stop: () => act(stopCaptionTranslation, '没有停下，请重试'),
  }
})
