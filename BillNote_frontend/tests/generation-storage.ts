import assert from 'node:assert/strict'
import { createTaskStorage } from '../src/utils/taskStorage'
import { recordWrites as writes } from './shims/record-storage-driver'
const storage = createTaskStorage<{ tasks: object[]; currentTaskId: string | null }>()
const markdown = [{ ver_id: 'saved', content: 'long saved note'.repeat(10000) }]
const task = { id: 'large', status: 'SUMMARIZING', markdown, attemptStartedAt: 1 }
const state = { tasks: [task], currentTaskId: 'large' }
await storage.setItem('test', { state, version: 0 })
assert.equal(writes.length, 1)
for (let i = 0; i < 20; i++) {
  await storage.setItem('test', { state: { ...state, tasks: [{ ...task, lastStatusAt: i, statusMessage: `progress ${i}`, pollingError: undefined }] }, version: 0 })
}
assert.equal(writes.length, 1, 'progress-only polls never reserialize large notes')
await storage.setItem('test', { state: { ...state, tasks: [{ ...task, status: 'SUCCESS' }] }, version: 0 })
assert.equal(writes.length, 2, 'business status changes are durable')
const restored = await storage.getItem('test')
assert.equal(restored?.state.tasks[0] && (restored.state.tasks[0] as any).markdown[0].ver_id, 'saved')
assert.equal((restored?.state.tasks[0] as any).lastStatusAt, undefined)
await storage.setItem('test', { state: { ...state, tasks: [{ ...task, status: 'FAILED', statusMessage: '模型限流', last_active_status: 'SUMMARIZING', started_at: '2026-10-11T00:00:00Z', finished_at: '2026-10-11T00:00:06Z' }] }, version: 0 })
assert.equal(((await storage.getItem('test'))?.state.tasks[0] as any).statusMessage, '模型限流', 'terminal failure reason survives reload')
assert.equal(((await storage.getItem('test'))?.state.tasks[0] as any).last_active_status, 'SUMMARIZING')
assert.equal(((await storage.getItem('test'))?.state.tasks[0] as any).finished_at, '2026-10-11T00:00:06Z')
console.log('generation storage: progress skips giant-note writes / durable changes persist / roundtrip passed')
await storage.setItem('test', { state: { ...state, tasks: [{ ...task, status: 'SUBMISSION_UNKNOWN', formData: { request_id: 'accepted-no-response' }, statusMessage: '正在核对', submissionError: 'response lost' }] }, version: 0 })
const unknown = (await storage.getItem('test'))?.state.tasks[0] as any
assert.equal(unknown.formData.request_id, 'accepted-no-response')
assert.equal(unknown.submissionError, 'response lost')
assert.equal(unknown.statusMessage, '正在核对')

// Per-task sharding: editing one task or switching selection never rewrites unrelated notes.
const other = { id: 'other', status: 'SUCCESS', markdown: [{ ver_id: 'other-v1', content: 'second note'.repeat(5000) }], attemptStartedAt: 2 }
await storage.setItem('test', { state: { tasks: [task, other], currentTaskId: 'large' }, version: 0 })
const beforeEdit = writes.length
await storage.setItem('test', { state: { tasks: [{ ...task, status: 'SUCCESS' }, other], currentTaskId: 'large' }, version: 0 })
assert.equal(writes.length, beforeEdit + 1)
assert.deepEqual(writes[writes.length - 1].changed, ['task:large'], 'updating one note only writes that task shard')
await storage.setItem('test', { state: { tasks: [{ ...task, status: 'SUCCESS' }, other], currentTaskId: 'other' }, version: 0 })
assert.deepEqual(writes[writes.length - 1].changed, ['currentTaskId'], 'switching current note never rewrites any task shard')

// Cold rehydration warms shard caches so immediate selection change remains single-field.
const coldStorage = createTaskStorage<{ tasks: object[]; currentTaskId: string | null }>()
const coldRestored = await coldStorage.getItem('test')
assert.equal(coldRestored?.state.tasks.length, 2)
assert.equal((coldRestored?.state.tasks[1] as any).id, 'other')
await coldStorage.setItem('test', { state: { tasks: coldRestored!.state.tasks, currentTaskId: 'large' }, version: 0 })
assert.deepEqual(writes[writes.length - 1].changed, ['currentTaskId'], 'hydrated storage keeps shard refs warm')

// Legacy single-array `tasks` snapshot still hydrates cleanly and removes old `tasks` key on first sharded save.
const { recordStorageDriver } = await import('./shims/record-storage-driver')
await recordStorageDriver.commit('legacy-array', ['tasks', 'currentTaskId'], [['tasks', [other]], ['currentTaskId', 'other']], [], 0)
const legacyStorage = createTaskStorage<{ tasks: object[]; currentTaskId: string | null }>()
const legacyRestored = await legacyStorage.getItem('legacy-array')
assert.equal((legacyRestored?.state.tasks[0] as any)?.id, 'other', 'legacy single-field tasks snapshot stays readable')
await legacyStorage.setItem('legacy-array', { state: { tasks: [{ ...other, status: 'FAILED' }], currentTaskId: 'other' }, version: 0 })
const migratedSnapshot = await recordStorageDriver.read('legacy-array')
assert.equal('tasks' in migratedSnapshot.fields, false, 'first sharded save removes legacy whole-array tasks field')
assert.deepEqual(migratedSnapshot.fields.taskOrder, ['other'])
assert.equal((migratedSnapshot.fields['task:other'] as any)?.status, 'FAILED')
console.log('generation storage: per-task shards / warm hydration / legacy array migration passed')
