import type { IProvider } from '@/types'

export type ProviderProtocolName = 'openai-chat' | 'openai-responses' | 'anthropic' | 'gemini'

export interface RawProviderPayload {
  id: string | number
  name: string
  logo: string
  api_key: string
  api_key_configured?: boolean
  api_key_decryption_failed?: boolean
  base_url: string
  type: string
  enabled: number
  protocol?: string
}

export interface ProviderUpdatePatch {
  id: string
  name?: string
  apiKey?: string
  apiKeyTouched?: boolean
  baseUrl?: string
  logo?: string
  type?: string
  enabled?: number
  protocol?: ProviderProtocolName
}

export interface ProviderFormSnapshot {
  name: string
  apiKey: string
  baseUrl: string
  type: string
  protocol: ProviderProtocolName
}

export type ProviderFieldDraft = Partial<ProviderFormSnapshot>

const VALID_PROTOCOLS = new Set<ProviderProtocolName>([
  'openai-chat',
  'openai-responses',
  'anthropic',
  'gemini',
])

export function normalizeProviderProtocol(value?: string): ProviderProtocolName | undefined {
  return value && VALID_PROTOCOLS.has(value as ProviderProtocolName)
    ? (value as ProviderProtocolName)
    : undefined
}

export function normalizeRawProvider(item: RawProviderPayload): IProvider {
  const apiKey = typeof item.api_key === 'string' ? item.api_key : ''
  return {
    id: String(item.id),
    name: item.name,
    logo: item.logo,
    apiKey,
    apiKeyConfigured: typeof item.api_key_configured === 'boolean' ? item.api_key_configured : Boolean(apiKey),
    apiKeyDecryptionFailed: typeof item.api_key_decryption_failed === 'boolean' ? item.api_key_decryption_failed : undefined,
    baseUrl: item.base_url,
    type: item.type,
    enabled: item.enabled,
    protocol: normalizeProviderProtocol(item.protocol),
  }
}

export function assertMatchingProviderRecord(expectedId: string, item: IProvider): IProvider {
  if (String(item.id) !== String(expectedId)) {
    throw new Error('服务商信息不匹配，请刷新后重试')
  }
  return item
}

export function resolveEffectiveProviderProtocol(
  refreshedProtocol: ProviderProtocolName | undefined,
  submittedProtocol: ProviderProtocolName | undefined,
  fallbackProtocol: ProviderProtocolName,
): ProviderProtocolName {
  return refreshedProtocol || submittedProtocol || fallbackProtocol
}

export async function saveProviderWithReadbackVerification(params: {
  id: string
  patch: ProviderUpdatePatch
  previousFailed: boolean
  updateProvider: (patch: ProviderUpdatePatch) => Promise<void>
  loadProvider: (id: string) => Promise<IProvider>
  resolveFallbackProtocol: (refreshed: IProvider) => ProviderProtocolName
  commitVerified: (refreshed: IProvider, effectiveProtocol: ProviderProtocolName) => void
}): Promise<{
  verified: boolean
  apiKeyDecryptionFailed: boolean
  refreshed: IProvider | null
  effectiveProtocol?: ProviderProtocolName
}> {
  await params.updateProvider(params.patch)
  let refreshed: IProvider | null = null
  try {
    refreshed = assertMatchingProviderRecord(params.id, await params.loadProvider(params.id))
  } catch {
    refreshed = null
  }
  const recovery = resolveProviderRecoveryAfterSave(params.previousFailed, refreshed, params.id)
  if (!recovery.verified || !refreshed) {
    return {
      verified: false,
      apiKeyDecryptionFailed: recovery.apiKeyDecryptionFailed,
      refreshed: null,
    }
  }
  const effectiveProtocol = resolveEffectiveProviderProtocol(
    refreshed.protocol,
    params.patch.protocol,
    params.resolveFallbackProtocol(refreshed),
  )
  params.commitVerified(refreshed, effectiveProtocol)
  return {
    verified: true,
    apiKeyDecryptionFailed: recovery.apiKeyDecryptionFailed,
    refreshed,
    effectiveProtocol,
  }
}

/**
 * Only send `api_key` when the user explicitly entered a non-empty, unmasked secret.
 * Blank, untouched, or masked (`*`) values omit `api_key` so existing encrypted DB ciphertext stays intact.
 */
export function shouldSubmitProviderApiKey(apiKey: string | undefined, touched = true): boolean {
  if (!touched || typeof apiKey !== 'string') return false
  const trimmed = apiKey.trim()
  if (!trimmed || trimmed.includes('*')) return false
  return true
}

export function buildProviderUpdatePayload(patch: ProviderUpdatePatch): Record<string, unknown> {
  const payload: Record<string, unknown> = { id: patch.id }
  if (patch.name !== undefined) payload.name = patch.name
  if (patch.baseUrl !== undefined) payload.base_url = patch.baseUrl
  if (patch.logo !== undefined) payload.logo = patch.logo
  if (patch.type !== undefined) payload.type = patch.type
  if (patch.enabled !== undefined) payload.enabled = patch.enabled
  if (patch.protocol !== undefined) payload.protocol = patch.protocol
  if (shouldSubmitProviderApiKey(patch.apiKey, patch.apiKeyTouched ?? true)) {
    payload.api_key = patch.apiKey!.trim()
  }
  return payload
}

export function buildProviderEditPatch(
  id: string,
  current: ProviderFormSnapshot,
  baseline: ProviderFormSnapshot | null | undefined,
): {
  patch: ProviderUpdatePatch
  payload: Record<string, unknown>
  hasChanges: boolean
  attemptedKeyUpdate: boolean
} {
  const patch: ProviderUpdatePatch = { id }
  if (!baseline || current.name !== baseline.name) patch.name = current.name
  if (!baseline || current.baseUrl !== baseline.baseUrl) patch.baseUrl = current.baseUrl
  if (!baseline || current.type !== baseline.type) patch.type = current.type
  if (!baseline || current.protocol !== baseline.protocol) patch.protocol = current.protocol
  const apiKeyTouched = !baseline || current.apiKey !== baseline.apiKey
  const attemptedKeyUpdate = shouldSubmitProviderApiKey(current.apiKey, apiKeyTouched)
  if (attemptedKeyUpdate) {
    patch.apiKey = current.apiKey
    patch.apiKeyTouched = true
  }
  const payload = buildProviderUpdatePayload(patch)
  const hasChanges = Object.keys(payload).some(field => field !== 'id')
  return { patch, payload, hasChanges, attemptedKeyUpdate }
}

export function resolveProviderRecoveryAfterSave(
  previousFailed: boolean,
  readback: Pick<IProvider, 'id' | 'apiKeyDecryptionFailed'> | null | undefined,
  expectedId?: string,
): { apiKeyDecryptionFailed: boolean; verified: boolean } {
  const idMatches = !expectedId || (readback?.id !== undefined && String(readback.id) === String(expectedId))
  if (readback && idMatches && typeof readback.apiKeyDecryptionFailed === 'boolean') {
    return { apiKeyDecryptionFailed: readback.apiKeyDecryptionFailed, verified: true }
  }
  return { apiKeyDecryptionFailed: previousFailed, verified: false }
}

/**
 * When reopening the provider edit form, preserve a known `true` failure state from the list
 * if the detail response omits `api_key_decryption_failed` or returns a mismatched ID.
 */
export function resolveProviderDecryptionFailedOnLoad(
  detail: Pick<IProvider, 'id' | 'apiKeyDecryptionFailed'> | null | undefined,
  cachedFromList: Pick<IProvider, 'id' | 'apiKeyDecryptionFailed'> | null | undefined,
  expectedId?: string,
): boolean {
  const detailIdMatches = !expectedId || (detail?.id !== undefined && String(detail.id) === String(expectedId))
  if (detail && detailIdMatches && typeof detail.apiKeyDecryptionFailed === 'boolean') {
    return detail.apiKeyDecryptionFailed
  }
  const cachedIdMatches = !expectedId || (cachedFromList?.id !== undefined && String(cachedFromList.id) === String(expectedId))
  return Boolean(cachedFromList && cachedIdMatches && cachedFromList.apiKeyDecryptionFailed === true)
}

export function isProviderOnlineActionsBlocked(
  provider: Pick<IProvider, 'apiKeyDecryptionFailed'> | null | undefined,
): boolean {
  return provider?.apiKeyDecryptionFailed === true
}

/**
 * Preserve a known `apiKeyDecryptionFailed: true` state when a subsequent list refresh
 * omits the decryption flag (`undefined`) so card badges never clear prematurely.
 */
export function mergeProvidersPreservingRecovery(
  previous: readonly IProvider[],
  next: readonly IProvider[],
): IProvider[] {
  const failedIds = new Set(
    previous.filter(item => item.apiKeyDecryptionFailed === true).map(item => String(item.id)),
  )
  if (!failedIds.size) return [...next]
  return next.map(item => {
    if (item.apiKeyDecryptionFailed === undefined && failedIds.has(String(item.id))) {
      return { ...item, apiKeyDecryptionFailed: true }
    }
    return item
  })
}

export function applyProviderFieldDraft(
  baseline: ProviderFormSnapshot,
  fieldDraft: ProviderFieldDraft | null | undefined,
): ProviderFormSnapshot {
  if (!fieldDraft) return { ...baseline }
  return {
    name: fieldDraft.name ?? baseline.name,
    apiKey: fieldDraft.apiKey ?? baseline.apiKey,
    baseUrl: fieldDraft.baseUrl ?? baseline.baseUrl,
    type: fieldDraft.type ?? baseline.type,
    protocol: fieldDraft.protocol ?? baseline.protocol,
  }
}

export function updateProviderFieldDraft<K extends keyof ProviderFormSnapshot>(
  currentDraft: ProviderFieldDraft | undefined,
  field: K,
  value: ProviderFormSnapshot[K],
  baseline: ProviderFormSnapshot | null | undefined,
): ProviderFieldDraft | null {
  const next: ProviderFieldDraft = { ...(currentDraft || {}) }
  if (baseline && value === baseline[field]) {
    delete next[field]
  } else {
    next[field] = value
  }
  return Object.keys(next).length > 0 ? next : null
}
