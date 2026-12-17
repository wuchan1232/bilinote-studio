import { useEffect, useState } from 'react'
import { Check, ChevronRight, Plus } from 'lucide-react'
import { useNavigate } from 'react-router-dom'
import ProviderCard from '@/components/Form/modelForm/components/providerCard.tsx'
import PurposeModelPicker from '@/components/PurposeModelPicker'
import WebSearchControl from '@/components/WebSearchControl'
import WebSearchSettings from '@/components/WebSearchSettings'
import ModelContextSettings from '@/components/ModelContextSettings'
import { useProviderStore } from '@/store/providerStore'
import { usePurposeModelStore, type ModelPurpose } from '@/store/purposeModelStore'
import { fetchEnableModels } from '@/services/model'
import { isTranscriptionModel } from '@/utils/modelCapabilities'
import { useEffectiveProviderProtocol } from '@/hooks/useEffectiveProviderProtocol'
import { useModelCapabilities } from '@/hooks/useModelCapabilities'
import { useModelWebSearchSettings } from '@/hooks/useModelWebSearchSettings'
import { defaultReadingSettings, type AISettings } from '@/utils/aiSettings'
import { classifyProvider } from '@/utils/providerProfiles'
import { isQuickEdition } from '@/utils/edition'
import './api-settings.css'

const purposes: { key: ModelPurpose; name: string; hint?: string; allowFollowPrimary?: boolean }[] = [
  { key: 'generation', name: '笔记生成' },
  { key: 'reading', name: '阅读问答' },
  { key: 'organizer', name: '知识助手' },
  { key: 'translation', name: '字幕翻译', hint: '可单独选轻量模型', allowFollowPrimary: true },
]

const Provider = () => {
  const allProviders = useProviderStore(state => state.provider)
  const fetchProviderList = useProviderStore(state => state.fetchProviderList)
  const defaults = usePurposeModelStore(state => state.defaults)
  const synced = usePurposeModelStore(state => state.synced)
  const setDefault = usePurposeModelStore(state => state.setDefault)
  const syncFromServer = usePurposeModelStore(state => state.syncFromServer)
  const [savedPurpose, setSavedPurpose] = useState<ModelPurpose | null>(null)
  const [webDraft, setWebDraft] = useState<AISettings>(defaultReadingSettings)
  const navigate = useNavigate()

  useEffect(() => {
    void fetchProviderList().catch(() => undefined)
    void syncFromServer()
  }, [fetchProviderList, syncFromServer])

  useEffect(() => {
    if (!synced) return
    const autoKeys: ModelPurpose[] = isQuickEdition ? ['generation', 'reading'] : ['generation', 'reading', 'organizer']
    const missingKeys = autoKeys.filter(key => !defaults[key])
    if (!missingKeys.length) return
    let active = true
    const fill = async () => {
      try {
        const list = await fetchEnableModels()
        if (!active || !Array.isArray(list) || !list.length) return
        const enabledIds = new Set(allProviders.filter(item => item.enabled === 1).map(item => String(item.id)))
        const first = list.find(model => {
          if (!model?.model_name || isTranscriptionModel(model.model_name)) return false
          return !enabledIds.size || enabledIds.has(String(model.provider_id))
        })
        if (!first) return
        const selection = { provider_id: String(first.provider_id), model_name: first.model_name }
        const latest = usePurposeModelStore.getState().defaults
        for (const key of missingKeys) {
          if (!latest[key]) setDefault(key, selection)
        }
      } catch {
        // Ignore transient fetch errors; user can pick manually.
      }
    }
    void fill()
    const onUpdated = () => { void fill() }
    window.addEventListener('model-list-updated', onUpdated)
    return () => { active = false; window.removeEventListener('model-list-updated', onUpdated) }
  }, [synced, defaults, allProviders, setDefault])

  const readingModel = defaults.reading
  const readingProtocol = useEffectiveProviderProtocol(readingModel?.provider_id)
  const { capabilities } = useModelCapabilities(readingModel?.provider_id, readingModel?.model_name, readingProtocol)
  const resolvedWebSettings = useModelWebSearchSettings(
    readingModel,
    webDraft,
    Boolean(readingModel),
    capabilities?.external_search_available,
    capabilities?.native_search_fallback,
  )

  const providers = allProviders.filter(provider => provider.id !== 'groq')
  const kind = (provider: typeof providers[number]) => classifyProvider(provider.id, provider.baseUrl).kind
  const enabledOfficial = providers.filter(provider => kind(provider) === 'official' && provider.enabled === 1)
  const idleOfficial = providers.filter(provider => kind(provider) === 'official' && provider.enabled !== 1)
  const groups = [
    { title: '自定义连接', items: providers.filter(provider => kind(provider) === 'custom') },
    { title: '官方地址', items: enabledOfficial },
    { title: '本地连接', items: providers.filter(provider => kind(provider) === 'local') },
    { title: '未配置连接', items: providers.filter(provider => kind(provider) === 'unconfigured') },
  ]
  const list = (items: typeof providers) => <div className="api-provider-list">
    {items.map(provider => <ProviderCard key={provider.id} id={provider.id} providerName={provider.name} endpoint={provider.baseUrl} protocol={provider.protocol} />)}
  </div>

  return (
    <article className="settings-page api-settings">
      <header className="settings-page-header">
        <h1>模型与 API</h1>
      </header>

      <h2 className="settings-section-title">默认用途模型</h2>
      <section className="settings-card api-purpose-grid" aria-label="默认用途模型" data-setting-target="model-purpose-defaults">
        {purposes.filter(purpose => !isQuickEdition || purpose.key !== 'organizer').map(purpose => (
          <div className="api-purpose-cell" key={purpose.key}>
            <div className="api-purpose-head">
              <h2>{purpose.name}</h2>
              {savedPurpose === purpose.key
                ? <small className="api-saved"><Check size={12} />已保存</small>
                : purpose.hint && <span className="api-purpose-hint">{purpose.hint}</span>}
            </div>
            <PurposeModelPicker
              label={`${purpose.name}模型`}
              value={defaults[purpose.key]}
              allowFollowPrimary={purpose.allowFollowPrimary}
              followLabel="跟随主模型（默认）"
              onChange={selection => {
                setDefault(purpose.key, selection)
                setSavedPurpose(purpose.key)
              }}
            />
          </div>
        ))}
      </section>

      <div className="settings-section-header">
        <h2 className="settings-section-title">对话与联网</h2>
        <span className="settings-section-meta" title={readingModel ? `${readingModel.model_name} · 联网方式与上下文容量按默认阅读模型保存` : undefined}>
          {readingModel ? `阅读模型 · ${readingModel.model_name}` : '未选阅读模型'}
        </span>
      </div>
      <section className="settings-card" aria-label="对话与联网设置">
        <div className="api-dialogue-grid">
          <div className="api-dialogue-cell" data-setting-target="model-web-search-mode">
            <h2>联网方式</h2>
            <WebSearchControl
              value={resolvedWebSettings}
              onChange={setWebDraft}
              providerId={readingModel?.provider_id}
              modelName={readingModel?.model_name}
              protocol={readingProtocol}
              disabled={!readingModel}
            />
          </div>
          <ModelContextSettings compact providerId={readingModel?.provider_id} modelName={readingModel?.model_name} />
        </div>
        <div className="api-dialogue-divider" data-setting-target="model-external-search">
          <WebSearchSettings />
        </div>
      </section>

      <div className="settings-section-header" data-setting-target="model-providers">
        <h2 className="settings-section-title">模型服务商</h2>
        <button type="button" className="settings-button is-primary" onClick={() => navigate('/settings/model/new')}>
          <Plus size={14} strokeWidth={1.7} />添加服务商
        </button>
      </div>
      {groups.filter(group => group.items.length).map(group => <section key={group.title}>
        <h3 className="api-provider-group-title">{group.title}<span>{group.items.length}</span></h3>
        {list(group.items)}
      </section>)}
      {idleOfficial.length > 0 && <details className="api-provider-idle" open={idleOfficial.some(provider => provider.apiKeyDecryptionFailed) || (!enabledOfficial.length && providers.every(provider => kind(provider) === 'official'))}>
        <summary className="api-provider-group-title">
          <ChevronRight size={14} strokeWidth={1.85} className="api-provider-idle-chevron" aria-hidden="true" />
          未启用的官方预设<span>{idleOfficial.length}</span>
        </summary>
        {list(idleOfficial)}
      </details>}
      {!providers.length && <p className="api-empty">尚未添加模型服务商。</p>}
    </article>
  )
}

export default Provider
