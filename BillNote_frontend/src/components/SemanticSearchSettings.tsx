import { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import toast from 'react-hot-toast'
import ChoiceSelect from '@/components/ChoiceSelect'
import { Switch } from '@/components/ui/switch'
import {
  cancelSemanticIndex,
  clearSemanticIndex,
  getSemanticStatus,
  reindexSemantic,
  saveSemanticSettings,
} from '@/services/semanticSearch'
import {
  EMBEDDING_MODEL_HINTS,
  describeSemanticStatus,
  semanticFormError,
  semanticIndexPercent,
  shouldPollSemanticStatus,
  type SemanticStatus,
} from '@/utils/semanticSearch'

const errorText = (error: unknown, fallback: string) =>
  (error as { msg?: string; message?: string })?.msg || (error as Error)?.message || fallback

/** Settings for the optional semantic layer of library search and the knowledge assistant. */
export default function SemanticSearchSettings() {
  const [status, setStatus] = useState<SemanticStatus | null>(null)
  const [form, setForm] = useState({ enabled: false, provider_id: '', model: '' })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const statusSeqRef = useRef(0)
  const mountedRef = useRef(true)

  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
      statusSeqRef.current += 1
    }
  }, [])

  const apply = useCallback((next: SemanticStatus, resetForm = false) => {
    if (!mountedRef.current) return
    setStatus(next)
    if (resetForm) setForm({ enabled: next.enabled, provider_id: next.provider_id, model: next.model })
  }, [])

  useEffect(() => {
    const seq = ++statusSeqRef.current
    void getSemanticStatus()
      .then(next => { if (mountedRef.current && seq === statusSeqRef.current) apply(next, true) })
      .catch(() => { if (mountedRef.current && seq === statusSeqRef.current) setError('语义检索设置读取失败，请重新打开设置后重试。') })
  }, [apply])

  const polling = shouldPollSemanticStatus(status)
  useEffect(() => {
    if (!polling) return
    let active = true
    let inFlight = false
    const timer = window.setInterval(() => {
      if (inFlight) return
      inFlight = true
      const seq = ++statusSeqRef.current
      void getSemanticStatus()
        .then(next => { if (active && mountedRef.current && seq === statusSeqRef.current) apply(next) })
        .catch(() => undefined)
        .finally(() => { inFlight = false })
    }, 1500)
    return () => { active = false; window.clearInterval(timer) }
  }, [polling, apply])

  const run = async (action: () => Promise<SemanticStatus>, success?: string, resetForm = false) => {
    const seq = ++statusSeqRef.current
    setBusy(true)
    setError(null)
    try {
      const next = await action()
      if (!mountedRef.current) return
      statusSeqRef.current = seq + 1
      apply(next, resetForm)
      if (success) toast.success(success)
    } catch (failure) {
      if (mountedRef.current) setError(errorText(failure, '操作失败，请重试。'))
    } finally {
      if (mountedRef.current) setBusy(false)
    }
  }

  const providers = status?.providers ?? []
  const formError = semanticFormError(form, providers)
  const dirty = Boolean(status) && (form.enabled !== status!.enabled || form.provider_id !== status!.provider_id || form.model.trim() !== status!.model)
  const indexing = status?.indexer.status === 'indexing'
  const percent = semanticIndexPercent(status)
  const loaded = status !== null

  const toggle = (value: string) => {
    const enabled = value === 'on'
    if (!enabled && status?.enabled) {
      void run(() => saveSemanticSettings({
        enabled: false,
        provider_id: status.provider_id,
        model: status.model,
      }), '已关闭语义检索', true)
      return
    }
    setForm(current => ({ ...current, enabled, provider_id: current.provider_id || providers.find(p => p.api_key_configured)?.id || '' }))
  }

  return <>
    <div className="settings-row"><div><h2>语义检索</h2><p>按意思查找笔记，搜“省钱”也能找到写着“预算”的内容。开启后笔记会分段发给所选服务商计算向量，可能产生少量费用</p></div>
      <Switch aria-label="语义检索" disabled={!loaded || busy} checked={form.enabled} onCheckedChange={value => void toggle(value ? 'on' : 'off')} /></div>
    {form.enabled && <div className="settings-row"><div><h2>向量服务商与模型</h2><p>只支持 OpenAI 兼容接口，模型需是向量（embedding）模型，例如 text-embedding-3-small 或 BAAI/bge-m3</p></div>
      <div className="settings-row-group">
        <ChoiceSelect label="向量服务商" disabled={busy || !providers.length} value={form.provider_id}
          onChange={value => setForm(current => ({ ...current, provider_id: value }))}
          options={providers.length ? providers.map(item => ({ value: item.id, label: item.api_key_configured ? item.name : `${item.name}（未填写 API Key）` })) : [{ value: '', label: '没有可用服务商' }]}
          displayValue={providers.find(item => item.id === form.provider_id)?.name || '选择服务商'} />
        <input aria-label="向量模型名称" list="semantic-embedding-models" placeholder="向量模型名称" maxLength={200} disabled={busy} value={form.model}
          onChange={event => setForm(current => ({ ...current, model: event.target.value }))} />
        <datalist id="semantic-embedding-models">{EMBEDDING_MODEL_HINTS.map(name => <option key={name} value={name} />)}</datalist>
        <button type="button" disabled={busy || !dirty || Boolean(formError)} title={formError || undefined}
          onClick={() => void run(() => saveSemanticSettings({ ...form, model: form.model.trim() }), '语义检索设置已保存，正在建立索引', true)}>保存</button>
      </div></div>}
    {form.enabled && formError && dirty && <p className="settings-footnote">{formError}{!providers.length && <> <Link className="settings-link" to="/settings/model">管理模型服务商 →</Link></>}</p>}
    {(status?.enabled || Boolean(status?.indexed_sections)) && <div className="settings-row"><div><h2>语义索引</h2><p role="status">{describeSemanticStatus(status)}</p>
      {percent !== null && <div className="mt-2 h-1.5 w-full max-w-xs overflow-hidden rounded-full bg-muted" aria-hidden="true"><div className="h-full bg-primary transition-all" style={{ width: `${percent}%` }} /></div>}</div>
      <div className="settings-row-group">
        {indexing
          ? <button type="button" disabled={busy} onClick={() => void run(cancelSemanticIndex)}>停止</button>
          : <>
            {status?.enabled && <button type="button" disabled={busy} onClick={() => void run(() => reindexSemantic(false))}>{status.indexed_sections ? '更新索引' : '建立索引'}</button>}
            {status?.enabled && Boolean(status.indexed_sections) && <button type="button" disabled={busy} title="删除现有向量后全部重新计算" onClick={() => void run(() => reindexSemantic(true))}>重建</button>}
            {Boolean(status?.indexed_sections) && <button type="button" disabled={busy} title="只删除本地向量索引，不影响笔记" onClick={() => void run(clearSemanticIndex, '已清空语义索引')}>清空</button>}
          </>}
      </div></div>}
    {error && <p className="organizer-error" role="alert">{error}</p>}
  </>
}
