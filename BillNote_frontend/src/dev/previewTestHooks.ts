import { createOrganizerSession } from '@/services/organizer'
import { useNotesReadyStore } from '@/store/notesReadyStore'
import { useTaskStore } from '@/store/taskStore'
import { useCaptionTranslationStore } from '@/store/captionTranslationStore'
import request from '@/utils/request'

/** 供 tests/ui-stability.cases.mjs 布置场景；只随样例预览打包，正式版不包含。 */
Object.assign(window, {
  bilinotePreview: {
    unloadLibrary() {
      useNotesReadyStore.setState({ ready: false })
      useTaskStore.setState({ tasks: [] })
    },
    reloadLibrary: () => useTaskStore.getState().syncNotes(),
    async createSessions(count: number) {
      for (let i = 0; i < count; i += 1) await createOrganizerSession({ kind: 'all' })
    },
    /** 把当前笔记的字幕换成英文样例；message 是没有自动翻译的原因 */
    async foreignCaptions(count: number, message = '') {
      const taskId = useTaskStore.getState().currentTaskId!
      await request.post('/preview/foreign-captions', { task_id: taskId, count, message })
      await useTaskStore.getState().syncNotes()
      await useCaptionTranslationStore.getState().open(taskId)
    },
  },
})
