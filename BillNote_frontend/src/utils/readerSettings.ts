export const READER_SETTINGS_KEY = 'bilinote-reader-settings-v1'

export function savedReaderSettings(): { fontSize: number; wide: boolean } {
  let saved: { fontSize?: number; wide?: boolean } | null = null
  try { saved = JSON.parse(localStorage.getItem(READER_SETTINGS_KEY) || 'null') } catch { /* 用默认值 */ }
  const fontSize = Number(saved?.fontSize)
  return { fontSize: [14, 16, 18, 20, 22].includes(fontSize) ? fontSize : 16, wide: saved?.wide === true }
}
