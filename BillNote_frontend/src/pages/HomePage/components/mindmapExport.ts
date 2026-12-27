import JSZip from 'jszip'
import { Markmap } from 'markmap-view'
import type { INode, IPureNode } from 'markmap-common'
import { shortPhrase, type MindmapItem } from '@/utils/mindmap'
import { branchDepth, itemOf, MINDMAP_STYLE, plainText, toMarkmapTree } from './mindmapNodes'

export type MindmapExportFormat = 'xmind' | 'png' | 'svg' | 'html'

const PADDING = 48
const MAX_SCALE = 4
const MAX_SIDE = 16000
const MAX_PIXELS = 80_000_000
const SVG_NS = 'http://www.w3.org/2000/svg'
const LAYOUT = { maxWidth: 380, spacingHorizontal: 76, spacingVertical: 8, paddingX: 12 }
const everythingOpen = () => true

/** 导出图始终是白底，深色主题的浅强调色在上面看不清，改用中性深色。 */
function exportPalette() {
  const probe = document.createElement('span')
  probe.style.color = 'var(--reading-accent, var(--primary))'
  document.body.append(probe)
  const channels = (getComputedStyle(probe).color.match(/[\d.]+/g) || []).slice(0, 3).map(Number)
  probe.remove()
  const [r, g, b] = channels.length === 3 ? channels : [37, 99, 235]
  const base = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255 > 0.45 ? [51, 65, 85] : [r, g, b]
  const mix = (weight: number) => `rgb(${base.map(value => Math.round(value * weight + 148 * (1 - weight))).join(', ')})`
  return [mix(1), mix(1), mix(0.72), mix(0.5)]
}

/** 在屏幕外按全部展开重新排版，导出内容不受当前折叠和缩放影响。 */
async function renderWholeMap(root: MindmapItem) {
  const holder = document.createElement('div')
  holder.style.cssText = 'position:fixed;left:-20000px;top:0;width:1600px;height:1000px;pointer-events:none'
  const svg = document.createElementNS(SVG_NS, 'svg')
  svg.setAttribute('width', '1600')
  svg.setAttribute('height', '1000')
  holder.append(svg)
  document.body.append(holder)
  const palette = exportPalette()
  const map = Markmap.create(svg, { ...LAYOUT, duration: 0, style: () => MINDMAP_STYLE, color: (node: INode) => palette[branchDepth(node) - 1] })
  await map.setData(toMarkmapTree(root, everythingOpen))
  // 零时长的过渡也要到下一个定时器周期才写入坐标
  await new Promise(resolve => setTimeout(resolve, 80))
  return { svg, dispose: () => { map.destroy(); holder.remove() } }
}

/** foreignObject 在画布和多数绘图软件里不显示，换成普通文字。 */
async function buildSvg(root: MindmapItem) {
  const { svg, dispose } = await renderWholeMap(root)
  try {
    const { x, y, width, height } = svg.querySelector('g')!.getBBox()
    const box = { x: Math.floor(x - PADDING), y: Math.floor(y - PADDING), width: Math.ceil(width + PADDING * 2), height: Math.ceil(height + PADDING * 2) }
    const copy = svg.cloneNode(true) as SVGSVGElement
    const copies = copy.querySelectorAll('foreignObject')
    svg.querySelectorAll<SVGForeignObjectElement & { __data__?: INode }>('foreignObject').forEach((source, index) => {
      const item = itemOf(source.__data__!)
      const style = getComputedStyle(source.querySelector('.mm-text')!)
      const text = document.createElementNS(SVG_NS, 'text')
      for (const [name, value] of Object.entries({
        x: source.getAttribute('x') || '0', y: String(Number(source.getAttribute('height') || 21) / 2),
        'dominant-baseline': 'central', 'font-size': style.fontSize, 'font-weight': style.fontWeight, 'font-family': style.fontFamily, fill: '#1f2329',
      })) text.setAttribute(name, value)
      if (item.tag) {
        const tag = document.createElementNS(SVG_NS, 'tspan')
        tag.setAttribute('fill', '#6b7280')
        tag.textContent = `${item.tag} `
        text.append(tag)
      }
      text.append(plainText(item))
      copies[index].replaceWith(text)
    })
    copy.querySelectorAll('style, .markmap-highlight').forEach(item => item.remove())
    copy.querySelectorAll('path.markmap-link').forEach(item => item.setAttribute('fill', 'none'))
    copy.querySelectorAll('circle').forEach(item => item.setAttribute('fill', '#ffffff'))
    copy.querySelector(':scope > g')?.removeAttribute('transform')
    copy.removeAttribute('class')
    copy.removeAttribute('style')
    copy.setAttribute('xmlns', SVG_NS)
    copy.setAttribute('width', String(box.width))
    copy.setAttribute('height', String(box.height))
    copy.setAttribute('viewBox', `${box.x} ${box.y} ${box.width} ${box.height}`)
    const background = document.createElementNS(SVG_NS, 'rect')
    for (const [name, value] of Object.entries({ ...box, fill: '#ffffff' })) background.setAttribute(name, String(value))
    copy.prepend(background)
    return { source: new XMLSerializer().serializeToString(copy), width: box.width, height: box.height }
  } finally {
    dispose()
  }
}

export async function mindmapPng(root: MindmapItem): Promise<Blob> {
  const { source, width, height } = await buildSvg(root)
  const url = URL.createObjectURL(new Blob([source], { type: 'image/svg+xml;charset=utf-8' }))
  try {
    const image = new Image()
    image.src = url
    await image.decode()
    const scale = Math.max(0.5, Math.min(MAX_SCALE, MAX_SIDE / Math.max(width, height), Math.sqrt(MAX_PIXELS / (width * height))))
    const canvas = document.createElement('canvas')
    canvas.width = Math.round(width * scale)
    canvas.height = Math.round(height * scale)
    const context = canvas.getContext('2d')
    if (!context) throw new Error('无法创建画布')
    context.drawImage(image, 0, 0, canvas.width, canvas.height)
    return await new Promise((resolve, reject) => canvas.toBlob(blob => (blob ? resolve(blob) : reject(new Error('无法生成图片'))), 'image/png'))
  } finally {
    URL.revokeObjectURL(url)
  }
}

/** 单个文件即可离线打开：脚本直接写进网页，不从网上加载。 */
async function buildHtml(root: MindmapItem, title: string) {
  const [d3, view] = await Promise.all([
    import('../../../../node_modules/d3/dist/d3.min.js?raw'),
    import('../../../../node_modules/markmap-view/dist/browser/index.js?raw'),
  ])
  const inline = (code: string) => code.replace(/<\/script/gi, '<\\/script')
  const strip = (node: IPureNode): object => ({ content: node.content, children: node.children.map(strip) })
  const data = JSON.stringify(strip(toMarkmapTree(root, everythingOpen))).replace(/</g, '\\u003c')
  const heading = title.replace(/[&<>]/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' })[char]!)
  return `<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>${heading}</title>
<style>body { margin: 0; } #mindmap { display: block; width: 100vw; height: 100vh; }</style>
<script>${inline(d3.default)}</script>
<script>${inline(view.default)}</script>
</head>
<body>
<svg id="mindmap"></svg>
<script>
const colors = ${JSON.stringify(exportPalette())};
window.markmap.Markmap.create('#mindmap', {
  ...${JSON.stringify(LAYOUT)},
  initialExpandLevel: 3,
  style: () => ${JSON.stringify(MINDMAP_STYLE)},
  color: node => colors[Math.min(node.state.depth, 4) - 1],
}, ${data});
</script>
</body>
</html>`
}

async function buildXmind(root: MindmapItem, title: string) {
  const topic = (item: MindmapItem): object => {
    const text = item.tag ? `${item.tag}：${plainText(item)}` : plainText(item)
    return {
      id: crypto.randomUUID(),
      class: 'topic',
      title: text,
      ...(item.full && item.full !== item.text ? { notes: { plain: { content: item.full } } } : {}),
      ...(item.children.length ? { children: { attached: item.children.map(topic) } } : {}),
    }
  }
  const zip = new JSZip()
  zip.file('content.json', JSON.stringify([{ id: crypto.randomUUID(), class: 'sheet', title: shortPhrase(title) || '思维导图', rootTopic: topic(root), topicPositioning: 'fixed' }]))
  zip.file('metadata.json', JSON.stringify({ creator: { name: 'BiliNote Studio', version: '1.0.0' } }))
  zip.file('manifest.json', JSON.stringify({ 'file-entries': { 'content.json': {}, 'metadata.json': {} } }))
  return zip.generateAsync({ type: 'blob' })
}

export async function exportMindmap(format: MindmapExportFormat, root: MindmapItem, title: string) {
  const blob = format === 'xmind' ? await buildXmind(root, title)
    : format === 'png' ? await mindmapPng(root)
      : format === 'svg' ? new Blob([(await buildSvg(root)).source], { type: 'image/svg+xml;charset=utf-8' })
        : new Blob([await buildHtml(root, title)], { type: 'text/html;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = `${title || '思维导图'}.${format}`
  document.body.append(link)
  link.click()
  link.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
