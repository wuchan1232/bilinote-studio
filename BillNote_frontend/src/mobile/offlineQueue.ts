import type { Rating } from './api'

export interface StorageLike {
  getItem(key: string): string | null
  setItem(key: string, value: string): void
  removeItem(key: string): void
}
const key = 'bilinote-mobile-rate-queue-v1'
type Item = { payload: Rating; uncertain: boolean }
type Result = { synced: number; remaining: number; dropped: number }
const identity = (p: Rating) => JSON.stringify([p.task_id, p.source_kind, p.section_id || '', p.card_id || '', p.annotation_id || ''])
const active = new WeakMap<StorageLike, Promise<Result>>()
const generation = new WeakMap<StorageLike, number>()
const project = (p: Rating): Rating => {
  if (!p || !/^[\w-][\w.-]{0,511}$/.test(p.task_id) ||
    !['pit', 'qa', 'wrong_quiz', 'image_occlusion'].includes(p.source_kind) || ![1, 2, 3, 4].includes(p.rating)) {
    throw new Error('评分无效')
  }
  const result: Rating = { task_id: p.task_id, source_kind: p.source_kind, rating: p.rating }
  for (const k of ['section_id', 'annotation_id', 'card_id', 'selected_key'] as const) {
    const value = p[k]
    if (typeof value === 'string' && value && value.length <= 512) result[k] = value
  }
  return result
}
export function readPendingRatings(storage: StorageLike = sessionStorage): Item[] {
  const data: unknown = JSON.parse(storage.getItem(key) || '[]')
  if (!Array.isArray(data)) throw new Error('同步记录无效')
  return data.map(row => ({ payload: project(row.payload), uncertain: row.uncertain !== false }))
}

export function clearPendingRatings(storage: StorageLike = sessionStorage) {
  generation.set(storage, (generation.get(storage) || 0) + 1)
  active.delete(storage)
  storage.removeItem(key)
}

export function enqueuePendingRating(payload: Rating, storage: StorageLike = sessionStorage) {
  const rows = readPendingRatings(storage)
  const clean = project(payload)
  if (rows.some(row => identity(row.payload) === identity(clean))) return false
  if (rows.length >= 500) throw new Error('请先同步待提交的评分')
  storage.setItem(key, JSON.stringify([...rows, { payload: clean, uncertain: false }]))
  return true
}

// A timeout can happen after the server committed the review. Mark before dispatch;
// never re-send such a row automatically without a server idempotency guarantee.
export function flushPendingRatings(submitFn: (p: Rating) => Promise<unknown>, storage: StorageLike = sessionStorage) {
  const previous = active.get(storage)
  if (previous) return previous
  const epoch = generation.get(storage)
  const run = async (): Promise<Result> => {
    let synced = 0
    let dropped = 0
    for (;;) {
      if (generation.get(storage) !== epoch) return { synced, remaining: 0, dropped }
      const rows = readPendingRatings(storage)
      if (!rows.length || rows[0].uncertain) return { synced, dropped, remaining: rows.length }
      rows[0].uncertain = true
      storage.setItem(key, JSON.stringify(rows))
      try {
        await submitFn(rows[0].payload)
        synced++
      } catch (e) {
        const status = Number((e as { status?: number })?.status)
        if (generation.get(storage) !== epoch) return { synced, remaining: 0, dropped }
        if (!(status >= 400 && status < 500) || [401, 403, 408, 429].includes(status)) {
          const pending = readPendingRatings(storage)
          if (status === 429 && pending.length) {
            pending[0].uncertain = false
            storage.setItem(key, JSON.stringify(pending))
          }
          return { synced, remaining: pending.length, dropped }
        }
        dropped++
      }
      if (generation.get(storage) === epoch) storage.setItem(key, JSON.stringify(readPendingRatings(storage).slice(1)))
    }
  }
  const flight = run().finally(() => { if (active.get(storage) === flight) active.delete(storage) })
  active.set(storage, flight)
  return flight
}

export function resolveUncertainRating(retry: boolean, storage: StorageLike = sessionStorage) {
  if (active.has(storage)) return
  const rows = readPendingRatings(storage)
  if (!rows[0]?.uncertain) return
  if (retry) rows[0].uncertain = false
  else rows.shift()
  storage.setItem(key, JSON.stringify(rows))
}
