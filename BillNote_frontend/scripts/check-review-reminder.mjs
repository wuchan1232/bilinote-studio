import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const require = createRequire(import.meta.url)
const { build } = createRequire(require.resolve('vite/package.json'))('esbuild')

const bundled = await build({
  entryPoints: [fileURLToPath(new URL('../src/utils/reviewReminder.ts', import.meta.url))],
  bundle: true,
  write: false,
  platform: 'node',
  format: 'esm',
  logLevel: 'warning',
})

const {
  REVIEW_REMINDER_STORAGE_KEY,
  applyReminderSettingsChange,
  buildReminderMessage,
  formatDueBadge,
  isReminderDue,
  localDateKey,
  normalizeReminderSettings,
  normalizeReminderTime,
  readReminderSettings,
  runReminderTick,
  startReviewReminder,
  writeReminderSettings,
} = await import(`data:text/javascript;base64,${Buffer.from(bundled.outputFiles[0].text).toString('base64')}`)

const memoryStorage = (initial = {}) => {
  const data = new Map(Object.entries(initial))
  return {
    getItem: key => (data.has(key) ? data.get(key) : null),
    setItem: (key, value) => data.set(key, String(value)),
    raw: () => data,
  }
}

const at = (y, m, d, h, min) => new Date(y, m - 1, d, h, min)

// 1. 时间与设置的规范化
assert.equal(normalizeReminderTime('7:05'), '07:05')
assert.equal(normalizeReminderTime('23:59'), '23:59')
assert.equal(normalizeReminderTime('24:00'), '20:00')
assert.equal(normalizeReminderTime('abc'), '20:00')
assert.equal(normalizeReminderTime(undefined), '20:00')
assert.deepEqual(normalizeReminderSettings(null), { enabled: false, time: '20:00' })
assert.deepEqual(
  normalizeReminderSettings({ enabled: 'yes', time: '9:30', lastNotifiedDate: 'bad' }),
  { enabled: false, time: '09:30' },
)
assert.equal(localDateKey(at(2026, 3, 7, 0, 1)), '2026-03-07')

// 2. 读写：坏数据回到默认值，写入时会规范化
{
  const storage = memoryStorage({ [REVIEW_REMINDER_STORAGE_KEY]: '{not json' })
  assert.deepEqual(readReminderSettings(storage), { enabled: false, time: '20:00' })
  writeReminderSettings({ enabled: true, time: '8:00' }, storage)
  assert.deepEqual(readReminderSettings(storage), { enabled: true, time: '08:00' })
  assert.deepEqual(readReminderSettings(null), { enabled: false, time: '20:00' })
}

// 3. 是否该提醒：关闭、未到时间、今天已提醒都不提醒
{
  const base = { enabled: true, time: '20:00' }
  assert.equal(isReminderDue({ ...base, enabled: false }, at(2026, 3, 7, 21, 0)), false)
  assert.equal(isReminderDue(base, at(2026, 3, 7, 19, 59)), false)
  assert.equal(isReminderDue(base, at(2026, 3, 7, 20, 0)), true)
  assert.equal(isReminderDue({ ...base, lastNotifiedDate: '2026-03-07' }, at(2026, 3, 7, 22, 0)), false)
  assert.equal(isReminderDue({ ...base, lastNotifiedDate: '2026-03-06' }, at(2026, 3, 7, 22, 0)), true)
}

// 4. 修改设置：时间已过就从明天开始，避免刚打开就弹出；时间未到则今天照常提醒
{
  const off = { enabled: false, time: '20:00' }
  const lateOn = applyReminderSettingsChange(off, { enabled: true }, at(2026, 3, 7, 21, 0))
  assert.deepEqual(lateOn, { enabled: true, time: '20:00', lastNotifiedDate: '2026-03-07' })
  assert.equal(isReminderDue(lateOn, at(2026, 3, 7, 21, 5)), false)
  assert.equal(isReminderDue(lateOn, at(2026, 3, 8, 20, 0)), true)

  const earlyOn = applyReminderSettingsChange(off, { enabled: true }, at(2026, 3, 7, 19, 0))
  assert.deepEqual(earlyOn, { enabled: true, time: '20:00' })

  // 今天提醒过之后把时间往后调，不会当天再提醒一次
  const notified = { enabled: true, time: '08:00', lastNotifiedDate: '2026-03-07' }
  const later = applyReminderSettingsChange(notified, { time: '21:00' }, at(2026, 3, 7, 9, 0))
  assert.equal(later.lastNotifiedDate, '2026-03-07')

  // 没有变化时不改动已提醒日期
  const same = applyReminderSettingsChange({ enabled: true, time: '20:00' }, { enabled: true }, at(2026, 3, 7, 21, 0))
  assert.equal(same.lastNotifiedDate, undefined)
}

// 5. 一次检查：有到期条目时提醒一次并记下日期，同一天不再查询
{
  const storage = memoryStorage()
  writeReminderSettings({ enabled: true, time: '20:00' }, storage)
  let fetches = 0
  const notified = []
  const deps = {
    now: () => at(2026, 3, 7, 20, 1),
    storage,
    fetchDueCount: async () => {
      fetches += 1
      return 4
    },
    notify: count => notified.push(count),
  }
  assert.equal(await runReminderTick(deps), 'notified')
  assert.deepEqual(notified, [4])
  assert.equal(readReminderSettings(storage).lastNotifiedDate, '2026-03-07')
  assert.equal(await runReminderTick(deps), 'skipped')
  assert.equal(fetches, 1)

  // 第二天到点再提醒
  assert.equal(await runReminderTick({ ...deps, now: () => at(2026, 3, 8, 20, 0) }), 'notified')
  assert.deepEqual(notified, [4, 4])
}

// 6. 没有到期条目：不提醒，但当天不再反复查询
{
  const storage = memoryStorage()
  writeReminderSettings({ enabled: true, time: '20:00' }, storage)
  let fetches = 0
  const notified = []
  const deps = {
    now: () => at(2026, 3, 7, 20, 30),
    storage,
    fetchDueCount: async () => {
      fetches += 1
      return 0
    },
    notify: count => notified.push(count),
  }
  assert.equal(await runReminderTick(deps), 'none-due')
  assert.equal(await runReminderTick(deps), 'skipped')
  assert.equal(fetches, 1)
  assert.deepEqual(notified, [])
}

// 7. 后端不可用：不记为已提醒，下次检查重试
{
  const storage = memoryStorage()
  writeReminderSettings({ enabled: true, time: '20:00' }, storage)
  let fail = true
  const notified = []
  const deps = {
    now: () => at(2026, 3, 7, 20, 30),
    storage,
    fetchDueCount: async () => {
      if (fail) throw new Error('offline')
      return 2
    },
    notify: count => notified.push(count),
  }
  assert.equal(await runReminderTick(deps), 'error')
  assert.equal(readReminderSettings(storage).lastNotifiedDate, undefined)
  fail = false
  assert.equal(await runReminderTick(deps), 'notified')
  assert.deepEqual(notified, [2])
}

// 8. 查询期间另一处已经提醒过，或已被取消：不重复提醒
{
  const storage = memoryStorage()
  writeReminderSettings({ enabled: true, time: '20:00' }, storage)
  const notified = []
  const result = await runReminderTick({
    now: () => at(2026, 3, 7, 20, 30),
    storage,
    fetchDueCount: async () => {
      writeReminderSettings({ enabled: true, time: '20:00', lastNotifiedDate: '2026-03-07' }, storage)
      return 3
    },
    notify: count => notified.push(count),
  })
  assert.equal(result, 'skipped')
  assert.deepEqual(notified, [])

  const storage2 = memoryStorage()
  writeReminderSettings({ enabled: true, time: '20:00' }, storage2)
  const cancelled = await runReminderTick({
    now: () => at(2026, 3, 7, 20, 30),
    storage: storage2,
    fetchDueCount: async () => 3,
    notify: count => notified.push(count),
    isCancelled: () => true,
  })
  assert.equal(cancelled, 'skipped')
  assert.equal(readReminderSettings(storage2).lastNotifiedDate, undefined)
  assert.deepEqual(notified, [])
}

// 9. 循环：立即检查一次，停止后不再提醒
{
  const storage = memoryStorage()
  writeReminderSettings({ enabled: true, time: '20:00' }, storage)
  const notified = []
  let release
  const gate = new Promise(resolve => {
    release = resolve
  })
  const stop = startReviewReminder({
    now: () => at(2026, 3, 7, 20, 30),
    storage,
    fetchDueCount: () => gate,
    notify: count => notified.push(count),
    intervalMs: 10,
  })
  stop()
  release(5)
  await new Promise(resolve => setTimeout(resolve, 30))
  assert.deepEqual(notified, [])

  const stop2 = startReviewReminder({
    now: () => at(2026, 3, 7, 20, 30),
    storage,
    fetchDueCount: async () => 5,
    notify: count => notified.push(count),
    intervalMs: 10,
  })
  await new Promise(resolve => setTimeout(resolve, 40))
  stop2()
  assert.deepEqual(notified, [5])
}

// 10. 文案
assert.equal(buildReminderMessage(3).title, '今天有 3 项待复习')
assert.equal(formatDueBadge(7), '7')
assert.equal(formatDueBadge(120), '99+')

console.log('review reminder checks passed')
