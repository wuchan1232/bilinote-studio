import request from '@/utils/request'
import type { RelatedNotesResult, SemanticStatus } from '@/utils/semanticSearch'

export const getSemanticStatus = () =>
  request.get('/library/semantic', { suppressToast: true }) as unknown as Promise<SemanticStatus>

export const saveSemanticSettings = (settings: { enabled: boolean; provider_id: string; model: string }) =>
  request.put('/library/semantic', settings, { suppressToast: true }) as unknown as Promise<SemanticStatus>

export const reindexSemantic = (rebuild = false) =>
  request.post('/library/semantic/reindex', { rebuild }, { suppressToast: true }) as unknown as Promise<SemanticStatus>

export const cancelSemanticIndex = () =>
  request.post('/library/semantic/cancel', {}, { suppressToast: true }) as unknown as Promise<SemanticStatus>

export const clearSemanticIndex = () =>
  request.delete('/library/semantic/index', { suppressToast: true }) as unknown as Promise<SemanticStatus>

export const getRelatedNotes = (
  params: { query: string; scope: 'all' | 'folder'; folder_id?: string; exclude?: string; limit?: number },
  signal: AbortSignal,
) => request.get('/library/semantic/related', { params, signal, suppressToast: true, timeout: 30000 }) as unknown as Promise<RelatedNotesResult>
