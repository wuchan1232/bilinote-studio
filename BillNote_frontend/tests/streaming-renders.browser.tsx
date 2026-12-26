import { Profiler } from 'react'
import { createRoot } from 'react-dom/client'
import { flushSync } from 'react-dom'
import { BrowserRouter } from 'react-router-dom'
import ChatPanel from '@/pages/HomePage/components/ChatPanel'
import OrganizerPage from '@/pages/OrganizerPage'
import { useReadingAssistantStore as reading } from '@/store/readingAssistantStore'
import { useInterfaceStore } from '@/store/interfaceStore'
import { useOrganizerStore } from '@/store/organizerStore'
import { usePurposeModelStore } from '@/store/purposeModelStore'
import { setChatStreamTransport } from '@/services/chatStream'
import { defaultModelContext } from '@/services/modelContext'
import request from '@/utils/request'
import { markdownRenders } from './shims/counted-markdown'

// A headless page that is never painted gets no animation frames.
window.requestAnimationFrame = callback => window.setTimeout(() => callback(performance.now()), 16)
window.cancelAnimationFrame = id => window.clearTimeout(id)
const CHUNKS = 120
const sleep = (ms: number) => new Promise(resolve => setTimeout(resolve, ms))
const model = { provider_id: 'fixture', model_name: 'fixture-model' }
const wire = (event: unknown) => new TextEncoder().encode(`data: ${JSON.stringify(event)}\n\n`)
const now = '2026-01-01T00:00:00+00:00'
const session = { session_id: 'one', status: 'idle', scope: { kind: 'all' }, revision: 1, version_id: 'v1', created_at: now, updated_at: now, title: '旧对话', context: null,
  history: [{ id: 'q', role: 'user', content: '旧问题' }, { id: 'a', role: 'assistant', content: '旧的助手回答' }] }

request.defaults.adapter = async config => {
  const url = config.url || ''
  const data = url === '/model_capabilities' ? { ...model, protocol: 'openai-chat', features: {}, external_search_available: false }
    : url.startsWith('/model_context') ? defaultModelContext(model.provider_id, model.model_name)
      : /organizer\/sessions\/?$/.test(url) ? { sessions: [session] }
        : /organizer\/sessions\/one$/.test(url) ? session
          : url.includes('folders') ? { folders: [{ id: 'default', name: '默认' }], assignments: {} }
            : url.includes('library') ? { entries: {} } : []
  return { data: { code: 0, data }, status: 200, statusText: 'OK', headers: {}, config }
}

/** Emits small pieces faster than the screen refreshes, as models do. */
function streamed(done: unknown) {
  return new Response(new ReadableStream({
    async start(controller) {
      for (let index = 0; index < CHUNKS; index++) {
        controller.enqueue(wire({ type: 'delta', text: `片段${index} ` }))
        await sleep(index % 4 ? 0 : 40)
      }
      controller.enqueue(wire(done))
      controller.close()
    },
  }), { headers: { 'Content-Type': 'text/event-stream' } })
}

async function until(ready: () => unknown, message: string) {
  for (let index = 0; index < 400; index++) {
    if (ready()) return
    await sleep(20)
  }
  throw new Error(message)
}

function mount(element: React.ReactNode) {
  const host = document.body.appendChild(document.createElement('div'))
  const root = createRoot(host)
  flushSync(() => root.render(<BrowserRouter>{element}</BrowserRouter>))
  return { host, close: () => { root.unmount(); host.remove() } }
}

async function readingAssistant() {
  setChatStreamTransport(async () => streamed({ type: 'done', result: { answer: '新的回答', sources: [] } }))
  reading.getState().patch('note:n1', { model, input: '新问题', attachments: [], messages: [
    { id: 'u1', role: 'user', content: '旧问题' }, { id: 'a1', role: 'assistant', content: '旧回答', reply_to: 'u1' }] })
  const save = async () => {}
  const change = () => {}
  const view = mount(<ChatPanel taskId="n1" mode="half" onModeChange={change} onSaveAssistantAnnotation={save} />)
  await until(() => markdownRenders.has('旧回答'), '旧回答未显示')
  await sleep(300)
  markdownRenders.clear()
  view.host.querySelector<HTMLButtonElement>('[aria-label="发送问题"]')!.click()
  await until(() => markdownRenders.has('新的回答'), '新回答未完成')
  const count = markdownRenders.get('旧回答') || 0
  view.close()
  // The surrounding state changes a few times at the start and end of a turn.
  if (count > 4) throw new Error(`阅读助手流式回答期间，旧回答重绘了 ${count} 次`)
  return `PASS: 阅读助手流式回答不重绘旧回答（${count} 次）`
}

async function knowledgeAssistant() {
  usePurposeModelStore.setState(state => ({ defaults: { ...state.defaults, organizer: model } }))
  const finished = { ...session, revision: 2, version_id: 'v2', history: [...session.history,
    { id: 'q2', role: 'user', content: '新问题' }, { id: 'a2', role: 'assistant', content: '新的助手回答' }] }
  window.fetch = async () => streamed({ type: 'done', session: finished })
  await useOrganizerStore.getState().restore('one')
  let commits = 0
  const view = mount(<Profiler id="page" onRender={() => { commits++ }}><OrganizerPage /></Profiler>)
  await until(() => markdownRenders.has('旧的助手回答'), '旧的助手回答未显示')
  await sleep(300)
  markdownRenders.clear()
  commits = 0
  await useOrganizerStore.getState().send({ instruction: '新问题', ...model, scope: { kind: 'all' } } as never)
  await until(() => markdownRenders.has('新的助手回答'), `助手新回答未完成：${useOrganizerStore.getState().error}`)
  const partial = [...markdownRenders.keys()].filter(text => text.startsWith('片段')).length
  view.close()
  if (partial < 3) throw new Error(`流式内容没有逐步显示（${partial} 次）`)
  if (partial > CHUNKS / 2) throw new Error(`助手每个片段都单独重绘：${partial}/${CHUNKS}`)
  if ((markdownRenders.get('旧的助手回答') || 0) > 3) throw new Error('助手旧回答随流式内容重绘')
  return `PASS: 知识助手按帧合并流式片段（${CHUNKS} 个片段，${partial} 次重绘，${commits} 次提交）`
}

async function run() {
  await reading.persist.rehydrate()
  useInterfaceStore.setState({ streamReading: true })
  return [await readingAssistant(), await knowledgeAssistant()]
}

const report = (payload: unknown) => {
  const output = document.createElement('pre')
  output.id = 'streaming-renders-result'
  output.textContent = JSON.stringify(payload)
  document.body.append(output)
}
void run().then(results => report({ ok: true, results }), error => report({ ok: false, error: String(error?.stack || error) }))
