// 今日复习入口与每日提醒：纯逻辑（无 React、无网络），便于脚本测试。
// 提醒只在应用运行时生效：每分钟检查一次，到了设定时间且今天还没提醒过，就查询一次到期数量。

export const REVIEW_CHANGED_EVENT = 'bilinote-review-changed'
export const REVIEW_REMINDER_STORAGE_KEY = 'bilinote-review-reminder-v1'
export const DEFAULT_REVIEW_REMINDER_TIME = '20:00'

export interface ReviewReminderSettings {
  enabled: boolean
  /** 本地时间 HH:MM */
  time: string
  /** 最近一次完成提醒检查的本地日期 YYYY-MM-DD */
  lastNotifiedDate?: string
}

export interface ReminderStorage {
  getItem(key: string): string | null
  setItem(key: string, value: string): void
}

export type ReminderTickResult = 'skipped' | 'none-due' | 'notified' | 'error'

const TIME_PATTERN = /^([01]\d|2[0-3]):([0-5]\d)$/
const DATE_PATTERN = /^\d{4}-\d{2}-\d{2}$/

export function defaultReminderSettings(): ReviewReminderSettings {
  return { enabled: false, time: DEFAULT_REVIEW_REMINDER_TIME }
}

export function normalizeReminderTime(raw: unknown): string {
  if (typeof raw !== 'string') return DEFAULT_REVIEW_REMINDER_TIME
  const value = raw.trim()
  const loose = /^(\d{1,2}):(\d{2})$/.exec(value)
  if (!loose) return DEFAULT_REVIEW_REMINDER_TIME
  const padded = `${loose[1].padStart(2, '0')}:${loose[2]}`
  return TIME_PATTERN.test(padded) ? padded : DEFAULT_REVIEW_REMINDER_TIME
}

export function normalizeReminderSettings(raw: unknown): ReviewReminderSettings {
  if (!raw || typeof raw !== 'object') return defaultReminderSettings()
  const source = raw as Record<string, unknown>
  const settings: ReviewReminderSettings = {
    enabled: source.enabled === true,
    time: normalizeReminderTime(source.time),
  }
  if (typeof source.lastNotifiedDate === 'string' && DATE_PATTERN.test(source.lastNotifiedDate)) {
    settings.lastNotifiedDate = source.lastNotifiedDate
  }
  return settings
}

function browserStorage(): ReminderStorage | null {
  try {
    return typeof window !== 'undefined' && window.localStorage ? window.localStorage : null
  } catch {
    return null
  }
}

export function readReminderSettings(storage: ReminderStorage | null = browserStorage()): ReviewReminderSettings {
  if (!storage) return defaultReminderSettings()
  try {
    const raw = storage.getItem(REVIEW_REMINDER_STORAGE_KEY)
    return normalizeReminderSettings(raw ? JSON.parse(raw) : null)
  } catch {
    return defaultReminderSettings()
  }
}

export function writeReminderSettings(
  settings: ReviewReminderSettings,
  storage: ReminderStorage | null = browserStorage(),
): void {
  if (!storage) return
  try {
    storage.setItem(REVIEW_REMINDER_STORAGE_KEY, JSON.stringify(normalizeReminderSettings(settings)))
  } catch {
    // 存储不可用时本次会话内不提醒，避免反复弹出
  }
}

export function localDateKey(date: Date): string {
  const y = date.getFullYear()
  const m = String(date.getMonth() + 1).padStart(2, '0')
  const d = String(date.getDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}

function minutesOfDay(time: string): number {
  const [h, m] = normalizeReminderTime(time).split(':').map(Number)
  return h * 60 + m
}

function hasTimePassed(time: string, now: Date): boolean {
  return now.getHours() * 60 + now.getMinutes() >= minutesOfDay(time)
}

/** 开启提醒、到了设定时间、今天还没检查过时返回 true。 */
export function isReminderDue(settings: ReviewReminderSettings, now: Date): boolean {
  if (!settings.enabled) return false
  if (settings.lastNotifiedDate === localDateKey(now)) return false
  return hasTimePassed(settings.time, now)
}

/**
 * 用户修改开关或时间后的新设置。
 * 如果今天的提醒时间已经过了，就把今天记为已提醒，第一次提醒从明天开始，
 * 避免刚打开开关就立刻弹出通知。
 */
export function applyReminderSettingsChange(
  previous: ReviewReminderSettings,
  patch: Partial<Pick<ReviewReminderSettings, 'enabled' | 'time'>>,
  now: Date,
): ReviewReminderSettings {
  const next: ReviewReminderSettings = {
    ...previous,
    ...patch,
    time: normalizeReminderTime(patch.time ?? previous.time),
  }
  const changed = next.enabled !== previous.enabled || next.time !== previous.time
  if (changed && next.enabled && hasTimePassed(next.time, now)) {
    next.lastNotifiedDate = localDateKey(now)
  }
  return normalizeReminderSettings(next)
}

export function buildReminderMessage(count: number): { title: string; body: string } {
  return {
    title: `今天有 ${count} 项待复习`,
    body: '错题和高频避坑到期了，点开复习本过一遍。',
  }
}

export interface ReminderTickDeps {
  now: () => Date
  storage?: ReminderStorage | null
  fetchDueCount: () => Promise<number>
  notify: (count: number) => void
  isCancelled?: () => boolean
}

export async function runReminderTick(deps: ReminderTickDeps): Promise<ReminderTickResult> {
  const storage = deps.storage === undefined ? browserStorage() : deps.storage
  const startedAt = deps.now()
  if (!isReminderDue(readReminderSettings(storage), startedAt)) return 'skipped'

  let count: number
  try {
    count = await deps.fetchDueCount()
  } catch {
    // 后端暂时不可用：不记为已提醒，下一分钟再试
    return 'error'
  }
  if (deps.isCancelled?.()) return 'skipped'

  // 查询期间可能有别的实例已经提醒过，或用户改了设置，重新读取再决定
  const latest = readReminderSettings(storage)
  const now = deps.now()
  if (!isReminderDue(latest, now)) return 'skipped'
  writeReminderSettings({ ...latest, lastNotifiedDate: localDateKey(now) }, storage)

  if (!Number.isFinite(count) || count <= 0) return 'none-due'
  deps.notify(Math.floor(count))
  return 'notified'
}

export interface ReminderLoopDeps extends ReminderTickDeps {
  intervalMs?: number
}

/** 立即检查一次，然后按间隔检查；返回停止函数。 */
export function startReviewReminder(deps: ReminderLoopDeps): () => void {
  let stopped = false
  let running = false
  const tick = () => {
    if (stopped || running) return
    running = true
    void runReminderTick({ ...deps, isCancelled: () => stopped || Boolean(deps.isCancelled?.()) })
      .catch(() => 'error' as const)
      .finally(() => {
        running = false
      })
  }
  tick()
  const timer = setInterval(tick, deps.intervalMs ?? 60_000)
  return () => {
    stopped = true
    clearInterval(timer)
  }
}

/** 复习状态变化（答题、标为掌握、关闭复习本）后通知各处刷新到期数量。 */
export function notifyReviewChanged(): void {
  if (typeof window === 'undefined') return
  try {
    window.dispatchEvent(new CustomEvent(REVIEW_CHANGED_EVENT))
  } catch {
    // 忽略
  }
}

export function formatDueBadge(count: number): string {
  return count > 99 ? '99+' : String(count)
}
