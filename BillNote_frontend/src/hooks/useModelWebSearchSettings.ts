import { useEffect, useMemo } from 'react'
import { modelSearchKey, useModelWebSearchStore } from '@/store/modelWebSearchStore'
import type { PurposeModelSelection } from '@/store/purposeModelStore'
import type { AISettings } from '@/utils/aiSettings'

export function useModelWebSearchSettings(
  model: PurposeModelSelection | null | undefined,
  settings: AISettings,
  ready = true,
  externalAvailable?: boolean,
  nativeFallback?: boolean,
): AISettings {
  const key = modelSearchKey(model?.provider_id, model?.model_name)
  const remembered = useModelWebSearchStore(state => key ? state.modes[key] : undefined)
  const defaultMode = externalAvailable === false ? 'native' : nativeFallback ? 'external' : 'native'
  useEffect(() => {
    if (!ready || !key || !model || externalAvailable === undefined) return
    if (nativeFallback && externalAvailable === true) {
      if (remembered !== 'external') {
        useModelWebSearchStore.getState().setMode(model.provider_id, model.model_name, 'external')
      }
      return
    }
    useModelWebSearchStore.getState().initializeMode(model.provider_id, model.model_name, defaultMode)
  }, [ready, key, model, defaultMode, externalAvailable, nativeFallback, remembered])
  let effectiveMode = remembered ?? defaultMode
  if (nativeFallback && externalAvailable === true) effectiveMode = 'external'
  if (effectiveMode === 'external' && externalAvailable === false) effectiveMode = 'native'
  return useMemo(() => ({ ...settings, web_search: true, web_search_mode: effectiveMode }), [settings, effectiveMode])
}
