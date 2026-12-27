import type { INode, IPureNode } from 'markmap-common'
import { MATH, type MindmapItem } from '@/utils/mindmap'

export type MindmapPayload = NonNullable<INode['payload']> & { item: MindmapItem; path: string }
export const itemOf = (node: INode) => (node.payload as MindmapPayload).item
/** 不能渲染公式的地方去掉 $ 定界符 */
export const plainText = (item: MindmapItem) => (item.math ? item.text.split(MATH).map(part => (MATH.test(part) ? part.slice(1, -1) : part)).join('') : item.text)
export const pathOf = (node: INode) => (node.payload as MindmapPayload).path

const escapeHtml = (text: string) => text.replace(/[&<>"]/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[char]!)
type MathRenderer = (tex: string) => string

function contentHtml(item: MindmapItem, math?: MathRenderer) {
  const text = item.code ? `<code>${escapeHtml(item.text)}</code>` : !item.math ? escapeHtml(item.text)
    : item.text.split(MATH).map(part => (!MATH.test(part) ? escapeHtml(part) : math ? math(part.slice(1, -1)) : escapeHtml(part.slice(1, -1)))).join('')
  const title = item.full && item.full !== item.text ? ` title="${escapeHtml(item.full.slice(0, 400))}"` : ''
  return `<span class="mm-text${item.chapter ? ' mm-chapter' : ''}"${title}>${item.tag ? `<i class="mm-tag">${item.tag}</i> ` : ''}${text}</span>`
}

/** 每个节点带上自己的路径，用来在切换视图或内容更新后找回展开状态。 */
export function toMarkmapTree(item: MindmapItem, isOpen: (path: string, depth: number) => boolean, math?: MathRenderer, path = '', depth = 1): IPureNode {
  const seen = new Map<string, number>()
  const children = item.children.map(child => {
    const count = seen.get(child.text) || 0
    seen.set(child.text, count + 1)
    return toMarkmapTree(child, isOpen, math, `${path}/${child.text}${count ? `#${count}` : ''}`, depth + 1)
  })
  const payload: MindmapPayload = { item, path, fold: children.length && !isOpen(path, depth) ? 1 : 0 }
  return { content: contentHtml(item, math), children, payload }
}

export function walkNodes(node: INode, visit: (node: INode) => void) {
  visit(node)
  node.children?.forEach(child => walkNodes(child, visit))
}

/** 节点字号随层级变化；导出的图片和网页也用这一份。 */
export const MINDMAP_STYLE = `
.markmap { --markmap-font: 400 14px/1.5 var(--ui-font, "Microsoft YaHei", "PingFang SC", system-ui, sans-serif); }
.markmap-node[data-depth="1"] .mm-text { font-size: 17px; font-weight: 650; }
.markmap-node[data-depth="2"] .mm-text { font-size: 15px; }
.markmap .mm-chapter { font-weight: 600; }
.markmap .mm-text code { border-radius: 6px; padding: 1px 5px; font-size: 0.9em; }
.markmap .mm-tag { margin-right: 3px; font-style: normal; font-size: 0.86em; opacity: 0.72; }
`
export const branchDepth = (node: INode) => Math.min(node.state?.depth ?? 1, 4)
