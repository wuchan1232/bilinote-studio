import { createOrganizerSession } from '@/services/organizer'
import { useNotesReadyStore } from '@/store/notesReadyStore'
import { useTaskStore } from '@/store/taskStore'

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
  },
})
