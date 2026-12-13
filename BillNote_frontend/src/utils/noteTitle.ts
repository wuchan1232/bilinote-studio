import type { Task } from '@/store/taskStore'

/** Display name: the user's or automatic name first, then the source title. */
export function noteTitle(task: Pick<Task, 'audioMeta' | 'note_title'> | undefined | null, fallback = '未命名笔记'): string {
  return task?.note_title?.text?.trim() || task?.audioMeta?.title?.trim() || fallback
}

/** Text used for list filtering, so both the new name and the source title match. */
export function noteSearchText(task: Pick<Task, 'audioMeta' | 'note_title'>): string {
  return [task.note_title?.text, task.audioMeta?.title].filter(Boolean).join(' ')
}
