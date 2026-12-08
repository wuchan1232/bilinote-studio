import assert from 'node:assert/strict'
import type { LibrarySearchHit } from '../src/services/librarySearch.ts'
import {
  createAsyncRequestGuard,
  dedupePaletteNoteHits,
  isImeComposing,
  libraryHitToNavigationSource,
  paletteNoteItemId,
  resolveActiveItemId,
  selectVisibleSearchHits,
  stepActiveItemId,
} from '../src/utils/librarySearchNavigation.ts'

const makeHit = (overrides: Partial<LibrarySearchHit>): LibrarySearchHit => ({
  note_id: 'note-1',
  title: 'Python Asyncio',
  archived: false,
  folder_id: 'default',
  folder_name: '默认文件夹',
  version_id: 'v1',
  source_id: 'note-1:v1:s1',
  section_id: 's1',
  section_title: '核心原理',
  text: 'Python Asyncio 调度器',
  excerpt: 'Python Asyncio 调度器',
  match_kind: 'body',
  match_text: 'Python Asyncio',
  match_start_utf16: 4,
  match_end_utf16: 18,
  ...overrides,
})

// 1. Unified hit -> NavigationSource mapping for body and title hits.
const bodySource = libraryHitToNavigationSource(makeHit({ match_kind: 'body', match_start_utf16: 10, match_end_utf16: 24 }))
assert.equal(bodySource.source_type, 'note')
assert.equal(bodySource.note_id, 'note-1')
assert.equal(bodySource.version_id, 'v1')
assert.equal(bodySource.section_id, 's1')
assert.deepEqual(bodySource.search_match, { start: 10, end: 24, text: 'Python Asyncio' })
assert.equal(bodySource.metadata_only, undefined)

const titleSource = libraryHitToNavigationSource(
  makeHit({ note_id: 'note-2', version_id: '', source_id: 'note:note-2::metadata', section_id: 'metadata', match_kind: 'title', archived: true }),
)
assert.equal(titleSource.source_type, 'note')
assert.equal(titleSource.note_id, 'note-2')
assert.equal(titleSource.version_id, undefined)
assert.equal(titleSource.archived, true)
assert.equal(titleSource.metadata_only, true)
assert.equal(titleSource.search_match, undefined)

const titleWithVersionSource = libraryHitToNavigationSource(
  makeHit({ note_id: 'note-3', version_id: 'v2', source_id: 'note:note-3:v2:metadata', section_id: 'metadata', match_kind: 'title' }),
)
assert.equal(titleWithVersionSource.version_id, undefined)
assert.equal(titleWithVersionSource.metadata_only, true)

// 2. CommandPalette deduplication accepts remote title hits and prefers body hit over title hit for same note_id.
const deduped = dedupePaletteNoteHits([
  makeHit({ note_id: 'n1', source_id: 'n1:title', match_kind: 'title' }),
  makeHit({ note_id: 'n2', source_id: 'n2:title', match_kind: 'title', archived: true }),
  makeHit({ note_id: 'n1', source_id: 'n1:body', match_kind: 'body', section_id: 'sec-2' }),
  makeHit({ note_id: 'n1', source_id: 'n1:body-dup', match_kind: 'body', section_id: 'sec-3' }),
])
assert.deepEqual(
  deduped.remote.map(item => [item.note_id, item.match_kind, item.source_id]),
  [
    ['n1', 'body', 'n1:body'],
    ['n2', 'title', 'n2:title'],
  ],
)
assert.equal(deduped.supersededLocalIds.has('n1'), true)
assert.equal(deduped.supersededLocalIds.has('n2'), true)
assert.equal(deduped.supersededLocalIds.has('n3'), false)

// 3. Stale async response guard + synchronous query-scoped visibility prevents stale first-submit hits.
const guard = createAsyncRequestGuard()
const t1 = guard.next()
const scopedFromT1 = { token: t1, hits: [makeHit({ note_id: 'stale-note' })] }
assert.equal(selectVisibleSearchHits(scopedFromT1, guard.current()).length, 1)
const t2 = guard.next()
assert.equal(guard.isLatest(t1), false)
assert.equal(guard.isLatest(t2), true)
assert.deepEqual(selectVisibleSearchHits(scopedFromT1, guard.current()), [])
guard.invalidate()
assert.equal(guard.isLatest(t2), false)

// 4. Unified note:<note_id> keeps keyboard focus pinned on the same note when remote dedupe replaces a local item.
const beforeRemoteIds = [paletteNoteItemId('n1'), paletteNoteItemId('n2')]
const selectedBeforeRemote = stepActiveItemId(beforeRemoteIds, beforeRemoteIds[0], 1)
assert.equal(selectedBeforeRemote, 'note:n2')
const afterRemoteIds = [paletteNoteItemId('n2'), paletteNoteItemId('n1')]
assert.equal(resolveActiveItemId(afterRemoteIds, selectedBeforeRemote), 'note:n2')

// 4. Stable ID keyboard focus stepping & IME composition guard.
const ids = ['hit:a', 'hit:b', 'hit:c']
assert.equal(resolveActiveItemId(ids, null), 'hit:a')
assert.equal(resolveActiveItemId(ids, 'hit:b'), 'hit:b')
assert.equal(resolveActiveItemId(ids, 'hit:gone'), 'hit:a')
assert.equal(resolveActiveItemId([], 'hit:a'), null)

assert.equal(stepActiveItemId(ids, 'hit:a', 1), 'hit:b')
assert.equal(stepActiveItemId(ids, 'hit:c', 1), 'hit:a')
assert.equal(stepActiveItemId(ids, 'hit:a', -1), 'hit:c')
assert.equal(stepActiveItemId(ids, null, -1), 'hit:c')
assert.equal(stepActiveItemId(ids, null, 1), 'hit:a')

assert.equal(isImeComposing({ isComposing: true }), true)
assert.equal(isImeComposing({ nativeEvent: { isComposing: true } }), true)
assert.equal(isImeComposing({ keyCode: 229 }), true)
assert.equal(isImeComposing({ nativeEvent: { keyCode: 229 } }), true)
assert.equal(isImeComposing({ isComposing: false, keyCode: 13 }), false)

console.log('Library navigation checks passed.')
