import request from '@/utils/request'

export interface McpConfig {
  allow_enqueue: boolean
  updated_at: string
  client_config_json: string
  tools: Array<{ name: string; description: string }>
}

export const getMcpConfig = () => request.get<never, McpConfig>('/mcp/config', { suppressToast: true })

export const updateMcpConfig = (settings: { allow_enqueue: boolean }) =>
  request.put<never, McpConfig>('/mcp/config', { allow_enqueue: settings.allow_enqueue }, { suppressToast: true })
