import { useCallback, useEffect, useRef, useState } from 'react'
import { ArchiveRestore, Download, Loader2, RefreshCw, ShieldAlert, Trash2 } from 'lucide-react'
import { toast } from 'react-hot-toast'
import ChoiceSelect from '@/components/ChoiceSelect'
import { Switch } from '@/components/ui/switch'
import { SettingsRowsSkeleton } from '@/components/skeletons'
import { Skeleton, SkeletonArea, SkeletonText } from '@/components/ui/skeleton'
import {
  clearTempMediaCache,
  downloadLibraryBackup,
  getPlaybackCachePolicy,
  getSystemStorage,
  restoreLibraryBackup,
  updatePlaybackCachePolicy,
  type PlaybackCachePolicy,
  type StorageSummary,
} from '@/services/system'

function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB']
  let val = bytes
  let idx = 0
  while (val >= 1024 && idx < units.length - 1) {
    val /= 1024
    idx++
  }
  return `${val >= 100 || idx === 0 ? Math.round(val) : val.toFixed(1)} ${units[idx]}`
}

function formatShare(bytes: number, total: number): string {
  if (!total || bytes <= 0) return '0%'
  const pct = (bytes / total) * 100
  if (pct < 0.1) return '<0.1%'
  return `${pct >= 10 ? Math.round(pct) : pct.toFixed(1)}%`
}

const CATEGORY_COLORS: Record<string, string> = {
  temp_media: 'var(--storage-cat-media)',
  note_results: 'var(--storage-cat-notes)',
  screenshots: 'var(--storage-cat-shots)',
  uploads: 'var(--storage-cat-uploads)',
  vector_db: 'var(--storage-cat-vector)',
  database: 'var(--storage-cat-db)',
}

function colorForCategory(id: string): string {
  return CATEGORY_COLORS[id] || 'var(--reading-accent, var(--primary))'
}

export default function StoragePage() {
  const [summary, setSummary] = useState<StorageSummary | null>(null)
  const [loading, setLoading] = useState(true)
  const [clearing, setClearing] = useState(false)
  const [confirmClear, setConfirmClear] = useState(false)
  const [includeSecrets, setIncludeSecrets] = useState(false)
  const [includeUploads, setIncludeUploads] = useState(true)
  const [exporting, setExporting] = useState(false)
  const [restoring, setRestoring] = useState(false)
  const [pendingRestoreFile, setPendingRestoreFile] = useState<File | null>(null)
  const [lastPreBackup, setLastPreBackup] = useState('')
  const [hoveredCatId, setHoveredCatId] = useState<string | null>(null)
  const [playbackPolicy, setPlaybackPolicy] = useState<PlaybackCachePolicy | null>(null)
  const [playbackError, setPlaybackError] = useState(false)
  const [playbackBusy, setPlaybackBusy] = useState(false)
  const playbackSeqRef = useRef(0)
  const fileInputRef = useRef<HTMLInputElement>(null)

  const refresh = useCallback(async () => {
    setLoading(true)
    try {
      const data = await getSystemStorage()
      setSummary(data)
    } catch {
      toast.error('读取存储空间信息失败')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void refresh()
  }, [refresh])

  const loadPlaybackPolicy = useCallback(async () => {
    const seq = ++playbackSeqRef.current
    setPlaybackError(false)
    try {
      const data = await getPlaybackCachePolicy()
      if (seq === playbackSeqRef.current) setPlaybackPolicy(data)
    } catch {
      if (seq === playbackSeqRef.current) setPlaybackError(true)
    }
  }, [])

  useEffect(() => {
    void loadPlaybackPolicy()
    return () => { playbackSeqRef.current += 1 }
  }, [loadPlaybackPolicy])

  const savePlaybackPolicy = async (patch: Partial<PlaybackCachePolicy>) => {
    const seq = ++playbackSeqRef.current
    setPlaybackBusy(true)
    try {
      const updated = await updatePlaybackCachePolicy(patch)
      if (seq === playbackSeqRef.current) {
        setPlaybackPolicy(updated)
        setPlaybackError(false)
        toast.success('回看缓存策略已保存')
      }
    } catch {
      if (seq === playbackSeqRef.current) toast.error('保存回看缓存策略失败')
    } finally {
      if (seq === playbackSeqRef.current) setPlaybackBusy(false)
    }
  }

  const handleClearCache = async () => {
    setClearing(true)
    try {
      const res = await clearTempMediaCache()
      setSummary(res.storage)
      setConfirmClear(false)
      toast.success(
        res.deleted_files > 0
          ? `已清理 ${res.deleted_files} 个临时缓存文件，释放 ${formatBytes(res.freed_bytes)}`
          : '当前没有可清理的临时音视频缓存',
      )
    } catch {
      toast.error('清理临时缓存失败，请重试')
    } finally {
      setClearing(false)
    }
  }

  const handleExportBackup = async () => {
    if (exporting) return
    setExporting(true)
    try {
      const { blob, filename } = await downloadLibraryBackup(includeSecrets, includeUploads)
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = filename
      document.body.appendChild(link)
      link.click()
      link.remove()
      window.setTimeout(() => URL.revokeObjectURL(url), 1000)
    } catch (err) {
      const msg = (err as { msg?: string; message?: string })?.msg || (err as Error)?.message || '导出备份失败，请重试'
      toast.error(msg)
    } finally {
      setExporting(false)
    }
  }

  const handleRestoreConfirm = async () => {
    if (!pendingRestoreFile || restoring) return
    setRestoring(true)
    try {
      const res = await restoreLibraryBackup(pendingRestoreFile)
      setLastPreBackup(res.pre_backup_path)
      setPendingRestoreFile(null)
      toast.success(`已恢复 ${res.restored_files} 个文件，建议刷新页面以加载最新笔记库`)
      await refresh()
    } catch (err) {
      const msg = (err as { msg?: string; message?: string })?.msg || (err as Error)?.message || '恢复备份失败'
      toast.error(msg)
    } finally {
      setRestoring(false)
    }
  }

  const tempCat = summary?.categories.find(c => c.id === 'temp_media')
  const uploadBytes = summary?.categories.find(c => c.id === 'uploads')?.bytes || 0
  const totalBytes = summary?.total_bytes || 0
  const nonZeroCategories = (summary?.categories || []).filter(c => c.bytes > 0)
  const hoveredCat = hoveredCatId ? summary?.categories.find(c => c.id === hoveredCatId) || null : null

  return (
    <article className="settings-page">
      <header className="settings-page-header">
        <div className="flex items-center justify-between gap-2">
          <div>
            <h1>存储与维护</h1>
            <p>空间占比、临时缓存清理与整库备份</p>
          </div>
          <button
            type="button"
            className="inline-flex h-8 items-center gap-1.5 rounded-full border border-[var(--surface-hairline)] px-3 text-xs hover:bg-[var(--surface-hover)]"
            disabled={loading}
            onClick={() => void refresh()}
          >
            <RefreshCw size={13} className={loading ? 'animate-spin' : ''} />
            <span>刷新统计</span>
          </button>
        </div>
      </header>

      <h2 className="settings-section-title">本地空间占用</h2>
      <section className="settings-card" data-setting-target="storage-usage">
        {loading && !summary ? (
          <>
            <SkeletonArea label="正在统计本地空间" className="flex flex-col gap-3 border-b border-[var(--surface-hairline)] py-4">
              <div>
                <h2 className="text-[length:var(--ui-font-size)] font-medium"><SkeletonText width={64} /></h2>
                <p className="mt-0.5 text-[12px]"><SkeletonText width="46%" /></p>
              </div>
              <Skeleton className="h-3 w-full rounded-full" />
              <div className="text-[11px]"><SkeletonText width="72%" /></div>
            </SkeletonArea>
            <SettingsRowsSkeleton rows={7} label="正在读取各类占用" />
          </>
        ) : summary ? (
          <>
            <div className="flex flex-col gap-3 border-b border-[var(--surface-hairline)] py-4">
              <div className="flex items-baseline justify-between gap-2">
                <div>
                  <h2 className="text-[length:var(--ui-font-size)] font-medium text-foreground">合计占用</h2>
                  <p className="mt-0.5 text-[12px] text-[var(--settings-copy-muted)]">
                    {hoveredCat
                      ? `${hoveredCat.label} · ${formatBytes(hoveredCat.bytes)}（${formatShare(hoveredCat.bytes, totalBytes)}）`
                      : '不含已下载的本地 Whisper 语音模型体积'}
                  </p>
                </div>
                <span className="text-sm font-semibold tabular-nums">{formatBytes(totalBytes)}</span>
              </div>

              {/* macOS 风格分类存储占比分布条（Flexbox 归一化占比 + 最小 5px 可见宽，绝不溢出裁切尾圆角） */}
              <div
                className="flex h-3 w-full gap-[1.5px] overflow-hidden rounded-full bg-[color-mix(in_srgb,var(--surface-text)_10%,transparent)] shadow-[inset_0_1px_2px_rgba(0,0,0,0.18)]"
                role="img"
                aria-label={
                  totalBytes > 0
                    ? `存储占比分布：${nonZeroCategories.map(c => `${c.label} ${formatShare(c.bytes, totalBytes)}`).join('，')}`
                    : '暂无本地存储占用'
                }
                onMouseLeave={() => setHoveredCatId(null)}
              >
                {totalBytes > 0 && nonZeroCategories.map(cat => {
                  const dimmed = Boolean(hoveredCatId && hoveredCatId !== cat.id)
                  return (
                    <div
                      key={cat.id}
                      data-storage-bar-segment={cat.id}
                      title={`${cat.label}：${formatBytes(cat.bytes)}（${formatShare(cat.bytes, totalBytes)}）`}
                      onMouseEnter={() => setHoveredCatId(cat.id)}
                      style={{
                        flexGrow: cat.bytes,
                        flexShrink: 1,
                        flexBasis: 0,
                        minWidth: '5px',
                        backgroundColor: colorForCategory(cat.id),
                        opacity: dimmed ? 0.36 : 1,
                        transition: 'flex-grow 360ms var(--ease-spring), opacity 160ms var(--ease-apple)',
                      }}
                      className="h-full cursor-pointer first:rounded-l-full last:rounded-r-full"
                    />
                  )
                })}
              </div>

              {/* 紧凑色点图例 */}
              <div className="flex flex-wrap items-center gap-x-3.5 gap-y-1">
                {summary.categories.map(cat => {
                  const dimmed = Boolean(hoveredCatId && hoveredCatId !== cat.id)
                  return (
                    <button
                      key={cat.id}
                      type="button"
                      className="inline-flex items-center gap-1.5 text-[11px] text-muted-foreground transition-opacity hover:text-foreground"
                      style={{ opacity: dimmed ? 0.45 : 1 }}
                      onMouseEnter={() => setHoveredCatId(cat.id)}
                      onMouseLeave={() => setHoveredCatId(null)}
                    >
                      <span
                        className="h-2 w-2 shrink-0 rounded-full"
                        style={{ backgroundColor: colorForCategory(cat.id) }}
                        aria-hidden="true"
                      />
                      <span>{cat.label}</span>
                      <span className="tabular-nums opacity-75">{formatShare(cat.bytes, totalBytes)}</span>
                    </button>
                  )
                })}
              </div>
            </div>

            {summary.categories.map(cat => {
              const active = hoveredCatId === cat.id
              return (
                <div
                  key={cat.id}
                  className={`settings-row settings-storage-row${active ? ' is-active' : ''}`}
                  onMouseEnter={() => setHoveredCatId(cat.id)}
                  onMouseLeave={() => setHoveredCatId(null)}
                >
                  <div className="flex items-center gap-2.5">
                    <span
                      className="h-2.5 w-2.5 shrink-0 rounded-full"
                      style={{ backgroundColor: colorForCategory(cat.id) }}
                      aria-hidden="true"
                    />
                    <div>
                      <h2>{cat.label}</h2>
                      <p>{cat.files} 个文件</p>
                    </div>
                  </div>
                  <span className="text-xs font-medium tabular-nums text-muted-foreground">
                    {formatBytes(cat.bytes)}
                    <span className="ml-1.5 opacity-70">{formatShare(cat.bytes, totalBytes)}</span>
                  </span>
                </div>
              )
            })}
            <div className="settings-row">
              <div>
                <h2>清理临时音视频缓存</h2>
                <p>仅删临时音视频缓存，保留笔记、截图与数据库</p>
              </div>
              {confirmClear ? (
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    disabled={clearing}
                    className="rounded-full border border-[var(--surface-hairline)] px-3 py-1 text-xs"
                    onClick={() => setConfirmClear(false)}
                  >
                    取消
                  </button>
                  <button
                    type="button"
                    disabled={clearing}
                    className="inline-flex items-center gap-1 rounded-full bg-destructive px-3 py-1 text-xs font-medium text-white disabled:opacity-50"
                    onClick={() => void handleClearCache()}
                  >
                    {clearing ? <Loader2 size={12} className="animate-spin" /> : <Trash2 size={12} />}
                    <span>确认清理</span>
                  </button>
                </div>
              ) : (
                <button
                  type="button"
                  disabled={!tempCat || tempCat.bytes === 0}
                  className="inline-flex items-center gap-1.5 rounded-full border border-[var(--surface-border)] px-3 py-1.5 text-xs font-medium hover:bg-[var(--surface-hover)] disabled:opacity-45"
                  onClick={() => setConfirmClear(true)}
                >
                  <Trash2 size={13} />
                  <span>一键清理</span>
                </button>
              )}
            </div>
          </>
        ) : <div className="settings-row"><p>未能读取占用，请点“刷新统计”重试。</p></div>}
      </section>

      <h2 className="settings-section-title">回看缓存策略</h2>
      <section className="settings-card" data-setting-target="storage-playback">
        <div className="settings-row">
          <div>
            <h2>低码率本地视频回看缓存</h2>
            <p>{playbackError ? '读取回看缓存策略失败，请重试' : '为在线视频缓存回看副本，支持悬浮播放与字幕同步'}</p>
          </div>
          {playbackError ? (
            <button type="button" className="settings-button" onClick={() => void loadPlaybackPolicy()}>重新读取</button>
          ) : (
            <Switch aria-label="低码率回看缓存" disabled={playbackBusy || !playbackPolicy} checked={Boolean(playbackPolicy?.enabled)} onCheckedChange={value => void savePlaybackPolicy({ enabled: value })} />
          )}
        </div>
        {playbackPolicy?.enabled && (
          <div className="settings-row">
            <div>
              <h2>自动清理规则</h2>
              <p>超期或超容量时按最旧文件自动清理，不影响笔记正文</p>
            </div>
            <div className="settings-row-group">
              <ChoiceSelect
                label="保留时长"
                disabled={playbackBusy}
                value={String(playbackPolicy.retention_days)}
                onChange={value => void savePlaybackPolicy({ retention_days: Number(value) as PlaybackCachePolicy['retention_days'] })}
                options={[{ value: '7', label: '7 天' }, { value: '30', label: '30 天' }, { value: '0', label: '不限时长' }]}
              />
              <ChoiceSelect
                label="容量上限"
                disabled={playbackBusy}
                value={String(playbackPolicy.max_size_mb)}
                onChange={value => void savePlaybackPolicy({ max_size_mb: Number(value) })}
                options={[{ value: '512', label: '512 MB' }, { value: '1024', label: '1 GB' }, { value: '2048', label: '2 GB' }, { value: '5120', label: '5 GB' }]}
              />
            </div>
          </div>
        )}
      </section>

      <h2 className="settings-section-title">整库备份与恢复</h2>
      <section className="settings-card" data-setting-target="storage-backup">
        <div className="settings-row">
          <div>
            <h2>导出整库 .zip 备份</h2>
            <p>含笔记、截图、助手会话与数据库；不含笔记问答记录，默认不含 API Key 与 Cookie</p>
            {uploadBytes > 0 && (
              <label className="mt-2 flex w-fit cursor-pointer items-center gap-1.5 text-xs text-muted-foreground">
                <input
                  type="checkbox"
                  checked={includeUploads}
                  onChange={e => setIncludeUploads(e.target.checked)}
                />
                <span>包含上传的原始文件（{formatBytes(uploadBytes)}）</span>
              </label>
            )}
            <label className="mt-2 flex w-fit cursor-pointer items-center gap-1.5 text-xs text-muted-foreground">
              <input
                type="checkbox"
                checked={includeSecrets}
                onChange={e => setIncludeSecrets(e.target.checked)}
              />
              <span>包含 API 密钥与 Cookie 凭据（仅用于本人私密迁移）</span>
            </label>
          </div>
          <button
            type="button"
            disabled={exporting}
            onClick={() => void handleExportBackup()}
            className="inline-flex shrink-0 items-center gap-1.5 rounded-full bg-[var(--action-primary-bg)] px-3.5 py-1.5 text-xs font-medium text-[var(--action-primary-fg)] hover:opacity-90 disabled:opacity-55"
          >
            {exporting ? <Loader2 size={13} className="animate-spin" /> : <Download size={13} />}
            <span>{exporting ? '正在导出…' : '导出备份'}</span>
          </button>
        </div>

        <div className="settings-row">
          <div>
            <h2>从 .zip 备份恢复</h2>
            <p>导入前先校验并自动预备份当前数据至 backups 目录</p>
            {lastPreBackup && (
              <p className="mt-1 text-[11px] text-muted-foreground">最近预备份：{lastPreBackup}</p>
            )}
          </div>
          <div className="flex shrink-0 items-center gap-2">
            <input
              ref={fileInputRef}
              type="file"
              accept=".zip,application/zip"
              hidden
              onChange={e => {
                const file = e.target.files?.[0] || null
                setPendingRestoreFile(file)
                e.target.value = ''
              }}
            />
            <button
              type="button"
              disabled={restoring}
              className="inline-flex items-center gap-1.5 rounded-full border border-[var(--surface-border)] px-3 py-1.5 text-xs font-medium hover:bg-[var(--surface-hover)] disabled:opacity-45"
              onClick={() => fileInputRef.current?.click()}
            >
              <ArchiveRestore size={13} />
              <span>选择备份包</span>
            </button>
          </div>
        </div>

        {pendingRestoreFile && (
          <div className="mb-4 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-500/35 bg-amber-500/10 px-3 py-2.5 text-xs">
            <span className="flex items-center gap-1.5 text-foreground">
              <ShieldAlert size={14} className="shrink-0 text-amber-500" />
              <span>即将恢复「{pendingRestoreFile.name}」，系统会先自动预备份当前数据。确认继续？</span>
            </span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={restoring}
                className="rounded-full border border-[var(--surface-hairline)] px-3 py-1 text-xs"
                onClick={() => setPendingRestoreFile(null)}
              >
                取消
              </button>
              <button
                type="button"
                disabled={restoring}
                className="inline-flex items-center gap-1 rounded-full bg-[var(--action-primary-bg)] px-3 py-1 text-xs font-medium text-[var(--action-primary-fg)] disabled:opacity-50"
                onClick={() => void handleRestoreConfirm()}
              >
                {restoring && <Loader2 size={12} className="animate-spin" />}
                <span>{restoring ? '正在恢复…' : '确认恢复'}</span>
              </button>
            </div>
          </div>
        )}
      </section>
    </article>
  )
}
