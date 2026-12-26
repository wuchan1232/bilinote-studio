import { create } from 'zustand'
import { createJSONStorage, persist, type StateStorage } from 'zustand/middleware'
import type { FormInput } from '@/pages/HomePage/components/NoteForm'
import type { GenerateNotePayload } from '@/services/note'
import type { GenerationOptions } from '@/services/generationRuns'
import { CHUNK_PRESETS } from '@/utils/generationOptions'

const safeLocalStorage: StateStorage = {
  getItem(name) {
    try { return window.localStorage.getItem(name) } catch { return null }
  },
  setItem(name, value) {
    try { window.localStorage.setItem(name, value) } catch { /* keep the draft in memory */ }
  },
  removeItem(name) {
    try { window.localStorage.removeItem(name) } catch { /* storage may be disabled */ }
  },
}

interface LinkSourceDraft {
  video_url: string
  platform: string
}

interface LocalSourceDraft {
  video_url: string
  fileName: string
  uploadProgress: number | null
}

interface CreateNoteDraft {
  values: Partial<FormInput>
  providerId: string
  generationOptions: GenerationOptions | null
  chunkPolicyVersion: number
  fileName: string
  uploadProgress: number | null
  linkDraft: LinkSourceDraft | null
  localDraft: LocalSourceDraft | null
  pending: GenerateNotePayload | null
  submitting: boolean
  uploading: boolean
  notice: string
  submittedAt: number
  advancedOpen: boolean
  optionsOpen: boolean
}

const emptyDraft = (): CreateNoteDraft => ({ values: {}, providerId: '', generationOptions: null, chunkPolicyVersion: 2,
  fileName: '', uploadProgress: null, linkDraft: null, localDraft: null, pending: null, submitting: false, uploading: false, notice: '', submittedAt: 0,
  advancedOpen: false, optionsOpen: false })

/** Creation has its own draft; configuring an existing note must never overwrite it. */
export const useCreateNoteDraftStore = create<CreateNoteDraft & {
  update: (patch: Partial<CreateNoteDraft>) => void
  clearSource: (source?: 'link' | 'local') => void
}>()(persist((set) => ({ ...emptyDraft(),
  update: patch => set(patch),
  clearSource: (source) => set(state => {
    const activeIsLocal = source ? source === 'local' : state.values.platform === 'local'
    return {
      values: { ...state.values, video_url: '' },
      fileName: activeIsLocal ? '' : state.fileName,
      uploadProgress: activeIsLocal ? null : state.uploadProgress,
      linkDraft: activeIsLocal ? state.linkDraft : null,
      localDraft: activeIsLocal ? null : state.localDraft,
      pending: null,
      notice: '',
      submitting: false,
    }
  }),
}), {
  name: 'bilinote-create-draft-v1',
  storage: createJSONStorage(() => safeLocalStorage),
  // Never restore an in-flight spinner after restarting. Keep an uncertain submission
  // so the user checks its request ID before generating the same video again.
  partialize: state => ({ values: state.values, providerId: state.providerId, generationOptions: state.generationOptions,
    chunkPolicyVersion: state.chunkPolicyVersion,
    fileName: state.fileName, uploadProgress: state.uploadProgress === 100 ? 100 : null,
    linkDraft: state.linkDraft,
    localDraft: state.localDraft
      ? { ...state.localDraft, uploadProgress: state.localDraft.uploadProgress === 100 ? 100 : null }
      : null,
    pending: state.pending,
    advancedOpen: state.advancedOpen, optionsOpen: state.optionsOpen }),
  merge: (persisted, current) => {
    const saved = persisted as Partial<CreateNoteDraft> | undefined
    if (!saved || typeof saved !== 'object') return current
    let generationOptions = saved.generationOptions || null
    if (generationOptions && saved.chunkPolicyVersion !== 2
      && generationOptions.chunk_seconds === CHUNK_PRESETS.conservative.chunk_seconds
      && generationOptions.chunk_text_chars === CHUNK_PRESETS.conservative.chunk_text_chars) {
      generationOptions = { ...generationOptions, ...CHUNK_PRESETS.long }
    }
    const linkDraft = saved.linkDraft && typeof saved.linkDraft.video_url === 'string'
      ? { video_url: saved.linkDraft.video_url, platform: typeof saved.linkDraft.platform === 'string' ? saved.linkDraft.platform : 'auto' }
      : null
    const localDraft = saved.localDraft && typeof saved.localDraft.video_url === 'string'
      ? {
          video_url: saved.localDraft.video_url,
          fileName: typeof saved.localDraft.fileName === 'string' ? saved.localDraft.fileName : '',
          uploadProgress: saved.localDraft.uploadProgress === 100 ? 100 : null,
        }
      : null
    return { ...current,
      values: saved.values && typeof saved.values === 'object' && !Array.isArray(saved.values) ? saved.values : {},
      providerId: typeof saved.providerId === 'string' ? saved.providerId : '',
      generationOptions,
      chunkPolicyVersion: 2,
      fileName: typeof saved.fileName === 'string' ? saved.fileName : '',
      uploadProgress: saved.uploadProgress === 100 ? 100 : null,
      linkDraft,
      localDraft,
      pending: saved.pending?.task_id && saved.pending?.request_id ? saved.pending : null,
      advancedOpen: saved.advancedOpen === true, optionsOpen: saved.optionsOpen === true,
    }
  },
}))
