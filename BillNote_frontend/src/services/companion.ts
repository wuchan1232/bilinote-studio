import request from '@/utils/request'

interface Network {
  ip: string
  kind: string
  label: string
}
export interface CompanionConfig {
  enabled: boolean
  token: string
  bind_host: string
  port: number
  updated_at: string
  running: boolean
  status: { running: boolean; host: string; port: number; error: string }
  interfaces: Network[]
  pairing_url: string
  urls: Array<Network & { api_base: string; url: string }>
}

const silent = { suppressToast: true }
export const getCompanionConfig = () => request.get<never, CompanionConfig>('/companion/config', silent)
export const updateCompanionConfig = (changes: Partial<Pick<CompanionConfig, 'enabled' | 'bind_host' | 'port'>>) =>
  request.put<never, CompanionConfig>('/companion/config', changes, silent)
export const rotateCompanionToken = () => request.post<never, CompanionConfig>('/companion/rotate', {}, silent)
