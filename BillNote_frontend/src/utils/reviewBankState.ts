import type {
  ReviewBankItem,
  ReviewBankResponse,
  ReviewQuizPracticeResult,
} from '@/services/note'

export type ReviewFilterKind = 'all' | 'wrong_quiz' | 'pit'
export type ReviewStatusFilter = 'due' | 'pending' | 'mastered'

export interface ReviewBankCounts {
  due_total?: number
  pending_total?: number
  mastered_total?: number
}

export interface ReviewBankCache {
  byStatus: Partial<Record<ReviewStatusFilter, ReviewBankResponse>>
  counts: ReviewBankCounts
  dirtyStatuses: Partial<Record<ReviewStatusFilter, boolean>>
}

export interface PracticePickState {
  key: string
  isCorrect: boolean
  nextInterval?: number
}

export interface ReviewBankViewModel {
  phase: 'loading' | 'error' | 'empty' | 'list'
  currentData: ReviewBankResponse | null
  visibleItems: ReviewBankItem[]
  counts: ReviewBankCounts
}

export interface ReviewBankControllerState {
  open: boolean
  kind: ReviewFilterKind
  statusFilter: ReviewStatusFilter
  loading: boolean
  error: string
  cache: ReviewBankCache
  expandedKeys: Record<string, boolean>
  practicePicked: Record<string, PracticePickState>
  busyKey: string | null
}

export interface ReviewBankControllerCallbacks {
  onToastSuccess?: (message: string) => void
  onToastError?: (message: string) => void
  onStatsChanged?: () => void
}

export interface ReviewBankControllerDeps extends ReviewBankControllerCallbacks {
  fetchReviewBank: (params: {
    kind: 'all'
    status: ReviewStatusFilter
    limit: number
  }) => Promise<ReviewBankResponse>
  submitReviewQuizPractice: (payload: {
    task_id: string
    section_id: string
    selected_key?: string
    mastered?: boolean
  }) => Promise<ReviewQuizPracticeResult>
  updateReviewPitStatus: (payload: {
    task_id: string
    section_id: string
    annotation_id: string
    remembered?: boolean
    mastered?: boolean
  }) => Promise<{ interval_days?: number; mastered?: boolean }>
}

const ALL_STATUSES: readonly ReviewStatusFilter[] = ['due', 'pending', 'mastered']

export function createEmptyReviewBankCache(): ReviewBankCache {
  return { byStatus: {}, counts: {}, dirtyStatuses: {} }
}

export function recordReviewBankResponse(
  cache: ReviewBankCache,
  status: ReviewStatusFilter,
  response: ReviewBankResponse,
): ReviewBankCache {
  const nextDirty = { ...cache.dirtyStatuses }
  delete nextDirty[status]
  const nextCounts: ReviewBankCounts = {
    due_total: typeof response.due_total === 'number' ? response.due_total : cache.counts.due_total,
    pending_total: typeof response.pending_total === 'number' ? response.pending_total : cache.counts.pending_total,
    mastered_total: typeof response.mastered_total === 'number' ? response.mastered_total : cache.counts.mastered_total,
  }
  const nextByStatus: Partial<Record<ReviewStatusFilter, ReviewBankResponse>> = {
    ...cache.byStatus,
    [status]: response,
  }
  // 若最新响应中的全局总数与另一状态的旧缓存不一致，立即淘汰过时缓存
  for (const other of ALL_STATUSES) {
    if (other === status) continue
    const cached = nextByStatus[other]
    const latestTotal = getKnownTotalForStatus(nextCounts, other)
    if (cached && typeof latestTotal === 'number' && cached.total !== latestTotal) {
      delete nextByStatus[other]
    }
  }
  return {
    byStatus: nextByStatus,
    counts: nextCounts,
    dirtyStatuses: nextDirty,
  }
}

export function markAllReviewStatusesDirty(
  cache: ReviewBankCache,
  keepStatusForCurrentView?: ReviewStatusFilter,
): ReviewBankCache {
  const nextByStatus: Partial<Record<ReviewStatusFilter, ReviewBankResponse>> = {}
  if (keepStatusForCurrentView && cache.byStatus[keepStatusForCurrentView]) {
    nextByStatus[keepStatusForCurrentView] = cache.byStatus[keepStatusForCurrentView]
  }
  const nextDirty: Partial<Record<ReviewStatusFilter, boolean>> = {}
  for (const status of ALL_STATUSES) {
    nextDirty[status] = true
  }
  return {
    byStatus: nextByStatus,
    counts: cache.counts,
    dirtyStatuses: nextDirty,
  }
}

export function purgeDirtyReviewStatuses(cache: ReviewBankCache): ReviewBankCache {
  let changed = false
  const nextByStatus: Partial<Record<ReviewStatusFilter, ReviewBankResponse>> = { ...cache.byStatus }
  for (const status of ALL_STATUSES) {
    if (cache.dirtyStatuses[status] && status in nextByStatus) {
      delete nextByStatus[status]
      changed = true
    }
  }
  if (!changed) return cache
  return {
    byStatus: nextByStatus,
    counts: cache.counts,
    dirtyStatuses: cache.dirtyStatuses,
  }
}

export function getKnownTotalForStatus(
  counts: ReviewBankCounts,
  status: ReviewStatusFilter,
): number | undefined {
  if (status === 'due') return counts.due_total
  if (status === 'pending') return counts.pending_total
  return counts.mastered_total
}

export function selectReviewBankView(
  cache: ReviewBankCache,
  statusFilter: ReviewStatusFilter,
  kind: ReviewFilterKind,
  { loading, error }: { loading: boolean; error: string },
): ReviewBankViewModel {
  const currentData = cache.byStatus[statusFilter] ?? null
  if (!currentData) {
    if (error && !loading) {
      return { phase: 'error', currentData: null, visibleItems: [], counts: cache.counts }
    }
    // 仅当该状态未脏且已知总数为 0 时在静默刷新期间展示稳态空态，绝不借用其他状态或过期旧卡
    const knownTotal = getKnownTotalForStatus(cache.counts, statusFilter)
    if (!cache.dirtyStatuses[statusFilter] && knownTotal === 0) {
      return { phase: 'empty', currentData: null, visibleItems: [], counts: cache.counts }
    }
    return { phase: 'loading', currentData: null, visibleItems: [], counts: cache.counts }
  }

  if (error && !loading) {
    return { phase: 'error', currentData, visibleItems: [], counts: cache.counts }
  }

  const visibleItems = (currentData.items || []).filter(item => {
    if (kind === 'all') return true
    if (kind === 'wrong_quiz') return item.kind === 'wrong_quiz'
    return item.kind === 'pit_annotation'
  })

  return {
    phase: visibleItems.length ? 'list' : 'empty',
    currentData,
    visibleItems,
    counts: cache.counts,
  }
}

export interface ReviewBankController {
  getState: () => ReviewBankControllerState
  getView: () => ReviewBankViewModel
  subscribe: (listener: () => void) => () => void
  updateCallbacks: (callbacks: ReviewBankControllerCallbacks) => void
  setOpen: (open: boolean) => void
  setKind: (kind: ReviewFilterKind) => void
  setStatusFilter: (status: ReviewStatusFilter) => void
  toggleExpand: (key: string) => void
  clearPracticePick: (key: string) => void
  loadBank: (targetStatus: ReviewStatusFilter, options?: { silent?: boolean }) => Promise<void>
  handlePracticePick: (item: ReviewBankItem, itemKey: string, optionKey: string) => Promise<void>
  handleAdvancePitReview: (item: ReviewBankItem, itemKey: string) => Promise<void>
  handleToggleMastered: (item: ReviewBankItem, itemKey: string, nextMastered: boolean) => Promise<void>
  handleTopicQuizCompleted: () => Promise<void>
}

export function createReviewBankController(deps: ReviewBankControllerDeps): ReviewBankController {
  let state: ReviewBankControllerState = {
    open: false,
    kind: 'all',
    statusFilter: 'due',
    loading: false,
    error: '',
    cache: createEmptyReviewBankCache(),
    expandedKeys: {},
    practicePicked: {},
    busyKey: null,
  }

  let requestSeq = 0
  let callbacks: ReviewBankControllerCallbacks = {
    onToastSuccess: deps.onToastSuccess,
    onToastError: deps.onToastError,
    onStatsChanged: deps.onStatsChanged,
  }
  const listeners = new Set<() => void>()

  const emit = (patch: Partial<ReviewBankControllerState>) => {
    state = { ...state, ...patch }
    for (const listener of listeners) listener()
  }

  const loadBank = async (targetStatus: ReviewStatusFilter, options?: { silent?: boolean }) => {
    const seq = ++requestSeq
    emit({
      loading: options?.silent ? state.loading : true,
      error: '',
    })
    try {
      const result = await deps.fetchReviewBank({ kind: 'all', status: targetStatus, limit: 200 })
      if (!state.open || seq !== requestSeq) return
      emit({
        cache: recordReviewBankResponse(state.cache, targetStatus, result),
        loading: false,
      })
    } catch {
      if (!state.open || seq !== requestSeq) return
      emit({
        error: '暂无法读取复习库，请稍后重试',
        loading: false,
      })
    }
  }

  const refreshActiveAfterOpenOrSwitch = (nextStatus: ReviewStatusFilter) => {
    const cleanedCache = purgeDirtyReviewStatuses(state.cache)
    const hasFreshCache = Boolean(cleanedCache.byStatus[nextStatus] && !cleanedCache.dirtyStatuses[nextStatus])
    emit({
      statusFilter: nextStatus,
      cache: cleanedCache,
      expandedKeys: {},
      practicePicked: {},
      error: '',
    })
    if (state.open) {
      void loadBank(nextStatus, { silent: hasFreshCache })
    }
  }

  return {
    getState: () => state,
    getView: () => selectReviewBankView(state.cache, state.statusFilter, state.kind, {
      loading: state.loading,
      error: state.error,
    }),
    subscribe: listener => {
      listeners.add(listener)
      return () => { listeners.delete(listener) }
    },
    updateCallbacks: next => {
      callbacks = { ...next }
    },
    setOpen: nextOpen => {
      if (nextOpen === state.open) return
      if (!nextOpen) {
        requestSeq++
        emit({
          open: false,
          loading: false,
          cache: purgeDirtyReviewStatuses(state.cache),
        })
        return
      }
      const cleanedCache = purgeDirtyReviewStatuses(state.cache)
      const hasFreshCache = Boolean(
        cleanedCache.byStatus[state.statusFilter] && !cleanedCache.dirtyStatuses[state.statusFilter],
      )
      emit({
        open: true,
        cache: cleanedCache,
        expandedKeys: {},
        practicePicked: {},
        error: '',
      })
      void loadBank(state.statusFilter, { silent: hasFreshCache })
    },
    setKind: nextKind => {
      if (nextKind === state.kind) return
      emit({ kind: nextKind })
    },
    setStatusFilter: nextStatus => {
      if (nextStatus === state.statusFilter) return
      refreshActiveAfterOpenOrSwitch(nextStatus)
    },
    toggleExpand: key => {
      emit({
        expandedKeys: { ...state.expandedKeys, [key]: !state.expandedKeys[key] },
      })
    },
    clearPracticePick: key => {
      if (!(key in state.practicePicked)) return
      const next = { ...state.practicePicked }
      delete next[key]
      emit({ practicePicked: next })
    },
    loadBank,
    handlePracticePick: async (item, itemKey, optionKey) => {
      if (state.busyKey) return
      const startedStatus = state.statusFilter
      emit({ busyKey: itemKey })
      try {
        const result = await deps.submitReviewQuizPractice({
          task_id: item.task_id,
          section_id: item.section_id,
          selected_key: optionKey,
        })
        // 答题变更已落库：作废答题前全部在途旧查询，防止旧快照晚到复活过期卡片
        requestSeq++
        const stillOnStartedTab = state.open && state.statusFilter === startedStatus
        const nextCache = markAllReviewStatusesDirty(
          state.cache,
          stillOnStartedTab ? startedStatus : undefined,
        )
        emit({
          cache: nextCache,
          practicePicked: stillOnStartedTab
            ? {
                ...state.practicePicked,
                [itemKey]: { key: optionKey, isCorrect: result.is_correct, nextInterval: result.interval_days },
              }
            : state.practicePicked,
        })
        if (result.is_correct && result.interval_days) {
          callbacks.onToastSuccess?.(`答对了，已安排 ${result.interval_days} 天后复习`)
        }
        if (state.open && !stillOnStartedTab) {
          await loadBank(state.statusFilter)
        }
        callbacks.onStatsChanged?.()
      } catch {
        const fallbackCorrect = Boolean(item.correct_key && optionKey === item.correct_key)
        if (state.open && state.statusFilter === startedStatus) {
          emit({
            practicePicked: {
              ...state.practicePicked,
              [itemKey]: { key: optionKey, isCorrect: fallbackCorrect },
            },
          })
        }
      } finally {
        emit({ busyKey: null })
      }
    },
    handleAdvancePitReview: async (item, itemKey) => {
      if (state.busyKey || !item.annotation_id) return
      emit({ busyKey: itemKey })
      try {
        const result = await deps.updateReviewPitStatus({
          task_id: item.task_id,
          section_id: item.section_id,
          annotation_id: item.annotation_id,
          remembered: true,
        })
        requestSeq++
        callbacks.onToastSuccess?.(`已记牢，${result.interval_days || 1} 天后再次复习`)
        emit({ cache: markAllReviewStatusesDirty(state.cache) })
        if (state.open) {
          await loadBank(state.statusFilter)
        }
        callbacks.onStatsChanged?.()
      } catch {
        callbacks.onToastError?.('推进复习计划失败，请稍后重试')
      } finally {
        emit({ busyKey: null })
      }
    },
    handleToggleMastered: async (item, itemKey, nextMastered) => {
      if (state.busyKey) return
      emit({ busyKey: itemKey })
      try {
        if (item.kind === 'wrong_quiz') {
          await deps.submitReviewQuizPractice({
            task_id: item.task_id,
            section_id: item.section_id,
            mastered: nextMastered,
          })
        } else if (item.annotation_id) {
          await deps.updateReviewPitStatus({
            task_id: item.task_id,
            section_id: item.section_id,
            annotation_id: item.annotation_id,
            mastered: nextMastered,
          })
        }
        requestSeq++
        callbacks.onToastSuccess?.(nextMastered ? '已标为掌握' : '已移回待复习')
        emit({ cache: markAllReviewStatusesDirty(state.cache) })
        if (state.open) {
          await loadBank(state.statusFilter)
        }
        callbacks.onStatsChanged?.()
      } catch {
        callbacks.onToastError?.('更新复习状态失败，请稍后重试')
      } finally {
        emit({ busyKey: null })
      }
    },
    handleTopicQuizCompleted: async () => {
      requestSeq++
      emit({ cache: markAllReviewStatusesDirty(state.cache) })
      if (state.open) {
        await loadBank(state.statusFilter)
      }
      callbacks.onStatsChanged?.()
    },
  }
}
