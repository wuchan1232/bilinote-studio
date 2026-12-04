import assert from 'node:assert/strict'
import { webcrypto } from 'node:crypto'
import type { OrganizerSession, OrganizerStreamEvent } from '@/services/organizer'

const storage = new Map<string, string>()
Object.defineProperty(globalThis, 'localStorage', {
  value: {
    getItem: (key: string) => storage.get(key) || null,
    setItem: (key: string, value: string) => storage.set(key, value),
    removeItem: (key: string) => storage.delete(key),
  },
  configurable: true,
})
if (!globalThis.crypto) Object.defineProperty(globalThis, 'crypto', { value: webcrypto })

function sseResponse(events: OrganizerStreamEvent[], abortEarly = false): Response {
  const encoder = new TextEncoder()
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const evt of events) {
        controller.enqueue(encoder.encode(`data: ${JSON.stringify(evt)}\n\n`))
      }
      if (abortEarly) {
        controller.error(new Error('模拟 SSE 连接中途断开'))
        return
      }
      controller.close()
    },
  })
  return new Response(stream, { status: 200, headers: { 'Content-Type': 'text/event-stream; charset=utf-8' } })
}

async function run() {
  const { useOrganizerStore: store } = await import('@/store/organizerStore')
  const organizerApi = await import('@/services/organizer')
  const { default: request } = await import('@/utils/request')
  const current: OrganizerSession = {
    session_id: 'session-a',
    revision: 0,
    status: 'idle',
    scope: { kind: 'all', authorized: false, exclude_favorites: false, target_count: 0 },
    history: [],
    plan: null,
    result: null,
    error: null,
    events: [],
    updated_at: 1,
  }
  const calls: { path: string; body: Record<string, unknown> }[] = []
  let deferred: ((value: OrganizerSession) => void) | undefined
  let delayCompaction = false
  let deferredCompact: ((value: OrganizerSession) => void) | undefined
  let failStream = false
  let dropStreamHalfway = false
  const originalGet = request.get
  const originalPost = request.post

  request.get = (async (path: string) => structuredClone(path === '/organizer/sessions' ? { sessions: [current] } : current)) as typeof request.get
  request.post = (async (path: string, body: Record<string, unknown>) => {
    calls.push({ path, body })
    if (path === '/organizer/sessions') return structuredClone(current)
    assert.equal(body.expected_revision, current.revision, 'Each mutation binds current server revision')
    assert.equal(typeof body.request_id, 'string')
    if (path.endsWith('/compact')) {
      if (delayCompaction) return await new Promise<OrganizerSession>(resolve => { deferredCompact = resolve })
      current.memory = { summary: '历史摘要', through_id: current.history[0]?.id || null, compacted_messages: 2 }
    } else if (path.endsWith('/cancel-compaction')) {
      // Compaction cancellation leaves approval and revision untouched.
    } else if (path.endsWith('/approve')) {
      assert.equal(body.plan_id, current.plan?.plan_id)
      current.status = 'completed'
      current.result = { plan_id: current.plan!.plan_id, status: 'executed', undo_available: true }
      current.revision++
    } else if (path.endsWith('/cancel')) {
      current.status = 'cancelled'
      current.plan = null
      current.revision++
    } else if (path.endsWith('/recover')) {
      current.status = 'idle'
      current.revision++
    }
    return structuredClone(current)
  }) as typeof request.post

  organizerApi.setOrganizerStreamTransport(async (sessionId, body, signal) => {
    calls.push({ path: `/organizer/sessions/${sessionId}/messages/stream`, body: body as unknown as Record<string, unknown> })
    if (failStream) throw new Error('测试请求失败')
    assert.equal(body.expected_revision, current.revision, 'SSE stream binds current server revision')
    assert.equal(typeof body.request_id, 'string')

    if (dropStreamHalfway) {
      current.revision++
      current.status = 'planning'
      current.updated_at++
      current.history.push({ id: `u-${current.revision}`, role: 'user', content: String(body.instruction), created_at: current.updated_at })
      return sseResponse([
        { type: 'meta', session_id: sessionId, expected_revision: current.revision - 1 },
        { type: 'work', phase: 'reading_notes' },
        { type: 'delta', text: '半截流式内容' },
      ], true)
    }

    if (body.instruction === '确认执行') {
      current.history.push({ id: 'confirmation-user', role: 'user', content: '确认执行', created_at: 2 })
      current.history.push({ id: 'confirmation-hint', role: 'assistant', content: '请点击计划按钮', created_at: 2 })
      return sseResponse([
        { type: 'meta', session_id: sessionId },
        { type: 'done', session: structuredClone(current) },
      ])
    }

    if (body.instruction === '延迟响应') {
      current.revision++
      current.status = 'planning'
      current.updated_at++
      current.history.push({ id: `u-${current.revision}`, role: 'user', content: '延迟响应', created_at: current.updated_at })
      const resolved = await new Promise<OrganizerSession>((resolve, reject) => {
        deferred = resolve
        signal.addEventListener('abort', () => reject(new DOMException('已停止回复', 'AbortError')), { once: true })
      })
      return sseResponse([{ type: 'done', session: structuredClone(resolved) }])
    }

    if (body.instruction === '流式防重校验') {
      current.revision++
      current.updated_at++
      current.status = 'completed'
      current.plan = null
      current.history.push({ id: `u-${current.revision}`, role: 'user', content: '流式防重校验', created_at: current.updated_at })
      current.history.push({
        id: `a-${current.revision}`,
        role: 'assistant',
        content: '第一段，第二段完整结论。',
        created_at: current.updated_at,
        work_log: ['检索笔记库'],
      })
      return sseResponse([
        { type: 'meta', session_id: sessionId },
        { type: 'work', phase: 'reading_notes' },
        { type: 'work', text: '检索笔记库' },
        { type: 'delta', text: '第一段' },
        { type: 'delta', text: '，第二段完整结论。' },
        { type: 'done', session: structuredClone(current) },
      ])
    }

    current.revision++
    current.updated_at++
    current.history.push({ id: `u-${current.revision}`, role: 'user', content: String(body.instruction), created_at: current.updated_at })
    current.scope = { kind: 'folder', folder_id: 'office', folder_name: '办公效率', target_count: 2, authorized: true, exclude_favorites: false }
    current.status = 'awaiting_approval'
    current.plan = {
      plan_id: `p-${current.revision}`,
      status: 'planned',
      explanation: '只归档办公效率',
      operations: [{ type: 'archive', task_ids: ['office-1', 'office-2'] }],
      scope_count: 2,
      metadata_only: true,
    }
    current.history.push({ id: `a-${current.revision}`, role: 'assistant', content: current.plan.explanation, created_at: current.updated_at, phase: 'awaiting_approval' })
    return sseResponse([
      { type: 'meta', session_id: sessionId },
      { type: 'plan', plan: structuredClone(current.plan) },
      { type: 'delta', text: current.plan.explanation },
      { type: 'done', session: structuredClone(current) },
    ])
  })

  try {
    storage.set('bilinote-organizer-active-session-v1', current.session_id)
    await store.getState().initialize()
    assert.equal(store.getState().session?.session_id, 'session-a', 'Refresh restores by ID from server')
    const body = { instruction: '归档办公效率', provider_id: 'organizer-provider', model_name: 'model', scope: { kind: 'all' as const } }
    await store.getState().send(body)
    const oldMessage = store.getState().messages.at(-1)!
    assert.equal(oldMessage.phase, 'pending')
    await store.getState().send({ ...body, instruction: '确认执行', reasoning_effort: 'high', context_limit: 272000 })
    assert.equal(store.getState().messages.find(message => message.phase === 'pending')?.id, oldMessage.id, 'Text confirmation preserves the original proposal card')
    assert.equal(store.getState().messages.at(-1)?.plan, undefined, 'Approval authority is not attached to the conversational hint')
    assert.equal(calls.at(-1)?.body.reasoning_effort, 'high')
    assert.equal(calls.at(-1)?.body.context_limit, 272000)

    const beforeCompact = structuredClone(current)
    await store.getState().send({ ...body, instruction: '/compact' })
    assert.ok(calls.at(-1)?.path.endsWith('/compact'), 'Compaction uses dedicated endpoint')
    assert.equal(calls.at(-1)?.body.instruction, undefined, 'Command is not submitted as model conversation')
    assert.deepEqual(store.getState().session?.history, beforeCompact.history)
    assert.deepEqual(store.getState().session?.plan, beforeCompact.plan)
    assert.equal(store.getState().session?.revision, beforeCompact.revision)
    assert.match(store.getState().compactNotice || '', /压缩完成/)

    await store.getState().send({ ...body, instruction: '压缩上下文' })
    assert.match(store.getState().compactNotice || '', /无需压缩/)

    delayCompaction = true
    const pendingCompact = store.getState().send({ ...body, instruction: '/compact' })
    for (let i = 0; i < 6; i++) await Promise.resolve()
    assert.equal(store.getState().busy, 'compacting')
    const beforeStop = structuredClone(current)
    await store.getState().cancel()
    assert.ok(calls.at(-1)?.path.endsWith('/cancel-compaction'))
    assert.equal(store.getState().session?.revision, beforeStop.revision)
    assert.deepEqual(store.getState().session?.plan, beforeStop.plan)
    const lateCompact = structuredClone(current)
    lateCompact.memory = { summary: '不应提交的晚到摘要', through_id: null, compacted_messages: 99 }
    deferredCompact!(lateCompact)
    await pendingCompact
    assert.deepEqual(store.getState().session?.memory, beforeStop.memory)
    assert.match(store.getState().compactNotice || '', /已停止/)
    delayCompaction = false

    assert.equal(store.getState().scope, 'all', 'Resolved folder target never narrows the UI query ceiling')
    store.getState().setDraft('那排除收藏')
    await store.getState().send({ ...body, instruction: '那排除收藏' })
    assert.equal(calls.filter(call => call.path.endsWith('/messages/stream')).length, 3, 'Pending plan allows follow-up messages')
    assert.equal(await store.getState().execute(oldMessage.id), false, 'Old message cannot confirm a replacement plan')
    const latest = store.getState().messages.at(-1)!
    assert.equal(await store.getState().execute(latest.id), true, 'Only current server-bound plan executes')
    assert.deepEqual([...storage.keys()].sort(), ['bilinote-organizer-active-session-v1', 'bilinote-organizer-active-session-v1-composer'], 'Storage saves only active session ID and composer preferences')
    assert.equal(storage.values().next().value, 'session-a', 'Storage never saves messages or plans')

    // Review Focus #5（前半）：真实 SSE 多段增量合并权威快照绝不产生重复消息
    const beforeStreamCount = store.getState().messages.length
    await store.getState().send({ ...body, instruction: '流式防重校验' })
    assert.equal(store.getState().messages.length, beforeStreamCount + 2, 'Streaming delta + authoritative snapshot merge produces exactly 1 user + 1 assistant message without duplicates')
    assert.equal(store.getState().messages.filter(m => m.text === '第一段，第二段完整结论。').length, 1, 'No duplicate assistant reply after SSE done merge')
    assert.equal(store.getState().messages.some(m => m.active), false, 'No leftover active stream placeholder after completion')

    // Review Focus #5（前半）：SSE 异常断流后脱离 busy 假死，refresh() 正确恢复权威快照
    dropStreamHalfway = true
    await store.getState().send({ ...body, instruction: '断流恢复测试' })
    dropStreamHalfway = false
    assert.equal(store.getState().busy, null, 'Dropped SSE stream exits busy state instead of hanging')
    assert.match(store.getState().error || '', /断开|中断|同步/)
    // 模拟后端最终完成并持久化，refresh() 后应脱离 planning 状态且无重复消息
    current.status = 'completed'
    current.updated_at++
    current.history.push({ id: `a-recovered-${current.revision}`, role: 'assistant', content: '断流后从服务端恢复的权威答案', created_at: current.updated_at })
    await store.getState().refresh()
    assert.equal(store.getState().session?.status, 'completed', 'Refresh recovers session out of planning state')
    assert.equal(store.getState().messages.some(m => m.active), false, 'Refresh clears provisional streaming placeholder')
    assert.equal(store.getState().messages.filter(m => m.text === '断流后从服务端恢复的权威答案').length, 1)

    // 取消竞态保护
    const sending = store.getState().send({ ...body, instruction: '延迟响应' })
    for (let i = 0; i < 6; i++) await Promise.resolve()
    assert.equal(typeof deferred, 'function')
    const stale = structuredClone(current)
    stale.status = 'awaiting_approval'
    await store.getState().cancel()
    deferred!(stale)
    await sending
    assert.equal(store.getState().session?.status, 'cancelled', 'Late model response cannot revive cancelled plan')
    assert.equal(store.getState().busy, null)

    current.history.push({ id: 'server-only', role: 'assistant', content: '服务器保存的回答', created_at: 1 })
    store.setState({ messages: [{ id: 'client-fake', role: 'assistant', text: '客户端伪造' }] })
    await store.getState().restore(current.session_id)
    assert.equal(store.getState().messages.at(-1)?.text, '服务器保存的回答', 'Restoration replaces client history with authoritative snapshot')

    current.status = 'interrupted'
    await store.getState().refresh()
    await store.getState().recover()
    assert.equal(calls.at(-1)?.path.endsWith('/recover'), true, 'Recovery requires explicit server action')
    assert.equal(store.getState().session?.status, 'idle')

    current.status = 'awaiting_approval'
    current.updated_at = 200
    current.events = [{ sequence: 4, type: 'ready', message: '', created_at: 200 }]
    await store.getState().refresh()
    const stalePoll = structuredClone(current)
    stalePoll.status = 'planning'
    stalePoll.updated_at = 100
    stalePoll.events = []
    request.get = (async () => stalePoll) as typeof request.get
    await store.getState().refresh()
    assert.equal(store.getState().session?.status, 'awaiting_approval', 'Same-revision late poll cannot regress terminal state')
    request.get = (async (path: string) => structuredClone(path === '/organizer/sessions' ? { sessions: [current] } : current)) as typeof request.get

    const safePlan = { plan_id: 'safe-plan', status: 'planned' as const, explanation: '安全计划', operations: [{ type: 'archive' as const, task_ids: ['office-1'] }], scope_count: 1, metadata_only: true }
    current.revision++
    current.plan = safePlan
    current.result = null
    await store.getState().restore(current.session_id)
    const safeMessageId = store.getState().messages.at(-1)!.id
    current.plan = { ...safePlan, metadata_only: false }
    current.revision++
    await store.getState().refresh()
    assert.match(store.getState().error || '', /安全确认/)
    const beforeUnsafe = calls.length
    assert.equal(await store.getState().execute(safeMessageId), false)
    assert.equal(calls.length, beforeUnsafe, 'Unsafe metadata plan never posts confirmation')
    current.plan = { ...safePlan, operations: [{ type: 'delete' } as never] }
    current.revision++
    await store.getState().refresh()
    assert.equal(await store.getState().execute(safeMessageId), false, 'Unknown operation snapshot cannot execute')

    current.plan = safePlan
    current.revision++
    current.status = 'idle'
    await store.getState().refresh()
    failStream = true
    await store.getState().send({ ...body, instruction: '失败后保留草稿' })
    failStream = false
    assert.equal(store.getState().draft, '失败后保留草稿')
    assert.match(store.getState().error || '', /测试请求失败/)
    assert.equal(store.getState().messages.some(item => item.phase === 'executed'), false, 'Failed request cannot claim execution')

    let runtime = 'process-one'
    request.get = (async (path: string) => structuredClone(path === '/organizer/sessions' ? { sessions: [current], runtime_id: runtime } : current)) as typeof request.get
    await store.getState().initialize()
    assert.equal(store.getState().session, null, 'Unknown previous backend opens a new conversation')
    await store.getState().restore(current.session_id)
    await store.getState().initialize()
    assert.equal(store.getState().session?.session_id, current.session_id, 'Same backend restores active conversation')
    runtime = 'process-two'
    await store.getState().initialize()
    assert.equal(store.getState().session, null, 'Restarted backend opens fresh conversation')
    assert.equal(store.getState().messages.length, 0)
    assert.equal(store.getState().sessions.length, 1, 'Restart keeps explicitly accessible history')

    store.getState().setModel({ provider_id: 'preview-2', model_name: 'gemini-3.8-flash' })
    store.getState().setControls({ reasoning_effort: 'medium', context_limit: 272000 })
    const savedPreferences = [...storage.entries()].find(([key]) => key.endsWith('-composer'))
    assert.ok(savedPreferences)
    const preferences = JSON.parse(savedPreferences![1]).state
    assert.deepEqual(Object.keys(preferences).sort(), ['controls', 'model', 'modelOverridden'])
    assert.equal(preferences.model.model_name, 'gemini-3.8-flash')
    assert.equal(preferences.controls.reasoning_effort, 'medium')

    current.status = 'planning'
    current.plan = null
    current.revision++
    current.updated_at++
    current.streaming_reply = '来自上游的第一段'
    await store.getState().restore(current.session_id)
    assert.equal(store.getState().messages.at(-1)?.text, '来自上游的第一段')
    assert.equal(store.getState().messages.at(-1)?.plan, undefined, 'Partial text grants no approval authority')
    current.streaming_reply += '，第二段'
    current.updated_at++
    await store.getState().refresh()
    assert.equal(store.getState().messages.at(-1)?.text, '来自上游的第一段，第二段')
    current.status = 'cancelled'
    current.streaming_reply = ''
    current.revision++
    current.updated_at++
    await store.getState().refresh()
    assert.equal(store.getState().messages.some(message => message.id.endsWith(':stream')), false, 'Cancellation removes provisional text')

    console.log('Organizer sessions: SSE streaming, anti-duplicate snapshot merge, drop recovery, revisions, cancellation race, explicit recovery, composer preferences passed')
  } finally {
    organizerApi.setOrganizerStreamTransport(undefined)
    request.get = originalGet
    request.post = originalPost
  }
}

void run().catch(error => {
  console.error(error)
  process.exitCode = 1
})
