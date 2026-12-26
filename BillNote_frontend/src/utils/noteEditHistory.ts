export interface PersistedEditHistory<T> {
  entries: T[]
  index: number
}

const STORAGE_PREFIX = 'bilinote-edit-history:v1'
const MAX_HISTORY_ENTRIES = 40

function storageKey(taskId: string, kind: 'structured' | 'markdown'): string {
  return `${STORAGE_PREFIX}:${taskId}:${kind}`
}

// History is a disposable cache. Never touch note data, drafts or other origin storage.
export function clearEditHistory(taskId: string): void {
  if (!taskId || typeof window === 'undefined') return
  for (const kind of ['structured', 'markdown'] as const) {
    try { window.localStorage.removeItem(storageKey(taskId, kind)) } catch { /* storage unavailable */ }
  }
}

export function pruneSingleEntryEditHistories(): void {
  if (typeof window === 'undefined') return
  try {
    const storage = window.localStorage
    const keys: string[] = []
    for (let i = 0; i < storage.length; i++) {
      const key = storage.key(i)
      if (key?.startsWith(STORAGE_PREFIX + ':')) keys.push(key)
    }
    for (const key of keys) {
      // A read error is not evidence of a corrupt value.
      let raw: string | null
      try { raw = storage.getItem(key) } catch { continue }
      if (raw === null) continue
      try {
        const parsed = JSON.parse(raw)
        if (Array.isArray(parsed?.entries) && parsed.entries.length > 1) continue
      } catch { /* invalid JSON is disposable */ }
      try {
        // Recheck in case a different tab just started editing this note.
        if (storage.getItem(key) === raw) storage.removeItem(key)
      } catch { /* leave the cache untouched when storage is restricted */ }
    }
  } catch { /* storage access/enumeration may be disabled */ }
}

function canonicalize(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(canonicalize)
  if (value && typeof value === 'object') {
    const out: Record<string, unknown> = {}
    for (const key of Object.keys(value as Record<string, unknown>).sort()) {
      const val = (value as Record<string, unknown>)[key]
      if (val !== undefined) out[key] = canonicalize(val)
    }
    return out
  }
  return value
}

function snapshotKey<T>(value: T): string {
  return typeof value === 'string' ? value : JSON.stringify(canonicalize(value))
}

function writeHistory<T>(
  taskId: string,
  kind: 'structured' | 'markdown',
  history: PersistedEditHistory<T>,
): PersistedEditHistory<T> {
  if (typeof window === 'undefined' || !taskId) return history
  let next = history
  while (next.entries.length > 1) {
    try {
      window.localStorage.setItem(storageKey(taskId, kind), JSON.stringify(next))
      return next
    } catch {
      // 配额不足时优先移除靠近早期的中间记录，始终保留起点(index 0)与当前位置附近状态
      const dropIndex = next.index > 1 ? 1 : next.entries.length - 1
      if (dropIndex === next.index) break
      const entries = next.entries.filter((_, idx) => idx !== dropIndex)
      const index = dropIndex < next.index ? next.index - 1 : next.index
      next = { entries, index }
    }
  }
  try {
    window.localStorage.setItem(storageKey(taskId, kind), JSON.stringify(next))
  } catch {
    // 忽略受限环境下的存储失败，保持内存态历史可用
  }
  return next
}

export function loadEditHistory<T>(
  taskId: string,
  kind: 'structured' | 'markdown',
  current: T,
  fallbackInitial?: T | null,
): PersistedEditHistory<T> {
  const currentKey = snapshotKey(current)
  const fallbackKey = fallbackInitial != null ? snapshotKey(fallbackInitial) : null

  if (typeof window !== 'undefined' && taskId) {
    try {
      const raw = window.localStorage.getItem(storageKey(taskId, kind))
      if (raw) {
        const parsed = JSON.parse(raw) as Partial<PersistedEditHistory<T>>
        if (
          Array.isArray(parsed.entries)
          && parsed.entries.length > 0
          && typeof parsed.index === 'number'
          && parsed.index >= 0
          && parsed.index < parsed.entries.length
        ) {
          const entries = parsed.entries as T[]
          let index = parsed.index
          if (snapshotKey(entries[index]) === currentKey) {
            return { entries, index }
          }
          const matched = entries.findIndex(item => snapshotKey(item) === currentKey)
          if (matched >= 0) {
            return { entries, index: matched }
          }
          const nextEntries = [...entries.slice(0, index + 1), current]
          while (nextEntries.length > MAX_HISTORY_ENTRIES) {
            nextEntries.splice(1, 1)
          }
          index = nextEntries.length - 1
          return { entries: nextEntries, index }
        }
      }
    } catch {
      // 忽略损坏缓存，回退至当前内容重建历史栈
    }
  }

  const initial: PersistedEditHistory<T> =
    fallbackInitial != null && fallbackKey !== currentKey
      ? { entries: [fallbackInitial, current], index: 1 }
      : { entries: [current], index: 0 }
  return initial
}

export function pushEditHistory<T>(
  taskId: string,
  kind: 'structured' | 'markdown',
  history: PersistedEditHistory<T>,
  nextValue: T,
): PersistedEditHistory<T> {
  if (history.entries[history.index] !== undefined && snapshotKey(history.entries[history.index]) === snapshotKey(nextValue)) {
    return history
  }
  const entries = [...history.entries.slice(0, history.index + 1), nextValue]
  while (entries.length > MAX_HISTORY_ENTRIES) {
    // 始终保留 index 0（最初起点/AI 原版），确保永久可一路退回最初版本
    entries.splice(1, 1)
  }
  return writeHistory(taskId, kind, { entries, index: entries.length - 1 })
}

export function stepEditHistory<T>(
  taskId: string,
  kind: 'structured' | 'markdown',
  history: PersistedEditHistory<T>,
  delta: -1 | 1,
): { nextHistory: PersistedEditHistory<T>; value: T } | null {
  const targetIndex = history.index + delta
  if (targetIndex < 0 || targetIndex >= history.entries.length) return null
  const nextHistory = writeHistory(taskId, kind, { entries: history.entries, index: targetIndex })
  return { nextHistory, value: nextHistory.entries[nextHistory.index] }
}

export function replaceHistoryEntry<T>(
  taskId: string,
  kind: 'structured' | 'markdown',
  history: PersistedEditHistory<T>,
  value: T,
): PersistedEditHistory<T> {
  if (snapshotKey(history.entries[history.index]) === snapshotKey(value)) return history
  const entries = history.entries.map((item, idx) => (idx === history.index ? value : item))
  return writeHistory(taskId, kind, { entries, index: history.index })
}

/**
 * 将普通 Markdown 按逻辑段落栏切分（保护 fenced code block 内部空行不被拆分），
 * 供编辑模式下点击单栏原地编辑使用。
 */
export function splitMarkdownBlocks(markdown: string): string[] {
  const normalized = (markdown || '').replace(/\r\n/g, '\n')
  if (!normalized.trim()) return []
  const lines = normalized.split('\n')
  const blocks: string[] = []
  let buffer: string[] = []
  let fenceMarker: string | null = null

  const flush = () => {
    const joined = buffer.join('\n').trimEnd()
    if (joined.trim()) blocks.push(joined)
    buffer = []
  }

  for (const line of lines) {
    const trimmed = line.trim()
    const fenceMatch = trimmed.match(/^(`{3,}|~{3,})/)
    if (fenceMatch) {
      if (!fenceMarker) {
        fenceMarker = fenceMatch[1][0].repeat(fenceMatch[1].length)
      } else if (trimmed.startsWith(fenceMarker) && trimmed.slice(fenceMarker.length).trim() === '') {
        fenceMarker = null
      }
      buffer.push(line)
      continue
    }
    if (!fenceMarker && trimmed === '') {
      flush()
      continue
    }
    buffer.push(line)
  }
  flush()
  return blocks
}

export function joinMarkdownBlocks(blocks: string[]): string {
  return blocks
    .map(block => block.trimEnd())
    .filter(block => block.trim().length > 0)
    .join('\n\n')
}
