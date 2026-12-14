/** Helpers for course overview notes, which link to each episode with `#note/<id>`. */

export const COLLECTION_OVERVIEW_KIND = 'collection_overview'
export const MIN_OVERVIEW_NOTES = 2
export const MAX_OVERVIEW_NOTES = 200
const NOTE_LINK_PREFIX = '#note/'
const NOTE_ID = /^[A-Za-z0-9_-]{1,80}$/

interface OverviewCandidate {
  id: string
  status?: string
  createdAt?: string
  archived_at?: string | null
  audioMeta?: { title?: string }
  formData?: { kind?: string } | null
}

export function isCollectionOverview(task: { formData?: { kind?: string } | null } | null | undefined): boolean {
  return task?.formData?.kind === COLLECTION_OVERVIEW_KIND
}

export function parseNoteLinkTarget(href: string | undefined | null): {
  taskId: string; timestamp?: number; sectionId?: string
} | null {
  if (!href?.startsWith(NOTE_LINK_PREFIX)) return null
  const parts = /^([^?#]+)(?:\?t=(\d+(?:\.\d+)?))?(?:#([^?#]+))?$/.exec(href.slice(NOTE_LINK_PREFIX.length))
  if (!parts) return null
  try {
    const taskId = decodeURIComponent(parts[1])
    if (!NOTE_ID.test(taskId)) return null
    const timestamp = parts[2] === undefined ? undefined : Number(parts[2])
    if (timestamp !== undefined && !Number.isFinite(timestamp)) return null
    const sectionId = parts[3] === undefined ? undefined : decodeURIComponent(parts[3])
    if (sectionId !== undefined && !/^[\p{L}\p{N}_.:-]{1,160}$/u.test(sectionId)) return null
    return {
      taskId,
      ...(timestamp === undefined ? {} : { timestamp }),
      ...(sectionId === undefined ? {} : { sectionId }),
    }
  } catch { return null }
}

/** Keep the ID-only API for callers that do not navigate into the note. */
export function noteLinkTarget(href: string | undefined | null): string | null {
  return parseNoteLinkTarget(href)?.taskId ?? null
}

/** Finished episodes among the selection, oldest first, which is the order a collection was imported in. */
export function overviewSourceNotes<T extends OverviewCandidate>(tasks: readonly T[], selectedIds: readonly string[]): T[] {
  const selected = new Set(selectedIds)
  return tasks
    .filter(task => selected.has(task.id) && task.status === 'SUCCESS' && !isCollectionOverview(task))
    .slice()
    .sort((a, b) => (a.createdAt || '').localeCompare(b.createdAt || '')
      || (a.audioMeta?.title || '').localeCompare(b.audioMeta?.title || '', 'zh-CN', { numeric: true }))
}

export function overviewSelectionProblem(count: number): string | null {
  if (count < MIN_OVERVIEW_NOTES) return `至少选中 ${MIN_OVERVIEW_NOTES} 篇已生成完成的笔记`
  if (count > MAX_OVERVIEW_NOTES) return `一次最多 ${MAX_OVERVIEW_NOTES} 篇`
  return null
}

export function defaultOverviewTitle(folderName: string | undefined, isDefaultFolder: boolean): string {
  const name = (folderName || '').trim()
  return !isDefaultFolder && name ? name : '我的课程'
}
