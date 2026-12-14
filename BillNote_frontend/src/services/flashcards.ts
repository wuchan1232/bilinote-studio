import request from '@/utils/request'
import { appendStudioToken } from '@/utils/studioAuth'
import { localFlashcardPath, type OcclusionRect } from '@/utils/imageOcclusion'

export type Rating = 1 | 2 | 3 | 4
export type FlashcardSource = 'wrong_quiz' | 'pit' | 'qa' | 'image_occlusion'
export interface FlashcardFsrs {
  scheduler?: string
  fsrs_state: string
  stability: number
  difficulty: number
  lapses: number
  reps: number
  interval_days: number
  ease?: number
  review_count?: number
  last_rating?: Rating | null
  last_reviewed_at?: string | null
  next_review_at?: string | null
  rating_previews?: Record<string, { rating: Rating; interval_days: number; label: string }>
}
export interface FlashcardDeckItem {
  card_key: string
  source_kind: FlashcardSource
  task_id: string
  version_id?: string | null
  note_title: string
  section_id: string
  section_title: string
  annotation_id?: string
  card_id?: string
  front: string
  back: string
  options?: { key: string; text: string }[]
  correct_key?: string
  selected_key?: string
  image_url?: string
  occlusions?: OcclusionRect[]
  timestamp?: number | null
  timestamp_label?: string
  is_due: boolean
  mastered: boolean
  fsrs: FlashcardFsrs
  updated_at?: string
}
export interface FlashcardDeckResponse {
  cards: FlashcardDeckItem[]
  counts: {
    total: number; due_total: number; pending_total?: number; mastered_total?: number
    wrong_quiz: number; pit: number; qa: number; image_occlusion: number
  }
}
export interface FlashcardQuery {
  status?: 'due' | 'pending' | 'mastered' | 'all'
  source?: 'all' | FlashcardSource
  task_id?: string
  limit?: number
}
export interface FlashcardPayload {
  card_type: 'qa' | 'image_occlusion'
  section_id?: string
  section_title?: string
  front: string
  back?: string
  image_url?: string
  occlusions?: OcclusionRect[]
  timestamp?: number | null
  timestamp_label?: string
}
export interface NoteFlashcardRecord extends FlashcardPayload, Partial<FlashcardFsrs> {
  id: string; mastered: boolean; created_at?: string; updated_at?: string
}
export type RatingPayload = Pick<FlashcardDeckItem, 'task_id' | 'source_kind'> &
  Partial<Pick<FlashcardDeckItem, 'section_id' | 'annotation_id' | 'card_id' | 'selected_key' | 'mastered'>> &
  { rating: Rating }
export type RatingResult = Pick<FlashcardDeckItem, 'card_key' | 'source_kind' | 'task_id' | 'mastered' | 'is_due' | 'fsrs'>

const quiet = { suppressToast: true }
function notePath(taskId: string, cardId?: string) {
  const segment = (id: string) => {
    if (!id || id === '.' || id === '..') throw new Error('无效的笔记或卡片编号')
    return encodeURIComponent(id)
  }
  return `/learning/notes/${segment(taskId)}/flashcards` + (cardId === undefined ? '' : '/' + segment(cardId))
}
export function resolveFlashcardImageUrl(rawUrl: string, baseURL: string = request.defaults.baseURL || '/api') {
  try {
    const origin = new URL(baseURL, window.location.origin).origin
    if (origin !== new URL(request.defaults.baseURL || '/api', window.location.origin).origin) return ''
    const path = localFlashcardPath(rawUrl, origin)
    return path ? appendStudioToken(origin + path) : ''
  } catch { return '' }
}
export const fetchFlashcardDeck = (params: FlashcardQuery = {}) =>
  request.get<unknown, FlashcardDeckResponse>('/learning/flashcards/deck', { ...quiet, params })
export const rateFlashcard = (payload: RatingPayload) =>
  request.post<unknown, RatingResult>('/learning/flashcards/rate', payload, quiet)
export const listNoteFlashcards = (taskId: string) =>
  request.get<unknown, { items: NoteFlashcardRecord[] }>(notePath(taskId), quiet)
export const createNoteFlashcard = (taskId: string, data: FlashcardPayload) =>
  request.post<unknown, NoteFlashcardRecord>(notePath(taskId), data, quiet)
export const updateNoteFlashcard = (taskId: string, cardId: string, data: Partial<FlashcardPayload>) =>
  request.put<unknown, NoteFlashcardRecord>(notePath(taskId, cardId), data, quiet)
export const deleteNoteFlashcard = (taskId: string, cardId: string) =>
  request.delete<unknown, { deleted: boolean; id: string }>(notePath(taskId, cardId), quiet)
