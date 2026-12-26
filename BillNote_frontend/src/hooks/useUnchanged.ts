import { useRef } from 'react'

export function keepUnchanged<T>(previous: T, next: T): T {
  return previous === next || JSON.stringify(previous) === JSON.stringify(next) ? previous : next
}

/** 内容相同的新对象沿用旧引用，避免依赖它的状态被重置。 */
export function useUnchanged<T>(value: T): T {
  const held = useRef(value)
  held.current = keepUnchanged(held.current, value)
  return held.current
}
