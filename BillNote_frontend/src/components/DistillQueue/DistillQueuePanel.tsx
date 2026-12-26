import { useCallback, useEffect, useLayoutEffect, useRef, useState, type MouseEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import toast from 'react-hot-toast'
import { HairlineCloseIcon } from '@/pages/HomePage/components/StructuredNoteReader/AnnotationIcons'
import { CancelGenerationDialog, RegenerateConfirmDialog } from '@/components/RegenerateConfirmDialog'
import { useDistillQueueStore } from '@/store/distillQueueStore'
import { openNoteSource } from '@/utils/openNoteSource'
import type { DistillJobRecord, DistillNotificationMode, JobKind } from '@/utils/distillNotifications'
import './distill-queue.css'

interface DistillQueuePanelProps {
  variant: 'popover' | 'inline'
  onClose?: () => void
  onPointerEnter?: () => void
  onPointerLeave?: () => void
  onDialogOpenChange?: (open: boolean) => void
}

const NOTIFY_OPTIONS: Array<{ value: DistillNotificationMode; label: string; title: string }> = [
  { value: 'all_done', label: '全完提醒', title: '蒸馏完队列中所有任务后合并提醒（默认）' },
  { value: 'each', label: '每篇', title: '每完成或失败一篇立即提醒' },
  { value: 'off', label: '关闭', title: '关闭蒸馏完成提醒' },
]

const KIND_LABELS: Record<JobKind, string> = {
  generate: '新建',
  regenerate: '重生成',
  upgrade_structured: '结构化升级',
  batch_item: '批量',
  collection_overview: '课程总览',
}

function formatElapsed(job: DistillJobRecord, nowMs: number): string {
  const startRaw = job.started_at || job.created_at
  const start = startRaw ? Date.parse(startRaw) : NaN
  if (!Number.isFinite(start)) return ''
  const end = job.finished_at ? Date.parse(job.finished_at) : nowMs
  const sec = Math.max(0, Math.floor((end - start) / 1000))
  if (sec < 60) return `${sec}s`
  const min = Math.floor(sec / 60)
  const rem = sec % 60
  return `${min}m${rem < 10 ? `0${rem}` : rem}s`
}

export default function DistillQueuePanel({
  variant,
  onClose,
  onPointerEnter,
  onPointerLeave,
  onDialogOpenChange,
}: DistillQueuePanelProps) {
  const navigate = useNavigate()
  const activeJobs = useDistillQueueStore(state => state.activeJobs)
  const recentJobs = useDistillQueueStore(state => state.recentJobs)
  const activeCount = useDistillQueueStore(state => state.activeCount)
  const notificationMode = useDistillQueueStore(state => state.notificationMode)
  const setNotificationMode = useDistillQueueStore(state => state.setNotificationMode)
  const busyJobIds = useDistillQueueStore(state => state.busyJobIds)
  const clearingFinished = useDistillQueueStore(state => state.clearingFinished)
  const cancel = useDistillQueueStore(state => state.cancel)
  const retry = useDistillQueueStore(state => state.retry)
  const dismiss = useDistillQueueStore(state => state.dismiss)
  const clearFinished = useDistillQueueStore(state => state.clearFinished)
  const resumeInterrupted = useDistillQueueStore(state => state.resumeInterrupted)
  const resumingInterrupted = useDistillQueueStore(state => state.resumingInterrupted)

  const [nowMs, setNowMs] = useState(() => Date.now())
  const [confirmRetryJobId, setConfirmRetryJobId] = useState<string | null>(null)
  const [confirmCancelJobId, setConfirmCancelJobId] = useState<string | null>(null)
  const [confirmResumeJobIds, setConfirmResumeJobIds] = useState<string[] | null>(null)
  const popoverRef = useRef<HTMLElement | null>(null)
  const lastDialogTriggerRef = useRef<HTMLButtonElement | null>(null)

  const hasOpenDialog = Boolean(
    confirmRetryJobId
    || confirmCancelJobId
    || (confirmResumeJobIds && confirmResumeJobIds.length > 0),
  )

  useLayoutEffect(() => {
    onDialogOpenChange?.(hasOpenDialog)
  }, [hasOpenDialog, onDialogOpenChange])

  useEffect(() => () => {
    onDialogOpenChange?.(false)
  }, [onDialogOpenChange])

  const openCancelDialog = (event: MouseEvent<HTMLButtonElement>, jobId: string) => {
    lastDialogTriggerRef.current = event.currentTarget
    onDialogOpenChange?.(true)
    setConfirmCancelJobId(jobId)
  }

  const openResumeDialog = (event: MouseEvent<HTMLButtonElement>, jobIds: string[]) => {
    lastDialogTriggerRef.current = event.currentTarget
    onDialogOpenChange?.(true)
    setConfirmResumeJobIds(jobIds)
  }

  const openRetryDialog = (event: MouseEvent<HTMLButtonElement>, jobId: string) => {
    lastDialogTriggerRef.current = event.currentTarget
    onDialogOpenChange?.(true)
    setConfirmRetryJobId(jobId)
  }

  const handleDialogCloseAutoFocus = useCallback((event: Event) => {
    event.preventDefault()
    const trigger = lastDialogTriggerRef.current
    if (trigger && trigger.isConnected && !trigger.disabled) {
      trigger.focus()
      return
    }
    const closeBtn = popoverRef.current?.querySelector<HTMLButtonElement>('.distill-queue-close')
    if (closeBtn && closeBtn.isConnected && !closeBtn.disabled) {
      closeBtn.focus()
      return
    }
    popoverRef.current?.focus()
  }, [])

  useEffect(() => {
    if (activeJobs.length === 0) return
    const timer = window.setInterval(() => setNowMs(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [activeJobs.length])

  // inline 模式在完全无任务时隐藏，保持新建页简洁
  if (variant === 'inline' && activeJobs.length === 0 && recentJobs.length === 0) {
    return null
  }

  const openNote = async (taskId: string) => {
    try {
      if (!await openNoteSource({ source_type: 'note', note_id: taskId, metadata_only: true })) return
      navigate('/?view=read')
      onClose?.()
    } catch (error) {
      const failure = error as { msg?: string; message?: string }
      toast.error(failure?.msg || failure?.message || '无法打开这篇笔记')
    }
  }

  const resumableInterruptedJobs = recentJobs.filter(job => job.interrupted && job.retryable && !job.note_archived)
  const interruptedCount = resumableInterruptedJobs.length
  const completedCount = recentJobs.filter(job => job.status === 'SUCCESS').length
  const recentLimit = variant === 'inline' ? 6 : 20
  const displayRecent = recentJobs.slice(0, Math.max(recentLimit, interruptedCount))
  const confirmRetryJob = recentJobs.find(job => job.job_id === confirmRetryJobId)
  const confirmSaveOnlyCount = (confirmResumeJobIds ?? []).filter(id =>
    resumableInterruptedJobs.some(job => job.job_id === id && job.save_recovery_available),
  ).length
  const confirmResumeAllSaveOnly = confirmSaveOnlyCount > 0
    && confirmSaveOnlyCount === confirmResumeJobIds?.length

  return (
    <section
      id={variant === 'popover' ? 'distill-queue-popover' : undefined}
      ref={popoverRef}
      tabIndex={variant === 'popover' ? -1 : undefined}
      role="region"
      aria-label="蒸馏队列"
      className={variant === 'popover' ? 'distill-queue-surface distill-queue-popover' : 'distill-queue-inline'}
      onPointerEnter={onPointerEnter}
      onPointerLeave={onPointerLeave}
    >
      <header className="distill-queue-header">
        <div className="distill-queue-title-group">
          <span className="distill-queue-title">蒸馏队列</span>
          {activeCount > 0 && (
            <span className="distill-queue-count-pill" aria-label={`进行中 ${activeCount} 项`}>
              {activeCount > 99 ? '99+' : activeCount}
            </span>
          )}
        </div>

        <div className="distill-queue-header-actions">
          <div className="distill-notify-switch" role="radiogroup" aria-label="完成提醒方式">
            {NOTIFY_OPTIONS.map(option => (
              <button
                key={option.value}
                type="button"
                role="radio"
                aria-checked={notificationMode === option.value}
                title={option.title}
                className="distill-notify-option"
                onClick={() => setNotificationMode(option.value)}
              >
                {option.label}
              </button>
            ))}
          </div>

          {variant === 'popover' && onClose && (
            <button
              type="button"
              className="distill-queue-close"
              aria-label="收起蒸馏队列"
              title="收起"
              onClick={onClose}
            >
              <HairlineCloseIcon size={14} />
            </button>
          )}
        </div>
      </header>

      <div className="distill-queue-body">
        {activeJobs.length === 0 && displayRecent.length === 0 ? (
          <div className="distill-queue-empty">当前没有正在蒸馏的任务</div>
        ) : (
          <>
            {activeJobs.length > 0 && (
              <>
                <div className="distill-queue-section-head">
                  <span>进行中（{activeJobs.length}）</span>
                </div>
                <div className="distill-queue-list">
                  {activeJobs.map(job => {
                    const busy = Boolean(busyJobIds[job.job_id])
                    const elapsed = formatElapsed(job, nowMs)
                    return (
                      <div key={job.job_id} className="distill-job-card">
                        <div className="distill-job-top">
                          <div className="distill-job-meta-main">
                            <span className="distill-job-title" title={job.title || job.task_id}>
                              {job.title || '视频标题待解析'}
                            </span>
                            <div className="distill-job-sub">
                              <span className="distill-job-status-dot distill-job-status-dot--active" aria-hidden="true" />
                              <span>{job.stage_message || '处理中'}</span>
                              {job.kind !== 'generate' && <span>· {KIND_LABELS[job.kind] || job.kind}</span>}
                              {job.model_name && <span>· {job.model_name}</span>}
                              {elapsed && <span>· {elapsed}</span>}
                            </div>
                          </div>
                          <div className="distill-job-actions">
                            <button
                              type="button"
                              className="distill-job-action-btn"
                              disabled={busy}
                              onClick={event => openCancelDialog(event, job.job_id)}
                            >
                              {busy ? '取消中…' : '取消'}
                            </button>
                          </div>
                        </div>
                        <div
                          className="distill-job-progress-track"
                          role="progressbar"
                          aria-valuenow={job.progress}
                          aria-valuemin={0}
                          aria-valuemax={100}
                          aria-label={`${job.title || '任务'}进度`}
                        >
                          <div
                            className="distill-job-progress-fill"
                            style={{ width: `${Math.max(4, Math.min(100, job.progress))}%` }}
                          />
                        </div>
                      </div>
                    )
                  })}
                </div>
              </>
            )}

            {displayRecent.length > 0 && (
              <>
                <div className="distill-queue-section-head">
                  <span>近期记录（{recentJobs.length}）</span>
                  <span className="distill-queue-section-actions">
                    {interruptedCount > 0 && (
                      <button
                        type="button"
                        className="distill-queue-link-btn"
                        disabled={resumingInterrupted}
                        onClick={event => openResumeDialog(event, resumableInterruptedJobs.map(job => job.job_id))}
                      >
                        {resumingInterrupted ? '继续中…' : `全部继续（${interruptedCount}）`}
                      </button>
                    )}
                    {completedCount > 0 && (
                      <button
                        type="button"
                        className="distill-queue-link-btn"
                        disabled={clearingFinished}
                        onClick={() => void clearFinished()}
                      >
                        {clearingFinished ? '清空中…' : '清空已完成'}
                      </button>
                    )}
                  </span>
                </div>
                <div className="distill-queue-list">
                  {displayRecent.map(job => {
                    const busy = Boolean(busyJobIds[job.job_id])
                    const dotClass = job.status === 'SUCCESS'
                      ? 'distill-job-status-dot--success'
                      : job.status === 'FAILED' && !job.interrupted
                        ? 'distill-job-status-dot--failed'
                        : 'distill-job-status-dot--cancelled'
                    const statusLabel = job.status === 'SUCCESS'
                      ? '已完成'
                      : job.interrupted
                        ? '已中断'
                        : job.status === 'FAILED'
                          ? '失败'
                          : '已取消'

                    return (
                      <div key={job.job_id} className="distill-job-card">
                        <div className="distill-job-top">
                          <div className="distill-job-meta-main">
                            <span className="distill-job-title" title={job.title || job.task_id}>
                              {job.title || '未命名笔记'}
                            </span>
                            <div className="distill-job-sub">
                              <span className={`distill-job-status-dot ${dotClass}`} aria-hidden="true" />
                              <span>{statusLabel}</span>
                              {job.note_archived && <span>· 已归档</span>}
                              {job.model_name && <span>· {job.model_name}</span>}
                            </div>
                          </div>
                          <div className="distill-job-actions">
                            {job.status === 'SUCCESS' ? (
                              <button
                                type="button"
                                className="distill-job-action-btn distill-job-action-btn--accent"
                                onClick={() => openNote(job.task_id)}
                              >
                                打开阅读
                              </button>
                            ) : (
                              <>
                                {job.retryable && !job.note_archived && (
                                  <button
                                    type="button"
                                    className="distill-job-action-btn"
                                    disabled={busy}
                                    onClick={event => openRetryDialog(event, job.job_id)}
                                  >
                                    {job.save_recovery_available
                                      ? (busy ? '恢复中…' : '恢复保存')
                                      : busy
                                        ? (job.interrupted ? '继续中…' : '重试中…')
                                        : (job.interrupted ? '继续' : '重试')}
                                  </button>
                                )}
                                {job.interrupted ? (
                                  <button
                                    type="button"
                                    className="distill-job-action-btn distill-job-action-btn--subtle"
                                    disabled={busy}
                                    title="放弃继续并从队列移除"
                                    onClick={() => void dismiss(job.job_id)}
                                  >
                                    放弃
                                  </button>
                                ) : (
                                  <button
                                    type="button"
                                    className="distill-job-dismiss-btn"
                                    disabled={busy}
                                    aria-label="移除这条记录"
                                    title="从队列移除"
                                    onClick={() => void dismiss(job.job_id)}
                                  >
                                    <HairlineCloseIcon size={12} />
                                  </button>
                                )}
                                <button
                                  type="button"
                                  className="distill-job-action-btn"
                                  onClick={() => openNote(job.task_id)}
                                >
                                  详情
                                </button>
                              </>
                            )}
                          </div>
                        </div>
                        {job.status === 'FAILED' && (!job.interrupted || !job.retryable) && job.error_summary && (
                          <p className="distill-job-error" title={job.error_summary}>
                            {job.error_summary}
                            {job.interrupted && !job.retryable && '。可在详情页确认。'}
                          </p>
                        )}
                      </div>
                    )
                  })}
                </div>
              </>
            )}
          </>
        )}
      </div>
      <RegenerateConfirmDialog
        open={Boolean(confirmRetryJobId)}
        onOpenChange={open => { if (!open) setConfirmRetryJobId(null) }}
        onCloseAutoFocus={handleDialogCloseAutoFocus}
        disabled={Boolean(confirmRetryJobId && busyJobIds[confirmRetryJobId])}
        {...(confirmRetryJob?.save_recovery_available
          ? {
              title: '恢复保存已有正文？',
              description: '只完成已有正文的保存，不会重复调用模型。',
              confirmLabel: '恢复保存',
            }
          : confirmRetryJob?.interrupted
            ? {
                title: '继续这个任务？',
                description: '按原设置从中断处继续，已完成的转写会复用；可能产生模型调用费用。',
                confirmLabel: '继续',
              }
            : {})}
        onConfirm={async () => {
          if (!confirmRetryJobId) return
          await retry(confirmRetryJobId)
        }}
      />
      <RegenerateConfirmDialog
        open={Boolean(confirmResumeJobIds && confirmResumeJobIds.length > 0)}
        onOpenChange={open => { if (!open) setConfirmResumeJobIds(null) }}
        onCloseAutoFocus={handleDialogCloseAutoFocus}
        disabled={resumingInterrupted}
        title={confirmResumeAllSaveOnly
          ? `恢复保存 ${confirmSaveOnlyCount} 个任务？`
          : `继续 ${confirmResumeJobIds?.length ?? 0} 个中断的任务？`}
        description={confirmResumeAllSaveOnly
          ? '只完成已有正文的保存，不会重复调用模型。'
          : confirmSaveOnlyCount
            ? '已有完整正文的任务仅恢复保存；其余任务按原设置继续，可能产生模型调用费用。'
            : '按原设置重新排队，已完成的转写会复用；可能产生模型调用费用。'}
        confirmLabel={confirmResumeAllSaveOnly ? '全部恢复保存' : '全部继续'}
        onConfirm={async () => {
          if (!confirmResumeJobIds?.length) return
          await resumeInterrupted(confirmResumeJobIds)
        }}
      />
      <CancelGenerationDialog
        open={Boolean(confirmCancelJobId)}
        onOpenChange={open => { if (!open) setConfirmCancelJobId(null) }}
        onCloseAutoFocus={handleDialogCloseAutoFocus}
        disabled={Boolean(confirmCancelJobId && busyJobIds[confirmCancelJobId])}
        onConfirm={async () => {
          if (!confirmCancelJobId) return
          await cancel(confirmCancelJobId)
        }}
      />
    </section>
  )
}
