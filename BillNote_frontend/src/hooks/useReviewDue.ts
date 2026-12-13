import { useCallback, useEffect, useRef, useState } from 'react'
import { fetchReviewBank } from '@/services/note'
import { REVIEW_CHANGED_EVENT } from '@/utils/reviewReminder'

const PERIODIC_REFRESH_MS = 30 * 60 * 1000
const FOCUS_REFRESH_MIN_GAP_MS = 60 * 1000

export async function fetchDueReviewCount(): Promise<number> {
  const res = await fetchReviewBank({ kind: 'all', status: 'due', limit: 1 })
  return res.due_total ?? res.total ?? 0
}

interface UseReviewDueOptions {
  /** 变化时重新查询，例如当前笔记 id */
  refreshKey?: unknown
  /** 窗口重新获得焦点和每 30 分钟时也刷新（全局入口用） */
  watchFocus?: boolean
}

/** 今日到期复习数量。复习状态变化时由 notifyReviewChanged() 触发所有调用方刷新。 */
export function useReviewDue({ refreshKey, watchFocus = false }: UseReviewDueOptions = {}) {
  const [dueCount, setDueCount] = useState(0)
  const requestSeqRef = useRef(0)
  const mountedRef = useRef(true)

  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
      requestSeqRef.current += 1
    }
  }, [])

  const refresh = useCallback(() => {
    const seq = ++requestSeqRef.current
    void fetchDueReviewCount()
      .then(count => {
        if (mountedRef.current && seq === requestSeqRef.current) {
          setDueCount(count)
        }
      })
      .catch(() => undefined)
  }, [])

  useEffect(() => {
    refresh()
  }, [refresh, refreshKey])

  useEffect(() => {
    window.addEventListener(REVIEW_CHANGED_EVENT, refresh)
    return () => window.removeEventListener(REVIEW_CHANGED_EVENT, refresh)
  }, [refresh])

  useEffect(() => {
    if (!watchFocus) return
    let lastFocusRefresh = Date.now()
    const onFocus = () => {
      const now = Date.now()
      if (now - lastFocusRefresh < FOCUS_REFRESH_MIN_GAP_MS) return
      lastFocusRefresh = now
      refresh()
    }
    window.addEventListener('focus', onFocus)
    const timer = window.setInterval(refresh, PERIODIC_REFRESH_MS)
    return () => {
      window.removeEventListener('focus', onFocus)
      window.clearInterval(timer)
    }
  }, [refresh, watchFocus])

  return { dueCount, refresh }
}
