export interface FreezeReaderWidthOptions {
  bodyEl?: HTMLElement | null
  viewportEl?: HTMLElement | null
  transitionEl?: HTMLElement | null
  properties?: readonly string[]
  fallbackMs: number
}

interface ActiveFreezeState {
  viewportEl: HTMLElement | null
  prevOverflowX: string
  tokens: Set<symbol>
}

const activeFreezes = new WeakMap<HTMLElement, ActiveFreezeState>()

function isReducedMotionEnabled(): boolean {
  if (typeof document === 'undefined' || typeof window === 'undefined') return true
  if (document.documentElement.dataset.reducedMotion === 'true') return true
  return window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false
}

/**
 * 在侧栏 / 右侧面板 / 目录过渡动画期间临时锁定 .reader-body 的像素宽度，
 * 避免长笔记在动画每帧重复断行重排，动画结束时统一释放并只重排一次。
 */
export function freezeReaderWidth({
  bodyEl,
  viewportEl,
  transitionEl,
  properties,
  fallbackMs,
}: FreezeReaderWidthOptions): void {
  if (isReducedMotionEnabled()) return
  const body = bodyEl ?? document.querySelector<HTMLElement>('.reader-body')
  if (!body || !body.isConnected) return

  const measuredWidth = body.getBoundingClientRect().width
  if (!Number.isFinite(measuredWidth) || measuredWidth < 120) return

  const viewport = viewportEl ?? body.closest<HTMLElement>('.reader-viewport')
  let state = activeFreezes.get(body)
  if (!state) {
    body.style.width = `${measuredWidth}px`
    const prevOverflowX = viewport ? viewport.style.overflowX : ''
    if (viewport) viewport.style.overflowX = 'hidden'
    state = {
      viewportEl: viewport,
      prevOverflowX,
      tokens: new Set(),
    }
    activeFreezes.set(body, state)
  }

  const token = Symbol('freeze-reader-width')
  state.tokens.add(token)

  let settled = false
  let timerId = 0

  const finish = () => {
    if (settled) return
    settled = true
    window.clearTimeout(timerId)
    if (transitionEl) {
      transitionEl.removeEventListener('transitionend', onTransitionEnd)
      transitionEl.removeEventListener('transitioncancel', onTransitionEnd)
    }
    const current = activeFreezes.get(body)
    if (!current) return
    current.tokens.delete(token)
    if (current.tokens.size === 0) {
      activeFreezes.delete(body)
      body.style.width = ''
      if (current.viewportEl) {
        current.viewportEl.style.overflowX = current.prevOverflowX
      }
    }
  }

  const onTransitionEnd = (event: TransitionEvent) => {
    if (event.target !== transitionEl) return
    if (properties && properties.length > 0 && !properties.includes(event.propertyName)) return
    finish()
  }

  if (transitionEl) {
    transitionEl.addEventListener('transitionend', onTransitionEnd)
    transitionEl.addEventListener('transitioncancel', onTransitionEnd)
  }
  timerId = window.setTimeout(finish, Math.max(60, fallbackMs))
}
