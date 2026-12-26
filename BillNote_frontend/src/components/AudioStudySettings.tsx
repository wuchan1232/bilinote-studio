import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import ChoiceSelect from '@/components/ChoiceSelect'
import { useModelStore } from '@/store/modelStore'
import { useProviderStore } from '@/store/providerStore'
import { getAudioStudyConfig, updateAudioStudyConfig, type AudioStudyConfig } from '@/services/audioStudy'
import { SettingsRowsSkeleton } from '@/components/skeletons'

const OPENAI_TTS_MODEL_HINTS = ['tts-1', 'tts-1-hd', 'gpt-4o-mini-tts', 'FunAudioLLM/CosyVoice2-0.5B']
const OPENAI_TTS_VOICE_HINTS = ['alloy', 'nova', 'shimmer', 'echo', 'fable', 'onyx', 'coral', 'sage']

const isOfficialDeepSeekEndpoint = (url?: string) => {
  try {
    const parsed = new URL((url || '').trim())
    return parsed.protocol === 'https:' && parsed.hostname.toLowerCase() === 'api.deepseek.com'
  } catch {
    return false
  }
}

export default function AudioStudySettings() {
  const models = useModelStore(s => s.modelList)
  const load = useModelStore(s => s.loadEnabledModels)
  const allProviders = useProviderStore(s => s.provider)
  const fetchProviders = useProviderStore(s => s.fetchProviderList)
  const [config, setConfig] = useState<AudioStudyConfig>()
  const [saving, setSaving] = useState(false)
  const [notice, setNotice] = useState('')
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
  useEffect(() => {
    void load()
    if (!allProviders.length) void fetchProviders().catch(() => undefined)
  }, [load, fetchProviders, allProviders.length])

  if (!config && !notice) return <SettingsRowsSkeleton rows={3} label="正在读取听学设置" />
  if (!config) return <div className="settings-row" role="status"><span className="settings-status">{notice}</span>
    <button type="button" className="settings-button" onClick={() => { setNotice(''); retry(n => n + 1) }}>重试</button></div>

  const providerById = new Map(allProviders.map(p => [p.id, p]))
  const providers = new Map<string, string>()
  for (const model of models) {
    const id = model.provider_id
    if (!id || providers.has(id)) continue
    const fields = model as { provider_name?: string; providerName?: string; provider?: unknown }
    const name = fields.provider_name || fields.providerName ||
      (typeof fields.provider === 'string' ? fields.provider : '')
    providers.set(id, name && name !== id ? name + ' · ' + id : id)
  }

  const hasOfficialDeepSeek = allProviders.some(
    p => p.enabled === 1 && isOfficialDeepSeekEndpoint(p.baseUrl)
  )
  const selectedProvider = config.provider_id ? providerById.get(config.provider_id) : undefined
  const selectedIsOfficialDeepSeek = Boolean(selectedProvider && isOfficialDeepSeekEndpoint(selectedProvider.baseUrl))
  const showProviderRow = config.provider_mode === 'auto' || config.provider_mode === 'openai_compatible'
  const required = config.provider_mode === 'openai_compatible'
  const effectiveEngine: 'system' | 'deepseek' | 'openai_compatible' =
    config.provider_mode === 'deepseek'
      ? 'deepseek'
      : config.provider_mode === 'system'
        ? 'system'
        : config.provider_mode === 'auto'
          ? (!config.provider_id ? 'system' : selectedIsOfficialDeepSeek ? 'deepseek' : 'openai_compatible')
          : 'openai_compatible'

  const officialDeepSeekInOpenAiCompat = config.provider_mode === 'openai_compatible' && selectedIsOfficialDeepSeek
  const missing = showProviderRow && (config.provider_id ? !providers.has(config.provider_id) : required)

  const edit = (patch: Partial<AudioStudyConfig>) => {
    setConfig({ ...config, ...patch })
    setNotice('')
  }

  async function save() {
    if (!config || saving || missing || officialDeepSeekInOpenAiCompat) return
    setSaving(true)
    setNotice('保存中…')
    try {
      await updateAudioStudyConfig({
        provider_mode: config.provider_mode,
        provider_id: config.provider_mode === 'deepseek' || config.provider_mode === 'system'
          ? null
          : (config.provider_id || null),
        tts_model: config.tts_model.trim() || 'tts-1',
        voice: effectiveEngine === 'deepseek'
          ? (config.voice === 'tide' ? 'tide' : 'stella')
          : (config.voice.trim() || 'alloy'),
        default_mode: config.default_mode,
        speed: config.speed,
      })
      setNotice('已保存')
    } catch { setNotice('保存失败，请重试') }
    finally { setSaving(false) }
  }

  const options = Array.from(providers, ([value, label]) => ({ value, label })).filter(item => {
    if (config.provider_mode !== 'openai_compatible') return true
    if (item.value === config.provider_id) return true
    const meta = providerById.get(item.value)
    return !meta || !isOfficialDeepSeekEndpoint(meta.baseUrl)
  })

  const sourceHint = config.provider_mode === 'deepseek'
    ? (hasOfficialDeepSeek
        ? '自动复用「模型与 API」中的官方 DeepSeek 密钥'
        : <>请先在 <Link className="settings-link" to="/settings/model">模型与 API →</Link> 启用官方 DeepSeek</>)
    : config.provider_mode === 'system'
      ? '使用本机系统语音离线朗读，无需配置模型与密钥'
      : config.provider_mode === 'auto'
        ? (!config.provider_id
            ? '当前走本机免费系统语音；指定供应商后优先云端合成'
            : selectedIsOfficialDeepSeek
              ? '已选官方 DeepSeek，将自动调用官方语音接口'
              : '优先调用所选云端语音，失败时自动回退系统语音')
        : '调用所选服务商的 /audio/speech 接口，需服务商支持 TTS'

  const providerHint = officialDeepSeekInOpenAiCompat
    ? '官方 DeepSeek 请在上方切换为「DeepSeek 语音 · 官方 API」'
    : missing
      ? '请先启用并选择支持 TTS 的供应商'
      : '云端合成可能产生费用'

  const canSave = !saving
    && !missing
    && !officialDeepSeekInOpenAiCompat
    && (effectiveEngine !== 'openai_compatible' || (Boolean(config.tts_model.trim()) && Boolean(config.voice.trim())))

  return <>
    <div className="settings-row">
      <div>
        <h2>语音来源</h2>
        <p>{sourceHint}</p>
      </div>
      <ChoiceSelect label="语音来源" disabled={saving} value={config.provider_mode}
        onChange={value => {
          const mode = value as AudioStudyConfig['provider_mode']
          if (mode === 'deepseek') {
            edit({ provider_mode: mode, voice: config.voice === 'tide' ? 'tide' : 'stella' })
          } else if (mode === 'openai_compatible') {
            edit({
              provider_mode: mode,
              ...(selectedIsOfficialDeepSeek ? { provider_id: null } : {}),
              ...(config.voice === 'stella' || config.voice === 'tide' ? { voice: 'alloy' } : {}),
            })
          } else {
            edit({ provider_mode: mode })
          }
        }}
        options={[
          { value: 'auto', label: '自动 · 云端优先，系统兜底' },
          { value: 'deepseek', label: 'DeepSeek 语音 · 官方 API' },
          { value: 'system', label: '本地系统语音 · 免费' },
          { value: 'openai_compatible', label: 'OpenAI 兼容 /audio/speech' },
        ]} />
    </div>
    {showProviderRow && (
      <div className="settings-row">
        <div>
          <h2>语音供应商</h2>
          <p>{providerHint}</p>
        </div>
        <ChoiceSelect label="语音供应商" disabled={saving} value={config.provider_id || ':none:'}
          options={[{ value: ':none:', label: required ? '选择供应商' : '不指定 · 系统语音' }, ...options]}
          onChange={value => {
            const nextId = value === ':none:' ? null : value
            const nextMeta = nextId ? providerById.get(nextId) : undefined
            const nextIsDeepSeek = Boolean(nextMeta && isOfficialDeepSeekEndpoint(nextMeta.baseUrl))
            edit(nextIsDeepSeek
              ? { provider_id: nextId, voice: config.voice === 'tide' ? 'tide' : 'stella' }
              : { provider_id: nextId })
          }} />
      </div>
    )}
    <div className="settings-row">
      <div><h2>默认听学模式</h2><p>播客改写可能调用云端模型</p></div>
      <ChoiceSelect label="默认听学模式" value={config.default_mode} disabled={saving}
        onChange={value => edit({ default_mode: value as AudioStudyConfig['default_mode'] })}
        options={[{ value: 'quick', label: '极速朗读' }, { value: 'podcast', label: '复盘播客' }]} />
    </div>
    {effectiveEngine === 'openai_compatible' && (
      <div className="settings-row">
        <div>
          <h2>TTS 模型</h2>
          <p>常见：tts-1、tts-1-hd、gpt-4o-mini-tts</p>
        </div>
        <input aria-label="TTS 模型" className="settings-inline-input" list="audio-study-tts-models"
          placeholder="tts-1" disabled={saving} value={config.tts_model}
          onChange={e => edit({ tts_model: e.target.value })} />
        <datalist id="audio-study-tts-models">
          {OPENAI_TTS_MODEL_HINTS.map(model => <option key={model} value={model} />)}
        </datalist>
      </div>
    )}
    {effectiveEngine === 'deepseek' && (
      <div className="settings-row">
        <div><h2>音色</h2><p>播放时可在播放器内调节倍速</p></div>
        <ChoiceSelect label="DeepSeek 音色" disabled={saving} value={config.voice === 'tide' ? 'tide' : 'stella'}
          onChange={voice => edit({ voice })}
          options={[
            { value: 'stella', label: 'Stella · 女声（默认）' },
            { value: 'tide', label: 'Tide · 男声' },
          ]} />
      </div>
    )}
    {effectiveEngine === 'openai_compatible' && (
      <div className="settings-row">
        <div>
          <h2>音色</h2>
          <p>常见：alloy、nova、shimmer，可填服务商自定义音色</p>
        </div>
        <input aria-label="音色" className="settings-inline-input" list="audio-study-voices"
          placeholder="alloy" value={config.voice} disabled={saving}
          onChange={e => edit({ voice: e.target.value })} />
        <datalist id="audio-study-voices">
          {OPENAI_TTS_VOICE_HINTS.map(v => <option key={v} value={v} />)}
        </datalist>
      </div>
    )}
    {effectiveEngine !== 'deepseek' && (
      <div className="settings-row">
        <div><h2>合成语速</h2></div>
        <ChoiceSelect label="合成语速" value={String(config.speed)} disabled={saving}
          options={Array.from(new Set([0.85, 1, 1.15, 1.3, config.speed]), v => ({ value: String(v), label: (v === 1 ? '1.0' : v) + 'x' }))}
          onChange={value => edit({ speed: Number(value) })} />
      </div>
    )}
    <div className="settings-row"><span className="settings-status" role="status">{notice}</span>
      <button type="button" className="settings-button is-primary"
        disabled={!canSave}
        onClick={() => void save()}>保存听学设置</button>
    </div>
  </>
}
