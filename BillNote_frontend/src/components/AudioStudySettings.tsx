import { useEffect, useState } from 'react'
import ChoiceSelect from '@/components/ChoiceSelect'
import { useModelStore } from '@/store/modelStore'
import { getAudioStudyConfig, updateAudioStudyConfig, type AudioStudyConfig } from '@/services/audioStudy'

export default function AudioStudySettings() {
  const models = useModelStore(s => s.modelList)
  const load = useModelStore(s => s.loadEnabledModels)
  const [config, setConfig] = useState<AudioStudyConfig>()
  const [saving, setSaving] = useState(false)
  const [notice, setNotice] = useState('正在读取…')
  const [attempt, retry] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    void getAudioStudyConfig(controller.signal).then(value => {
      if (controller.signal.aborted) return
      setConfig(value)
      setNotice('')
    }).catch(() => { if (!controller.signal.aborted) setNotice('暂时无法读取') })
    return () => controller.abort()
  }, [attempt])
  useEffect(() => { void load() }, [load])

  if (!config) return <div className="settings-row" role="status">{notice}
    <button type="button" onClick={() => retry(n => n + 1)}>重试</button></div>
  const providers = new Map<string, string>()
  for (const model of models) {
    const id = model.provider_id
    if (!id || providers.has(id)) continue
    const fields = model as { provider_name?: string; providerName?: string; provider?: unknown }
    const name = fields.provider_name || fields.providerName ||
      (typeof fields.provider === 'string' ? fields.provider : '')
    providers.set(id, name && name !== id ? name + ' · ' + id : id)
  }
  const cloud = config.provider_mode !== 'system'
  const required = config.provider_mode === 'openai_compatible'
  const missing = cloud && (config.provider_id ? !providers.has(config.provider_id) : required)
  const edit = (patch: Partial<AudioStudyConfig>) => {
    setConfig({ ...config, ...patch })
    setNotice('')
  }
  async function save() {
    if (!config || saving || missing) return
    setSaving(true)
    setNotice('保存中…')
    try {
      await updateAudioStudyConfig({
        provider_mode: config.provider_mode, provider_id: config.provider_id || null,
        tts_model: config.tts_model.trim(), voice: config.voice.trim(),
        default_mode: config.default_mode, speed: config.speed,
      })
      setNotice('已保存')
    } catch { setNotice('保存失败，请重试') }
    finally { setSaving(false) }
  }
  const options = Array.from(providers, ([value, label]) => ({ value, label }))
  const textField = 'w-40 rounded-xl border bg-transparent px-3 py-1.5'
  return <>
    <div className="settings-row"><h2>语音来源</h2>
      <ChoiceSelect label="语音来源" disabled={saving} value={config.provider_mode}
        onChange={value => edit({ provider_mode: value as AudioStudyConfig['provider_mode'] })}
        options={[{ value: 'auto', label: '自动 · 云端优先，系统兜底' },
          { value: 'system', label: '本地系统语音 · 免费' },
          { value: 'openai_compatible', label: 'OpenAI 兼容 /audio/speech' }]} />
    </div>
    {cloud && <div className="settings-row"><div><h2>语音供应商</h2>
      <p>{missing ? '请先启用并选择供应商' : '云端合成可能产生费用'}</p></div>
      <ChoiceSelect label="语音供应商" disabled={saving} value={config.provider_id || ':none:'}
        options={[{ value: ':none:', label: required ? '选择供应商' : '不指定 · 系统语音' }, ...options]}
        onChange={value => edit({ provider_id: value === ':none:' ? null : value })} />
    </div>}
    <div className="settings-row"><div><h2>默认听学模式</h2><p>播客改写可能调用云端模型</p></div>
      <ChoiceSelect label="默认听学模式" value={config.default_mode} disabled={saving}
        onChange={value => edit({ default_mode: value as AudioStudyConfig['default_mode'] })}
        options={[{ value: 'quick', label: '极速朗读' }, { value: 'podcast', label: '复盘播客' }]} />
    </div>
    {cloud && <div className="settings-row"><h2>TTS 模型</h2>
      <input aria-label="TTS 模型" className={textField} disabled={saving} value={config.tts_model}
        onChange={e => edit({ tts_model: e.target.value })} />
    </div>}
    <div className="settings-row"><h2>音色</h2>
      <input aria-label="音色" className={textField} list="audio-study-voices" value={config.voice}
        disabled={saving} onChange={e => edit({ voice: e.target.value })} />
      <datalist id="audio-study-voices">{['alloy', 'nova', 'shimmer'].map(v => <option key={v} value={v} />)}</datalist>
    </div>
    <div className="settings-row"><h2>合成语速</h2>
      <ChoiceSelect label="合成语速" value={String(config.speed)} disabled={saving}
        options={Array.from(new Set([0.85, 1, 1.15, 1.3, config.speed]), v => ({ value: String(v), label: (v === 1 ? '1.0' : v) + 'x' }))}
        onChange={value => edit({ speed: Number(value) })} />
    </div>
    <div className="settings-row"><span role="status">{notice}</span>
      <button type="button" className="rounded-full bg-muted px-4 py-2 disabled:opacity-50"
        disabled={saving || missing || !config.voice.trim() || (cloud && !config.tts_model.trim())}
        onClick={() => void save()}>保存听学设置</button>
    </div>
  </>
}
