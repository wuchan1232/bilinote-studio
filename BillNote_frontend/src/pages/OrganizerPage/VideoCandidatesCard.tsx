import { useEffect, useId, useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { AlertTriangle, CheckCircle2, ChevronDown, ExternalLink, Film, Loader2, Play, Sparkles, X } from 'lucide-react'
import toast from 'react-hot-toast'
import PurposeModelPicker from '@/components/PurposeModelPicker'
import ChoiceSelect from '@/components/ChoiceSelect'
import { noteStyles } from '@/constant/note'
import { usePurposeModelStore, type PurposeModelSelection } from '@/store/purposeModelStore'
import { useInterfaceStore } from '@/store/interfaceStore'
import { useFolderStore } from '@/store/folderStore'
import { useDistillQueueStore } from '@/store/distillQueueStore'
import { useOrganizerStore } from '@/store/organizerStore'
import {
  enqueueOrganizerCandidates,
  type VideoCandidate,
  type VideoSearchMeta,
} from '@/services/organizer'
import { openNoteSource } from '@/utils/openNoteSource'
import { isJobActiveStatus, type DistillJobRecord } from '@/utils/distillNotifications'

interface VideoCandidatesCardProps {
  sessionId: string
  candidates: VideoCandidate[]
  meta?: VideoSearchMeta
  disabled?: boolean
}

function formatDuration(seconds: number | null): string {
  if (seconds == null || !Number.isFinite(seconds) || seconds < 0) return ''
  const total = Math.round(seconds)
  const h = Math.floor(total / 3600)
  const m = Math.floor((total % 3600) / 60)
  const s = total % 60
  if (h > 0) return `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
  return `${m}:${String(s).padStart(2, '0')}`
}

function safeVideoHref(raw: string): string | undefined {
  try {
    const parsed = new URL(raw)
    if (parsed.protocol === 'http:' || parsed.protocol === 'https:') return parsed.href
  } catch {
    return undefined
  }
  return undefined
}

// 默认只露出前几条，避免候选列表把回答挤出视野
const COLLAPSED_COUNT = 3

const JOB_STATUS_LABELS: Record<string, string> = {
  QUEUED: '排队中',
  PARSING: '解析链接',
  DOWNLOADING: '拉取媒体',
  TRANSCRIBING: '音频转写中',
  SUMMARIZING: '生成笔记中',
  FORMATTING: '整理排版中',
  SAVING: '保存笔记中',
  SUCCESS: '已生成笔记',
  FAILED: '生成失败',
  CANCELLED: '已取消',
}

export default function VideoCandidatesCard({
  sessionId,
  candidates,
  meta,
  disabled = false,
}: VideoCandidatesCardProps) {
  const navigate = useNavigate()
  const baseId = useId()
  // 2A 策略：仅使用 defaults.generation 作为默认笔记生成模型，严禁回退到知识助手模型
  const defaultGenerationModel = usePurposeModelStore(state => state.defaults.generation)
  const defaultOutputLanguage = useInterfaceStore(state => state.outputLanguage || 'zh-CN')
  const folders = useFolderStore(state => state.folders)
  const activeJobs = useDistillQueueStore(state => state.activeJobs)
  const recentJobs = useDistillQueueStore(state => state.recentJobs)
  const busyJobIds = useDistillQueueStore(state => state.busyJobIds)
  const cancelQueueJob = useDistillQueueStore(state => state.cancel)
  const refreshQueue = useDistillQueueStore(state => state.refresh)
  const setQueuePanelOpen = useDistillQueueStore(state => state.setPanelOpen)
  const markCandidatesEnqueued = useOrganizerStore(state => state.markCandidatesEnqueued)

  const [genModel, setGenModel] = useState<PurposeModelSelection | null>(defaultGenerationModel)
  const [modelTouched, setModelTouched] = useState(false)
  const [style, setStyle] = useState<string>('knowledge')
  const [outputLanguage, setOutputLanguage] = useState<string>(defaultOutputLanguage)
  const [targetFolderId, setTargetFolderId] = useState<string>('default')
  const [selectedIds, setSelectedIds] = useState<string[]>([])
  const [expanded, setExpanded] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [submitError, setSubmitError] = useState<string | null>(null)

  useEffect(() => {
    if (!modelTouched) {
      setGenModel(defaultGenerationModel)
    }
  }, [defaultGenerationModel, modelTouched])

  const jobsById = useMemo(() => {
    const byJob = new Map<string, DistillJobRecord>()
    const byTask = new Map<string, DistillJobRecord>()
    for (const job of [...activeJobs, ...recentJobs]) {
      byJob.set(job.job_id, job)
      if (job.task_id) byTask.set(job.task_id, job)
    }
    return { byJob, byTask }
  }, [activeJobs, recentJobs])

  const getCandidateJob = (cand: VideoCandidate): DistillJobRecord | undefined => {
    if (cand.enqueued_job_id) {
      const hit = jobsById.byJob.get(cand.enqueued_job_id)
      if (hit) return hit
    }
    if (cand.enqueued_task_id) {
      const hit = jobsById.byTask.get(cand.enqueued_task_id)
      if (hit) return hit
    }
    return undefined
  }

  const selectableIds = useMemo(
    () =>
      candidates
        .filter(cand => {
          if (cand.already_imported) return false
          const job = getCandidateJob(cand)
          if (job && (isJobActiveStatus(job.status) || job.status === 'SUCCESS')) return false
          if (cand.enqueued_task_id && !job) return false
          return true
        })
        .map(cand => cand.candidate_id),
    [candidates, jobsById],
  )

  const validSelectedIds = useMemo(
    () => selectedIds.filter(id => selectableIds.includes(id)),
    [selectedIds, selectableIds],
  )

  const allSelectableChecked = selectableIds.length > 0 && validSelectedIds.length === selectableIds.length

  const toggleCandidate = (candidateId: string) => {
    setSelectedIds(prev => (prev.includes(candidateId) ? prev.filter(id => id !== candidateId) : [...prev, candidateId]))
  }

  const toggleSelectAll = () => {
    if (allSelectableChecked) {
      setSelectedIds([])
    } else {
      setSelectedIds(selectableIds)
    }
  }

  const openNote = async (noteId: string) => {
    try {
      if (await openNoteSource({ note_id: noteId, source_type: 'note', text: '' })) navigate('/?view=read')
    } catch {
      toast.error('对应笔记暂不可用，请刷新笔记库后重试')
    }
  }

  const handleEnqueue = async () => {
    if (!validSelectedIds.length || submitting || disabled) return
    if (!genModel?.provider_id || !genModel?.model_name) {
      setSubmitError('请先选择笔记生成模型，或前往设置配置默认生成模型。')
      return
    }
    setSubmitting(true)
    setSubmitError(null)
    try {
      const result = await enqueueOrganizerCandidates(sessionId, {
        candidate_ids: validSelectedIds,
        provider_id: genModel.provider_id,
        model_name: genModel.model_name,
        style,
        output_language: outputLanguage,
        ...(targetFolderId && targetFolderId !== 'default' ? { folder_id: targetFolderId } : {}),
      })
      markCandidatesEnqueued(result.enqueued, result.batch_id)
      setSelectedIds(prev => prev.filter(id => !validSelectedIds.includes(id)))
      toast.success(`已将 ${result.enqueued.length} 条视频加入蒸馏队列`)
      void refreshQueue().catch(() => undefined)
    } catch (error) {
      const msg = (error as { msg?: string; message?: string })?.msg
        || (error as Error)?.message
        || '批量入队失败，请检查所选模型或网络状态。'
      setSubmitError(msg)
      toast.error(msg)
    } finally {
      setSubmitting(false)
    }
  }

  const warnings = meta?.warnings || []
  const bilibiliBlocked = meta?.platform_status?.bilibili?.code === 'cookie_required'
  const canSubmit = validSelectedIds.length > 0 && Boolean(genModel?.provider_id && genModel?.model_name) && !submitting && !disabled

  const visibleCandidates = expanded
    ? candidates
    : candidates.filter((cand, index) => index < COLLAPSED_COUNT || validSelectedIds.includes(cand.candidate_id))
  const hiddenCount = candidates.length - visibleCandidates.length

  if (!candidates.length && !warnings.length) return null

  return (
    <section className="video-candidates-panel" aria-label="候选视频列表与批量生成">
      <header className="video-candidates-header">
        <div className="video-candidates-title">
          <Film size={14} aria-hidden="true" />
          <span>发现候选视频 · {candidates.length} 条</span>
        </div>
        {(hiddenCount > 0 || expanded) && candidates.length > COLLAPSED_COUNT && (
          <button type="button" className="video-candidates-more" aria-expanded={expanded} onClick={() => setExpanded(open => !open)}>
            {expanded ? '收起' : `展开其余 ${hiddenCount} 条`}
            <ChevronDown size={13} aria-hidden="true" />
          </button>
        )}
        {selectableIds.length > 0 && (
          <button
            type="button"
            className="video-candidates-select-all"
            disabled={submitting || disabled}
            onClick={toggleSelectAll}
          >
            {allSelectableChecked ? '取消全选' : `全选未入库（${selectableIds.length}）`}
          </button>
        )}
      </header>

      {warnings.length > 0 && (
        <div className="video-candidates-warning" role="status">
          <AlertTriangle size={14} aria-hidden="true" />
          <div className="video-candidates-warning-text">
            {warnings.map((msg, idx) => <p key={idx}>{msg}</p>)}
            {bilibiliBlocked && (
              <Link className="video-candidates-config-link" to="/settings/download">
                前往「设置 · 视频下载」配置 B 站 Cookie →
              </Link>
            )}
          </div>
        </div>
      )}

      {candidates.length > 0 && (
        <div className="video-candidates-list" role="group" aria-label="勾选要蒸馏的视频">
          {visibleCandidates.map(cand => {
            const cbId = `${baseId}-${cand.candidate_id}`
            const job = getCandidateJob(cand)
            const jobActive = job ? isJobActiveStatus(job.status) : false
            const jobCompleted = job?.status === 'SUCCESS'
            const completedNoteId = (jobCompleted && job?.task_id) || (cand.already_imported ? cand.existing_task_id : null)
            const selectable = selectableIds.includes(cand.candidate_id)
            const checked = validSelectedIds.includes(cand.candidate_id)
            const href = safeVideoHref(cand.url)
            const duration = formatDuration(cand.duration_seconds)
            const hasStatus = cand.already_imported || Boolean(job) || Boolean(cand.enqueued_task_id)
            const platformLabel = cand.platform === 'bilibili' ? 'B 站' : cand.platform === 'youtube' ? 'YouTube' : cand.platform

            return (
              <article className={`video-cand-card${checked ? ' is-checked' : ''}`} key={cand.candidate_id} title={cand.summary || undefined}>
                <div className="video-cand-check">
                  {selectable ? (
                    <label className="video-cand-checkbox-label" htmlFor={cbId}>
                      <input
                        id={cbId}
                        type="checkbox"
                        className="video-cand-checkbox"
                        checked={checked}
                        disabled={submitting || disabled}
                        onChange={() => toggleCandidate(cand.candidate_id)}
                      />
                      <span className="sr-only">选择视频：{cand.title}</span>
                    </label>
                  ) : (
                    <span className="video-cand-check-placeholder" aria-hidden="true">
                      {completedNoteId ? <CheckCircle2 size={15} /> : jobActive ? <Loader2 size={15} className="organizer-spin" /> : null}
                    </span>
                  )}
                </div>

                {cand.thumbnail && (
                  <img
                    className="video-cand-thumb"
                    src={cand.thumbnail}
                    alt=""
                    loading="lazy"
                    referrerPolicy="no-referrer"
                  />
                )}

                <div className="video-cand-body">
                  <div className="video-cand-title-row">
                    <span className={`video-cand-platform is-${cand.platform}`}>{platformLabel}</span>
                    {href ? (
                      <a className="video-cand-title" href={href} title={cand.title} target="_blank" rel="noopener noreferrer">
                        <span>{cand.title}</span>
                        <ExternalLink size={11} aria-hidden="true" />
                      </a>
                    ) : (
                      <strong className="video-cand-title" title={cand.title}><span>{cand.title}</span></strong>
                    )}
                  </div>

                  <div className="video-cand-meta">
                    {cand.author && <span>{cand.author}</span>}
                    {duration && <span>{duration}</span>}
                    {cand.published_at && <span>{cand.published_at}</span>}
                  </div>

                  {hasStatus && <div className="video-cand-status-row">
                    {cand.already_imported && cand.existing_task_id && (
                      <>
                        <span className="video-cand-badge is-imported">已入库</span>
                        <button type="button" className="video-cand-inline-btn" onClick={() => void openNote(cand.existing_task_id!)}>
                          <Play size={11} aria-hidden="true" />打开笔记
                        </button>
                      </>
                    )}

                    {!cand.already_imported && job && (
                      <div className="video-cand-job-bar">
                        <span className={`video-cand-badge is-job-${job.status}`}>
                          {JOB_STATUS_LABELS[job.status] || job.status}
                          {job.stage_message ? ` · ${job.stage_message}` : ''}
                        </span>
                        {jobActive && (
                          <>
                            <progress
                              className="video-cand-progress"
                              max={100}
                              value={Math.max(5, Math.min(100, Number(job.progress || 0)))}
                              aria-label={`${cand.title} 生成进度`}
                            />
                            <button
                              type="button"
                              className="video-cand-inline-btn"
                              disabled={Boolean(busyJobIds[job.job_id])}
                              onClick={() => void cancelQueueJob(job.job_id)}
                            >
                              <X size={11} aria-hidden="true" />取消
                            </button>
                          </>
                        )}
                        {jobCompleted && job.task_id && (
                          <button type="button" className="video-cand-inline-btn is-accent" onClick={() => void openNote(job.task_id)}>
                            <Play size={11} aria-hidden="true" />打开笔记
                          </button>
                        )}
                        {job.status === 'FAILED' && (
                          <button type="button" className="video-cand-inline-btn" onClick={() => setQueuePanelOpen(true)}>
                            查看队列详情
                          </button>
                        )}
                      </div>
                    )}

                    {!cand.already_imported && !job && cand.enqueued_task_id && (
                      <div className="video-cand-job-bar">
                        <span className="video-cand-badge is-job-queued">已加入蒸馏队列</span>
                        <button type="button" className="video-cand-inline-btn" onClick={() => setQueuePanelOpen(true)}>
                          查看队列
                        </button>
                      </div>
                    )}
                  </div>}
                </div>
              </article>
            )
          })}
        </div>
      )}

      {validSelectedIds.length > 0 && (
        <footer className="video-candidates-footer">
          <div className="video-candidates-controls">
            <PurposeModelPicker
              inline
              label="笔记生成模型"
              value={genModel}
              onChange={next => {
                setModelTouched(true)
                setGenModel(next)
                setSubmitError(null)
              }}
              disabled={submitting || disabled}
            />
            <ChoiceSelect
              label="笔记风格"
              className="choice-compact"
              menuClassName="choice-menu-compact"
              value={style}
              disabled={submitting || disabled}
              onChange={setStyle}
              options={noteStyles.map(item => ({ value: item.value, label: item.label }))}
            />
            <ChoiceSelect
              label="输出语言"
              className="choice-compact"
              menuClassName="choice-menu-compact"
              value={outputLanguage}
              disabled={submitting || disabled}
              onChange={setOutputLanguage}
              options={[
                { value: 'zh-CN', label: '简体中文' },
                { value: 'source', label: '跟随原文' },
              ]}
            />
            <ChoiceSelect
              label="目标文件夹"
              className="choice-compact"
              menuClassName="choice-menu-compact"
              value={targetFolderId}
              disabled={submitting || disabled}
              onChange={setTargetFolderId}
              options={[
                { value: 'default', label: '默认文件夹' },
                ...folders
                  .filter(f => f.id !== 'default')
                  .map(f => ({ value: f.id, label: f.name })),
              ]}
            />
          </div>

          <div className="video-candidates-submit-row">
            {!genModel?.provider_id || !genModel?.model_name ? (
              <p className="video-candidates-cost-hint is-missing">
                未配置默认笔记生成模型（不会自动使用知识助手模型），请先选择模型或
                <Link to="/settings/model">前往设置配置</Link>。
              </p>
            ) : (
              <p className="video-candidates-cost-hint">
                将调用「{genModel.model_name}」依次蒸馏 {validSelectedIds.length} 条视频（按所选生成模型计费）
              </p>
            )}

            <button
              type="button"
              className="organizer-primary video-candidates-submit"
              disabled={!canSubmit}
              onClick={() => void handleEnqueue()}
            >
              {submitting ? <Loader2 size={13} className="organizer-spin" aria-hidden="true" /> : <Sparkles size={13} aria-hidden="true" />}
              生成笔记（{validSelectedIds.length}）
            </button>
          </div>

          {submitError && <p className="video-candidates-error" role="alert">{submitError}</p>}
        </footer>
      )}
    </section>
  )
}
