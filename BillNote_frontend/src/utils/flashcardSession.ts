import type { FlashcardDeckItem, Rating } from '../services/flashcards'
import { areAllOcclusionsRevealed, revealAllOcclusionsMap } from './imageOcclusion'

export interface SessionState {
  cards: FlashcardDeckItem[]
  index: number
  flipped: boolean
  revealed: Record<string, boolean>
  picked?: string
  completedCount: number
  againCount: number
  repeatCounts: Record<string, number>
}
export const createInitialFlashcardSession = (cards: FlashcardDeckItem[]): SessionState => ({
  cards: [...cards], index: 0, flipped: false, revealed: {}, completedCount: 0, againCount: 0, repeatCounts: {},
})
export const currentSessionCard = (s: SessionState): FlashcardDeckItem | undefined => s.cards[s.index]
export const isFlashcardSessionDone = (s: SessionState) => s.index >= s.cards.length

export function flipFlashcardSession(s: SessionState): SessionState {
  const card = currentSessionCard(s)
  return !card || s.flipped ? s : {
    ...s, flipped: true, revealed: revealAllOcclusionsMap(card.occlusions ?? []),
  }
}
export function toggleSessionOcclusion(s: SessionState, id: string): SessionState {
  const boxes = currentSessionCard(s)?.occlusions ?? []
  if (s.flipped || !boxes.some(r => r.id === id)) return s
  const revealed = { ...s.revealed, [id]: true }
  return { ...s, revealed, flipped: areAllOcclusionsRevealed(boxes, revealed) }
}
export function pickSessionQuizOption(s: SessionState, key: string): SessionState {
  if (s.flipped || !currentSessionCard(s)?.options?.some(o => o.key === key)) return s
  return flipFlashcardSession({ ...s, picked: key })
}
export function advanceSessionAfterRating(s: SessionState, rating: Rating, updatedPatch?: Partial<FlashcardDeckItem>): SessionState {
  const card = currentSessionCard(s)
  if (!card || !s.flipped || ![1, 2, 3, 4].includes(rating)) return s
  const key = card.card_key
  const times = s.repeatCounts[key] ?? 0
  const requeue = rating === 1 && times < 2
  return {
    cards: requeue ? [...s.cards, { ...card, ...updatedPatch }] : s.cards,
    index: s.index + 1, flipped: false, picked: undefined, revealed: {},
    completedCount: s.completedCount + (requeue ? 0 : 1),
    againCount: s.againCount + (rating === 1 ? 1 : 0),
    repeatCounts: requeue ? { ...s.repeatCounts, [key]: times + 1 } : s.repeatCounts,
  }
}
export function mapKeyToFlashcardAction(key: string, opts: { flipped: boolean; ctrlOrMeta?: boolean; altKey?: boolean }) {
  if (opts.ctrlOrMeta || opts.altKey) return null
  if (key === 'Escape') return 'close'
  if (key === 'o' || key === 'O') return 'open_note'
  if (key === ' ' || key === 'Spacebar') return 'flip'
  if (opts.flipped && /^[1-4]$/.test(key)) return Number(key) as Rating
  return null
}
