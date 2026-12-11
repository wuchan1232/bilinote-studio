import type { NavigationSource } from '@/store/sourceNavigationStore'

export type SemanticIndexerStatus = 'idle' | 'indexing' | 'done' | 'error'

export interface SemanticProviderOption {
  id: string
  name: string
  api_key_configured: boolean
}

export interface SemanticStatus {
  enabled: boolean
  provider_id: string
  model: string
  providers: SemanticProviderOption[]
  indexer: { status: SemanticIndexerStatus; done: number; total: number; message: string; finished_at: number | null }
  indexed_sections: number
  indexed_notes: number
  ready: boolean
}

export interface RelatedNote {
  note_id: string
  version_id: string
  source_id: string
  section_id: string
  section_title: string
  title: string
  archived: boolean
  folder_id: string
  folder_name: string
  excerpt: string
  score: number
}

export interface RelatedNotesResult {
  enabled: boolean
  results: RelatedNote[]
  error?: string
}

/** Common embedding models, offered as hints only; any model the provider serves works. */
export const EMBEDDING_MODEL_HINTS = ['text-embedding-3-small', 'BAAI/bge-m3', 'text-embedding-v3', 'nomic-embed-text']

export function semanticFormError(form: { enabled: boolean; provider_id: string; model: string }, providers: SemanticProviderOption[]): string | null {
  if (!form.enabled) return null
  if (!providers.length) return '还没有可用的 OpenAI 兼容服务商，请先在“模型服务”里添加并填写 API Key'
  const provider = providers.find(item => item.id === form.provider_id)
  if (!provider) return '请选择用来计算向量的服务商'
  if (!provider.api_key_configured) return `${provider.name} 还没有填写 API Key`
  if (!form.model.trim()) return '请填写向量模型名称'
  if (form.model.trim().length > 200) return '模型名称过长'
  return null
}

export function semanticIndexPercent(status: SemanticStatus | null): number | null {
  if (!status || status.indexer.status !== 'indexing' || status.indexer.total <= 0) return null
  return Math.min(100, Math.round((status.indexer.done / status.indexer.total) * 100))
}

export function describeSemanticStatus(status: SemanticStatus | null): string {
  if (!status) return '正在读取…'
  const { indexer } = status
  if (indexer.status === 'indexing') {
    return indexer.total > 0 ? `正在建立索引：${indexer.done} / ${indexer.total} 段` : indexer.message || '正在读取笔记…'
  }
  if (!status.enabled) return status.indexed_sections ? `已关闭，保留了 ${status.indexed_notes} 篇笔记的索引` : '未开启'
  if (indexer.status === 'error') return indexer.message || '建立索引失败，请检查服务商和模型后重试'
  if (status.indexed_sections) return `已索引 ${status.indexed_notes} 篇笔记（${status.indexed_sections} 段）`
  return '还没有索引，点“建立索引”开始'
}

export function shouldPollSemanticStatus(status: SemanticStatus | null): boolean {
  return status?.indexer.status === 'indexing'
}

/** Open a related note at the section that matched, without a literal highlight. */
export function relatedNoteToNavigationSource(item: RelatedNote): NavigationSource {
  return {
    source_type: 'note',
    note_id: item.note_id,
    version_id: item.version_id,
    source_id: item.source_id,
    section_id: item.section_id,
    section_title: item.section_title,
    title: item.title,
    archived: item.archived,
  }
}
