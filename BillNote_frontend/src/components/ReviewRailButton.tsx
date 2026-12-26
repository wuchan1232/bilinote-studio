import { lazy, Suspense, useCallback, useEffect, useState } from 'react'
import { GraduationCap } from 'lucide-react'
import { toast } from 'react-hot-toast'
import { fetchDueReviewCount, useReviewDue } from '@/hooks/useReviewDue'
import { useTaskStore } from '@/store/taskStore'
import { buildReminderMessage, formatDueBadge, startReviewReminder } from '@/utils/reviewReminder'

const ReviewBankDialog = lazy(() => import('@/components/ReviewBankDialog'))

function sendSystemReminder(count: number, onOpen: () => void): boolean {
  if (typeof document === 'undefined' || !document.hidden) return false
  if (typeof Notification === 'undefined' || Notification.permission !== 'granted') return false
  try {
    const { title, body } = buildReminderMessage(count)
    const notice = new Notification(`BiliNote Studio · ${title}`, { body, tag: 'bilinote-review-reminder' })
    notice.onclick = () => {
      try {
        window.focus()
      } catch {
        // 忽略聚焦失败
      }
      notice.close()
      onOpen()
    }
    return true
  } catch {
    return false
  }
}

/** 左侧栏的今日复习入口：显示到期数量，点开复习本，并负责每日提醒。 */
export default function ReviewRailButton() {
  const currentTaskId = useTaskStore(state => state.currentTaskId)
  const { dueCount } = useReviewDue({ watchFocus: true, refreshKey: currentTaskId })
  const [mounted, setMounted] = useState(false)
  const [open, setOpen] = useState(false)

  const openReview = useCallback(() => {
    setMounted(true)
    setOpen(true)
  }, [])

  useEffect(() => {
    window.addEventListener('bilinote-open-review-bank', openReview)
    return () => window.removeEventListener('bilinote-open-review-bank', openReview)
  }, [openReview])

  useEffect(() => {
    const notify = (count: number) => {
      if (sendSystemReminder(count, openReview)) return
      const { title } = buildReminderMessage(count)
      toast(t => (
        <span className="flex items-center gap-3 text-sm">
          <span>{title}</span>
          <button
            type="button"
            className="rounded-full bg-[var(--action-primary-bg)] px-2.5 py-1 text-xs font-medium text-[var(--action-primary-fg)]"
            onClick={() => {
              toast.dismiss(t.id)
              openReview()
            }}
          >
            去复习
          </button>
        </span>
      ), { id: 'bilinote-review-reminder', duration: 15_000 })
    }
    return startReviewReminder({
      now: () => new Date(),
      fetchDueCount: fetchDueReviewCount,
      notify,
    })
  }, [openReview])

  const label = dueCount > 0 ? `今日复习，${dueCount} 项到期` : '今日复习'

  return (
    <div className="workspace-rail-create-wrap">
      <button
        type="button"
        className={`workspace-icon ${open ? 'workspace-icon--active' : ''}`}
        title={dueCount > 0 ? `今日复习（${dueCount} 项到期）` : '今日复习'}
        aria-label={label}
        aria-haspopup="dialog"
        onClick={openReview}
      >
        <GraduationCap size={17} strokeWidth={1.6} />
      </button>
      <span
        className="workspace-rail-badge"
        data-visible={dueCount > 0 ? 'true' : 'false'}
        data-wide={dueCount >= 10 ? 'true' : 'false'}
        aria-hidden="true"
        style={{ pointerEvents: 'none' }}
      >
        {dueCount > 0 ? formatDueBadge(dueCount) : ''}
      </span>
      {mounted && (
        <Suspense fallback={null}>
          <ReviewBankDialog open={open} onOpenChange={setOpen} />
        </Suspense>
      )}
    </div>
  )
}
