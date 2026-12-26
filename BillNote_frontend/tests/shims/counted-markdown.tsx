import type { ReactNode } from 'react'

/** Stands in for react-markdown and records how often each text is rendered. */
export const markdownRenders = new Map<string, number>()
export default function CountedMarkdown({ children }: { children?: ReactNode }) {
  const text = String(children)
  markdownRenders.set(text, (markdownRenders.get(text) || 0) + 1)
  return <div>{text}</div>
}
