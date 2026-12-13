// 导出到 Obsidian 库 / Anki 时记住的设置（只存在本机浏览器存储里）。

export const INTEGRATION_SETTINGS_STORAGE_KEY = 'bilinote-export-integrations-v1'

export interface IntegrationSettings {
  obsidianVaultPath: string
  obsidianSubfolder: string
  ankiDeck: string
}

export const DEFAULT_INTEGRATION_SETTINGS: IntegrationSettings = {
  obsidianVaultPath: '',
  obsidianSubfolder: 'BiliNote',
  ankiDeck: 'BiliNote',
}

interface SettingsStorage {
  getItem(key: string): string | null
  setItem(key: string, value: string): void
}

function browserStorage(): SettingsStorage | null {
  try {
    return typeof window !== 'undefined' && window.localStorage ? window.localStorage : null
  } catch {
    return null
  }
}

function text(value: unknown, fallback: string, maxLength: number): string {
  return typeof value === 'string' ? value.slice(0, maxLength) : fallback
}

export function normalizeIntegrationSettings(raw: unknown): IntegrationSettings {
  const source = raw && typeof raw === 'object' ? raw as Record<string, unknown> : {}
  return {
    obsidianVaultPath: text(source.obsidianVaultPath, DEFAULT_INTEGRATION_SETTINGS.obsidianVaultPath, 1024),
    obsidianSubfolder: text(source.obsidianSubfolder, DEFAULT_INTEGRATION_SETTINGS.obsidianSubfolder, 200),
    ankiDeck: text(source.ankiDeck, DEFAULT_INTEGRATION_SETTINGS.ankiDeck, 200),
  }
}

export function readIntegrationSettings(storage: SettingsStorage | null = browserStorage()): IntegrationSettings {
  if (!storage) return { ...DEFAULT_INTEGRATION_SETTINGS }
  try {
    const raw = storage.getItem(INTEGRATION_SETTINGS_STORAGE_KEY)
    return normalizeIntegrationSettings(raw ? JSON.parse(raw) : null)
  } catch {
    return { ...DEFAULT_INTEGRATION_SETTINGS }
  }
}

export function writeIntegrationSettings(
  settings: IntegrationSettings,
  storage: SettingsStorage | null = browserStorage(),
): void {
  if (!storage) return
  try {
    storage.setItem(INTEGRATION_SETTINGS_STORAGE_KEY, JSON.stringify(normalizeIntegrationSettings(settings)))
  } catch {
    // 存储不可用时仅本次有效
  }
}

/** 推送结果的一句话总结。 */
export function describeAnkiPush(result: { added: number; duplicates: number; failed: number; deck: string }): string {
  const parts = [`已推送 ${result.added} 张到「${result.deck}」`]
  if (result.duplicates > 0) parts.push(`${result.duplicates} 张已存在，已跳过`)
  if (result.failed > 0) parts.push(`${result.failed} 张失败`)
  return parts.join('，')
}
