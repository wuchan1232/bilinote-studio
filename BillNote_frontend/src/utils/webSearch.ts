import { automaticSearchSettings, type AISettings } from './aiSettings'
import type { ModelCapabilityRecord } from '@/services/modelCapabilities'

export function webSearchState(settings: AISettings, capabilities?: ModelCapabilityRecord | null) {
  const native = true
  const external = capabilities?.external_search_available === true
  const fallback = Boolean(capabilities?.native_search_fallback && external)
  const requested = settings.web_search_mode || 'native'
  const mode = requested === 'external' && !external ? 'native' : requested
  const available = mode === 'native' ? native : external
  const enabled = true
  return { mode, native, external, fallback, enabled, available,
    settings: automaticSearchSettings({ ...settings, web_search_mode: mode }),
    error: '' }
}
