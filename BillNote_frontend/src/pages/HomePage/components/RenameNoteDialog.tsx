import { useEffect, useRef, useState } from 'react'
import toast from 'react-hot-toast'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { useTaskStore, type Task } from '@/store/taskStore'
import { noteTitle } from '@/utils/noteTitle'

const MAX_CHARS = 80

interface Props {
  task: Task
  onClose: () => void
}

const RenameNoteDialog = ({ task, onClose }: Props) => {
  const [busy, setBusy] = useState(false)
  const [name, setName] = useState(noteTitle(task, ''))
  const [error, setError] = useState<string | null>(null)
  const dirtyRef = useRef(false)
  const taskIdRef = useRef(task.id)
  const currentTitle = noteTitle(task, '')

  useEffect(() => {
    if (taskIdRef.current !== task.id) {
      taskIdRef.current = task.id
      dirtyRef.current = false
      setName(currentTitle)
      setError(null)
      return
    }
    if (!dirtyRef.current) {
      setName(currentTitle)
      setError(null)
    }
  }, [task.id, currentTitle])

  const source = task.audioMeta?.title?.trim()
  const manual = task.note_title?.source === 'manual'

  const submit = (request: Promise<unknown>, done: string) => {
    setBusy(true)
    void request
      .then(() => { toast.success(done); onClose() })
      .catch(error => { console.error('保存笔记名称失败', error); setBusy(false) })
  }

  const save = () => {
    const value = name.replace(/\s+/g, ' ').trim()
    if (!value) return setError('名称不能为空')
    if (Array.from(value).length > MAX_CHARS) return setError(`名称最多 ${MAX_CHARS} 字`)
    setError(null)
    submit(useTaskStore.getState().renameTask(task.id, value), '已重命名')
  }

  return <Dialog open onOpenChange={open => { if (!open && !busy) onClose() }}>
    <DialogContent className="max-w-lg" onEscapeKeyDown={event => { if (busy) event.preventDefault() }} onPointerDownOutside={event => { if (busy) event.preventDefault() }}>
      <DialogHeader>
        <DialogTitle>重命名笔记</DialogTitle>
        {source && <DialogDescription className="truncate" title={source}>原标题：{source}</DialogDescription>}
      </DialogHeader>
      <form className="space-y-2 py-1" onSubmit={event => { event.preventDefault(); save() }}>
        <input
          autoFocus
          aria-label="笔记名称"
          disabled={busy}
          className="block w-full rounded border border-input bg-background px-3 py-2 text-sm"
          value={name}
          onChange={event => { dirtyRef.current = true; setName(event.target.value); setError(null) }}
        />
        {error && <p className="text-sm text-destructive" role="alert">{error}</p>}
      </form>
      <DialogFooter className="gap-2 sm:justify-between">
        <Button variant="ghost" disabled={busy} onClick={() => submit(useTaskStore.getState().resetTaskName(task.id), '已恢复自动命名')}>{manual ? '恢复自动命名' : '重新自动命名'}</Button>
        <div className="flex gap-2">
          <Button variant="outline" disabled={busy} onClick={onClose}>取消</Button>
          <Button disabled={busy} onClick={save}>{busy ? '保存中…' : '保存'}</Button>
        </div>
      </DialogFooter>
    </DialogContent>
  </Dialog>
}

export default RenameNoteDialog
