import type { CSSProperties, KeyboardEvent, ReactNode } from 'react'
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
  /** 切换整块内容用 tabs，表单取值用 radio */
  kind?: 'buttons' | 'radio' | 'tabs'
  disabled?: boolean
  className?: string
}

const ROLES = {
  buttons: { list: 'group', item: undefined, state: 'aria-pressed' },
  radio: { list: 'radiogroup', item: 'radio', state: 'aria-checked' },
  tabs: { list: 'tablist', item: 'tab', state: 'aria-selected' },
} as const

/** 少量互斥选项的切换，全应用共用这一种样式。 */
export default function Segmented<T extends string>({ label, value, options, onChange, kind = 'buttons', disabled, className }: Props<T>) {
  const roles = ROLES[kind]
  const index = Math.max(0, options.findIndex(option => option.value === value))
  const roving = kind !== 'buttons'
  const move = (event: KeyboardEvent<HTMLDivElement>) => {
    const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key]
    if (!roving || (!step && event.key !== 'Home' && event.key !== 'End')) return
    event.preventDefault()
    const next = event.key === 'Home' ? 0 : event.key === 'End' ? options.length - 1 : (index + step! + options.length) % options.length
    onChange(options[next].value)
    event.currentTarget.querySelectorAll('button')[next]?.focus()
  }
  return (
    <div
      role={roles.list}
      aria-label={label}
      className={cn('codex-segmented', className)}
      style={{ '--segment-count': options.length, '--segment-index': index } as CSSProperties}
      onKeyDown={move}
    >
      <span className="codex-segmented-thumb" aria-hidden="true" />
      {options.map((option, position) => (
        <button
          key={option.value}
          type="button"
          role={roles.item}
          {...{ [roles.state]: option.value === value }}
          aria-label={option.ariaLabel}
          title={option.title}
          disabled={disabled || option.disabled}
          tabIndex={roving && position !== index ? -1 : undefined}
          className={cn('codex-segmented-tab', option.value === value && 'is-active')}
          onClick={() => { if (option.value !== value) onChange(option.value) }}
        >
          {option.label}
        </button>
      ))}
    </div>
  )
}
