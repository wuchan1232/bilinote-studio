import { memo } from 'react'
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
          a({ href, children }) {
            const safe = safeHref(href)
            if (!safe) return <span>{children}</span>
            return (
              <a href={safe} target="_blank" rel="noopener noreferrer">
                {children}
              </a>
            )
          },
          table({ children }) {
            return (
              <div className="assistant-table-wrap">
                <table>{children}</table>
              </div>
            )
          },
          th({ children }) {
            return <th scope="col">{children}</th>
          },
          pre({ children }) {
            return <>{children}</>
          },
          code({ className, children, ...props }) {
            const match = /language-([\w-]+)/.exec(className || '')
            const raw = String(children).replace(/\n$/, '')
            const isBlock = Boolean(match) || raw.includes('\n')
            if (isBlock) {
              return <CodeBlock language={match?.[1] || 'text'} code={raw} />
            }
            return (
              <code className="assistant-inline-code" {...props}>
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
