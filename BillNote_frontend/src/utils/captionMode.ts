export type CaptionMode = 'original' | 'bilingual' | 'translated'

export const CAPTION_MODES: { value: CaptionMode; label: string }[] = [
  { value: 'original', label: '原文' },
  { value: 'bilingual', label: '双语' },
  { value: 'translated', label: '译文' },
]
const MODE_KEY = 'bilinote-transcript-caption-mode'

export function readCaptionMode(): CaptionMode {
  try {
    const saved = localStorage.getItem(MODE_KEY)
    return CAPTION_MODES.find(item => item.value === saved)?.value || 'bilingual'
  } catch {
    return 'bilingual'
  }
}

export function saveCaptionMode(mode: CaptionMode) {
  try { localStorage.setItem(MODE_KEY, mode) } catch { /* 存储受限时只在本次有效 */ }
}
