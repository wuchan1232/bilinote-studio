import { create } from 'zustand'
import type { ChatSource } from '@/services/chat'
import type { QuotePart } from '@/utils/quoteSource'

export type NavigationSource = Omit<ChatSource, 'text' | 'source_type'> & {
  text?: string
  source_type?: ChatSource['source_type']
  quote_parts?: QuotePart[]
  search_match?: { start: number; end: number; text: string }
  metadata_only?: boolean
  image_source?: { path: string; blockId?: string }
  section_id?: string
  quiz_id?: string
  annotation_id?: string
  highlight_query?: string
}
export const useSourceNavigationStore = create<{ source: NavigationSource | null; open: (source: NavigationSource) => void; clear: () => void }>(set => ({
  source: null,
  open: source => set({ source }),
  clear: () => set({ source: null }),
}))
