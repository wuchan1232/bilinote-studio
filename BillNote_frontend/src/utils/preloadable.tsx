import { createElement, lazy, useState, type ComponentType } from 'react'

/**
 * 与 lazy 相同，另可提前载入。
 * lazy 即使模块已在内存里，首次渲染仍会先显示占位；提前载入后这里直接渲染，不闪占位文字。
 */
export function preloadable<P extends object>(load: () => Promise<{ default: ComponentType<P> }>) {
  let current: ComponentType<P> = lazy(load) as unknown as ComponentType<P>
  function Preloadable(props: P) {
    // 已挂载的实例不换组件，否则会重建并丢失状态
    const [Component] = useState(() => current)
    return createElement(Component, props)
  }
  Preloadable.preload = () => load().then(module => { current = module.default }, () => undefined)
  return Preloadable
}
