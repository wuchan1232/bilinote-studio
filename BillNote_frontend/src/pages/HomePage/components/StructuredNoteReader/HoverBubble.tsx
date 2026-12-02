import { forwardRef, memo, useCallback, useEffect, useImperativeHandle, useLayoutEffect, useRef, useState, type RefObject } from 'react'

export interface HoverBubbleHandle {
  show: (dotEl: HTMLElement, hint: string, key: string) => void
  hide: () => void
  reset: () => void
}

interface HoverBubbleProps {
  stageRef: RefObject<HTMLDivElement | null>
}

const HOVER_SHOW_DELAY_MS = 135

const HoverBubble = memo(forwardRef<HoverBubbleHandle, HoverBubbleProps>(function HoverBubble({ stageRef }, ref) {
  const [hoverTip, setHoverTip] = useState<{ key: string; hint: string; left: number; top: number } | null>(null)
  const [hoverVisible, setHoverVisible] = useState(false)
  const bubbleRef = useRef<HTMLDivElement>(null)
  const targetRef = useRef<HTMLElement | null>(null)
  const showTimerRef = useRef<number | null>(null)

  const clearShowTimer = useCallback(() => {
    if (showTimerRef.current !== null) {
      window.clearTimeout(showTimerRef.current)
      showTimerRef.current = null
    }
  }, [])

  const computePosition = useCallback((dotEl: HTMLElement) => {
    const stage = stageRef.current
    if (!stage) return null
    const stageRect = stage.getBoundingClientRect()
    const dRect = dotEl.getBoundingClientRect()
    const bubbleW = bubbleRef.current?.offsetWidth || 160
    const bubbleH = bubbleRef.current?.offsetHeight || 28
    const centerLeft = dRect.left - stageRect.left + dRect.width / 2 - bubbleW / 2
    const left = Math.max(12, Math.min(centerLeft, stageRect.width - bubbleW - 12))
    const aboveTop = dRect.top - stageRect.top - bubbleH - 8
    const top = aboveTop >= 8 ? aboveTop : dRect.bottom - stageRect.top + 8
    return { left, top }
  }, [stageRef])

  const updateHoverPosition = useCallback(() => {
    const dotEl = targetRef.current
    if (!dotEl || !bubbleRef.current) return
    const pos = computePosition(dotEl)
    if (!pos) return
    setHoverTip(prev =>
      prev && (Math.abs(prev.left - pos.left) > 0.5 || Math.abs(prev.top - pos.top) > 0.5)
        ? { ...prev, left: pos.left, top: pos.top }
        : prev,
    )
  }, [computePosition])

  useEffect(() => clearShowTimer, [clearShowTimer])

  useImperativeHandle(
    ref,
    () => ({
      show(dotEl: HTMLElement, hint: string, key: string) {
        clearShowTimer()
        if (!stageRef.current) return
        targetRef.current = dotEl
        showTimerRef.current = window.setTimeout(() => {
          showTimerRef.current = null
          if (targetRef.current !== dotEl) return
          const pos = computePosition(dotEl)
          if (!pos) return
          setHoverTip({ key, hint, left: pos.left, top: pos.top })
          setHoverVisible(true)
        }, HOVER_SHOW_DELAY_MS)
      },
      hide() {
        clearShowTimer()
        targetRef.current = null
        // Keep last tip text & coordinates mounted during fade-out so the bubble never shrinks or jumps.
        setHoverVisible(false)
      },
      reset() {
        clearShowTimer()
        targetRef.current = null
        setHoverVisible(false)
        setHoverTip(null)
      },
    }),
    [clearShowTimer, computePosition, stageRef],
  )

  useLayoutEffect(() => {
    if (!hoverVisible || !hoverTip) return
    updateHoverPosition()
  }, [hoverVisible, hoverTip?.key, hoverTip?.hint, updateHoverPosition])

  useEffect(() => {
    if (!hoverVisible) return
    const stage = stageRef.current
    if (!stage) return
    const syncPosition = () => {
      if (targetRef.current) updateHoverPosition()
    }
    const resizeObserver =
      typeof ResizeObserver !== 'undefined' ? new ResizeObserver(syncPosition) : null
    resizeObserver?.observe(stage)
    const mutationObserver =
      typeof MutationObserver !== 'undefined' ? new MutationObserver(syncPosition) : null
    if (mutationObserver) {
      mutationObserver.observe(document.documentElement, {
        attributes: true,
        attributeFilter: ['style', 'class'],
      })
      const readerBody = stage.closest('.reader-body')
      if (readerBody) {
        mutationObserver.observe(readerBody, { attributes: true, attributeFilter: ['style'] })
      }
    }
    return () => {
      resizeObserver?.disconnect()
      mutationObserver?.disconnect()
    }
  }, [hoverVisible, stageRef, updateHoverPosition])

  return (
    <div
      ref={bubbleRef}
      className={`hover-bubble glass-surface${hoverVisible && hoverTip ? ' is-visible' : ''}`}
      aria-hidden={!hoverVisible}
      style={{
        left: hoverTip ? `${hoverTip.left}px` : undefined,
        top: hoverTip ? `${hoverTip.top}px` : undefined,
      }}
    >
      <span className="bubble-dot" />
      <span>{hoverTip?.hint || ''}</span>
    </div>
  )
}))

HoverBubble.displayName = 'HoverBubble'

export default HoverBubble
