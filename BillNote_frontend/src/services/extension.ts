import request from '@/utils/request'

export interface NativeHostStatus {
  supported: boolean
  registered: boolean
  chrome_registered: boolean
  edge_registered: boolean
  manifest_path?: string
  host_name: string
  official_extension_id: string
}

export interface ExtensionPairingConfig {
  enabled: boolean
  token: string
  allowed_extension_ids: string[]
  api_base_hint?: string
  updated_at?: string
  native_host?: NativeHostStatus
}

export interface UpdateExtensionPairingPayload {
  enabled?: boolean
  allowed_extension_ids?: string[]
}

const EXTENSION_ID_RE = /^[a-p]{32}$/

export function normalizeExtensionIdInput(raw: string): { ids: string[]; invalid: string[] } {
  const tokens = raw
    .split(/[\s,;，；]+/)
    .map(item => item.trim())
    .filter(Boolean)

  const ids: string[] = []
  const invalid: string[] = []
  const seen = new Set<string>()

  for (const token of tokens) {
    let cleaned = token.toLowerCase()
    const match = cleaned.match(/^chrome-extension:\/\/([a-p]{32})(?:\/.*)?$/)
    if (match) {
      cleaned = match[1]
    }
    if (!EXTENSION_ID_RE.test(cleaned)) {
      invalid.push(token)
      continue
    }
    if (!seen.has(cleaned)) {
      seen.add(cleaned)
      ids.push(cleaned)
    }
  }
  return { ids, invalid }
}

export const getExtensionPairing = () =>
  request.get('/extension/pairing', { suppressToast: true }) as unknown as Promise<ExtensionPairingConfig>

export const updateExtensionPairing = (payload: UpdateExtensionPairingPayload) =>
  request.put('/extension/pairing', payload, { suppressToast: true }) as unknown as Promise<ExtensionPairingConfig>

export const rotateExtensionPairingToken = () =>
  request.post('/extension/pairing/rotate', undefined, { suppressToast: true }) as unknown as Promise<ExtensionPairingConfig>

export const registerExtensionNativeHost = () =>
  request.post('/extension/native-host/register', undefined, { suppressToast: true }) as unknown as Promise<ExtensionPairingConfig>

export const unregisterExtensionNativeHost = () =>
  request.post('/extension/native-host/unregister', undefined, { suppressToast: true }) as unknown as Promise<ExtensionPairingConfig>
