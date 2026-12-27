import ChoiceSelect from '@/components/ChoiceSelect'
import { useInterfaceStore } from '@/store/interfaceStore'
import { useDistillQueueStore } from '@/store/distillQueueStore'
import type { DistillNotificationMode } from '@/utils/distillNotifications'
import { useEffect, useState } from 'react'
import OrganizerRetentionDialog from '@/components/OrganizerRetentionDialog'
import { getOrganizerRetention, previewOrganizerRetention, retentionFailure, setOrganizerRetention, listOrganizerSessions, type OrganizerRetentionPreview } from '@/services/organizer'
import { useOrganizerStore } from '@/store/organizerStore'
import { isQuickEdition } from '@/utils/edition'
import { isTauriDesktop } from '@/hooks/useQuickCapture'
import toast from 'react-hot-toast'
import { getNoteNamingSettings, updateNoteNamingSettings, type NoteNamingMode } from '@/services/note'
import { Switch } from '@/components/ui/switch'
import { CAPTION_LANGUAGES, getCaptionSettings, updateCaptionSettings, type CaptionAutoMode, type CaptionSettings } from '@/services/captionTranslation'

const RETENTION_LIMITS = [5, 10, 20, 50, 100]

export default function General() {
  const preferences = useInterfaceStore()
  const notificationMode = useDistillQueueStore(state => state.notificationMode)
  const setNotificationMode = useDistillQueueStore(state => state.setNotificationMode)
  const [savedLimit, setSavedLimit] = useState<number | null>(null)
  const [pendingLimit, setPendingLimit] = useState<number | null>(null)
  const [retentionBusy, setRetentionBusy] = useState(false)
  const [retentionError, setRetentionError] = useState<string | null>(null)
  const [preview, setPreview] = useState<OrganizerRetentionPreview | null>(null)
  const [namingMode, setNamingMode] = useState<NoteNamingMode | null>(null)

  useEffect(() => {
    let live = true
    void getNoteNamingSettings().then(data => { if (live) setNamingMode(data.mode) }).catch(() => undefined)
    return () => { live = false }
  }, [])

  const [captions, setCaptions] = useState<CaptionSettings | null>(null)
  useEffect(() => {
    let live = true
    void getCaptionSettings().then(data => { if (live) setCaptions(data) }).catch(() => undefined)
    return () => { live = false }
  }, [])

  const saveCaptions = async (changes: Partial<Pick<CaptionSettings, 'auto' | 'target_lang'>>) => {
    if (!captions) return
    setCaptions({ ...captions, ...changes })
    try {
      setCaptions(await updateCaptionSettings(changes))
    } catch {
      setCaptions(captions)
      toast.error('保存字幕翻译设置失败')
    }
  }

  const saveNamingMode = async (mode: NoteNamingMode) => {
    const previous = namingMode
    setNamingMode(mode)
    try {
      setNamingMode((await updateNoteNamingSettings(mode)).mode)
    } catch {
      setNamingMode(previous)
      toast.error('保存命名方式失败')
    }
  }

  const isDesktop = isTauriDesktop()

  useEffect(() => {
    if (isQuickEdition) return
    let live = true
    void getOrganizerRetention()
      .then(data => { if (live) setSavedLimit(data.limit) })
      .catch(() => { if (live) setRetentionError('知识助手会话设置读取失败，请重新打开设置后重试。') })
    return () => { live = false }
  }, [])

  const saveLimit = async (next: number, confirmed?: OrganizerRetentionPreview) => {
    if (!confirmed && next === savedLimit) return
    // 等用户确认清理名单时，下拉继续显示刚选的数量；其余情况回到已保存的数量。
    let awaitingConfirm = Boolean(confirmed)
    setPendingLimit(next); setRetentionBusy(true); setRetentionError(null)
    try {
      if (!confirmed) {
        const proposed = await previewOrganizerRetention('set_limit', next)
        if (proposed.blocked) { setRetentionError('运行中或已中断的会话受到保护，无法腾出足够位置。请先完成或恢复这些会话，再调整保留数量。'); return }
        if (proposed.evictions.length) { awaitingConfirm = true; setPreview(proposed); return }
      }
      const result = await setOrganizerRetention(next, confirmed?.confirmation_token || undefined)
      awaitingConfirm = false
      setSavedLimit(result.limit); setPreview(null)
      try { useOrganizerStore.setState({ sessions: (await listOrganizerSessions()).sessions }); await useOrganizerStore.getState().refresh() }
      catch { setRetentionError('保留数量已保存，但会话列表刷新失败。请返回知识助手重新读取。') }
    } catch (error) {
      const proposed = retentionFailure(error)
      if (proposed) {
        awaitingConfirm = !proposed.blocked
        if (proposed.blocked) { setPreview(null); setRetentionError('运行中或已中断的会话受到保护，无法腾出足够位置。设置未更改。') }
        else { setPreview(proposed); setRetentionError('会话列表已变化，请重新审阅清理名单后确认。') }
      } else setRetentionError((error as { msg?: string; message?: string }).msg || (error as Error).message || '设置保存失败，请重试。')
    } finally {
      setRetentionBusy(false)
      if (!awaitingConfirm) setPendingLimit(null)
    }
  }

  const shownLimit = pendingLimit ?? savedLimit ?? 10
  const limitOptions = [...new Set([...RETENTION_LIMITS, shownLimit])].sort((a, b) => a - b)

  return (
    <article className="settings-page">
      <header className="settings-page-header"><h1>常规</h1></header>

      <h2 className="settings-section-title">工作区</h2>
      <section className="settings-card">
        <div className="settings-row" data-setting-target="general-start-page">
          <div><h2>启动页面</h2></div>
          <ChoiceSelect label="启动页面" value={preferences.startPage} onChange={value => preferences.update({ startPage: value as 'recent' | 'create' })} options={[{ value: 'recent', label: '最近阅读' }, { value: 'create', label: '新建笔记' }]} />
        </div>
        <div className="settings-row" data-setting-target="general-restore-reading">
          <div><h2>自动恢复阅读位置</h2></div>
          <Switch aria-label="自动恢复阅读位置" checked={preferences.restoreReadingPosition} onCheckedChange={value => preferences.update({ restoreReadingPosition: value })} />
        </div>
        {isDesktop && (
          <div className="settings-row" data-setting-target="general-quick-capture">
            <div><h2>全局快捷捕获</h2><p>后台读取剪贴板链接并提交队列</p></div>
            <div className="settings-row-group">
              <ChoiceSelect label="全局快捷键" disabled={!preferences.quickCaptureEnabled} value={preferences.quickCaptureShortcut || 'Alt+Shift+B'} onChange={value => preferences.update({ quickCaptureShortcut: value })} options={[{ value: 'Alt+Shift+B', label: 'Alt+Shift+B' }, { value: 'Ctrl+Shift+B', label: 'Ctrl+Shift+B' }, { value: 'Ctrl+Alt+B', label: 'Ctrl+Alt+B' }]} />
              <Switch aria-label="全局快捷捕获开关" checked={preferences.quickCaptureEnabled} onCheckedChange={value => preferences.update({ quickCaptureEnabled: value })} />
            </div>
          </div>
        )}
      </section>

      <h2 className="settings-section-title">笔记生成</h2>
      <section className="settings-card">
        <div className="settings-row" data-setting-target="general-notification">
          <div><h2>蒸馏完成提醒</h2></div>
          <ChoiceSelect label="蒸馏完成提醒" value={notificationMode} onChange={value => setNotificationMode(value as DistillNotificationMode)} options={[{ value: 'all_done', label: '全部完成后（默认）' }, { value: 'each', label: '每完成一篇' }, { value: 'off', label: '关闭' }]} />
        </div>
        <div className="settings-row" data-setting-target="general-naming">
          <div><h2>笔记命名</h2></div>
          <ChoiceSelect label="笔记命名" disabled={namingMode === null} value={namingMode || 'ai'} onChange={value => void saveNamingMode(value as NoteNamingMode)} options={[{ value: 'ai', label: 'AI 根据内容命名（默认）' }, { value: 'clean', label: '整理后的原标题' }, { value: 'original', label: '保留原标题' }]} />
        </div>
        <div className="settings-row" data-setting-target="general-language">
          <div><h2>笔记输出语言</h2></div>
          <ChoiceSelect label="笔记输出语言" value={preferences.outputLanguage || 'zh-CN'} onChange={value => preferences.update({ outputLanguage: value as 'zh-CN' | 'source' })} options={[{ value: 'zh-CN', label: '默认简体中文' }, { value: 'source', label: '跟随原文' }]} />
        </div>
        <div className="settings-row" data-setting-target="general-caption-auto">
          <div><h2>自动翻译外语字幕</h2>{captions?.auto === 'all' && <p>长字幕会增加模型费用</p>}</div>
          <ChoiceSelect label="自动翻译外语字幕" disabled={!captions} value={captions?.auto || 'short'} onChange={value => void saveCaptions({ auto: value as CaptionAutoMode })} options={[{ value: 'short', label: `${captions?.short_limit || 260} 句以内（默认）` }, { value: 'all', label: '全部' }, { value: 'off', label: '关闭' }]} />
        </div>
        <div className="settings-row" data-setting-target="general-caption-language">
          <div><h2>字幕译文语言</h2></div>
          <ChoiceSelect label="字幕译文语言" disabled={!captions} value={captions?.target_lang || 'zh-CN'} onChange={value => void saveCaptions({ target_lang: value })} options={CAPTION_LANGUAGES} />
        </div>
      </section>

      <h2 className="settings-section-title">对话</h2>
      <section className="settings-card">
        <div className="settings-row" data-setting-target="general-send-key">
          <div><h2>发送快捷键</h2></div>
          <ChoiceSelect label="发送快捷键" value={preferences.sendKey} onChange={value => preferences.update({ sendKey: value as 'enter' | 'mod-enter' })} options={[{ value: 'enter', label: 'Enter 发送' }, { value: 'mod-enter', label: 'Ctrl+Enter 发送' }]} />
        </div>
        <div className="settings-row" data-setting-target="general-stream">
          <div><h2>流式回复</h2></div>
          <Switch aria-label="流式回复" checked={preferences.streamReading} onCheckedChange={value => preferences.update({ streamReading: value })} />
        </div>
        {!isQuickEdition && (
          <div className="settings-row" data-setting-target="general-organizer-retention">
            <div><h2>知识助手会话上限</h2><p>超出时先确认再清理</p></div>
            <ChoiceSelect label="知识助手会话上限" value={String(shownLimit)} disabled={retentionBusy || savedLimit === null} onChange={value => void saveLimit(Number(value))} options={limitOptions.map(value => ({ value: String(value), label: `${value} 个` }))} />
          </div>
        )}
        {retentionError && !preview && <p className="organizer-error" role="alert">{retentionError}</p>}
      </section>

      <OrganizerRetentionDialog preview={preview} busy={retentionBusy} error={retentionError} onCancel={() => { setPreview(null); setRetentionError(null); setPendingLimit(null) }} onConfirm={() => { if (preview) void saveLimit(preview.limit, preview) }} />
    </article>
  )
}
