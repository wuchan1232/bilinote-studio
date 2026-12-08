import { createRecordStorage } from '@/utils/recordStorage'

// Progress-only updates should not stringify and rewrite every saved transcript.
const transient = new Set(['statusMessage', 'pollingError', 'lastStatusAt', 'phaseStartedAt', 'submissionError', 'submissionInFlight'])
const TASK_KEY_PREFIX = 'task:'

const durableTask = (task: Record<string, unknown>) => Object.fromEntries(Object.entries(task).filter(([key]) =>
  !transient.has(key)
  || (key === 'statusMessage' && ['FAILED', 'SUCCESS', 'SUBMISSION_UNKNOWN'].includes(String(task.status)))
  || (key === 'submissionError' && task.status === 'SUBMISSION_UNKNOWN')))

const equal = (a: Record<string, unknown>, b: Record<string, unknown>) => {
  const keys = Object.keys(a)
  return keys.length === Object.keys(b).length && keys.every(key => a[key] === b[key])
}

const sameOrder = (a: string[], b: string[]) => a.length === b.length && a.every((id, index) => id === b[index])

export function createTaskStorage<S extends { tasks: object[]; currentTaskId: string | null }>() {
  let prevSourceTasks: object[] | undefined
  let cachedOrder: string[] = []
  let cachedByKey = new Map<string, { raw: object; durable: Record<string, unknown> }>()

  return createRecordStorage<S>(state => {
    if (prevSourceTasks !== state.tasks) {
      const nextOrder: string[] = []
      const nextByKey = new Map<string, { raw: object; durable: Record<string, unknown> }>()
      const seenIds = new Set<string>()

      state.tasks.forEach((rawTask, index) => {
        const record = rawTask as Record<string, unknown>
        const rawId = typeof record.id === 'string' && record.id ? record.id : `__idx_${index}`
        const uniqueId = seenIds.has(rawId) ? `${rawId}__${index}` : rawId
        seenIds.add(uniqueId)
        const key = `${TASK_KEY_PREFIX}${uniqueId}`
        nextOrder.push(uniqueId)

        const prev = cachedByKey.get(key)
        if (prev && prev.raw === rawTask) {
          nextByKey.set(key, prev)
          return
        }
        const nextDurable = durableTask(record)
        if (prev && equal(nextDurable, prev.durable)) {
          nextByKey.set(key, { raw: rawTask, durable: prev.durable })
        } else {
          nextByKey.set(key, { raw: rawTask, durable: nextDurable })
        }
      })

      if (!sameOrder(nextOrder, cachedOrder)) cachedOrder = nextOrder
      cachedByKey = nextByKey
      prevSourceTasks = state.tasks
    }

    const fields: Record<string, unknown> = {
      currentTaskId: state.currentTaskId,
      taskOrder: cachedOrder,
    }
    for (const [key, entry] of cachedByKey) {
      fields[key] = entry.durable
    }
    return fields
  }, fields => {
    // 兼容旧版整数组 `tasks` 字段，首次写入时自动迁移为按任务分片并清理旧字段
    if (Array.isArray(fields.tasks)) {
      prevSourceTasks = undefined
      cachedOrder = []
      cachedByKey = new Map()
      return { tasks: fields.tasks, currentTaskId: fields.currentTaskId ?? null } as S
    }
    const tasks: Record<string, unknown>[] = []
    const nextOrder: string[] = []
    const nextByKey = new Map<string, { raw: object; durable: Record<string, unknown> }>()
    const usedKeys = new Set<string>()

    if (Array.isArray(fields.taskOrder)) {
      for (const id of fields.taskOrder) {
        if (typeof id !== 'string') continue
        const key = `${TASK_KEY_PREFIX}${id}`
        const value = fields[key]
        if (Object.prototype.hasOwnProperty.call(fields, key) && value && typeof value === 'object') {
          const record = value as Record<string, unknown>
          tasks.push(record)
          nextOrder.push(id)
          nextByKey.set(key, { raw: record, durable: record })
          usedKeys.add(key)
        }
      }
    }
    for (const [key, value] of Object.entries(fields)) {
      if (key.startsWith(TASK_KEY_PREFIX) && !usedKeys.has(key) && value && typeof value === 'object') {
        const record = value as Record<string, unknown>
        const id = key.slice(TASK_KEY_PREFIX.length)
        tasks.push(record)
        nextOrder.push(id)
        nextByKey.set(key, { raw: record, durable: record })
      }
    }

    // 预热缓存，使启动恢复后的首次轻量状态变更只写增量字段
    cachedOrder = Array.isArray(fields.taskOrder) && sameOrder(nextOrder, fields.taskOrder as string[])
      ? fields.taskOrder as string[]
      : nextOrder
    cachedByKey = nextByKey
    prevSourceTasks = tasks
    return { tasks, currentTaskId: fields.currentTaskId ?? null } as S
  })
}
