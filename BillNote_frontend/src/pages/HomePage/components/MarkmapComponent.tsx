import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { zoomIdentity, zoomTransform } from 'd3'
import { Markmap } from 'markmap-view'
import type { INode } from 'markmap-common'
import { ChevronsDownUp, ChevronsUpDown, Copy, Download, FileCode2, Globe, ImageDown, Loader2, Maximize2, Minimize2, Network, Scan } from 'lucide-react'
import { toast, Toaster } from 'react-hot-toast'
import ChoiceSelect from '@/components/ChoiceSelect'
import { prefersReducedMotion } from '@/utils/motion'
import { readableDepth, type MindmapItem, type MindmapTarget } from '@/utils/mindmap'
import { branchDepth, itemOf, MINDMAP_STYLE, pathOf, plainText, toMarkmapTree, walkNodes } from './mindmapNodes'
import type { MindmapExportFormat } from './mindmapExport'
import './mindmap.css'

/** 14px 的字缩到 0.8 倍约 11px，再小就看不清。 */
const MIN_READABLE_SCALE = 0.8
const EDGE = 28
const DURATION = 260

interface SavedView { source: string; open: Set<string>; moved: boolean; transform: { x: number; y: number; k: number }; width: number }
/** 切回正文或换笔记后再打开，保持原来的位置和展开状态；只留在本次运行里。 */
const savedViews = new Map<string, SavedView>()
const MAX_SAVED = 30

const EXPORTS: { format: MindmapExportFormat | 'copy'; label: string; Icon: typeof Network }[] = [
  { format: 'xmind', label: 'XMind', Icon: Network },
  { format: 'png', label: 'PNG 图片', Icon: ImageDown },
  { format: 'copy', label: '复制图片', Icon: Copy },
  { format: 'svg', label: 'SVG 矢量图', Icon: FileCode2 },
  { format: 'html', label: '离线网页', Icon: Globe },
]

interface Props {
  root: MindmapItem
  /** 保存展开状态和位置用的标识，通常是笔记编号 */
  viewKey: string
  title: string
  onOpenNode: (target: MindmapTarget) => void
}

const isOpenNode = (node: INode) => Boolean(node.children?.length) && !node.payload?.fold

export default function MindmapView({ root, viewKey, title, onOpenNode }: Props) {
  const frameRef = useRef<HTMLDivElement>(null)
  const svgRef = useRef<SVGSVGElement>(null)
  const mapRef = useRef<Markmap | null>(null)
  const viewRef = useRef({ moved: false, width: 0 })
  const zoomToggle = useRef<{ x: number; y: number; k: number } | null>(null)
  const pinned = useRef<{ node: INode; x: number; y: number } | null>(null)
  const [chapters, setChapters] = useState<INode[]>([])
  const [allOpen, setAllOpen] = useState(false)
  const [isFullscreen, setIsFullscreen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [exportOpen, setExportOpen] = useState(false)
  const [menu, setMenu] = useState<{ x: number; y: number; node: INode } | null>(null)
  const [math, setMath] = useState<{ render: (tex: string) => string } | null>(null)
  const source = useMemo(() => JSON.stringify(root), [root])
  const needsMath = source.includes('"math":true')

  useEffect(() => {
    if (!needsMath || math) return
    let live = true
    void Promise.all([import('katex'), import('katex/dist/katex.min.css')]).then(([{ default: katex }]) => {
      if (live) setMath({ render: tex => katex.renderToString(tex, { throwOnError: false, output: 'html' }) })
    }).catch(() => { if (live) setMath({ render: tex => tex.replace(/[&<>]/g, '') }) })
    return () => { live = false }
  }, [needsMath, math])

  const moveTo = useCallback((next: { x: number; y: number; k: number }, animate: boolean) => {
    const map = mapRef.current
    if (!map) return
    const transform = zoomIdentity.translate(next.x, next.y).scale(next.k)
    map.svg.interrupt()
    if (animate && !prefersReducedMotion()) map.svg.transition().duration(DURATION).call(map.zoom.transform, transform)
    else map.svg.call(map.zoom.transform, transform)
  }, [])

  /** 整张图放得下就居中；放不下时保持文字可读，把标题放在左侧中间。 */
  const fit = useCallback((animate: boolean, minScale = MIN_READABLE_SCALE) => {
    const map = mapRef.current
    const svg = svgRef.current
    const top = map?.state.data
    if (!map || !svg || !top) return
    const { width, height } = svg.getBoundingClientRect()
    if (width < 40 || height < 40) return
    const { x1, x2, y1, y2 } = map.state.rect
    const k = Math.max(minScale, Math.min(1, (width - EDGE * 2) / Math.max(1, x2 - x1), (height - EDGE * 2) / Math.max(1, y2 - y1)))
    const mapWidth = (x2 - x1) * k
    const mapHeight = (y2 - y1) * k
    const x = mapWidth <= width - EDGE ? (width - mapWidth) / 2 - x1 * k : EDGE - x1 * k
    const y = mapHeight <= height - EDGE ? (height - mapHeight) / 2 - y1 * k : height / 2 - (top.state.rect.y + top.state.rect.height / 2) * k
    viewRef.current = { moved: false, width }
    zoomToggle.current = null
    moveTo({ x, y, k }, animate)
  }, [moveTo])

  const refresh = useCallback(() => {
    const data = mapRef.current?.state.data
    if (!data) return
    const list: INode[] = []
    let folded = false
    walkNodes(data, node => {
      if (itemOf(node).chapter) list.push(node)
      if (node.children?.length && node.payload?.fold) folded = true
    })
    setChapters(list)
    setAllOpen(!folded)
  }, [])

  useEffect(() => {
    const svg = svgRef.current
    if (!svg) return
    const map = Markmap.create(svg, {
      color: node => `var(--mm-branch-${branchDepth(node)})`,
      style: () => MINDMAP_STYLE,
      maxWidth: 380,
      spacingHorizontal: 76,
      spacingVertical: 8,
      paddingX: 12,
      duration: 0,
    })
    mapRef.current = map
    // 手抖几像素仍算点击，不算拖动
    map.zoom.clickDistance(4)
    map.zoom.interpolate((from, to) => t => from.map((value: number, index: number) => value + (to[index] - value) * t) as [number, number, number])
    map.zoom.on('zoom.view', event => { if (event.sourceEvent) { viewRef.current.moved = true; zoomToggle.current = null } })

    const internals = map as unknown as { _relayout: () => void }
    const relayout = internals._relayout.bind(map)
    internals._relayout = () => {
      relayout()
      // markmap 默认拦住文字上的按下事件，放开后从文字上也能拖动
      map.svg.selectAll('foreignObject.markmap-foreign').on('mousedown', null)
      svg.querySelectorAll<SVGGElement & { __data__?: INode }>('g.markmap-node').forEach(group => {
        const node = group.__data__
        const folded = Boolean(node?.children?.length && node.payload?.fold)
        let count = group.querySelector<SVGTextElement>(':scope > text')
        if (!folded || !node) { count?.remove(); return }
        if (!count) {
          count = document.createElementNS('http://www.w3.org/2000/svg', 'text')
          count.setAttribute('class', 'mm-count')
          group.append(count)
        }
        count.setAttribute('x', String(node.state.rect.width))
        count.setAttribute('y', String(node.state.rect.height + map.options.lineWidth(node) / 2))
        count.textContent = String(node.children.length)
      })
      const pin = pinned.current
      pinned.current = null
      if (!pin) return
      // 展开或收起后，点的那个节点留在原处；新出现的内容超出右边时再左移
      const view = zoomTransform(svg)
      const { rect } = pin.node.state
      let x = view.x + (pin.x - rect.x) * view.k
      const y = view.y + (pin.y - rect.y - rect.height) * view.k
      if (isOpenNode(pin.node)) {
        let right = 0
        walkNodes(pin.node, node => { if (node.state.rect.width) right = Math.max(right, node.state.rect.x + node.state.rect.width) })
        const overflow = right * view.k + x - svg.clientWidth + EDGE
        if (overflow > 0) x -= Math.min(overflow, Math.max(0, rect.x * view.k + x - EDGE))
      }
      moveTo({ x, y, k: view.k }, true)
    }
    const toggle = map.toggleNode.bind(map)
    map.toggleNode = async (node, recursive) => {
      map.options.duration = prefersReducedMotion() ? 0 : DURATION
      pinned.current = { node, x: node.state.rect.x, y: node.state.rect.y + node.state.rect.height }
      viewRef.current.moved = true
      zoomToggle.current = null
      await toggle(node, recursive)
      refresh()
    }

    const observer = new ResizeObserver(([entry]) => {
      const { width, height } = entry.contentRect
      const view = viewRef.current
      if (width < 40 || height < 40 || !map.state.data || Math.abs(width - view.width) <= 24) return
      if (!view.moved) fit(false)
      else view.width = width
    })
    observer.observe(svg)
    return () => {
      observer.disconnect()
      map.zoom.on('zoom.view', null)
      map.destroy()
      mapRef.current = null
    }
  }, [fit, moveTo, refresh])

  useEffect(() => {
    const map = mapRef.current
    const svg = svgRef.current
    if (!map || !svg || (needsMath && !math)) return
    let live = true
    let shown = false
    const saved = savedViews.get(viewKey)
    const { width, height } = svg.getBoundingClientRect()
    const depth = readableDepth(root, width - EDGE * 2, height - EDGE * 2, MIN_READABLE_SCALE)
    const isOpen = (path: string, level: number) => (saved ? saved.open.has(path) || level === 1 : level < depth)
    map.options.duration = 0
    svg.style.opacity = '0'
    void map.setData(toMarkmapTree(root, isOpen, math?.render)).then(() => {
      if (!live) return
      if (saved?.moved && saved.source === source && Math.abs(saved.width - width) <= 24) {
        viewRef.current = { moved: true, width }
        moveTo(saved.transform, false)
      } else fit(false)
      svg.style.opacity = ''
      shown = true
      refresh()
    })
    return () => {
      live = false
      const data = map.state.data
      if (!shown || !data) return
      const open = new Set<string>()
      walkNodes(data, node => { if (isOpenNode(node)) open.add(pathOf(node)) })
      const { x, y, k } = zoomTransform(svg)
      savedViews.delete(viewKey)
      savedViews.set(viewKey, { source, open, moved: viewRef.current.moved, transform: { x, y, k }, width: viewRef.current.width })
      if (savedViews.size > MAX_SAVED) savedViews.delete(savedViews.keys().next().value!)
    }
  }, [root, source, viewKey, math, needsMath, fit, moveTo, refresh])

  useEffect(() => {
    if (!menu && !exportOpen) return
    const close = (event: Event) => {
      if (event instanceof KeyboardEvent ? event.key !== 'Escape' : (event.target as Element | null)?.closest?.('[data-mindmap-menu]')) return
      setMenu(null)
      setExportOpen(false)
    }
    document.addEventListener('pointerdown', close)
    document.addEventListener('keydown', close)
    return () => { document.removeEventListener('pointerdown', close); document.removeEventListener('keydown', close) }
  }, [menu, exportOpen])

  useEffect(() => {
    const changed = () => {
      setIsFullscreen(Boolean(document.fullscreenElement))
      requestAnimationFrame(() => fit(false))
    }
    document.addEventListener('fullscreenchange', changed)
    return () => document.removeEventListener('fullscreenchange', changed)
  }, [fit])

  const setFolds = async (fold: (node: INode, depth: number) => boolean) => {
    const map = mapRef.current
    const data = map?.state.data
    if (!map || !data) return
    walkNodes(data, node => { if (node.children?.length) node.payload = { ...node.payload, fold: fold(node, node.state.depth) ? 1 : 0 } })
    map.options.duration = prefersReducedMotion() ? 0 : DURATION
    await map.renderData()
    fit(true)
    refresh()
  }

  const showChapter = async (index: number) => {
    const map = mapRef.current
    const data = map?.state.data
    const target = chapters[index]
    if (!map || !data || !target) return
    walkNodes(data, node => { if (pathOf(target).startsWith(`${pathOf(node)}/`)) node.payload = { ...node.payload, fold: 0 } })
    if (target.children.length) target.payload = { ...target.payload, fold: 0 }
    map.options.duration = prefersReducedMotion() ? 0 : DURATION
    await map.setHighlight(target)
    viewRef.current.moved = true
    await map.centerNode(target)
    refresh()
    setTimeout(() => { if (mapRef.current === map && map.state.highlight === target) void map.setHighlight(null) }, 1600)
  }

  const nodeAt = (target: EventTarget | null) => ((target as Element | null)?.closest?.('foreignObject') as (Element & { __data__?: INode }) | null)?.__data__

  const runExport = async (format: MindmapExportFormat | 'copy') => {
    setExportOpen(false)
    if (busy) return
    setBusy(true)
    try {
      const { exportMindmap, mindmapPng } = await import('./mindmapExport')
      if (format === 'copy') {
        // 剪贴板要求在点击后立刻写入，图片生成放在 Promise 里
        await navigator.clipboard.write([new ClipboardItem({ 'image/png': mindmapPng(root) })])
        toast.success('图片已复制')
      } else await exportMindmap(format, root, title)
    } catch {
      toast.error(format === 'copy' ? '复制图片失败，可改用导出 PNG' : '导出失败，请重试')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div ref={frameRef} className="mindmap-reader">
      <div className="mindmap-bar">
        <ChoiceSelect label="思维导图目录" value="" className="mindmap-chapters" container={isFullscreen ? frameRef.current : undefined} onChange={value => { if (value) void showChapter(Number(value)) }}
          options={[{ value: '', label: `目录 · ${chapters.length} 个章节` }, ...chapters.map((chapter, index) => ({ value: String(index), label: plainText(itemOf(chapter)) }))]} />
        <span className="mindmap-hint">点文字回到正文，点圆点展开；拖动移动，滚轮缩放</span>
        <div className="mindmap-actions" role="toolbar" aria-label="思维导图工具">
          <button type="button" className="mindmap-action-btn" title={allOpen ? '收起到章节' : '全部展开'} aria-label={allOpen ? '收起到章节' : '全部展开'} onClick={() => void setFolds((_, depth) => allOpen && depth > 1)}>
            {allOpen ? <ChevronsDownUp aria-hidden="true" /> : <ChevronsUpDown aria-hidden="true" />}
          </button>
          <button type="button" className="mindmap-action-btn" title="看全图" aria-label="看全图" onClick={() => fit(true, 0.1)}><Scan aria-hidden="true" /></button>
          <div className="mindmap-export" data-mindmap-menu>
            <button type="button" className="mindmap-action-btn" title="导出" aria-label="导出思维导图" aria-haspopup="menu" aria-expanded={exportOpen} disabled={busy} onClick={() => setExportOpen(!exportOpen)}>
              {busy ? <Loader2 className="animate-spin" aria-hidden="true" /> : <Download aria-hidden="true" />}
            </button>
            {exportOpen && <div role="menu" aria-label="导出格式" className="mindmap-menu mindmap-export-menu">
              {EXPORTS.map(({ format, label, Icon }) => <button key={format} type="button" role="menuitem" onClick={() => void runExport(format)}><Icon aria-hidden="true" />{label}</button>)}
            </div>}
          </div>
          <button type="button" className="mindmap-action-btn" title={isFullscreen ? '退出全屏' : '全屏查看'} aria-label={isFullscreen ? '退出全屏' : '全屏查看'}
            onClick={() => void (isFullscreen ? document.exitFullscreen() : frameRef.current?.requestFullscreen())}>
            {isFullscreen ? <Minimize2 aria-hidden="true" /> : <Maximize2 aria-hidden="true" />}
          </button>
        </div>
      </div>
      <svg ref={svgRef} className="mindmap-canvas"
        onClick={event => {
          const target = nodeAt(event.target) && itemOf(nodeAt(event.target)!).target
          if (!target) return
          if (document.fullscreenElement) void document.exitFullscreen()
          onOpenNode(target)
        }}
        onDoubleClickCapture={event => {
          // 双击空白处放大，再双击还原；文字和圆点有各自的单击操作
          event.stopPropagation()
          if ((event.target as Element).closest('foreignObject, circle')) return
          const { x, y, k } = zoomTransform(event.currentTarget)
          const back = zoomToggle.current
          if (back) { zoomToggle.current = null; moveTo(back, true); return }
          const box = event.currentTarget.getBoundingClientRect()
          const [px, py] = [event.clientX - box.left, event.clientY - box.top]
          moveTo({ x: px - (px - x) * 2, y: py - (py - y) * 2, k: k * 2 }, true)
          viewRef.current.moved = true
          zoomToggle.current = { x, y, k }
        }}
        onContextMenu={event => {
          event.preventDefault()
          const node = nodeAt(event.target)
          if (!node) { setMenu(null); return }
          const box = frameRef.current!.getBoundingClientRect()
          setMenu({ x: Math.max(4, Math.min(event.clientX - box.left, box.width - 160)), y: Math.max(4, Math.min(event.clientY - box.top, box.height - 90)), node })
        }} />
      {menu && <div role="menu" aria-label="节点操作" data-mindmap-menu className="mindmap-menu" style={{ left: menu.x, top: menu.y }}>
        {itemOf(menu.node).target && <button type="button" role="menuitem" onClick={() => { setMenu(null); onOpenNode(itemOf(menu.node).target!) }}>在正文中查看</button>}
        <button type="button" role="menuitem" onClick={() => {
          setMenu(null)
          void navigator.clipboard.writeText(itemOf(menu.node).full || itemOf(menu.node).text).then(() => toast.success('已复制原文'), () => toast.error('复制失败'))
        }}>复制原文</button>
      </div>}
      {isFullscreen && <Toaster position="top-center" />}
    </div>
  )
}
