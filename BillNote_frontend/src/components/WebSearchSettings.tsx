import { useEffect, useState } from 'react'
import ChoiceSelect from '@/components/ChoiceSelect'
import request from '@/utils/request'
import { capabilityErrorMessage } from '@/services/modelCapabilities'
import TavilyUsage from '@/components/TavilyUsage'
import './web-search-settings.css'

type SearchProvider = 'deepseek' | 'tavily' | 'searxng'
interface Profile { base_url: string; api_key: string }
interface Settings {
  enabled: boolean
  provider: SearchProvider
  base_url: string
  api_key: string
  profiles: Record<SearchProvider, Profile>
  ready?: boolean
  provider_ready?: Record<SearchProvider, boolean>
  deepseek_inherited?: boolean
}
const names: Record<SearchProvider, string> = { deepseek: 'DeepSeek Search', tavily: 'Tavily', searxng: 'SearXNG' }
const emptyProfiles = (): Record<SearchProvider, Profile> => ({
  deepseek: { base_url: 'https://api.deepseek.com/v1/tools/search', api_key: '' },
  tavily: { base_url: 'https://api.tavily.com', api_key: '' },
  searxng: { base_url: '', api_key: '' },
})
const normalize = (saved: Settings): Settings => {
  const provider = saved.provider || 'searxng'
  const base = emptyProfiles()
  const incoming = saved.profiles || { [provider]: { base_url: saved.base_url, api_key: saved.api_key } }
  return { ...saved, provider, profiles: { ...base, ...incoming } }
}

const missingHint = (provider: SearchProvider, settings: Settings | null) => {
  if (provider === 'deepseek') return settings?.deepseek_inherited ? '已就绪' : '待配置官方 DeepSeek 密钥'
  if (provider === 'tavily') return '待填写 API Key'
  return '待填写服务地址'
}

export default function WebSearchSettings() {
  const [settings, setSettings] = useState<Settings | null>(null)
  const [drafts, setDrafts] = useState(emptyProfiles)
  const [selected, setSelected] = useState<SearchProvider>('deepseek')
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [usageRevision, setUsageRevision] = useState(0)
  const profile = drafts[selected]
  const savedProfile = settings?.profiles[selected]
  const dirty = !!savedProfile && (profile.base_url !== savedProfile.base_url || profile.api_key !== savedProfile.api_key)
  const current = selected === settings?.provider
  const tavily = selected === 'tavily'
  const deepseek = selected === 'deepseek'
  const disabled = loading || busy || !settings
  const activeReady = Boolean(settings?.ready)

  useEffect(() => {
    let active = true
    void request.get('/web_search/settings', { suppressToast: true }).then(result => {
      if (!active) return
      const saved = normalize(result as unknown as Settings)
      setSettings(saved)
      setDrafts(saved.profiles)
      setSelected(saved.provider)
    }).catch(error => { if (active) setMessage(capabilityErrorMessage(error)) })
      .finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [])

  const notify = (saved: Settings) => {
    setUsageRevision(value => value + 1)
    setSettings(saved)
    window.dispatchEvent(new Event('bilinote-capabilities-updated'))
  }

  const saveAndActivate = () => {
    const provider = selected
    setBusy(true)
    setMessage('')
    void request.put('/web_search/settings', {
      enabled: true,
      provider,
      base_url: drafts[provider].base_url,
      api_key: drafts[provider].api_key,
    }, { suppressToast: true }).then(result => {
      const saved = normalize(result as unknown as Settings)
      notify(saved)
      setDrafts(previous => ({ ...previous, [provider]: saved.profiles[provider] }))
      setMessage(`已启用 ${names[provider]}`)
    }).catch(error => setMessage(capabilityErrorMessage(error))).finally(() => setBusy(false))
  }

  const edit = (change: Partial<Profile>) => {
    setDrafts(previous => ({ ...previous, [selected]: { ...previous[selected], ...change } }))
    setMessage('')
  }

  const summaryStatus = !settings
    ? '读取中…'
    : activeReady
      ? `${names[settings.provider]} · 已就绪`
      : `${names[settings.provider]} · ${missingHint(settings.provider, settings)}`

  return <div className="search-settings">
    <details className="settings-search-advanced">
      <summary>
        外部检索服务
        <span className="search-settings-state">{summaryStatus}</span>
      </summary>
      {settings && tavily && <TavilyUsage key={usageRevision} configured={!!settings.profiles.tavily.api_key} />}
      <form autoComplete="off" onSubmit={event => { event.preventDefault(); saveAndActivate() }}>
        <fieldset disabled={disabled}>
          <div className="settings-row search-settings-option">
            <span>检索服务</span>
            <ChoiceSelect label="检索服务" className="settings-fixed-control" value={selected} onChange={provider => { setSelected(provider as SearchProvider); setMessage('') }} disabled={disabled}
              options={(['deepseek', 'tavily', 'searxng'] as SearchProvider[]).map(provider => ({ value: provider, label: names[provider] }))} />
          </div>
          {!tavily && !deepseek && <div className="settings-field">
            <label htmlFor="search-service-url">检索服务地址</label>
            <input id="search-service-url" name="external-search-endpoint" type="url" autoComplete="off" placeholder="https://search.example.com" value={profile.base_url} onChange={event => edit({ base_url: event.target.value })} />
            <small>SearXNG 需启用 JSON；搜索问题会发送到当前服务。</small>
          </div>}
          <div className="settings-field">
            <label htmlFor="search-service-key">{tavily ? 'Tavily API Key' : deepseek ? 'DeepSeek API Key（可选）' : '访问令牌（可选）'}</label>
            <input id="search-service-key" name="external-search-access-token" type="password" autoComplete="new-password" required={tavily} placeholder={tavily ? 'tvly-…' : deepseek ? (settings?.deepseek_inherited ? '留空自动复用已启用的 DeepSeek 官方密钥' : 'sk-…（或先启用 DeepSeek 官方服务商）') : 'Bearer 令牌（如需要）'} value={profile.api_key} onChange={event => edit({ api_key: event.target.value })} />
            {deepseek && <small>{settings?.deepseek_inherited ? '已检测到官方 DeepSeek 密钥，留空即可直接使用。' : '留空将自动复用「模型与 API」中的官方 DeepSeek 密钥。'}</small>}
          </div>
          {tavily && <p className="settings-footnote search-settings-cost">基础搜索每次 1 点；读取网页不消耗 Tavily 点数。<a className="settings-link" href="https://app.tavily.com" target="_blank" rel="noopener noreferrer">获取 API Key ↗</a><br />每月 1,000 免费点数，以账户实际额度为准。</p>}
          <div className="search-settings-actions">
            <button type="submit" className="settings-button is-primary" disabled={disabled || (current && !dirty && activeReady)}>
              {current && !dirty && activeReady ? '当前已启用' : dirty ? '保存并启用' : '启用此服务'}
            </button>
            {dirty && <span className="search-settings-unsaved">未保存</span>}
          </div>
        </fieldset>
      </form>
    </details>
    {message && <p className="search-settings-message" role="status">{message}</p>}
  </div>
}
