import { create } from 'zustand'
import type { IProvider } from '@/types'
import { addProvider, deleteProviderById, getProviderById, getProviderList, updateProviderById } from '@/services/model'
import { useProviderProtocolStore } from '@/store/providerProtocolStore'
import {
  assertMatchingProviderRecord,
  buildProviderUpdatePayload,
  mergeProvidersPreservingRecovery,
  normalizeRawProvider,
  type ProviderUpdatePatch,
  type RawProviderPayload,
} from '@/utils/providerRecovery'

interface ProviderStore {
  provider: IProvider[]
  setProvider: (provider: IProvider) => void
  setAllProviders: (providers: IProvider[]) => void
  getProviderById: (id: string | number) => IProvider | undefined
  getProviderList: () => IProvider[]
  fetchProviderList: () => Promise<void>
  loadProviderById: (id: string, options?: { syncProtocol?: boolean; requireMatchingId?: boolean }) => Promise<IProvider>
  addNewProvider: (provider: Partial<IProvider>) => Promise<string>
  updateProvider: (provider: ProviderUpdatePatch, options?: { skipListRefresh?: boolean }) => Promise<void>
  deleteProvider: (id: string) => Promise<void>
}

const syncProtocols = (items: IProvider[]) => {
  const setProtocol = useProviderProtocolStore.getState().setProtocol
  for (const item of items) {
    if (item.protocol) setProtocol(item.id, item.protocol)
  }
}

export const useProviderStore = create<ProviderStore>((set, get) => ({
  provider: [],
  setProvider: provider => set(state => ({ provider: state.provider.some(item => item.id === provider.id) ? state.provider.map(item => item.id === provider.id ? provider : item) : [...state.provider, provider] })),
  setAllProviders: provider => set({ provider }),
  getProviderById: id => get().provider.find(provider => String(provider.id) === String(id)),
  getProviderList: () => get().provider,
  fetchProviderList: async () => {
    const list = await getProviderList() as unknown as RawProviderPayload[]
    const normalized = list.map(normalizeRawProvider)
    syncProtocols(normalized)
    set(state => ({ provider: mergeProvidersPreservingRecovery(state.provider, normalized) }))
  },
  loadProviderById: async (id, options) => {
    const item = normalizeRawProvider(await getProviderById(id) as unknown as RawProviderPayload)
    if (options?.requireMatchingId) {
      assertMatchingProviderRecord(id, item)
    }
    if (options?.syncProtocol !== false && item.protocol && String(item.id) === String(id)) {
      useProviderProtocolStore.getState().setProtocol(item.id, item.protocol)
    }
    return item
  },
  addNewProvider: async provider => {
    const result = await addProvider({
      ...provider,
      api_key: provider.apiKey || '',
      base_url: provider.baseUrl,
      protocol: provider.protocol,
    }) as unknown as string | { id: string }
    await get().fetchProviderList()
    const id = typeof result === 'string' ? result : result?.id
    if (!id) throw new Error('服务商已保存，但返回的标识为空，请刷新列表。')
    return String(id)
  },
  updateProvider: async (provider, options) => {
    await updateProviderById(buildProviderUpdatePayload(provider))
    if (!options?.skipListRefresh) {
      await get().fetchProviderList()
    }
  },
  deleteProvider: async id => {
    await deleteProviderById(id)
    await get().fetchProviderList()
  },
}))
