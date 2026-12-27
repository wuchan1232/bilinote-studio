import { useEffect } from 'react'
import { isTranslating, useCaptionTranslationStore } from '@/store/captionTranslationStore'

const POLL_MS = 2000
const RETRY_MS = 10000

/** 打开笔记时读取一次翻译状态，翻译期间定时更新。 */
export function useCaptionTranslationSync(taskId: string | null) {
  const active = useCaptionTranslationStore(store => store.taskId === taskId && isTranslating(store.state))

  useEffect(() => {
    if (taskId) void useCaptionTranslationStore.getState().open(taskId).catch(() => undefined)
  }, [taskId])

  useEffect(() => {
    if (!active) return
    let timer = 0
    let live = true
    const poll = (delay: number) => {
      timer = window.setTimeout(async () => {
        const ok = await useCaptionTranslationStore.getState().refresh().then(() => true, () => false)
        if (live) poll(ok ? POLL_MS : RETRY_MS)
      }, delay)
    }
    poll(POLL_MS)
    return () => { live = false; window.clearTimeout(timer) }
  }, [active])
}
