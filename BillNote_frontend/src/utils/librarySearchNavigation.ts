import type { LibrarySearchHit } from '@/services/librarySearch'
import type { NavigationSource } from '@/store/sourceNavigationStore'

export interface KeyboardImeEventLike {
  isComposing?: boolean
  keyCode?: number
  nativeEvent?: {
    isComposing?: boolean
    keyCode?: number
  }
}

export function isImeComposing(event: KeyboardImeEventLike): boolean {
  return Boolean(
    event.isComposing
    || event.nativeEvent?.isComposing
    || event.keyCode === 229
    || event.nativeEvent?.keyCode === 229,
  )
}

export function libraryHitToNavigationSource(hit: LibrarySearchHit): NavigationSource {
  if (hit.match_kind === 'body') {
    return {
      source_type: 'note',
      ...hit,
      search_match: { start: hit.match_start_utf16, end: hit.match_end_utf16, text: hit.match_text },
    }
  }
  const { version_id: _omittedVersionId, ...rest } = hit
  return {
    source_type: 'note',
    ...rest,
    metadata_only: true,
  }
}

export function paletteNoteItemId(noteId: string): string {
  return `note:${noteId}`
}

export interface ScopedSearchHits<T> {
  token: number
  hits: T[]
}

export function selectVisibleSearchHits<T>(scoped: ScopedSearchHits<T>, currentToken: number): T[] {
  return scoped.token === currentToken ? scoped.hits : []
}

/**
 * Deduplicate remote search hits by note_id (preferring body-located hit over title-only hit)
 * and report note_ids that supersede local title-only note entries in the command palette.
 */
export function dedupePaletteNoteHits(
  remoteHits: readonly LibrarySearchHit[],
): { remote: LibrarySearchHit[]; supersededLocalIds: Set<string> } {
  const ordered: LibrarySearchHit[] = []
  const indexByNoteId = new Map<string, number>()

  for (const hit of remoteHits) {
    if (!hit?.note_id) continue
    const existingIndex = indexByNoteId.get(hit.note_id)
    if (existingIndex === undefined) {
      indexByNoteId.set(hit.note_id, ordered.length)
      ordered.push(hit)
      continue
    }
    if (ordered[existingIndex].match_kind !== 'body' && hit.match_kind === 'body') {
      ordered[existingIndex] = hit
    }
  }

  return {
    remote: ordered,
    supersededLocalIds: new Set(indexByNoteId.keys()),
  }
}

export function resolveActiveItemId(ids: readonly string[], currentId: string | null): string | null {
  if (!ids.length) return null
  if (currentId && ids.includes(currentId)) return currentId
  return ids[0]
}

export function stepActiveItemId(
  ids: readonly string[],
  currentId: string | null,
  delta: 1 | -1,
): string | null {
  if (!ids.length) return null
  const index = currentId ? ids.indexOf(currentId) : -1
  if (index < 0) return delta > 0 ? ids[0] : ids[ids.length - 1]
  return ids[(index + delta + ids.length) % ids.length]
}

export interface AsyncRequestGuard {
  next: () => number
  invalidate: () => number
  isLatest: (token: number) => boolean
  current: () => number
}

export function createAsyncRequestGuard(): AsyncRequestGuard {
  let latest = 0
  return {
    next: () => {
      latest += 1
      return latest
    },
    invalidate: () => {
      latest += 1
      return latest
    },
    isLatest: (token: number) => token === latest,
    current: () => latest,
  }
}
