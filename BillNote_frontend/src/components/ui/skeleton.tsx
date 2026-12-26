import type { CSSProperties, ReactNode } from 'react'
import { cn } from '@/lib/utils'
import './skeleton.css'

export function Skeleton({ className, style }: { className?: string; style?: CSSProperties }) {
  return <span className={cn('skeleton rounded-md', className)} style={style} />
}

/** 放在标题、段落等文字元素里，行高沿用该元素。 */
export function SkeletonText({ width, className }: { width: number | string; className?: string }) {
  return <span className={cn('skeleton-text', className)} style={{ width }}>&nbsp;</span>
}

export function SkeletonArea({ label, className, children }: { label: string; className?: string; children: ReactNode }) {
  return <div className={cn('skeleton-area', className)} role="status" aria-busy="true" aria-label={label}>
    <div aria-hidden="true" className="contents">{children}</div>
  </div>
}
