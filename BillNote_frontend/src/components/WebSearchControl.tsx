import ChoiceSelect from '@/components/ChoiceSelect'
import { useModelCapabilities } from '@/hooks/useModelCapabilities'
import { clearNativeSearchFallback } from '@/services/modelCapabilities'
import type { AISettings } from '@/utils/aiSettings'
import type { ProviderProtocol } from '@/store/providerProtocolStore'
import './web-search-control.css'
import { webSearchState } from '@/utils/webSearch'
import { useModelWebSearchStore, type WebSearchMode } from '@/store/modelWebSearchStore'

interface Props { value: AISettings; onChange: (value: AISettings) => void; providerId?: string; modelName?: string; protocol: ProviderProtocol; disabled?: boolean }
export default function WebSearchControl({ value, onChange, providerId, modelName, protocol, disabled }: Props) {
  const { capabilities } = useModelCapabilities(providerId, modelName, protocol)
  const { native, external, fallback, mode } = webSearchState(value, capabilities)
  const changeMode = (nextMode: string) => {
    if (!providerId || !modelName) return
    useModelWebSearchStore.getState().setMode(providerId, modelName, nextMode as WebSearchMode)
    onChange({ ...value, web_search: true, web_search_mode: nextMode as WebSearchMode })
    if (nextMode === 'native' && capabilities?.native_search_fallback) {
      void clearNativeSearchFallback(providerId, modelName, protocol)
        .then(() => window.dispatchEvent(new Event('bilinote-capabilities-updated')))
        .catch(() => undefined)
    }
  }
  return <div className="assistant-web-control">
    <ChoiceSelect
      label="联网方式"
      value={mode}
      disabled={disabled || !providerId || !modelName}
      className="assistant-web-mode"
      onChange={changeMode}
      options={[
        { value: 'native', label: '原生搜索', disabled: !native },
        { value: 'external', label: external ? '外部检索' : '外部检索（待配置）', disabled: !external },
      ]}
    />
    {fallback && mode === 'external' && <span className="assistant-web-hint" role="status">原生不可用，已自动转外部检索</span>}
  </div>
}
