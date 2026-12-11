import request from '@/utils/request'
import type { AnkiCard } from '@/utils/structuredExport'

export interface ObsidianWriteResult {
  status: 'created' | 'updated'
  path: string
  relative_path: string
  looks_like_vault: boolean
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
