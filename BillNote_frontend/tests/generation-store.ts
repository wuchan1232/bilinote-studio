import assert from 'node:assert/strict'
const local = new Map<string, string>()
Object.assign(globalThis, { localStorage: {
  getItem: (name: string) => local.get(name) ?? null,
  setItem: (name: string, value: string) => { local.set(name, value) },
  removeItem: (name: string) => { local.delete(name) },
} })
const { useTaskStore: store } = await import('../src/store/taskStore')
const { default: request } = await import('../src/utils/request')
await store.persist.rehydrate()
store.getState().addPendingTask('saved', 'bilibili', { provider_id: 'p', model_name: 'm', request_id: 'previous-request' })
store.getState().updateTaskContent('saved', { status: 'SUCCESS', markdown: 'old saved note' })
const old = store.getState().tasks[0].markdown
store.getState().updateTaskContent('saved', { status: 'SUCCESS', markdown: 'duplicate', statusMessage: '完成', lastStatusAt: 22 })
assert.equal(store.getState().tasks[0].markdown, old)
assert.equal(store.getState().tasks[0].lastStatusAt, 22)
const calls: any[] = []
request.post = (async (_path: string, body: any) => { calls.push(body); throw { code: -1, msg: 'response unavailable' } }) as typeof request.post
const originalError = console.error
console.error = () => undefined
await assert.rejects(store.getState().retryTask('saved'), error => (error as any).msg === 'response unavailable')
console.error = originalError
assert.equal(calls.length, 1, 'failed submission is never retried automatically')
assert.equal(store.getState().tasks[0].markdown, old, 'unknown submission keeps old versions')
assert.equal(store.getState().tasks[0].status, 'SUBMISSION_UNKNOWN')
assert.equal(store.getState().tasks[0].submissionError, 'response unavailable')
assert.notEqual(calls[0].request_id, 'previous-request', 'explicit regeneration creates a fresh request ID')
assert.equal(store.getState().tasks[0].formData.request_id, calls[0].request_id, 'unknown accepted request keeps the submitted ID')
await assert.rejects(store.getState().retryTask('saved'), /避免重复提交/)
assert.equal(calls.length, 1, 'unknown acceptance blocks another paid POST')
store.getState().updateTaskContent('saved', { status: 'SUCCESS', submissionError: undefined })
request.post = (async (_path: string, body: any) => { calls.push(body); return { task_id: body.task_id } }) as typeof request.post
await store.getState().retryTask('saved', { provider_id: 'p', model_name: 'm', request_id: 'user-attempt' })
assert.equal(calls[1].request_id, 'user-attempt')
assert.equal(store.getState().tasks[0].status, 'PENDING')
assert.equal(store.getState().tasks[0].markdown, old)
assert.equal(store.getState().tasks[0].submissionError, undefined)
assert.equal(store.getState().tasks[0].formData.request_id, 'user-attempt')
assert.equal(typeof store.getState().tasks[0].attemptStartedAt, 'number')
assert.equal(store.getState().tasks[0].last_active_status, 'PENDING')
assert.equal(store.getState().tasks[0].finished_at, undefined)
store.getState().updateTaskContent('saved', { status: 'FAILED', statusMessage: 'finish_reason=length', last_active_status: 'SUMMARIZING', finished_at: '2026-10-11T00:00:06Z' })
const remote = { ...store.getState().tasks[0], statusMessage: undefined, last_active_status: undefined, finished_at: undefined }
request.get = (async () => remote) as typeof request.get
await store.getState().loadTask('saved')
assert.equal(store.getState().tasks[0].statusMessage, 'finish_reason=length', 'opening a note preserves terminal message omitted by old endpoint')
assert.equal(store.getState().tasks[0].last_active_status, 'SUMMARIZING')
request.get = (async () => [remote]) as typeof request.get
await store.getState().syncNotes()
assert.equal(store.getState().tasks[0].statusMessage, 'finish_reason=length', 'startup sync preserves same-attempt terminal details')
assert.equal(store.getState().tasks[0].finished_at, '2026-10-11T00:00:06Z')
let resolveDetail!: (value: any) => void
request.get = (async () => new Promise(resolve => { resolveDetail = resolve })) as typeof request.get
const staleLoad = store.getState().loadTask('saved')
await store.getState().retryTask('saved', { provider_id: 'p', model_name: 'm', request_id: 'next-attempt' })
resolveDetail(remote)
await staleLoad
assert.equal(store.getState().tasks[0].status, 'PENDING', 'late detail cannot roll back a new generation')
assert.equal(store.getState().tasks[0].last_active_status, 'PENDING')
store.getState().updateTaskContent('saved', { status: 'FAILED', statusMessage: 'prior failure' })
const rejectedId = store.getState().tasks[0].formData.request_id
request.post = (async () => { throw { code: 400, msg: '明确拒绝' } }) as typeof request.post
console.error = () => undefined
await assert.rejects(store.getState().retryTask('saved'), error => (error as any).code === 400)
console.error = originalError
assert.equal(store.getState().tasks[0].status, 'FAILED', 'explicit rejection keeps prior terminal status')
assert.equal(store.getState().tasks[0].formData.request_id, rejectedId, 'explicit rejection does not replace the accepted request ID')
let releasePost!: (value: any) => void
let concurrentPosts = 0
request.post = (async (_path: string, body: any) => {
  concurrentPosts++
  const persisted = (await store.persist.getOptions().storage!.getItem('task-storage'))!
  assert.equal(persisted.state.tasks[0].formData.request_id, body.request_id, 'request ID is durable before POST')
  assert.equal(persisted.state.tasks[0].status, 'SUBMISSION_UNKNOWN')
  return new Promise(resolve => { releasePost = resolve })
}) as typeof request.post
const firstPost = store.getState().retryTask('saved')
await assert.rejects(store.getState().retryTask('saved'), /避免重复提交/)
await new Promise(resolve => setTimeout(resolve, 0))
assert.equal(concurrentPosts, 1, 'simultaneous retries are single-flight before POST returns')
releasePost({ task_id: 'saved' })
await firstPost
assert.equal(store.getState().tasks[0].status, 'PENDING')
store.getState().updateTaskContent('saved', { status: 'FAILED' })
request.post = (async () => { throw { code: -1, msg: 'request never reached server' } }) as typeof request.post
console.error = () => undefined
await assert.rejects(store.getState().retryTask('saved'))
console.error = originalError
const uncertainId = store.getState().tasks[0].formData.request_id
let resumedPosts = 0
request.post = (async (_path: string, body: any) => {
  resumedPosts++
  assert.equal(body.request_id, uncertainId, 'explicit recovery uses the saved ID, never a new paid attempt')
  assert.equal(body.resume_submission, undefined, 'client-only control is not sent to server')
  return new Promise(resolve => { releasePost = resolve })
}) as typeof request.post
const resumed = store.getState().resumeSubmission('saved')
await assert.rejects(store.getState().resumeSubmission('saved'), /避免重复提交/)
await new Promise(resolve => setTimeout(resolve, 0))
assert.equal(resumedPosts, 1, 'explicit same-ID recovery is single-flight')
releasePost({ task_id: 'saved' })
await resumed
assert.equal(store.getState().tasks[0].status, 'PENDING', 'never-accepted request has a safe explicit recovery')
assert.equal(store.getState().tasks[0].formData.request_id, uncertainId)
store.getState().updateTaskContent('saved', { status: 'FAILED', cancelled: true, statusMessage: '已取消' })
request.post = (async (_path: string, body: any) => ({ task_id: body.task_id })) as typeof request.post
await store.getState().retryTask('saved', { provider_id: 'p', model_name: 'm', request_id: 'after-cancel' })
assert.equal(store.getState().tasks[0].cancelled, false, 'new retry clears stale cancelled flag')
assert.equal(store.getState().tasks[0].status, 'PENDING')

// syncNotes skips POST /notes/import when server already has all local task IDs,
// and only uploads truly missing legacy-local tasks.
const importPayloads: any[] = []
const existingTask = store.getState().tasks[0]
request.get = (async () => [existingTask]) as typeof request.get
request.post = (async (path: string, body: any) => {
  if (path === '/notes/import') importPayloads.push(body)
  return []
}) as typeof request.post
await store.getState().syncNotes()
assert.equal(importPayloads.length, 0, 'syncNotes must not re-upload tasks already present on server')

store.getState().addPendingTask('legacy-only', 'bilibili', { provider_id: 'p', model_name: 'm', request_id: 'legacy-req' })
const legacyTask = store.getState().tasks.find(t => t.id === 'legacy-only')!
let listCalls = 0
request.get = (async () => {
  listCalls++
  return listCalls === 1 ? [existingTask] : [existingTask, legacyTask]
}) as typeof request.get
await store.getState().syncNotes()
assert.equal(importPayloads.length, 1, 'syncNotes uploads only tasks missing on server')
assert.deepEqual(importPayloads[0].tasks.map((t: any) => t.id), ['legacy-only'])

// Concurrent syncNotes calls share one in-flight request, then reset for subsequent syncs.
let concurrentLists = 0
let releaseList!: (value: any) => void
request.get = (async () => {
  concurrentLists++
  return new Promise(resolve => { releaseList = resolve })
}) as typeof request.get
const p1 = store.getState().syncNotes()
const p2 = store.getState().syncNotes()
assert.equal(concurrentLists, 1, 'concurrent syncNotes calls deduplicate into a single list request')
releaseList([existingTask, legacyTask])
await Promise.all([p1, p2])
request.get = (async () => { concurrentLists++; return [existingTask, legacyTask] }) as typeof request.get
await store.getState().syncNotes()
assert.equal(concurrentLists, 2, 'subsequent syncNotes runs normally after prior sync settles')

// New in-flight PENDING task created while listNotes() is in flight survives stale remote snapshot,
// while a pre-existing completed note deleted remotely is not resurrected.
store.getState().addPendingTask('remote-deleted-old', 'bilibili', { provider_id: 'p', model_name: 'm', request_id: 'old-deleted-req' })
store.getState().updateTaskContent('remote-deleted-old', { status: 'SUCCESS', markdown: 'deleted on server' })
let releaseRaceList!: (value: any) => void
let raceListCalls = 0
request.get = (async () => {
  raceListCalls++
  if (raceListCalls === 1) return new Promise(resolve => { releaseRaceList = resolve })
  return [existingTask, legacyTask]
}) as typeof request.get
const racingSync = store.getState().syncNotes()
store.getState().addPendingTask('sync-new-pending', 'bilibili', { provider_id: 'p', model_name: 'm', request_id: 'fresh-pending-req' })
store.getState().setCurrentTask('sync-new-pending')
// Server snapshot does not contain either remote-deleted-old or the just-created sync-new-pending.
releaseRaceList([existingTask, legacyTask])
await racingSync
assert.ok(store.getState().tasks.some(t => t.id === 'sync-new-pending'), 'in-flight task added during syncNotes must survive stale remote snapshot')
assert.equal(store.getState().currentTaskId, 'sync-new-pending', 'currentTaskId pointing to newly added in-flight task must be preserved')
assert.equal(store.getState().tasks.some(t => t.id === 'remote-deleted-old'), false, 'pre-existing note deleted on server must not be resurrected')

// #21: a list read before a rename or archive must not put the old values back.
const finished = { ...existingTask, status: 'SUCCESS', note_title: { text: '旧名', source: 'ai' }, archived_at: null }
request.get = (async () => [finished]) as typeof request.get
await store.getState().syncNotes()
let releaseStaleList!: (value: any) => void
request.get = (async () => new Promise(resolve => { releaseStaleList = resolve })) as typeof request.get
const lateSync = store.getState().syncNotes()
store.getState().updateTaskContent(finished.id, { note_title: { text: '新名', source: 'manual' }, archived_at: '2026-01-02T00:00:00Z' } as any)
releaseStaleList([finished])
await lateSync
const renamedTask = store.getState().tasks.find(t => t.id === finished.id)!
assert.equal(renamedTask.note_title?.text, '新名', 'late list keeps the new name')
assert.equal(renamedTask.archived_at, '2026-01-02T00:00:00Z', 'late list keeps the archive state')

// #23: folders created by the backend appear although the sidebar was already loaded.
const { useFolderStore } = await import('../src/store/folderStore')
let folderState = { folders: [{ id: 'default', name: '默认文件夹' }], assignments: {} as Record<string, string> }
request.get = (async () => structuredClone(folderState)) as typeof request.get
await useFolderStore.getState().loadFolders()
folderState = { folders: [...folderState.folders, { id: 'course', name: '课程合集' }], assignments: { n1: 'course' } }
await useFolderStore.getState().refreshFolders()
assert.deepEqual(useFolderStore.getState().folders.map(folder => folder.id), ['default', 'course'])
assert.deepEqual(useFolderStore.getState().assignments, { n1: 'course' })

// #22: a finished note that is not in the list yet still opens, instead of leaving the previous one on screen.
const { openNoteSource } = await import('../src/utils/openNoteSource')
store.getState().setCurrentTask(finished.id)
request.get = (async (path: string) => path === '/note_folders' ? structuredClone(folderState) : { ...finished, id: 'n1' }) as typeof request.get
assert.equal(await openNoteSource({ source_type: 'note', note_id: 'n1', metadata_only: true }), true)
assert.equal(store.getState().currentTaskId, 'n1')
assert.equal(store.getState().getCurrentTask()?.id, 'n1')
assert.equal(useFolderStore.getState().selectedFolderId, 'course')
console.log('generation store: versions preserved / progress refresh / retry errors propagate / single submission / fresh ID / cancelled reset / incremental sync / in-flight race passed')
