/**
 * Restore saved reading position before paint without stalling on lazy or pre-sized images.
 *
 * Pre-sized images (`data-sized="true"`) already occupy their final box height before decode,
 * and `loading="lazy"` images below the fold will not load while hidden—so never block reveal
 * waiting for them or inject synthetic height placeholders.
 */
const MAX_RESTORE_WAIT_MS = 120

export function prepareReadingRestore(viewport: HTMLElement, article: HTMLElement, restore: () => void, ready: () => void) {
  let disposed = false
  let shown = false
  let frame = 0
  let deadline: ReturnType<typeof setTimeout> | undefined
  let deadlineReached = false
  let fontsReady = !document.fonts || document.fonts.status === 'loaded'

  const hasBlockingImage = () => {
    const vpBottom = viewport.getBoundingClientRect().bottom
    const nodes = Array.from(article.querySelectorAll('img'))
    return nodes.some(image => {
      if (image.complete) return false
      if (image.dataset.restoreIgnore === 'true' || image.dataset.sized === 'true') return false
      if (image.closest('.video-source-row')) return false
      if (image.loading === 'lazy' || image.getAttribute('loading') === 'lazy') return false
      return image.getBoundingClientRect().top <= vpBottom
    })
  }

  const reveal = () => {
    if (disposed || shown) return
    shown = true
    if (deadline !== undefined) clearTimeout(deadline)
    if (frame) { cancelAnimationFrame(frame); frame = 0 }
    observer?.disconnect()
    article.removeEventListener('load', settled, true)
    article.removeEventListener('error', settled, true)
    restore()
    ready()
  }

  const armDeadline = () => {
    if (deadline !== undefined || disposed || shown) return
    deadline = setTimeout(() => {
      deadlineReached = true
      if (!disposed && !shown && viewport.clientHeight > 0) reveal()
    }, MAX_RESTORE_WAIT_MS)
  }

  const tryReveal = () => {
    frame = 0
    if (disposed || shown || !viewport.clientHeight) return
    restore()
    if (deadlineReached || (fontsReady && !hasBlockingImage())) {
      reveal()
      return
    }
    armDeadline()
  }

  const schedule = () => {
    if (!disposed && !shown && !frame) frame = requestAnimationFrame(tryReveal)
  }

  const settled = () => {
    if (!disposed && !shown && viewport.clientHeight > 0) schedule()
  }

  let observer: ResizeObserver | null = null

  // Fast path: viewport is already laid out and nothing blocks geometry -> reveal synchronously before first paint.
  if (viewport.clientHeight > 0) {
    restore()
    if (fontsReady && !hasBlockingImage()) {
      shown = true
      ready()
      return () => { disposed = true }
    }
    armDeadline()
  }

  observer = new ResizeObserver(() => {
    if (disposed || shown) return
    if (viewport.clientHeight > 0) tryReveal()
  })
  observer.observe(viewport)
  observer.observe(article)
  article.addEventListener('load', settled, true)
  article.addEventListener('error', settled, true)
  if (!fontsReady) void document.fonts.ready.then(() => { fontsReady = true; schedule() })
  if (viewport.clientHeight > 0) schedule()

  return () => {
    disposed = true
    if (deadline !== undefined) clearTimeout(deadline)
    if (frame) cancelAnimationFrame(frame)
    observer?.disconnect()
    article.removeEventListener('load', settled, true)
    article.removeEventListener('error', settled, true)
  }
}
