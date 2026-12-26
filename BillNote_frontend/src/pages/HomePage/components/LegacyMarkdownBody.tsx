import { memo, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import ReactMarkdown from 'react-markdown'
import gfm from 'remark-gfm'
import remarkMath from 'remark-math'
import rehypeKatex from 'rehype-katex'
import rehypeSlug from 'rehype-slug'
import 'katex/dist/katex.min.css'
import { ExternalLink, Play } from 'lucide-react'
import { toast } from 'react-hot-toast'
import CodeBlock from '@/components/CodeBlock'
import NoteImage from '@/components/NoteImage'
import { renderedNoteMarkdown } from '@/utils/searchLocation'
import { scrollMotion } from '@/utils/motion'
import { rehypeNoteOutline, resolveChapter, scrollToChapter } from '@/utils/noteOutline'
import { appendStudioToken } from '@/utils/studioAuth'
import { parseNoteLinkTarget } from '@/utils/collectionOverview'
import { openNoteSource } from '@/utils/openNoteSource'
import { joinMarkdownBlocks, splitMarkdownBlocks } from '@/utils/noteEditHistory'
import { rehypeReadingBlocks } from './ReadingSelection'

const remarkPlugins = [gfm, remarkMath]
const rehypePlugins = [rehypeKatex, rehypeSlug, rehypeNoteOutline, rehypeReadingBlocks]
const editRehypePlugins = [rehypeKatex, rehypeSlug, rehypeNoteOutline]
// Inserted by backend/app/gpt/universal_gpt.py when a long transcript is generated in parts.
const SEGMENT_NOTICE = '以下保留各来源分段的完整正文，未进行跨段模型合并。'
const SOURCE_SEGMENT = /^来源分段\s*\d+\s*$/

const plainText = (node: unknown): string => typeof node === 'string' || typeof node === 'number' ? String(node)
  : Array.isArray(node) ? node.map(plainText).join('')
  : node && typeof node === 'object' && 'props' in node ? plainText((node as { props?: { children?: unknown } }).props?.children) : ''

type MarkdownTagProps = Record<string, unknown> & {
  children?: React.ReactNode
  href?: string
  src?: string
  inline?: boolean
  className?: string
  node?: unknown
  ordered?: boolean
  index?: number
  depth?: number
  isHeader?: boolean
}

function createMarkdownComponents(baseURL: string, resourceBase?: string) {
  return {
    h1: ({ children, ...props }: MarkdownTagProps) => (
      <h1
        className="text-primary my-6 scroll-m-20 text-3xl font-extrabold tracking-tight lg:text-4xl"
        {...props}
      >
        {children}
      </h1>
    ),
    h2: ({ children, ...props }: MarkdownTagProps) => SOURCE_SEGMENT.test(plainText(children)) ? (
      <h2 className="note-source-segment" {...props}>{children}</h2>
    ) : (
      <h2
        className="text-primary mt-10 mb-4 scroll-m-20 border-b pb-2 text-2xl font-semibold tracking-tight first:mt-0"
        {...props}
      >
        {children}
      </h2>
    ),
    h3: ({ children, ...props }: MarkdownTagProps) => (
      <h3
        className="text-primary mt-8 mb-4 scroll-m-20 text-xl font-semibold tracking-tight"
        {...props}
      >
        {children}
      </h3>
    ),
    h4: ({ children, ...props }: MarkdownTagProps) => (
      <h4
        className="text-primary mt-6 mb-2 scroll-m-20 text-lg font-semibold tracking-tight"
        {...props}
      >
        {children}
      </h4>
    ),
    p: ({ children, ...props }: MarkdownTagProps) => (
      <p className="leading-7 [&:not(:first-child)]:mt-6" {...props}>
        {children}
      </p>
    ),
    a: ({ href, children, ...props }: MarkdownTagProps) => {
      const parsed = parseNoteLinkTarget(href)
      const firstChild = Array.isArray(children) ? children[0] : children
      const isOriginLink =
        !parsed && typeof firstChild === 'string' &&
        firstChild.startsWith('原片 @')

      if (isOriginLink) {
        const timeMatch = (firstChild as string).match(/原片 @ (\d{2}:\d{2})/)
        const timeText = timeMatch ? timeMatch[1] : '原片'

        return (
          <span className="origin-link my-2 inline-flex">
            <a
              href={href}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1.5 rounded-full bg-blue-50 px-3 py-1 text-sm font-medium text-blue-700 transition-colors hover:bg-blue-100"
              {...props}
            >
              <Play className="h-3.5 w-3.5" />
              <span>原片（{timeText}）</span>
            </a>
          </span>
        )
      }

      // 课程总览里指向其他笔记的链接（#note/<id>）
      if (parsed) {
        const handleNoteClick = (e: React.MouseEvent) => {
          e.preventDefault()
          openNoteSource({
            source_type: 'note', note_id: parsed.taskId, section_id: parsed.sectionId,
            start_time: parsed.timestamp, metadata_only: parsed.timestamp == null && !parsed.sectionId,
          })
            .catch(error => toast.error(error instanceof Error ? error.message : '无法打开这篇笔记'))
        }
        return (
          <a
            href={href}
            onClick={handleNoteClick}
            className="text-primary hover:text-primary/80 inline-flex items-center gap-0.5 font-medium underline underline-offset-4"
            {...props}
          >
            {children}
          </a>
        )
      }

      // 处理笔记内部锚点链接（如目录跳转）
      if (href?.startsWith('#')) {
        const handleAnchorClick = (e: React.MouseEvent) => {
          e.preventDefault()
          const link = e.currentTarget as HTMLElement
          const root = link.closest<HTMLElement>('.markdown-body')
          const target = root ? resolveChapter(root, href, link.textContent || '') : null
          if (target) {
            scrollToChapter(target, scrollMotion())
          } else {
            toast.error('未找到对应章节')
          }
        }

        return (
          <a
            href={href}
            onClick={handleAnchorClick}
            className="text-primary hover:text-primary/80 inline-flex items-center gap-0.5 font-medium underline underline-offset-4"
            {...props}
          >
            {children}
          </a>
        )
      }

      return (
        <a
          href={href}
          target="_blank"
          rel="noopener noreferrer"
          className="text-primary hover:text-primary/80 inline-flex items-center gap-0.5 font-medium underline underline-offset-4"
          {...props}
        >
          {children}
          {href?.startsWith('http') && (
            <ExternalLink className="ml-0.5 inline-block h-3 w-3" />
          )}
        </a>
      )
    },
    img: (rawProps: MarkdownTagProps) => {
      const props = { ...rawProps }
      delete props.node
      let src = String(props.src || '')
      if (resourceBase && !/^(?:[a-z][a-z\d+.-]*:|\/\/|\/)/i.test(src)) {
        src = new URL(src, new URL(baseURL + resourceBase, window.location.origin)).toString()
      } else if (src.startsWith('/api/') && baseURL) {
        src = baseURL + src
      } else if (src.startsWith('/') && !src.startsWith('/api/')) {
        src = baseURL + src
      }
      props.src = appendStudioToken(src)

      return (
        <NoteImage {...props} />
      )
    },
    strong: ({ children, ...props }: MarkdownTagProps) => (
      <strong className="text-primary font-bold" {...props}>
        {children}
      </strong>
    ),
    li: (rawProps: MarkdownTagProps) => {
      const { children, ...props } = rawProps
      delete props.ordered
      delete props.index
      delete props.node
      const rawText = String(children)
      const isFakeHeading = /^(\*\*.+\*\*)$/.test(rawText.trim())

      if (isFakeHeading) {
        return (
          <div className="text-primary my-4 text-lg font-bold">{children}</div>
        )
      }

      return (
        <li className="my-1" {...props}>
          {children}
        </li>
      )
    },
    ul: (rawProps: MarkdownTagProps) => {
      const { children, ...props } = rawProps
      delete props.ordered
      delete props.depth
      delete props.node
      return (
        <ul className="my-6 ml-6 list-disc [&>li]:mt-2" {...props}>
          {children}
        </ul>
      )
    },
    ol: (rawProps: MarkdownTagProps) => {
      const { children, ...props } = rawProps
      delete props.ordered
      delete props.depth
      delete props.node
      return (
        <ol className="my-6 ml-6 list-decimal [&>li]:mt-2" {...props}>
          {children}
        </ol>
      )
    },
    blockquote: ({ children, ...props }: MarkdownTagProps) => (
      <blockquote
        className="mt-6 rounded-xl border border-[var(--surface-hairline)] bg-[var(--surface-panel)]/75 px-4 py-3 text-muted-foreground"
        // Pipeline notice for chunked long videos; kept in the DOM so search offsets stay valid.
        hidden={plainText(children).trim() === SEGMENT_NOTICE || undefined}
        {...props}
      >
        {children}
      </blockquote>
    ),
    code: ({ inline, className, children, ...props }: MarkdownTagProps) => {
      const match = /language-(\w+)/.exec(className || '')
      const codeContent = String(children).replace(/\n$/, '')

      if (!inline && match) {
        return <CodeBlock language={match[1]} code={codeContent} />
      }

      return (
        <code
          className="bg-muted relative rounded px-[0.3rem] py-[0.2rem] font-mono text-sm"
          {...props}
        >
          {children}
        </code>
      )
    },
    table: ({ children, ...props }: MarkdownTagProps) => (
      <div className="note-legacy-table-wrap my-6 w-full overflow-x-auto">
        <table className="note-legacy-table w-full border-collapse text-sm" {...props}>
          {children}
        </table>
      </div>
    ),
    th: (rawProps: MarkdownTagProps) => {
      const { children, ...props } = rawProps
      delete props.isHeader
      delete props.node
      return (
        <th
          className="border-muted-foreground/20 border px-4 py-2 text-left font-medium whitespace-nowrap [&[align=center]]:text-center [&[align=right]]:text-right"
          {...props}
        >
          {children}
        </th>
      )
    },
    td: (rawProps: MarkdownTagProps) => {
      const { children, ...props } = rawProps
      delete props.isHeader
      delete props.node
      return (
        <td
          className="border-muted-foreground/20 border px-4 py-2 text-left [&[align=center]]:text-center [&[align=right]]:text-right"
          {...props}
        >
          {children}
        </td>
      )
    },
    hr: ({ ...props }: MarkdownTagProps) => (
      <hr className="border-muted-foreground/20 my-8" {...props} />
    ),
  }
}

export interface LegacyMarkdownBodyProps {
  content: string
  baseURL: string
  resourceBase?: string
  editMode?: boolean
  savingEdit?: boolean
  onSaveMarkdown?: (nextMarkdown: string) => Promise<void> | void
}

const LegacyMarkdownBody = memo(function LegacyMarkdownBody({
  content,
  baseURL,
  resourceBase,
  editMode = false,
  savingEdit = false,
  onSaveMarkdown,
}: LegacyMarkdownBodyProps) {
  const components = useMemo(() => createMarkdownComponents(baseURL, resourceBase), [baseURL, resourceBase])
  const blocks = useMemo(() => (editMode ? splitMarkdownBlocks(content) : []), [content, editMode])
  const [editingIndex, setEditingIndex] = useState<number | null>(null)
  const [draft, setDraft] = useState('')
  const textareaRef = useRef<HTMLTextAreaElement | null>(null)
  const settledRef = useRef(false)

  useEffect(() => {
    if (!editMode) {
      setEditingIndex(null)
      setDraft('')
    }
  }, [editMode, content])

  useEffect(() => {
    if (editingIndex !== null) {
      settledRef.current = false
      const el = textareaRef.current
      if (el) {
        el.focus()
        const end = el.value.length
        el.setSelectionRange(end, end)
      }
    }
  }, [editingIndex])

  useLayoutEffect(() => {
    const el = textareaRef.current
    if (el && editingIndex !== null) {
      el.style.height = 'auto'
      el.style.height = `${Math.max(el.scrollHeight, 36)}px`
    }
  }, [draft, editingIndex])

  if (!editMode || !onSaveMarkdown || blocks.length === 0) {
    return (
      <ReactMarkdown remarkPlugins={remarkPlugins} rehypePlugins={rehypePlugins} components={components}>
        {renderedNoteMarkdown(content)}
      </ReactMarkdown>
    )
  }

  const commitBlock = async (index: number, nextBlockText: string) => {
    if (savingEdit || settledRef.current) return
    settledRef.current = true
    const trimmed = nextBlockText.trim()
    const nextBlocks = !trimmed
      ? blocks.filter((_, idx) => idx !== index)
      : blocks.map((item, idx) => (idx === index ? nextBlockText.trimEnd() : item))
    const merged = joinMarkdownBlocks(nextBlocks)
    if (merged === content.trimEnd()) {
      setEditingIndex(null)
      return
    }
    await onSaveMarkdown(merged)
    setEditingIndex(null)
  }

  return (
    <div className="legacy-md-edit-list">
      {blocks.map((block, index) => {
        const isEditing = editingIndex === index
        if (isEditing) {
          return (
            <div
              key={`md-edit-${index}`}
              className="legacy-md-lane-editor"
              onClick={e => e.stopPropagation()}
              onKeyDown={e => {
                if (e.key === 'Escape') {
                  e.preventDefault()
                  e.stopPropagation()
                  settledRef.current = true
                  setEditingIndex(null)
                } else if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
                  e.preventDefault()
                  e.stopPropagation()
                  void commitBlock(index, draft)
                }
              }}
            >
              <textarea
                ref={textareaRef}
                className="legacy-md-lane-textarea"
                aria-label={`编辑第 ${index + 1} 段`}
                rows={1}
                value={draft}
                disabled={savingEdit}
                onChange={e => setDraft(e.target.value)}
                onBlur={e => {
                  const nextFocus = e.relatedTarget as Element | null
                  if (nextFocus?.closest('.topbar-edit-history')) {
                    settledRef.current = true
                    setEditingIndex(null)
                    return
                  }
                  void commitBlock(index, draft)
                }}
              />
            </div>
          )
        }
        return (
          <div
            key={`md-lane-${index}`}
            className="legacy-md-lane"
            title="点击编辑此栏"
            onClick={event => {
              if (event.target instanceof Element && event.target.closest('a, button')) return
              if (window.getSelection()?.toString().trim()) return
              setEditingIndex(index)
              setDraft(block)
            }}
          >
            <ReactMarkdown remarkPlugins={remarkPlugins} rehypePlugins={editRehypePlugins} components={components}>
              {renderedNoteMarkdown(block)}
            </ReactMarkdown>
          </div>
        )
      })}
    </div>
  )
})

export default LegacyMarkdownBody
