import type { ReactNode } from 'react'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
export interface Choice { value: string; label: ReactNode; disabled?: boolean }
export default function ChoiceSelect({ value, onChange, options, label, disabled, className = '', menuClassName = '', displayValue, placeholder, title, container }: { value: string; onChange: (value: string) => void; options: Choice[]; label: string; disabled?: boolean; className?: string; menuClassName?: string; displayValue?: ReactNode; placeholder?: string; title?: string; /** 全屏区域内使用时，菜单要挂在该区域里才看得见 */ container?: HTMLElement | null }) {
  const mappedValue = value || '__none__'
  const matched = options.find(option => (option.value || '__none__') === mappedValue)
  const resolvedLabel = displayValue !== undefined ? displayValue : (matched ? matched.label : (placeholder ?? ''))
  const isDisabled = disabled || options.length === 0
  return <Select value={matched ? mappedValue : '__unmatched__'} onValueChange={next => { if (next !== '__unmatched__') onChange(next === '__none__' ? '' : next) }} disabled={isDisabled}>
    <SelectTrigger className={`choice-trigger ${className}`} aria-label={label} title={title}><SelectValue>{resolvedLabel}</SelectValue></SelectTrigger>
    <SelectContent className={`choice-menu ${menuClassName}`} align="end" sideOffset={5} container={container}>{options.map(option => <SelectItem key={option.value || '__none__'} value={option.value || '__none__'} disabled={option.disabled}>{option.label}</SelectItem>)}</SelectContent>
  </Select>
}
