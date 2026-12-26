import type { CSSProperties, ReactNode } from 'react'
import { cn } from '@/lib/utils'

export interface SegmentedOption<T extends string> {
  value: T
  label: ReactNode
  /** 可见文字不完整时使用 */
  ariaLabel?: string
  title?: string
  disabled?: boolean
}

interface Props<T extends string> {
  label: string
  value: T
  options: readonly SegmentedOption<T>[]
  onChange: (value: T) => void
  className?: string
}

/** 少量互斥选项的切换。 */
export default function Segmented<T extends string>({ label, value, options, onChange, className }: Props<T>) {
  const index = Math.max(0, options.findIndex(option => option.value === value))
  return (
    <div
      role="group"
      aria-label={label}
      className={cn('codex-segmented', className)}
      style={{ '--segment-count': options.length, '--segment-index': index } as CSSProperties}
    >
      <span className="codex-segmented-thumb" aria-hidden="true" />
      {options.map(option => (
        <button
          key={option.value}
          type="button"
          aria-pressed={option.value === value}
          aria-label={option.ariaLabel}
          title={option.title}
          disabled={option.disabled}
          className={cn('codex-segmented-tab', option.value === value && 'is-active')}
          onClick={() => { if (option.value !== value) onChange(option.value) }}
        >
          {option.label}
        </button>
      ))}
    </div>
  )
}
