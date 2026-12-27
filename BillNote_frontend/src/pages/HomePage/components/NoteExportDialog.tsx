import { useMemo, useState } from 'react'
import toast from 'react-hot-toast'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import type { Task } from '@/store/taskStore'
import { useLibraryStore } from '@/store/libraryStore'
import { noteExportContent, noteVersions } from '@/utils/noteActions'
import { generationTitle } from '@/utils/taskProgress'
import ChoiceSelect from '@/components/ChoiceSelect'
import { formatVersionLabel } from '@/utils/versionLabel'
import { resolveStructuredNote } from '@/types/structuredNote'
import {
  buildAnkiCards,
  buildMarkdownZip,
  renderAnkiTsv,
  renderEnhancedMarkdown,
  renderInteractiveHtml,
  renderObsidianMarkdown,
  type ExportNoteMetadata,
} from '@/utils/structuredExport'
import {
  buildNoteAssetInventory,
  collectMediaRefs,
  makeObsidianAttachments,
  prepareExportMedia,
  type ExportMedia,
  type MissingShotRef,
} from '@/utils/exportMedia'
import { pushAnkiCards, writeObsidianNote, type ObsidianWriteResult } from '@/services/integrations'
import {
  describeAnkiPush,
  readIntegrationSettings,
  writeIntegrationSettings,
  type IntegrationSettings,
} from '@/utils/integrationSettings'

const INPUT_CLASS = 'w-full rounded-lg border border-[var(--surface-hairline)] bg-[var(--surface-input)] px-2.5 py-1.5 text-xs text-foreground placeholder:text-muted-foreground/70'

function errorMessage(error: unknown, fallback: string): string {
  const msg = (error as { msg?: unknown } | null)?.msg
  return typeof msg === 'string' && msg.trim() ? msg : fallback
}

type ExportFormat = 'markdown' | 'obsidian' | 'html' | 'anki'
type PendingMissingAction = 'markdown_zip' | 'obsidian_zip' | 'obsidian_write' | 'html'

const FORMAT_OPTIONS: Array<{ id: ExportFormat; label: string; ext: string }> = [
  { id: 'markdown', label: '增强 Markdown', ext: '.md / .zip' },
  { id: 'obsidian', label: 'Obsidian 增强', ext: '.md / .zip' },
  { id: 'html', label: '交互网页', ext: '.html' },
  { id: 'anki', label: 'Anki 闪卡', ext: '.tsv' },
]

const CONFLICT_REASON_TEXT: Record<string, string> = {
  external_edit: '检测到目标文件在 Obsidian 中被手动修改过，为保护手写内容已暂停覆盖。',
  missing_baseline: '检测到目标文件已存在但缺少上次同步指纹基线，为避免覆盖旧内容已暂停。',
  multiple_matches: '检测到多个包含相同笔记标识的文件，请明确选择处理方式。',
  target_changed_during_confirm: '确认期间目标文件或匹配列表发生变动，请核对最新状态后重新选择。',
}

function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export default function NoteExportDialog({ task, initialVersionId, onClose }: { task: Task; initialVersionId?: string; onClose: () => void }) {
  const versions = noteVersions(task)
  const libraryEntry = useLibraryStore(state => state.entries[task.id])
  const [versionId, setVersionId] = useState(() => initialVersionId || versions[0]?.ver_id || '')
  const [format, setFormat] = useState<ExportFormat>('markdown')
  const selectedVersionId = versions.some(version => version.ver_id === versionId) ? versionId : versions[0]?.ver_id || ''
  const selectedVersion = versions.find(version => version.ver_id === selectedVersionId)
  const rawContent = noteExportContent(task, selectedVersionId)
  const structuredDoc = useMemo(
    () => resolveStructuredNote(selectedVersion, rawContent),
    [selectedVersion, rawContent],
  )
  const title = generationTitle(task)
  const hasContent = Boolean(rawContent.trim() || structuredDoc)
  const mediaRefs = useMemo(() => collectMediaRefs(structuredDoc), [structuredDoc])
  const hasImages = mediaRefs.length > 0

  const ankiPreview = useMemo(
    () => renderAnkiTsv(structuredDoc, title),
    [structuredDoc, title],
  )

  const canExport = format === 'anki' ? ankiPreview.cardCount > 0 : hasContent
  const filename = Array.from(title.replace(/[<>:"/\\|?*]/g, '_'), character => character.charCodeAt(0) < 32 ? '_' : character).join('').trim() || 'note'

  const [integration, setIntegration] = useState<IntegrationSettings>(() => readIntegrationSettings())
  const [syncing, setSyncing] = useState(false)
  const [missingConfirm, setMissingConfirm] = useState<{
    action: PendingMissingAction
    media: ExportMedia
    missing: MissingShotRef[]
  } | null>(null)
  const [conflictState, setConflictState] = useState<{
    reason: string
    candidates: Array<{ path: string; sha256: string }>
    selectedPath: string
    pendingMedia?: ExportMedia
  } | null>(null)

  const updateIntegration = (patch: Partial<IntegrationSettings>) => {
    setIntegration(previous => {
      const next = { ...previous, ...patch }
      writeIntegrationSettings(next)
      return next
    })
  }

  const buildMeta = (): ExportNoteMetadata => ({
    title,
    sourceUrl: task.formData?.video_url,
    platform: task.audioMeta?.platform || task.formData?.platform,
    videoId: task.audioMeta?.video_id,
    modelName: selectedVersion?.model_name || task.formData?.model_name,
    createdAt: selectedVersion?.created_at || task.createdAt,
    tags: libraryEntry?.tags || [],
  })

  const buildObsidianBody = (media?: ExportMedia) => {
    if (!media || media.assets.size === 0) {
      return { content: renderObsidianMarkdown(structuredDoc, rawContent, buildMeta(), media ? { media } : {}), attachments: [] }
    }
    const { tokens, attachments } = makeObsidianAttachments(media, task.id)
    const content = renderObsidianMarkdown(structuredDoc, rawContent, buildMeta(), {
      media,
      obsidianAttachments: tokens,
    })
    return { content, attachments }
  }

  const vaultPath = integration.obsidianVaultPath.trim()
  const canSync = format === 'obsidian'
    ? hasContent && Boolean(vaultPath)
    : format === 'anki'
      ? ankiPreview.cardCount > 0
      : false

  const loadMedia = async () => {
    const inventory = buildNoteAssetInventory(structuredDoc, task.id)
    return await prepareExportMedia(structuredDoc, inventory)
  }

  const handleObsidianResult = (result: ObsidianWriteResult, media?: ExportMedia) => {
    if (result.status === 'conflict') {
      setConflictState({
        reason: result.conflict_reason,
        candidates: result.candidates,
        selectedPath: result.candidates[0]?.path || '',
        pendingMedia: media,
      })
      if (result.conflict_reason === 'target_changed_during_confirm') {
        toast.error('确认期间目标文件已变动，请重新确认')
      }
      return false
    }
    setConflictState(null)
    const verbMap: Record<string, string> = {
      updated: '已更新',
      unchanged: '内容未变化，未重复写入',
      copied: '已另存副本（原文件已保留）',
      created: '已写入',
    }
    if (result.baseline_synced === false) {
      toast(result.warning || '正文已写入，保护基线尚未同步；请勿立即重复覆盖。', { icon: '⚠️' })
    } else {
      toast.success(`${verbMap[result.status] || '已写入'} Obsidian：${result.relative_path}`)
    }
    if (!result.looks_like_vault) {
      toast('这个文件夹里没有 .obsidian 目录，确认一下它是不是 Obsidian 库', { icon: 'ℹ️' })
    }
    return true
  }

  const executeObsidianWrite = async (
    media?: ExportMedia,
    options?: { conflictAction?: 'overwrite' | 'save_copy'; expectedPath?: string; expectedSha?: string },
  ) => {
    const { content, attachments } = buildObsidianBody(media)
    const result = await writeObsidianNote({
      vault_path: vaultPath,
      subfolder: integration.obsidianSubfolder,
      filename,
      content,
      task_id: task.id,
      attachments,
      ...(options?.conflictAction ? { conflict_action: options.conflictAction } : {}),
      ...(options?.expectedPath ? { expected_target_path: options.expectedPath } : {}),
      ...(options?.expectedSha ? { expected_target_sha256: options.expectedSha } : {}),
    })
    if (handleObsidianResult(result, media)) {
      onClose()
    }
  }

  const executeActionWithMedia = async (action: PendingMissingAction, media: ExportMedia) => {
    const partial = media.missing.size > 0
    if (action === 'markdown_zip' && structuredDoc) {
      const { blob } = await buildMarkdownZip(structuredDoc, title, 'markdown', new Map(), buildMeta(), filename, media)
      downloadBlob(blob, `${filename}.zip`)
      toast.success(partial ? `已部分导出含图 Markdown（缺失 ${media.missing.size} 张）` : '已导出含图 Markdown 压缩包')
      onClose()
    } else if (action === 'obsidian_zip' && structuredDoc) {
      const { blob } = await buildMarkdownZip(structuredDoc, title, 'obsidian', new Map(), buildMeta(), filename, media)
      downloadBlob(blob, `${filename}-obsidian.zip`)
      toast.success(partial ? `已部分导出 Obsidian 图文包（缺失 ${media.missing.size} 张）` : '已导出 Obsidian 含图压缩包')
      onClose()
    } else if (action === 'html') {
      const html = renderInteractiveHtml(structuredDoc, rawContent, title, { media, meta: buildMeta() })
      downloadBlob(new Blob([html], { type: 'text/html;charset=utf-8' }), `${filename}.html`)
      toast.success(partial ? `已部分导出交互 HTML（缺失 ${media.missing.size} 张）` : '已导出单文件交互 HTML')
      onClose()
    } else if (action === 'obsidian_write') {
      await executeObsidianWrite(media)
    }
  }

  const runMediaAction = async (action: PendingMissingAction) => {
    if (syncing) return
    setSyncing(true)
    setMissingConfirm(null)
    try {
      const media = hasImages ? await loadMedia() : { assets: new Map(), missing: new Map(), missingDetails: [] }
      if (media.missingDetails.length > 0) {
        setMissingConfirm({ action, media, missing: media.missingDetails })
        return
      }
      await executeActionWithMedia(action, media)
    } catch (error) {
      console.error('导出或同步笔记失败', error)
      toast.error(errorMessage(error, action === 'obsidian_write' ? '写入 Obsidian 失败' : '导出失败，请稍后重试'))
    } finally {
      setSyncing(false)
    }
  }

  const confirmPartialExport = async () => {
    if (!missingConfirm || syncing) return
    const current = missingConfirm
    setMissingConfirm(null)
    setSyncing(true)
    try {
      await executeActionWithMedia(current.action, current.media)
    } catch (error) {
      console.error('继续部分导出失败', error)
      toast.error(errorMessage(error, '操作失败，请重试'))
    } finally {
      setSyncing(false)
    }
  }

  const resolveConflict = async (mode: 'save_copy' | 'overwrite') => {
    if (!conflictState || syncing) return
    const selected = conflictState.candidates.find(c => c.path === conflictState.selectedPath) || conflictState.candidates[0]
    if (mode === 'overwrite' && !selected) return
    setSyncing(true)
    try {
      await executeObsidianWrite(
        conflictState.pendingMedia,
        mode === 'save_copy'
          ? { conflictAction: 'save_copy' }
          : { conflictAction: 'overwrite', expectedPath: selected.path, expectedSha: selected.sha256 },
      )
    } catch (error) {
      console.error('处理 Obsidian 冲突失败', error)
      toast.error(errorMessage(error, '写入 Obsidian 失败'))
    } finally {
      setSyncing(false)
    }
  }

  const syncNote = async () => {
    if (!canSync || syncing) return
    if (format === 'obsidian') {
      await runMediaAction('obsidian_write')
      return
    }
    setSyncing(true)
    try {
      const result = await pushAnkiCards({
        cards: buildAnkiCards(structuredDoc, title),
        deck: integration.ankiDeck.trim() || undefined,
      })
      if (result.failed > 0 && result.added === 0 && result.duplicates === 0) {
        toast.error(describeAnkiPush(result))
        return
      }
      if (result.failed > 0) {
        toast(describeAnkiPush(result), { icon: '⚠️' })
        return
      }
      if (result.added > 0 || result.duplicates > 0) toast.success(describeAnkiPush(result))
      else {
        toast.error(describeAnkiPush(result))
        return
      }
      onClose()
    } catch (error) {
      console.error('推送到 Anki 失败', error)
      toast.error(errorMessage(error, '推送到 Anki 失败'))
    } finally {
      setSyncing(false)
    }
  }

  const exportSingleFile = () => {
    if (!canExport || syncing) return
    try {
      if (format === 'obsidian') {
        const body = buildObsidianBody().content
        downloadBlob(new Blob([body], { type: 'text/markdown;charset=utf-8' }), `${filename}.md`)
        toast.success('已导出 Obsidian Markdown（单文件）')
      } else if (format === 'anki') {
        downloadBlob(new Blob([ankiPreview.content], { type: 'text/tab-separated-values;charset=utf-8' }), `${filename}.tsv`)
        toast.success(`已导出 ${ankiPreview.cardCount} 张 Anki 闪卡`)
      } else {
        const body = structuredDoc ? renderEnhancedMarkdown(structuredDoc, title) : rawContent
        downloadBlob(new Blob([body], { type: 'text/markdown;charset=utf-8' }), `${filename}.md`)
        toast.success('已导出增强 Markdown（单文件）')
      }
      onClose()
    } catch (error) {
      console.error('导出笔记失败', error)
      toast.error('导出失败，请稍后重试')
    }
  }

  const formatHint = format === 'html'
    ? hasImages ? `单文件内嵌 ${mediaRefs.length} 处截图与离线交互，断网可读。` : '单文件零外链，离线可交互展开批注与自测判题。'
    : format === 'obsidian'
      ? hasImages ? `含 YAML 属性头、Callout 与 ${mediaRefs.length} 处截图（下载打包为 .zip，写库自动同步附件）。` : '含 YAML 属性头、Obsidian 折叠 Callout（原理 / 避坑 / 自测）与原片时间链接。'
      : format === 'anki'
        ? ankiPreview.cardCount > 0
          ? `将从自测题与高频避坑生成 ${ankiPreview.cardCount} 张制表符分隔闪卡（UTF-8 BOM，直接导入 Anki）。`
          : '当前版本暂无自测题或高频避坑条目，无法生成 Anki 闪卡。'
        : hasImages
          ? `保留单文件 .md，并提供含相对路径与 assets/ 配图的 .zip 包（共 ${mediaRefs.length} 处截图）。`
          : structuredDoc
            ? '完整保留核心结论、批注详卡与自测解析。'
            : '下载为标准 Markdown（.md）文件。'

  return (
    <Dialog open onOpenChange={open => { if (!open) onClose() }}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>导出笔记</DialogTitle>
          <DialogDescription className="break-words">{title}</DialogDescription>
        </DialogHeader>
        {versions.length > 0 && (
          <label className="flex flex-col gap-2 text-sm">
            笔记版本
            <ChoiceSelect
              label="导出笔记版本"
              className="metadata-choice"
              value={selectedVersionId}
              onChange={val => { setVersionId(val); setConflictState(null); setMissingConfirm(null) }}
              options={versions.map((version, index) => ({
                value: version.ver_id,
                label: `${formatVersionLabel(version, index, versions.length)} · ${version.model_name || '未记录模型'}`,
              }))}
            />
          </label>
        )}
        <div className="flex flex-col gap-2 text-sm">
          <span>导出格式</span>
          <div className="grid grid-cols-2 gap-1.5" role="radiogroup" aria-label="导出格式">
            {FORMAT_OPTIONS.map(option => {
              const selected = format === option.id
              return (
                <button
                  key={option.id}
                  type="button"
                  role="radio"
                  aria-checked={selected}
                  className={`flex items-center justify-between rounded-xl border px-3 py-2 text-left text-xs transition-colors ${
                    selected
                      ? 'border-[color-mix(in_srgb,var(--reading-accent,var(--primary))_45%,transparent)] bg-[color-mix(in_srgb,var(--reading-accent,var(--primary))_12%,transparent)] font-medium text-foreground'
                      : 'border-[var(--surface-hairline)] bg-[var(--surface-input)] text-muted-foreground hover:border-[var(--surface-border)] hover:text-foreground'
                  }`}
                  onClick={() => { setFormat(option.id); setConflictState(null); setMissingConfirm(null) }}
                >
                  <span>{option.label}</span>
                  <span className="font-mono text-[11px] opacity-75">
                    {option.id === 'anki' ? `${ankiPreview.cardCount} 张` : option.ext}
                  </span>
                </button>
              )
            })}
          </div>
        </div>
        <p className="text-xs leading-relaxed text-muted-foreground">{formatHint}</p>

        {missingConfirm && (
          <div role="alert" className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-3 text-xs space-y-2">
            <p className="font-medium text-foreground">有 {missingConfirm.missing.length} 处图片无法导出，将保留图注和缺失占位。是否继续？</p>
            <ul className="max-h-32 overflow-y-auto space-y-1 text-muted-foreground list-disc pl-4">
              {missingConfirm.missing.map((item, idx) => (
                <li key={`${item.ref}-${idx}`}>
                  {item.sectionTitle}{item.label ? ` · ${item.label}` : ''}{item.caption ? `（${item.caption.slice(0, 40)}）` : ''}
                  {'：'}{({ not_allowed: '未授权引用', unavailable: '读取失败', limit: '超出导出限制', corrupt: '图片损坏或无法解码' } as const)[item.reason]}
                </li>
              ))}
            </ul>
            <div className="flex justify-end gap-2 pt-1">
              <Button size="sm" variant="outline" onClick={() => setMissingConfirm(null)}>取消</Button>
              <Button size="sm" disabled={syncing} onClick={() => void confirmPartialExport()}>继续部分导出</Button>
            </div>
          </div>
        )}

        {conflictState && (
          <div role="alert" className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-3 text-xs space-y-2">
            <p className="font-medium text-foreground">{CONFLICT_REASON_TEXT[conflictState.reason] || '目标笔记存在冲突，已暂停覆盖。'}</p>
            <div className="space-y-1">
              {conflictState.candidates.map(cand => (
                <label key={cand.path} className="flex items-start gap-2 rounded-lg bg-background/60 px-2 py-1.5 cursor-pointer">
                  <input
                    type="radio"
                    name="obsidian-conflict-target"
                    checked={conflictState.selectedPath === cand.path}
                    onChange={() => setConflictState(prev => prev ? { ...prev, selectedPath: cand.path } : prev)}
                  />
                  <span className="break-all font-mono text-[11px]">{cand.path}</span>
                </label>
              ))}
            </div>
            <div className="flex flex-wrap justify-end gap-2 pt-1">
              <Button size="sm" variant="outline" onClick={() => setConflictState(null)}>取消</Button>
              <Button size="sm" variant="outline" disabled={syncing} onClick={() => void resolveConflict('save_copy')}>另存副本（保留原件）</Button>
              <Button size="sm" variant="destructive" disabled={syncing || !conflictState.selectedPath} onClick={() => void resolveConflict('overwrite')}>确认覆盖原文件</Button>
            </div>
          </div>
        )}

        {format === 'obsidian' && (
          <div className="flex flex-col gap-2 text-xs">
            <label className="flex flex-col gap-1">
              <span>Obsidian 库文件夹（可选，填了就能直接写入）</span>
              <input
                className={INPUT_CLASS}
                value={integration.obsidianVaultPath}
                onChange={event => updateIntegration({ obsidianVaultPath: event.target.value })}
                placeholder="例如 D:\Notes\MyVault 或 /Users/me/Obsidian/MyVault"
                spellCheck={false}
                aria-label="Obsidian 库文件夹"
              />
            </label>
            <label className="flex flex-col gap-1">
              <span>库内子文件夹</span>
              <input
                className={INPUT_CLASS}
                value={integration.obsidianSubfolder}
                onChange={event => updateIntegration({ obsidianSubfolder: event.target.value })}
                placeholder="留空则写在库的根目录"
                spellCheck={false}
                aria-label="库内子文件夹"
              />
            </label>
            <p className="leading-relaxed text-muted-foreground">检测到手写编辑、缺基线或重名副本时会先保留原件并请你选择处理方式。</p>
          </div>
        )}
        {format === 'anki' && ankiPreview.cardCount > 0 && (
          <div className="flex flex-col gap-2 text-xs">
            <label className="flex flex-col gap-1">
              <span>推送到牌组</span>
              <input
                className={INPUT_CLASS}
                value={integration.ankiDeck}
                onChange={event => updateIntegration({ ankiDeck: event.target.value })}
                placeholder="BiliNote"
                spellCheck={false}
                aria-label="Anki 牌组"
              />
            </label>
            <p className="leading-relaxed text-muted-foreground">直接推送需要 Anki 保持打开，并装好 AnkiConnect 插件；牌组里已有的同样卡片会自动跳过。</p>
          </div>
        )}
        {!hasContent && <p role="status" className="text-sm text-muted-foreground">所选版本暂无可导出的正文。</p>}
        <DialogFooter className="flex-wrap gap-2">
          <Button variant="outline" onClick={onClose}>取消</Button>
          {format === 'markdown' ? (
            <>
              <Button variant={hasImages ? 'outline' : 'default'} disabled={!canExport || syncing} onClick={exportSingleFile}>导出 .md</Button>
              {hasImages && structuredDoc && (
                <Button disabled={!canExport || syncing} onClick={() => void runMediaAction('markdown_zip')}>
                  {syncing ? '打包中…' : '导出含图 .zip'}
                </Button>
              )}
            </>
          ) : format === 'obsidian' ? (
            <>
              <Button variant="outline" disabled={!canExport || syncing} onClick={() => hasImages && structuredDoc ? void runMediaAction('obsidian_zip') : exportSingleFile()}>
                {hasImages ? '下载含图 .zip' : '下载 .md'}
              </Button>
              <Button disabled={!canSync || syncing} onClick={() => void syncNote()}>
                {syncing ? '处理中…' : '写入 Obsidian 库'}
              </Button>
            </>
          ) : format === 'html' ? (
            <Button disabled={!canExport || syncing} onClick={() => void runMediaAction('html')}>
              {syncing ? '打包中…' : '导出 HTML'}
            </Button>
          ) : (
            <>
              <Button variant="outline" disabled={!canExport || syncing} onClick={exportSingleFile}>下载 .tsv</Button>
              <Button disabled={!canSync || syncing} onClick={() => void syncNote()}>
                {syncing ? '处理中…' : `推送到 Anki（${ankiPreview.cardCount} 张）`}
              </Button>
            </>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
