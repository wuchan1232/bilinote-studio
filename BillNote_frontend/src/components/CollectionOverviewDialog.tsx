import { useEffect, useMemo, useState } from 'react'
import { BookOpenCheck } from 'lucide-react'
import toast from 'react-hot-toast'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { createCollectionOverview } from '@/services/note'
import { useModelStore } from '@/store/modelStore'
import { usePurposeModelStore } from '@/store/purposeModelStore'
import { useDistillQueueStore } from '@/store/distillQueueStore'
import { modelDisplayName } from '@/utils/modelDisplay'
import { overviewSelectionProblem } from '@/utils/collectionOverview'

interface CollectionOverviewDialogProps {
  open: boolean
  noteIds: string[]
  defaultTitle: string
  onOpenChange: (open: boolean) => void
  onSubmitted: () => void
}

const modelKey = (providerId: string, modelName: string) => JSON.stringify([providerId, modelName])

/** Asks one model call to write a course overview from the selected finished notes. */
export default function CollectionOverviewDialog({ open, noteIds, defaultTitle, onOpenChange, onSubmitted }: CollectionOverviewDialogProps) {
  const modelList = useModelStore(state => state.modelList)
  const loadEnabledModels = useModelStore(state => state.loadEnabledModels)
  const generationDefault = usePurposeModelStore(state => state.defaults.generation)
  const [title, setTitle] = useState(defaultTitle)
  const [chosenKey, setChosenKey] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => { if (open) void loadEnabledModels() }, [open, loadEnabledModels])
  useEffect(() => { if (open) setTitle(defaultTitle) }, [open, defaultTitle])

  const preferredKey = useMemo(() => {
    const preferred = generationDefault && modelList.some(m => m.provider_id === generationDefault.provider_id && m.model_name === generationDefault.model_name)
      ? generationDefault
      : modelList[0]
    return preferred ? modelKey(preferred.provider_id, preferred.model_name) : ''
  }, [generationDefault, modelList])
  const selectedKey = modelList.some(m => modelKey(m.provider_id, m.model_name) === chosenKey) ? chosenKey : preferredKey
  const problem = overviewSelectionProblem(noteIds.length)

  const submit = async () => {
    if (busy || problem) return
    let providerId = ''
    let modelName = ''
    try {
      [providerId, modelName] = JSON.parse(selectedKey) as [string, string]
    } catch { /* handled below */ }
    if (!providerId || !modelName) {
      toast.error('请先选择可用模型')
      return
    }
    setBusy(true)
    try {
      const result = await createCollectionOverview({
        note_ids: noteIds,
        collection_title: title.trim() || defaultTitle,
        provider_id: providerId,
        model_name: modelName,
      })
      void useDistillQueueStore.getState().refresh()
      const skipTip = result.skipped.length ? `，跳过 ${result.skipped.length} 篇` : ''
      toast.success(`正在用 ${result.source_count} 篇笔记生成「${result.title}」${skipTip}`)
      onSubmitted()
    } catch (error) {
      const msg = (error as { msg?: string; message?: string })?.msg || (error as { message?: string })?.message || '课程总览提交失败'
      toast.error(msg)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog open={open} onOpenChange={next => { if (!busy) onOpenChange(next) }}>
      <DialogContent onEscapeKeyDown={event => { if (busy) event.preventDefault() }} onPointerDownOutside={event => { if (busy) event.preventDefault() }}>
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2"><BookOpenCheck className="h-4 w-4 text-primary" aria-hidden="true" />生成课程总览</DialogTitle>
          <DialogDescription>
            把选中的 {noteIds.length} 篇笔记整理成一篇总览：各集要点、知识点先后关系、跨集重复内容和推荐复习顺序，并链接回每一集。同一组笔记再次生成会作为总览的新版本保存。
          </DialogDescription>
        </DialogHeader>
        <div className="grid gap-3 text-sm">
          <label className="grid gap-1">
            <span className="text-xs text-muted-foreground">课程名称</span>
            <input
              className="h-8 rounded-md border bg-background px-2 text-sm"
              value={title}
              maxLength={80}
              disabled={busy}
              onChange={event => setTitle(event.target.value)}
            />
          </label>
          <label className="grid gap-1">
            <span className="text-xs text-muted-foreground">使用模型</span>
            <select
              className="h-8 rounded-md border bg-background px-2 text-sm"
              value={selectedKey}
              disabled={busy || !modelList.length}
              onChange={event => setChosenKey(event.target.value)}
            >
              {modelList.length === 0
                ? <option value="">暂无可用模型</option>
                : modelList.map(model => (
                  <option key={`${model.provider_id}:${model.model_name}`} value={modelKey(model.provider_id, model.model_name)}>
                    {modelDisplayName(model)}
                  </option>
                ))}
            </select>
          </label>
          <p className="text-xs text-muted-foreground">{problem || '费用提示：本次只发起 1 次模型调用，按实际用量计费；生成在后台蒸馏队列里进行。'}</p>
        </div>
        <DialogFooter>
          <Button variant="outline" disabled={busy} onClick={() => onOpenChange(false)}>取消</Button>
          <Button disabled={busy || Boolean(problem) || !modelList.length} onClick={() => void submit()}>
            {busy ? '正在提交…' : '生成总览'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
