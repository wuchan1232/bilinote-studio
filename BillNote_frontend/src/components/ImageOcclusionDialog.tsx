import { useRef, useState, type PointerEvent } from 'react'
import { toast } from 'react-hot-toast'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { createNoteFlashcard, resolveFlashcardImageUrl } from '@/services/flashcards'
import { notifyReviewChanged } from '@/utils/reviewReminder'
import { normalizeDragRect, createOcclusionRect, MAX_OCCLUSION_RECTS, type OcclusionRect, type OcclusionBox } from '@/utils/imageOcclusion'

export interface OcclusionTarget {
  taskId: string; sectionId: string; sectionTitle: string; imageUrl: string; resolvedImageUrl: string; caption?: string
}
interface Props { target: OcclusionTarget | null; onClose: () => void; onSaved?: () => void }
const button = 'rounded-full border border-[var(--surface-border)] px-3 py-1.5 text-xs hover:bg-[var(--surface-hover)] disabled:opacity-45'
const bounds = (r: OcclusionBox) => ({ left: r.x * 100 + '%', top: r.y * 100 + '%', width: r.w * 100 + '%', height: r.h * 100 + '%' })

export default function ImageOcclusionDialog({ target, onClose, onSaved }: Props) {
  const [front, setFront] = useState(target?.caption || '被遮挡的内容是什么？')
  const [back, setBack] = useState('')
  const [boxes, setBoxes] = useState<OcclusionRect[]>([])
  const [preview, setPreview] = useState<OcclusionBox | null>(null)
  const [loaded, setLoaded] = useState(false)
  const [saving, setSaving] = useState(false)
  const active = useRef<{ id: number; x: number; y: number } | null>(null)
  const serial = useRef(0)
  const lock = useRef(false)
  if (!target) return null
  const image = resolveFlashcardImageUrl(target.imageUrl)
  const cancel = () => { active.current = null; setPreview(null) }
  const move = (event: PointerEvent<HTMLDivElement>, finish = false) => {
    const point = active.current
    if (!point || point.id !== event.pointerId) return
    const area = event.currentTarget.getBoundingClientRect()
    const box = normalizeDragRect(point.x * area.width, point.y * area.height,
      event.clientX - area.left, event.clientY - area.top, area.width, area.height)
    if (!finish) { setPreview(box); return }
    cancel()
    if (box && !lock.current) {
      const rect = createOcclusionRect(box, serial.current++)
      setBoxes(prev => prev.length < MAX_OCCLUSION_RECTS ? [...prev, rect] : prev)
    }
  }
  const save = async () => {
    if (lock.current || !loaded || !boxes.length || !front.trim() || active.current) return
    lock.current = true
    setSaving(true)
    try {
      await createNoteFlashcard(target.taskId, {
        card_type: 'image_occlusion', section_id: target.sectionId, section_title: target.sectionTitle,
        front: front.trim(), back: back.trim(), image_url: new URL(image).pathname, occlusions: boxes,
      })
    } catch {
      toast.error('保存失败，框选内容已保留')
      lock.current = false
      setSaving(false)
      return
    }
    notifyReviewChanged()
    toast.success('已加入刷卡')
    onSaved?.()
    onClose()
  }
  return (
    <Dialog open onOpenChange={next => { if (!next && !lock.current) onClose() }}>
      <DialogContent className="sm:max-w-3xl max-h-[90vh] overflow-y-auto backdrop-blur-xl" style={{
        background: 'var(--glass-bg-strong)', border: 'var(--glass-border)', boxShadow: 'var(--glass-shadow)',
      }}>
        <DialogTitle>制作遮挡卡</DialogTitle>
        <DialogDescription>拖动画框，点框删除 · 每边至少占图片的 2%</DialogDescription>
        <div className="relative mx-auto w-fit max-w-full touch-none select-none"
          onPointerDown={e => {
            if (!loaded || lock.current || e.button !== 0 || !e.isPrimary || active.current || boxes.length >= MAX_OCCLUSION_RECTS) return
            const area = e.currentTarget.getBoundingClientRect()
            if (!area.width || !area.height) return
            e.currentTarget.setPointerCapture(e.pointerId)
            active.current = { id: e.pointerId, x: (e.clientX - area.left) / area.width, y: (e.clientY - area.top) / area.height }
          }}
          onPointerMove={e => move(e)} onPointerUp={e => move(e, true)}
          onPointerCancel={cancel} onLostPointerCapture={cancel}>
          {image ? <img src={image} alt={target.caption || '视频截图'} draggable={false} referrerPolicy="no-referrer"
            className="block max-h-[45vh] max-w-full cursor-crosshair" style={{ width: 'auto', height: 'auto' }}
            onLoad={() => setLoaded(true)} onError={() => { setLoaded(false); toast.error('截图无法加载') }} /> : <p>截图地址不可用</p>}
          {boxes.map((box, i) => (
            <button key={box.id} aria-label={`删除遮挡 ${i + 1}`} disabled={saving}
              className="absolute overflow-hidden rounded-sm border border-white bg-slate-800/85 text-xs text-white"
              style={bounds(box)} onPointerDown={e => e.stopPropagation()}
              onClick={() => setBoxes(items => items.filter(r => r.id !== box.id))}>{i + 1}</button>
          ))}
          {preview && <div className="pointer-events-none absolute border-2 border-dashed bg-black/15" style={{ ...bounds(preview), borderColor: 'var(--reading-accent)' }} />}
        </div>
        <div className="flex items-center gap-2">
          <span className="mr-auto text-xs tabular-nums">{boxes.length} / {MAX_OCCLUSION_RECTS}</span>
          <button disabled={!boxes.length || saving} className={button} onClick={() => setBoxes(items => items.slice(0, -1))}>撤销</button>
          <button disabled={!boxes.length || saving} className={button} onClick={() => setBoxes([])}>清空</button>
        </div>
        <label className="text-sm">正面
          <input className="mt-1 block w-full rounded-xl border bg-transparent p-2" maxLength={1000} value={front} disabled={saving} onChange={e => setFront(e.target.value)} />
        </label>
        <label className="text-sm">背面说明（选填）
          <textarea className="mt-1 block w-full rounded-xl border bg-transparent p-2" maxLength={4000} rows={2} value={back} disabled={saving} onChange={e => setBack(e.target.value)} />
        </label>
        <div className="flex justify-end gap-2">
          <button disabled={saving} className={button} onClick={onClose}>取消</button>
          <button disabled={saving || !front.trim() || !loaded || !boxes.length} className={button}
            style={{ color: 'var(--reading-accent)' }} onClick={() => void save()}>{saving ? '保存中…' : '保存卡片'}</button>
        </div>
      </DialogContent>
    </Dialog>
  )
}
