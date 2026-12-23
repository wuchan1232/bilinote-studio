import request from '@/utils/request'
import type { AnkiCard } from '@/utils/structuredExport'

export type ObsidianWriteResult = {
  status: 'created' | 'updated' | 'unchanged' | 'copied'
  path: string
  relative_path: string
  baseline_synced?: boolean
  warning?: string
  looks_like_vault: boolean
} | {
  status: 'conflict'
  conflict_reason: 'external_edit' | 'missing_baseline' | 'multiple_matches' | 'target_changed_during_confirm'
  candidates: { path: string; sha256: string }[]
  looks_like_vault: boolean
  path?: never
  relative_path?: never
}

export interface AnkiPushResult {
  deck: string
  note_type: string
  added: number
  duplicates: number
  failed: number
}

export const writeObsidianNote = async (payload: {
  vault_path: string
  subfolder?: string
  filename: string
  content: string
  task_id: string
  conflict_action?: 'overwrite' | 'save_copy'
  expected_target_path?: string
  expected_target_sha256?: string
  attachments?: { token: string; source: string }[]
}): Promise<ObsidianWriteResult> => {
  return await request.post('/integrations/obsidian/write', payload, { suppressToast: true })
}

export const getAnkiStatus = async (): Promise<{ version: number; decks: string[] }> => {
  return await request.get('/integrations/anki/status', { suppressToast: true })
}

export const pushAnkiCards = async (payload: {
  cards: AnkiCard[]
  deck?: string
  note_type?: string
}): Promise<AnkiPushResult> => {
  return await request.post('/integrations/anki/push', payload, { suppressToast: true })
}
