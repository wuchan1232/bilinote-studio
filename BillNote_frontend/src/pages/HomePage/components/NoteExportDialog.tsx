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
  renderAnkiTsv,
  renderEnhancedMarkdown,
  renderInteractiveHtml,
  renderObsidianMarkdown,
} from '@/utils/structuredExport'
import { pushAnkiCards, writeObsidianNote } from '@/services/integrations'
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

const FORMAT_OPTIONS: Array<{ id: ExportFormat; label: string; ext: string }> = [
  { id: 'markdown', label: '增强 Markdown', ext: '.md' },
  { id: 'obsidian', label: 'Obsidian 增强', ext: '.md' },
  { id: 'html', label: '交互网页', ext: '.html' },
  { id: 'anki', label: 'Anki 闪卡', ext: '.tsv' },
]

export default function NoteExportDialog({ task, onClose }: { task: Task; onClose: () => void }) {
  const versions = noteVersions(task)
  const libraryEntry = useLibraryStore(state => state.entries[task.id])
  const [versionId, setVersionId] = useState(() => versions[0]?.ver_id || '')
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

  const ankiPreview = useMemo(
    () => renderAnkiTsv(structuredDoc, title),
    [structuredDoc, title],
  )

  const canExport = format === 'anki' ? ankiPreview.cardCount > 0 : hasContent
  const filename = Array.from(title.replace(/[<>:"/\\|?*]/g, '_'), character => character.charCodeAt(0) < 32 ? '_' : character).join('') || 'note'

  const [integration, setIntegration] = useState<IntegrationSettings>(() => readIntegrationSettings())
  const [syncing, setSyncing] = useState(false)
  const updateIntegration = (patch: Partial<IntegrationSettings>) => {
    setIntegration(previous => {
      const next = { ...previous, ...patch }
      writeIntegrationSettings(next)
      return next
    })
  }

  const buildObsidianBody = () => renderObsidianMarkdown(structuredDoc, rawContent, {
    title,
    sourceUrl: task.formData?.video_url,
    platform: task.audioMeta?.platform || task.formData?.platform,
    videoId: task.audioMeta?.video_id,
    modelName: selectedVersion?.model_name || task.formData?.model_name,
    createdAt: selectedVersion?.created_at || task.createdAt,
    tags: libraryEntry?.tags || [],
  })

  const vaultPath = integration.obsidianVaultPath.trim()
  const canSync = format === 'obsidian'
    ? hasContent && Boolean(vaultPath)
    : format === 'anki'
      ? ankiPreview.cardCount > 0
      : false

  const syncNote = async () => {
    if (!canSync || syncing) return
    setSyncing(true)
    try {
      if (format === 'obsidian') {
        const result = await writeObsidianNote({
          vault_path: vaultPath,
          subfolder: integration.obsidianSubfolder,
          filename,
          content: buildObsidianBody(),
          task_id: task.id,
        })
        const verb = result.status === 'updated' ? '已更新' : '已写入'
        toast.success(`${verb} Obsidian：${result.relative_path}`)
        if (!result.looks_like_vault) {
          toast('这个文件夹里没有 .obsidian 目录，确认一下它是不是 Obsidian 库', { icon: 'ℹ️' })
        }
      } else if (format === 'anki') {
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
      }
      onClose()
    } catch (error) {
      console.error('同步笔记失败', error)
      toast.error(errorMessage(error, format === 'anki' ? '推送到 Anki 失败' : '写入 Obsidian 失败'))
    } finally {
      setSyncing(false)
    }
  }

  const exportNote = () => {
    if (!canExport) return
    try {
      let body = ''
      let mime = 'text/markdown;charset=utf-8'
      let ext = 'md'
      let successMsg = '已导出增强 Markdown'

      if (format === 'html') {
        body = renderInteractiveHtml(structuredDoc, rawContent, title)
        mime = 'text/html;charset=utf-8'
        ext = 'html'
        successMsg = '已导出单文件交互 HTML'
      } else if (format === 'obsidian') {
        body = buildObsidianBody()
        mime = 'text/markdown;charset=utf-8'
        ext = 'md'
        successMsg = '已导出 Obsidian 增强 Markdown'
      } else if (format === 'anki') {
        body = ankiPreview.content
        mime = 'text/tab-separated-values;charset=utf-8'
        ext = 'tsv'
        successMsg = `已导出 ${ankiPreview.cardCount} 张 Anki 闪卡`
      } else {
        body = structuredDoc ? renderEnhancedMarkdown(structuredDoc, title) : rawContent
      }

      const url = URL.createObjectURL(new Blob([body], { type: mime }))
      const link = document.createElement('a')
      link.href = url
      link.download = `${filename}.${ext}`
      document.body.appendChild(link)
      link.click()
      link.remove()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
      toast.success(successMsg)
      onClose()
    } catch (error) {
      console.error('导出笔记失败', error)
      toast.error('导出失败，请稍后重试')
    }
  }

  const formatHint = format === 'html'
    ? '单文件零外链，离线可交互展开批注与自测判题。'
    : format === 'obsidian'
      ? '含 YAML 属性头、Obsidian 折叠 Callout（原理 / 避坑 / 自测）与原片时间链接。'
      : format === 'anki'
        ? ankiPreview.cardCount > 0
          ? `将从自测题与高频避坑生成 ${ankiPreview.cardCount} 张制表符分隔闪卡（UTF-8 BOM，直接导入 Anki）。`
          : '当前版本暂无自测题或高频避坑条目，无法生成 Anki 闪卡。'
        : structuredDoc
          ? '完整保留核心结论、批注详卡与自测解析。'
          : '下载为标准 Markdown（.md）文件。'

  const primaryLabel = format === 'html'
    ? '导出 HTML'
    : format === 'obsidian'
      ? '导出 Obsidian'
      : format === 'anki'
        ? `导出 Anki（${ankiPreview.cardCount} 张）`
        : '导出 Markdown'

  return (
    <Dialog open onOpenChange={open => { if (!open) onClose() }}>
      <DialogContent className="sm:max-w-md">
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
              onChange={setVersionId}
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
                  onClick={() => setFormat(option.id)}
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
            <p className="leading-relaxed text-muted-foreground">再次写入同一篇笔记会更新原文件（即使你在 Obsidian 里改过文件名），不会覆盖库里其他同名笔记。</p>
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
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>取消</Button>
          {format === 'obsidian' || format === 'anki' ? (
            <>
              <Button variant="outline" disabled={!canExport || syncing} onClick={exportNote}>
                {format === 'anki' ? '下载 .tsv' : '下载 .md'}
              </Button>
              <Button disabled={!canSync || syncing} onClick={() => void syncNote()}>
                {syncing ? '处理中…' : format === 'anki' ? `推送到 Anki（${ankiPreview.cardCount} 张）` : '写入 Obsidian 库'}
              </Button>
            </>
          ) : (
            <Button disabled={!canExport} onClick={exportNote}>{primaryLabel}</Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
