import { memo, type ComponentPropsWithoutRef } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import CodeBlock from '@/components/CodeBlock'

interface AssistantMarkdownProps {
  content: string
  streaming?: boolean
}

function safeHref(raw?: string): string | undefined {
  if (!raw) return undefined
  try {
    const parsed = new URL(raw)
    if (parsed.protocol === 'http:' || parsed.protocol === 'https:') {
      return parsed.href
    }
  } catch {
    return undefined
  }
  return undefined
}

const AssistantMarkdown = memo(function AssistantMarkdown({ content, streaming = false }: AssistantMarkdownProps) {
  if (!content) return null
  return (
    <div className={`assistant-markdown${streaming ? ' is-streaming' : ''}`}>
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          a(props: ComponentPropsWithoutRef<'a'>) {
            const safe = safeHref(props.href)
            if (!safe) return <span>{props.children}</span>
            return (
              <a href={safe} target="_blank" rel="noopener noreferrer">
                {props.children}
              </a>
            )
          },
          table(props: ComponentPropsWithoutRef<'table'>) {
            return (
              <div className="assistant-table-wrap">
                <table>{props.children}</table>
              </div>
            )
          },
          th(props: ComponentPropsWithoutRef<'th'>) {
            return <th scope="col">{props.children}</th>
          },
          pre(props: ComponentPropsWithoutRef<'pre'>) {
            return <>{props.children}</>
          },
          code(props: ComponentPropsWithoutRef<'code'> & { inline?: boolean }) {
            const { className, children, inline, ...rest } = props
            const match = /language-([\w-]+)/.exec(className || '')
            const raw = String(children).replace(/\n$/, '')
            const isBlock = !inline && (Boolean(match) || raw.includes('\n'))
            if (isBlock) {
              return <CodeBlock language={match?.[1] || 'text'} code={raw} />
            }
            return (
              <code className="assistant-inline-code" {...rest}>
                {children}
              </code>
            )
          },
        }}
      >
        {content}
      </ReactMarkdown>
    </div>
  )
})

export default AssistantMarkdown
