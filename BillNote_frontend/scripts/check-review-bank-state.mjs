import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const require = createRequire(import.meta.url)
const { build } = createRequire(require.resolve('vite/package.json'))('esbuild')

const bundled = await build({
  entryPoints: [fileURLToPath(new URL('../src/utils/reviewBankState.ts', import.meta.url))],
  bundle: true,
  write: false,
  platform: 'node',
  format: 'esm',
  logLevel: 'warning',
})

const { createReviewBankController } = await import(
  `data:text/javascript;base64,${Buffer.from(bundled.outputFiles[0].text).toString('base64')}`
)

const makeQuizItem = (id, mastered = false) => ({
  kind: 'wrong_quiz',
  task_id: id,
  note_title: `笔记 ${id}`,
  section_id: 's1',
  question: `题干 ${id}`,
  correct_key: 'A',
  mastered,
  is_due: !mastered,
})

const makeResponse = (items, totals) => ({
  total: items.length,
  wrong_quiz_count: items.length,
  pit_count: 0,
  due_total: totals.due,
  pending_total: totals.pending,
  mastered_total: totals.mastered,
  items,
})

const deferred = () => {
  let resolve
  let reject
  const promise = new Promise((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

// 1. 核心回归（生产 controller 真实分支）：
// 到期卡答对 -> 答题前在途旧查询晚到（仍含该卡）-> 切走再切回 -> 该卡绝不会再次作为可操作的到期卡出现
{
  const dueCard = makeQuizItem('due-1', false)
  const fetchQueue = []
  const fetchedStatuses = []
  const toasts = []

  const controller = createReviewBankController({
    fetchReviewBank: ({ status }) => {
      fetchedStatuses.push(status)
      const d = deferred()
      fetchQueue.push({ status, ...d })
      return d.promise
    },
    submitReviewQuizPractice: async () => ({
      is_correct: true,
      interval_days: 3,
      mastered: false,
    }),
    updateReviewPitStatus: async () => ({ interval_days: 3 }),
    onToastSuccess: msg => toasts.push(msg),
  })

  // 打开弹窗并拿到初始「今日到期」含 due-1
  controller.setOpen(true)
  assert.equal(controller.getView().phase, 'loading')
  fetchQueue.shift().resolve(makeResponse([dueCard], { due: 1, pending: 1, mastered: 0 }))
  await Promise.resolve()
  assert.equal(controller.getView().phase, 'list')
  assert.deepEqual(controller.getView().visibleItems.map(i => i.task_id), ['due-1'])

  // 模拟答题前发起了一个尚未返回的后台「今日到期」旧查询
  const staleInFlightDue = controller.loadBank('due', { silent: true })
  const staleDueReq = fetchQueue.shift()

  // 调用生产 handlePracticePick 答对 due-1
  await controller.handlePracticePick(dueCard, 'quiz:due-1:s1', 'A')
  assert.equal(controller.getState().practicePicked['quiz:due-1:s1']?.isCorrect, true)
  assert.ok(toasts.some(msg => msg.includes('3 天后复习')))

  // 答题前在途的旧查询此时晚到并仍携带 due-1，必须被 requestSeq 丢弃
  staleDueReq.resolve(makeResponse([dueCard], { due: 1, pending: 1, mastered: 0 }))
  await staleInFlightDue

  // 切到「待复习」再切回「今日到期」，新到期查询延迟未返
  controller.setStatusFilter('pending')
  const pendingReq = fetchQueue.shift()
  assert.equal(pendingReq.status, 'pending')
  assert.equal(controller.getView().phase, 'loading', 'pending cache was dirtied by practice and must show equal-height loading')
  assert.equal(controller.getView().visibleItems.length, 0)

  controller.setStatusFilter('due')
  const freshDueReq = fetchQueue.shift()
  assert.equal(freshDueReq.status, 'due')
  // 关键断言：切回「今日到期」后旧缓存已清除，due-1 绝不可再作为可操作卡片显示
  assert.equal(controller.getView().phase, 'loading', 'dirty due cache must be purged before fresh fetch settles')
  assert.equal(controller.getView().visibleItems.length, 0, 'answered due card must never reappear as actionable due card')

  // 即使更早的 pending 请求晚到，也不得覆盖当前 due 视图
  pendingReq.resolve(makeResponse([makeQuizItem('p-stale', false)], { due: 1, pending: 1, mastered: 0 }))
  await Promise.resolve()
  assert.equal(controller.getView().phase, 'loading')
  assert.equal(controller.getView().visibleItems.length, 0)

  // 最新 due 查询返回空列表 -> 稳定展示空态
  freshDueReq.resolve(makeResponse([], { due: 0, pending: 1, mastered: 0 }))
  await Promise.resolve()
  assert.equal(controller.getView().phase, 'empty')
  assert.equal(controller.getView().visibleItems.length, 0)

  // 同理：在「待复习」答对后直接关闭弹窗再重开 -> 旧脏缓存也被清除，绝不复活旧卡
  controller.setStatusFilter('pending')
  fetchQueue.shift().resolve(makeResponse([makeQuizItem('p-1', false)], { due: 0, pending: 1, mastered: 0 }))
  await Promise.resolve()
  await controller.handlePracticePick(makeQuizItem('p-1', false), 'quiz:p-1:s1', 'A')
  controller.setOpen(false)
  controller.setOpen(true)
  assert.equal(controller.getView().phase, 'loading', 'reopening after practice must purge dirty cache instead of resurrecting stale card')
  assert.equal(controller.getView().visibleItems.length, 0)
  fetchQueue.shift().resolve(makeResponse([], { due: 0, pending: 0, mastered: 0 }))
  await Promise.resolve()
  assert.equal(controller.getView().phase, 'empty')
}

// 2. 跨状态切换无旧卡泄露 + 已知 0 计数空库切换零闪烁 + 晚到修改请求不以旧闭包覆盖当前标签
{
  const fetchQueue = []
  const mutationGate = deferred()

  const controller = createReviewBankController({
    fetchReviewBank: ({ status }) => {
      const d = deferred()
      fetchQueue.push({ status, ...d })
      return d.promise
    },
    submitReviewQuizPractice: async () => {
      await mutationGate.promise
      return { is_correct: true, mastered: false }
    },
    updateReviewPitStatus: async () => ({ interval_days: 1 }),
  })

  // 打开「今日到期」，三态全 0 -> 切「待复习」直接稳态空显无 loading 闪烁
  controller.setOpen(true)
  fetchQueue.shift().resolve(makeResponse([], { due: 0, pending: 0, mastered: 0 }))
  await Promise.resolve()
  assert.equal(controller.getView().phase, 'empty')

  controller.setStatusFilter('pending')
  assert.equal(controller.getView().phase, 'empty', 'clean known-zero status switches steadily without loading flicker')
  assert.equal(controller.getView().visibleItems.length, 0)
  fetchQueue.shift().resolve(makeResponse([], { due: 0, pending: 0, mastered: 0 }))
  await Promise.resolve()

  // 切到「已掌握」并拿到 1 张已掌握卡
  controller.setStatusFilter('mastered')
  const masteredCard = makeQuizItem('m-1', true)
  fetchQueue.shift().resolve(makeResponse([masteredCard], { due: 2, pending: 2, mastered: 1 }))
  await Promise.resolve()
  assert.deepEqual(controller.getView().visibleItems.map(i => i.task_id), ['m-1'])

  // 发起「移回待复习」修改请求，返回前用户切到「今日到期」
  const togglePromise = controller.handleToggleMastered(masteredCard, 'quiz:m-1:s1', false)
  controller.setStatusFilter('due')
  const preMutationDueReq = fetchQueue.shift()
  assert.equal(controller.getView().phase, 'loading', 'mastered cards must never leak into due tab')
  assert.equal(controller.getView().visibleItems.length, 0)

  // 修改请求此时完成 -> 作废 preMutationDueReq，按当前最新标签 'due'（而非闭包旧 'mastered'）发起刷新
  mutationGate.resolve()
  await Promise.resolve()
  await Promise.resolve()
  const postMutationReq = fetchQueue.shift()
  assert.equal(postMutationReq.status, 'due', 'late mutation must refresh active statusFilter (due), never stale mastered')

  // 更早的 due 查询晚到，必须被丢弃
  preMutationDueReq.resolve(makeResponse([makeQuizItem('due-stale', false)], { due: 9, pending: 9, mastered: 9 }))
  await Promise.resolve()
  assert.equal(controller.getView().visibleItems.length, 0)

  postMutationReq.resolve(makeResponse([makeQuizItem('due-fresh', false)], { due: 1, pending: 1, mastered: 0 }))
  await togglePromise
  assert.equal(controller.getView().phase, 'list')
  assert.deepEqual(controller.getView().visibleItems.map(i => i.task_id), ['due-fresh'])
  assert.equal(controller.getState().cache.byStatus.mastered, undefined, 'mutation must clear mastered cache')
}

console.log('reviewBankState: production controller practice-invalidation / late-fetch / switch-isolation / zero-count / late-mutation checks passed')
