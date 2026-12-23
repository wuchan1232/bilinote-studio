// Real headless Chromium/Edge CDP test for DistillQueuePanel confirmation dialogs inside WorkspaceRail.
// Covers pinned + hover-open modes (waiting >= 600ms after leaving popover into dialog),
// all 6 confirmation actions (confirm & cancel), real mouse pointer sequence, Escape, Enter,
// overlay click, double-click dedupe, and backend error toast presentation.
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
import http from 'node:http'
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { spawn } from 'node:child_process'
import assert from 'node:assert/strict'
import { resolveBrowserExecutable } from './browser-helper.mjs'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const require = createRequire(import.meta.url)
const { build } = createRequire(require.resolve('vite/package.json'))('esbuild')

const browserPath = resolveBrowserExecutable()
if (!browserPath) {
  throw new Error('未找到可用的本地 Chrome/Chromium/Edge 浏览器')
}

const outJsonPath = process.env.QUEUE_DIALOGS_JSON || ''
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms))

class CdpClient {
  constructor(wsUrl) {
    this.wsUrl = wsUrl
    this.nextId = 1
    this.pending = new Map()
  }
  async connect() {
    this.ws = new WebSocket(this.wsUrl)
    await new Promise((resolve, reject) => {
      this.ws.addEventListener('open', resolve, { once: true })
      this.ws.addEventListener('error', reject, { once: true })
    })
    this.ws.addEventListener('message', event => {
      const msg = JSON.parse(String(event.data))
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id)
        this.pending.delete(msg.id)
        if (msg.error) reject(new Error(msg.error.message || JSON.stringify(msg.error)))
        else resolve(msg.result)
      }
    })
  }
  send(method, params = {}) {
    const id = this.nextId++
    this.ws.send(JSON.stringify({ id, method, params }))
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        this.pending.delete(id)
        reject(new Error(`CDP timeout: ${method}`))
      }, 8000)
      this.pending.set(id, {
        resolve: v => { clearTimeout(timer); resolve(v) },
        reject: e => { clearTimeout(timer); reject(e) },
      })
    })
  }
  async eval(expression) {
    const res = await this.send('Runtime.evaluate', {
      expression,
      awaitPromise: true,
      returnByValue: true,
    })
    if (res.exceptionDetails) {
      throw new Error(`CDP eval error: ${JSON.stringify(res.exceptionDetails.exception?.description || res.exceptionDetails.text)}`)
    }
    return res.result?.value
  }
  async mouseMove(x, y) {
    await this.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x, y, button: 'none' })
  }
  async mouseClick(x, y, { button = 'left', clickCount = 1 } = {}) {
    await this.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x, y, button: 'none' })
    await this.send('Input.dispatchMouseEvent', { type: 'mousePressed', x, y, button, clickCount })
    await this.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x, y, button, clickCount })
  }
  async keyPress(key, code = key, vk = 0) {
    await this.send('Input.dispatchKeyEvent', { type: 'keyDown', key, code, windowsVirtualKeyCode: vk, nativeVirtualKeyCode: vk })
    await this.send('Input.dispatchKeyEvent', { type: 'keyUp', key, code, windowsVirtualKeyCode: vk, nativeVirtualKeyCode: vk })
  }
  close() {
    try { this.ws?.close() } catch {}
  }
}

async function waitForJson(url, timeoutMs = 10000) {
  const start = Date.now()
  while (Date.now() - start < timeoutMs) {
    try {
      const res = await fetch(url)
      if (res.ok) return await res.json()
    } catch {}
    await sleep(100)
  }
  throw new Error(`Timeout waiting for ${url}`)
}

function makeHarnessEntry(dir) {
  const entry = path.join(dir, 'entry.tsx')
  writeFileSync(entry, `
import React from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { ThemeProvider } from 'next-themes'
import { Toaster } from 'react-hot-toast'
import WorkspaceRail from '@/layouts/WorkspaceRail'
import { useDistillQueueStore } from '@/store/distillQueueStore'

declare global {
  interface Window {
    __queueTest: {
      refresh: () => Promise<void>
      getEvents: () => string[]
      clearEvents: () => void
      activeInfo: () => { tag: string; text: string; id: string; cls: string; inPopover: boolean }
      getState: () => {
        panelOpen: boolean
        popoverVisible: boolean
        dialogVisible: boolean
        dialogTitle: string
        dialogConfirmLabel: string
        dialogCancelLabel: string
        activeTexts: string[]
        recentSummary: Array<{ job_id: string; status: string; interrupted?: boolean; save_recovery_available?: boolean }>
        toasts: string[]
      }
      buttonRect: (selector: string, text?: string) => { x: number; y: number; left: number; top: number; right: number; bottom: number; width: number; height: number } | null
      focusTag: () => string
    }
  }
}

const events: string[] = []
for (const evt of ['pointerdown', 'mousedown', 'pointerup', 'mouseup', 'click']) {
  document.addEventListener(evt, () => events.push(evt), true)
}

function Harness() {
  React.useEffect(() => {
    void useDistillQueueStore.getState().refresh()
  }, [])
  return (
    <ThemeProvider attribute="class" defaultTheme="light">
      <MemoryRouter initialEntries={['/?view=create']}>
        <div className="workspace" style={{ width: '1280px', height: '800px', display: 'flex', position: 'relative' }}>
          <WorkspaceRail active="create" onCreateClick={() => {}} />
          <main style={{ flex: 1, padding: '24px', position: 'relative' }}>
            <button id="outside-area" type="button" style={{ position: 'absolute', right: 40, bottom: 40, width: 120, height: 40 }}>外部空白区</button>
          </main>
        </div>
        <Toaster />
      </MemoryRouter>
    </ThemeProvider>
  )
}

window.__queueTest = {
  refresh: () => useDistillQueueStore.getState().refresh(),
  getEvents: () => [...events],
  clearEvents: () => { events.length = 0 },
  activeInfo: () => {
    const el = document.activeElement as HTMLElement | null
    const popover = document.getElementById('distill-queue-popover')
    return {
      tag: el?.tagName || '',
      text: (el?.textContent || '').trim(),
      id: el?.id || '',
      cls: String(el?.className || ''),
      inPopover: Boolean(el && popover?.contains(el)),
    }
  },
  getState: () => {
    const st = useDistillQueueStore.getState()
    const popover = document.getElementById('distill-queue-popover')
    const dialog = document.querySelector('[role="alertdialog"], [data-slot="dialog-content"]')
    const title = dialog?.querySelector('[data-slot="dialog-title"]')?.textContent?.trim() || ''
    const btns = dialog ? [...dialog.querySelectorAll('[data-slot="dialog-footer"] button')].map(b => (b.textContent || '').trim()) : []
    const toasts = [...document.querySelectorAll('[role="status"], [data-sonner-toast]')].map(el => (el.textContent || '').trim()).filter(Boolean)
    return {
      panelOpen: st.panelOpen,
      popoverVisible: Boolean(popover),
      dialogVisible: Boolean(dialog),
      dialogTitle: title,
      dialogCancelLabel: btns[0] || '',
      dialogConfirmLabel: btns[1] || '',
      activeTexts: [...document.querySelectorAll('[role="alertdialog"] button')].map(b => (b.textContent || '').trim()),
      recentSummary: st.recentJobs.map(j => ({
        job_id: j.job_id,
        status: j.status,
        interrupted: j.interrupted,
        save_recovery_available: j.save_recovery_available,
      })),
      toasts,
    }
  },
  buttonRect: (selector, text) => {
    const els = [...document.querySelectorAll(selector)]
    const target = text
      ? (els.find(el => (el.textContent || '').trim() === text)
        || els.find(el => (el.textContent || '').trim().includes(text)))
      : els[0]
    if (!target) return null
    const r = target.getBoundingClientRect()
    return { x: r.left + r.width / 2, y: r.top + r.height / 2, left: r.left, top: r.top, right: r.right, bottom: r.bottom, width: r.width, height: r.height }
  },
  focusTag: () => document.activeElement?.tagName || '',
}

createRoot(document.getElementById('root')!).render(<Harness />)
`)
  return entry
}

const cssContent = [
  'src/index.css',
  'src/accent.css',
  'src/layouts/workspace.css',
  'src/components/DistillQueue/distill-queue.css',
].map(rel => readFileSync(path.join(root, rel), 'utf8')).join('\n')

// Minimal layout styling without Tailwind compile step so Radix Dialog overlay & popover geometry are real.
const minimalCss = `
* { box-sizing: border-box; }
html, body, #root { margin: 0; padding: 0; width: 100%; height: 100%; font-family: system-ui, sans-serif; }
.workspace-rail { width: 56px; height: 100%; position: relative; background: #f2f2f4; }
.workspace-rail-create-wrap { position: relative; width: 40px; height: 40px; margin: 12px auto; }
.workspace-icon { width: 40px; height: 40px; display: grid; place-items: center; }
.workspace-rail-badge { position: absolute; right: -4px; bottom: -4px; width: 20px; height: 20px; border-radius: 999px; font-size: 11px; }
.distill-queue-popover { position: fixed; left: 68px; top: 12px; width: 380px; max-height: 680px; overflow: auto; background: #fff; border: 1px solid #ccc; border-radius: 12px; padding: 12px; z-index: 40; }
.distill-job-card { border: 1px solid #e5e5e5; border-radius: 8px; padding: 8px; margin: 6px 0; }
.distill-job-actions { display: flex; gap: 6px; margin-top: 4px; }
.distill-job-action-btn, .distill-queue-link-btn, .distill-queue-close { border: 1px solid #ccc; padding: 4px 8px; border-radius: 6px; background: #f8f8f8; cursor: pointer; }
[data-slot="dialog-overlay"] { position: fixed; inset: 0; z-index: 50; background: rgba(0,0,0,0.45); }
[data-slot="dialog-content"] { position: fixed; left: 50%; top: 50%; transform: translate(-50%, -50%); width: 420px; padding: 20px; background: #fff; border-radius: 16px; border: 1px solid #ccc; z-index: 51; }
[data-slot="dialog-footer"] { display: flex; justify-content: flex-end; gap: 8px; margin-top: 16px; }
[data-slot="dialog-footer"] button { padding: 6px 14px; border: 1px solid #aaa; border-radius: 8px; cursor: pointer; background: #fff; }
`

function makeJob(overrides) {
  return {
    job_id: 'job-x',
    task_id: 'task-x',
    kind: 'generate',
    batch_id: null,
    title: '合成验收任务',
    status: 'FAILED',
    progress: 0,
    stage_message: '已中断',
    model_name: 'mock-model',
    provider_id: 'mock-provider',
    created_at: '2026-12-22T09:00:00Z',
    started_at: '2026-12-22T09:00:01Z',
    finished_at: '2026-12-22T09:00:02Z',
    updated_at: '2026-12-22T09:00:02Z',
    error_summary: '已中断，可继续',
    retryable: true,
    interrupted: true,
    save_recovery_available: false,
    note_archived: false,
    ...overrides,
  }
}

const dir = mkdtempSync(path.join(tmpdir(), 'bn-queue-dialogs-'))
let server = null
let browserProc = null
let cdp = null

try {
  const entry = makeHarnessEntry(dir)
  const bundlePath = path.join(dir, 'bundle.js')
  await build({
    entryPoints: [entry],
    outfile: bundlePath,
    bundle: true,
    platform: 'browser',
    format: 'iife',
    jsx: 'automatic',
    absWorkingDir: root,
    nodePaths: [path.join(root, 'node_modules')],
    loader: { '.css': 'empty', '.svg': 'dataurl', '.png': 'dataurl' },
    alias: { '@': path.join(root, 'src') },
    define: {
      'import.meta.env': JSON.stringify({ VITE_API_BASE_URL: '/api' }),
      'process.env.NODE_ENV': '"production"',
    },
    logLevel: 'warning',
  })

  const html = `<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><style>${minimalCss}</style></head><body><div id="root"></div><script src="/bundle.js"></script></body></html>`
  const bundleBuf = readFileSync(bundlePath)

  let scenarioState = { active: [], recent: [] }
  let requests = []
  let apiBehavior = { delayMs: 0, failCode: 0, failMsg: '' }
  let modelCalls = 0

  const resetApi = (nextState, behavior = {}) => {
    scenarioState = {
      active: nextState.active.map(j => ({ ...j })),
      recent: nextState.recent.map(j => ({ ...j })),
    }
    requests = []
    modelCalls = 0
    apiBehavior = { delayMs: 0, failCode: 0, failMsg: '', ...behavior }
  }

  // Expose a clean global error handler & timeout guard
  const HARD_TIMEOUT_MS = 480000
  const hardTimer = setTimeout(() => {
    console.error('HARD_TIMEOUT')
    process.exit(2)
  }, HARD_TIMEOUT_MS)
  hardTimer.unref?.()

  server = http.createServer(async (req, res) => {
    const url = new URL(req.url || '/', 'http://127.0.0.1')
    if (url.pathname === '/') {
      res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' })
      res.end(html)
      return
    }
    if (url.pathname === '/bundle.js') {
      res.writeHead(200, { 'Content-Type': 'application/javascript; charset=utf-8' })
      res.end(bundleBuf)
      return
    }
    if (url.pathname === '/api/jobs' && req.method === 'GET') {
      res.writeHead(200, { 'Content-Type': 'application/json' })
      res.end(JSON.stringify({ code: 0, msg: 'ok', data: { active: scenarioState.active, recent: scenarioState.recent, active_count: scenarioState.active.length } }))
      return
    }
    if (url.pathname.startsWith('/api/jobs/events')) {
      res.writeHead(200, { 'Content-Type': 'text/event-stream' })
      res.end()
      return
    }
    let body = ''
    for await (const chunk of req) body += chunk
    const parsedBody = body ? JSON.parse(body) : null
    if (req.method === 'POST' && url.pathname.startsWith('/api/jobs/')) {
      requests.push({ method: req.method, path: url.pathname, body: parsedBody, ts: Date.now() })
      if (apiBehavior.delayMs > 0) await sleep(apiBehavior.delayMs)
      if (apiBehavior.failCode) {
        res.writeHead(apiBehavior.failCode, { 'Content-Type': 'application/json' })
        res.end(JSON.stringify({ code: apiBehavior.failCode, msg: apiBehavior.failMsg || '模拟后端拒绝操作', data: null }))
        return
      }
      const mRetry = url.pathname.match(/^\/api\/jobs\/([^/]+)\/retry$/)
      if (mRetry) {
        const jid = decodeURIComponent(mRetry[1])
        const target = scenarioState.recent.find(j => j.job_id === jid)
        if (!target) { res.writeHead(404); res.end(JSON.stringify({ code: 404, msg: 'not found', data: null })); return }
        if (target.save_recovery_available) {
          target.status = 'SUCCESS'
          target.interrupted = false
          target.retryable = false
          target.save_recovery_available = false
          target.error_summary = null
        } else {
          modelCalls += 1
          target.status = 'QUEUED'
          target.interrupted = false
          scenarioState.recent = scenarioState.recent.filter(j => j.job_id !== jid)
          scenarioState.active.push(target)
        }
        res.writeHead(200, { 'Content-Type': 'application/json' })
        res.end(JSON.stringify({ code: 0, msg: 'ok', data: target }))
        return
      }
      if (url.pathname === '/api/jobs/resume-interrupted') {
        const ids = parsedBody?.job_ids || scenarioState.recent.filter(j => j.interrupted && j.retryable).map(j => j.job_id)
        const resumed = []
        for (const jid of ids) {
          const target = scenarioState.recent.find(j => j.job_id === jid)
          if (!target) continue
          if (target.save_recovery_available) {
            target.status = 'SUCCESS'
            target.interrupted = false
            target.retryable = false
            target.save_recovery_available = false
          } else {
            modelCalls += 1
            target.status = 'QUEUED'
            target.interrupted = false
            scenarioState.recent = scenarioState.recent.filter(j => j.job_id !== jid)
            scenarioState.active.push(target)
          }
          resumed.push(target)
        }
        res.writeHead(200, { 'Content-Type': 'application/json' })
        res.end(JSON.stringify({ code: 0, msg: 'ok', data: { resumed, failed: [] } }))
        return
      }
      const mCancel = url.pathname.match(/^\/api\/jobs\/([^/]+)\/cancel$/)
      if (mCancel) {
        const jid = decodeURIComponent(mCancel[1])
        const target = scenarioState.active.find(j => j.job_id === jid)
        if (target) {
          target.status = 'CANCELLED'
          scenarioState.active = scenarioState.active.filter(j => j.job_id !== jid)
          scenarioState.recent.unshift(target)
        }
        res.writeHead(200, { 'Content-Type': 'application/json' })
        res.end(JSON.stringify({ code: 0, msg: 'ok', data: { job_id: jid, cancelled: true } }))
        return
      }
    }
    res.writeHead(200, { 'Content-Type': 'application/json' })
    res.end(JSON.stringify({ code: 0, msg: 'ok', data: [] }))
  })

  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve))
  const port = server.address().port
  const baseUrl = `http://127.0.0.1:${port}`

  const debugPort = 9222 + Math.floor(Math.random() * 500)
  const browserArgs = [
    '--headless=new',
    '--disable-gpu',
    '--no-first-run',
    '--no-default-browser-check',
    ...(process.platform === 'linux' ? ['--no-sandbox', '--disable-setuid-sandbox', '--disable-dev-shm-usage'] : []),
    `--remote-debugging-port=${debugPort}`,
    `--user-data-dir=${path.join(dir, 'profile')}`,
    '--window-size=1280,800',
    baseUrl,
  ]
  browserProc = spawn(browserPath, browserArgs, { windowsHide: true, stdio: 'ignore' })

  const targets = await waitForJson(`http://127.0.0.1:${debugPort}/json/list`)
  const pageTarget = targets.find(t => t.type === 'page') || targets[0]
  assert(pageTarget?.webSocketDebuggerUrl, 'No CDP page target')
  cdp = new CdpClient(pageTarget.webSocketDebuggerUrl)
  await cdp.connect()
  await cdp.send('Runtime.enable')
  await cdp.send('Page.enable')
  const runtimeErrors = []
  cdp.ws.addEventListener('message', event => {
    const msg = JSON.parse(String(event.data))
    if (msg.method === 'Runtime.exceptionThrown') {
      runtimeErrors.push(msg.params?.exceptionDetails?.exception?.description || msg.params?.exceptionDetails?.text || 'unknown')
    }
  })
  const startWait = Date.now()
  while (Date.now() - startWait < 8000) {
    const ready = await cdp.eval('Boolean(window.__queueTest)')
    if (ready) break
    await sleep(100)
  }
  const hasHarness = await cdp.eval('Boolean(window.__queueTest)')
  if (!hasHarness) {
    throw new Error(`Harness failed to mount. runtimeErrors=${JSON.stringify(runtimeErrors)}`)
  }

  const openPinned = async () => {
    await cdp.eval('window.__queueTest.refresh()')
    await sleep(100)
    const rect = await cdp.eval(`window.__queueTest.buttonRect('.workspace-rail-badge')`)
    if (rect && rect.width > 0) {
      await cdp.mouseClick(rect.x, rect.y)
    } else {
      const wrap = await cdp.eval(`window.__queueTest.buttonRect('.workspace-rail-create-wrap')`)
      await cdp.mouseClick(wrap.x, wrap.y, { button: 'right' })
    }
    await sleep(120)
    const st = await cdp.eval('window.__queueTest.getState()')
    assert.equal(st.popoverVisible, true, 'Pinned popover did not open')
  }

  const closeAll = async () => {
    await cdp.mouseMove(1100, 700)
    const st = await cdp.eval('window.__queueTest.getState()')
    if (st.dialogVisible) {
      await cdp.keyPress('Escape', 'Escape', 27)
      await sleep(80)
    }
    const st2 = await cdp.eval('window.__queueTest.getState()')
    if (st2.popoverVisible) {
      await cdp.mouseClick(1100, 700)
      await sleep(80)
    }
    await sleep(60)
  }

  const openHover = async () => {
    await cdp.eval('window.__queueTest.refresh()')
    await sleep(50)
    await cdp.mouseMove(900, 600)
    await sleep(260)
    const stPre = await cdp.eval('window.__queueTest.getState()')
    if (stPre.popoverVisible) {
      await cdp.mouseClick(900, 600)
      await sleep(80)
    }
    const wrap = await cdp.eval(`window.__queueTest.buttonRect('.workspace-rail-create-wrap')`)
    await cdp.mouseMove(wrap.x, wrap.y)
    const start = Date.now()
    let st = await cdp.eval('window.__queueTest.getState()')
    while (!st.popoverVisible && Date.now() - start < 1500) {
      await sleep(40)
      st = await cdp.eval('window.__queueTest.getState()')
    }
    assert.equal(st.popoverVisible, true, 'Hover popover did not open')
    const pop = await cdp.eval(`window.__queueTest.buttonRect('#distill-queue-popover')`)
    await cdp.mouseMove(pop.x, pop.y)
    await sleep(40)
  }

  console.log('HARNESS_READY')
  const matrixResults = []

  const actions = [
    {
      name: 'single_continue',
      triggerText: '继续',
      expectTitle: '继续这个任务？',
      expectConfirm: '继续',
      expectPath: '/api/jobs/j-cont/retry',
      expectModelCalls: 1,
      seed: () => ({ active: [], recent: [makeJob({ job_id: 'j-cont', interrupted: true, save_recovery_available: false })] }),
    },
    {
      name: 'single_retry',
      triggerText: '重试',
      expectTitle: '重新生成笔记？',
      expectConfirm: '确认重新生成',
      expectPath: '/api/jobs/j-retry/retry',
      expectModelCalls: 1,
      seed: () => ({ active: [], recent: [makeJob({ job_id: 'j-retry', status: 'FAILED', interrupted: false, error_summary: '上游超时' })] }),
    },
    {
      name: 'single_save_recovery',
      triggerText: '恢复保存',
      expectTitle: '恢复保存已有正文？',
      expectConfirm: '恢复保存',
      expectPath: '/api/jobs/j-save/retry',
      expectModelCalls: 0,
      seed: () => ({ active: [], recent: [makeJob({ job_id: 'j-save', interrupted: true, save_recovery_available: true })] }),
    },
    {
      name: 'batch_mixed',
      triggerText: '全部继续（2）',
      expectTitle: '继续 2 个中断的任务？',
      expectConfirm: '全部继续',
      expectPath: '/api/jobs/resume-interrupted',
      expectModelCalls: 1,
      seed: () => ({
        active: [],
        recent: [
          makeJob({ job_id: 'j-mix-save', interrupted: true, save_recovery_available: true }),
          makeJob({ job_id: 'j-mix-run', interrupted: true, save_recovery_available: false }),
        ],
      }),
    },
    {
      name: 'batch_save_only',
      triggerText: '全部继续（2）',
      expectTitle: '恢复保存 2 个任务？',
      expectConfirm: '全部恢复保存',
      expectPath: '/api/jobs/resume-interrupted',
      expectModelCalls: 0,
      seed: () => ({
        active: [],
        recent: [
          makeJob({ job_id: 'j-so-1', interrupted: true, save_recovery_available: true }),
          makeJob({ job_id: 'j-so-2', interrupted: true, save_recovery_available: true }),
        ],
      }),
    },
    {
      name: 'active_cancel',
      triggerText: '取消',
      expectTitle: '取消这次生成？',
      expectConfirm: '确认取消',
      expectPath: '/api/jobs/j-act/cancel',
      expectModelCalls: 0,
      seed: () => ({ active: [makeJob({ job_id: 'j-act', status: 'SUMMARIZING', interrupted: false, retryable: false, finished_at: null })], recent: [] }),
    },
  ]

  // 1. Both open modes × all 6 actions × (cancel + confirm)
  for (const openMode of ['pinned', 'hover']) {
    for (const spec of actions) {
      for (const decision of ['cancel', 'confirm']) {
        console.log('STEP_START', openMode, spec.name, decision)
        await closeAll()
        console.log('STEP_CLOSED', openMode, spec.name, decision)
        resetApi(spec.seed())
        if (openMode === 'pinned') await openPinned()
        else await openHover()
        console.log('STEP_OPENED', openMode, spec.name, decision)

        const trigRect = await cdp.eval(`window.__queueTest.buttonRect('#distill-queue-popover button', ${JSON.stringify(spec.triggerText)})`)
        assert(trigRect, `Missing trigger ${spec.triggerText} in ${openMode}/${spec.name}`)
        await cdp.mouseClick(trigRect.x, trigRect.y)
        await sleep(100)

        let st = await cdp.eval('window.__queueTest.getState()')
        assert.equal(st.dialogVisible, true, `Dialog did not open for ${openMode}/${spec.name}`)
        assert.equal(st.dialogTitle, spec.expectTitle)
        assert.equal(st.dialogConfirmLabel, spec.expectConfirm)

        if (openMode === 'hover') {
          // Move pointer into dialog (outside popover!) and wait >= 600ms (> 220ms hover timer)
          const dlgRect = await cdp.eval(`window.__queueTest.buttonRect('[data-slot="dialog-content"]')`)
          await cdp.mouseMove(dlgRect.x, dlgRect.top + 20)
          await sleep(620)
          st = await cdp.eval('window.__queueTest.getState()')
          assert.equal(st.popoverVisible, true, `Hover popover closed prematurely after 620ms in ${spec.name}`)
          assert.equal(st.dialogVisible, true, `Dialog unmounted prematurely after 620ms in ${spec.name}`)
        }

        console.log('RUN_CASE', openMode, spec.name, decision)

        const btnLabel = decision === 'cancel' ? st.dialogCancelLabel : st.dialogConfirmLabel
        await cdp.eval('window.__queueTest.clearEvents()')
        const btnRect = await cdp.eval(`window.__queueTest.buttonRect('[data-slot="dialog-footer"] button', ${JSON.stringify(btnLabel)})`)
        assert(btnRect, `Missing dialog button ${btnLabel}`)
        await cdp.mouseClick(btnRect.x, btnRect.y)
        await sleep(180)
        const evtSeq = await cdp.eval('window.__queueTest.getEvents()')
        assert(evtSeq.includes('pointerdown') && evtSeq.includes('mousedown') && evtSeq.includes('pointerup') && evtSeq.includes('mouseup') && evtSeq.includes('click'),
          `Incomplete pointer sequence in ${openMode}/${spec.name}/${decision}: ${JSON.stringify(evtSeq)}`)

        const after = await cdp.eval('window.__queueTest.getState()')
        const activeAfter = await cdp.eval('window.__queueTest.activeInfo()')
        assert.equal(after.dialogVisible, false, `Dialog stayed open in ${openMode}/${spec.name}/${decision}`)
        assert.equal(after.popoverVisible, true, `Popover closed unexpectedly in ${openMode}/${spec.name}/${decision}`)
        if (decision === 'cancel') {
          assert.equal(requests.length, 0, `Cancel emitted request in ${openMode}/${spec.name}`)
          assert.equal(activeAfter.text, spec.triggerText, `Focus did not return to trigger after cancel in ${openMode}/${spec.name}: ${JSON.stringify(activeAfter)}`)
        } else {
          assert.equal(requests.length, 1, `Confirm request count != 1 in ${openMode}/${spec.name}: ${requests.length}`)
          assert.equal(requests[0].path, spec.expectPath)
          assert.equal(modelCalls, spec.expectModelCalls, `Model calls mismatch in ${openMode}/${spec.name}`)
        }
        matrixResults.push({
          case: `${openMode}:${spec.name}:${decision}`,
          dialog_title: st.dialogTitle,
          button_clicked: btnLabel,
          pointer_sequence: evtSeq.slice(0, 5),
          request_count: requests.length,
          model_calls: modelCalls,
          popover_stayed_open: after.popoverVisible,
          focus_returned_to_trigger: decision === 'cancel' ? activeAfter.text === spec.triggerText : null,
          final_recent_statuses: after.recentSummary.map(r => `${r.job_id}:${r.status}`),
          ok: true,
        })
      }
    }
  }

  // 2. Escape closes dialog only (focus back to trigger), 2nd Escape closes popover
  await closeAll()
  resetApi({ active: [], recent: [makeJob({ job_id: 'j-esc', interrupted: true, save_recovery_available: true })] })
  await openPinned()
  let trig = await cdp.eval(`window.__queueTest.buttonRect('#distill-queue-popover button', '恢复保存')`)
  await cdp.mouseClick(trig.x, trig.y)
  await sleep(100)
  await cdp.keyPress('Escape', 'Escape', 27)
  await sleep(120)
  let escSt1 = await cdp.eval('window.__queueTest.getState()')
  let escFocus1 = await cdp.eval('window.__queueTest.activeInfo()')
  assert.equal(escSt1.dialogVisible, false)
  assert.equal(escSt1.popoverVisible, true)
  assert.equal(escFocus1.text, '恢复保存', `Escape did not restore focus: ${JSON.stringify(escFocus1)}`)
  assert.equal(requests.length, 0)
  await cdp.keyPress('Escape', 'Escape', 27)
  await sleep(120)
  let escSt2 = await cdp.eval('window.__queueTest.getState()')
  assert.equal(escSt2.popoverVisible, false, 'Second Escape did not close popover')
  matrixResults.push({ case: 'keyboard:escape_layered_and_focus', first_esc_popover_open: true, first_esc_focus: escFocus1.text, second_esc_popover_open: false, request_count: 0, ok: true })

  // 3. Keyboard Enter (cancel -> 0 req & focus back; Tab to confirm -> 1 req)
  await closeAll()
  resetApi({ active: [], recent: [makeJob({ job_id: 'j-enter', interrupted: true, save_recovery_available: true })] })
  await openPinned()
  trig = await cdp.eval(`window.__queueTest.buttonRect('#distill-queue-popover button', '恢复保存')`)
  await cdp.mouseClick(trig.x, trig.y)
  await sleep(100)
  await cdp.eval(`document.querySelector('[data-slot="dialog-footer"] button')?.focus()`)
  await sleep(50)
  // CDP synthetic Enter needs keyDown text="\r" or explicit keyboard click activation for HTML <button>
  await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Enter', code: 'Enter', text: '\r', unmodifiedText: '\r', windowsVirtualKeyCode: 13, nativeVirtualKeyCode: 13 })
  await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13, nativeVirtualKeyCode: 13 })
  await sleep(220)
  assert.equal(requests.length, 0)
  assert.equal((await cdp.eval('window.__queueTest.getState()')).popoverVisible, true)
  const enterFocus1 = await cdp.eval('window.__queueTest.activeInfo()')
  assert.equal(enterFocus1.text, '恢复保存', `Enter cancel focus mismatch: ${JSON.stringify(enterFocus1)}`)
  // Open again, focus confirm button and press Enter
  await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Enter', code: 'Enter', text: '\r', unmodifiedText: '\r', windowsVirtualKeyCode: 13, nativeVirtualKeyCode: 13 })
  await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13, nativeVirtualKeyCode: 13 })
  await sleep(160)
  await cdp.eval(`document.querySelectorAll('[data-slot="dialog-footer"] button')[1]?.focus()`)
  await sleep(60)
  await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Enter', code: 'Enter', text: '\r', unmodifiedText: '\r', windowsVirtualKeyCode: 13, nativeVirtualKeyCode: 13 })
  await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13, nativeVirtualKeyCode: 13 })
  await sleep(220)
  assert.equal(requests.length, 1, `Enter confirm expected 1 request, got ${requests.length}`)
  matrixResults.push({ case: 'keyboard:enter_cancel_then_confirm', cancel_requests: 0, confirm_requests: 1, model_calls: modelCalls, ok: true })

  // 4. Overlay click closes dialog only & restores focus; subsequent outside click closes popover
  await closeAll()
  resetApi({ active: [], recent: [makeJob({ job_id: 'j-ovl', interrupted: true, save_recovery_available: false })] })
  await openPinned()
  trig = await cdp.eval(`window.__queueTest.buttonRect('#distill-queue-popover button', '继续')`)
  await cdp.mouseClick(trig.x, trig.y)
  await sleep(100)
  await cdp.mouseClick(1100, 700) // hits [data-slot="dialog-overlay"] outside dialog content & popover
  await sleep(140)
  let ovlSt1 = await cdp.eval('window.__queueTest.getState()')
  let ovlFocus = await cdp.eval('window.__queueTest.activeInfo()')
  assert.equal(ovlSt1.dialogVisible, false)
  assert.equal(ovlSt1.popoverVisible, true, 'Overlay click closed parent popover!')
  assert.equal(ovlFocus.text, '继续', `Overlay click did not restore focus: ${JSON.stringify(ovlFocus)}`)
  assert.equal(requests.length, 0)
  await cdp.mouseClick(1100, 700) // ordinary outside click now closes popover
  await sleep(140)
  assert.equal((await cdp.eval('window.__queueTest.getState()')).popoverVisible, false, 'Normal outside click failed to close popover')
  matrixResults.push({ case: 'overlay_then_outside_click', overlay_kept_popover: true, focus_returned: ovlFocus.text, outside_closed_popover: true, request_count: 0, ok: true })

  // 5. Double-click dedupe under 250ms backend latency
  await closeAll()
  resetApi({ active: [], recent: [makeJob({ job_id: 'j-dbl', interrupted: true, save_recovery_available: true })] }, { delayMs: 250 })
  await openPinned()
  trig = await cdp.eval(`window.__queueTest.buttonRect('#distill-queue-popover button', '恢复保存')`)
  await cdp.mouseClick(trig.x, trig.y)
  await sleep(100)
  const cfRect = await cdp.eval(`window.__queueTest.buttonRect('[data-slot="dialog-footer"] button', '恢复保存')`)
  await cdp.mouseClick(cfRect.x, cfRect.y)
  await sleep(30)
  await cdp.mouseClick(cfRect.x, cfRect.y)
  await sleep(420)
  assert.equal(requests.length, 1, `Double-click emitted ${requests.length} requests!`)
  matrixResults.push({ case: 'double_click_dedupe', delay_ms: 250, request_count: requests.length, ok: true })

  // 6. Backend error toast presentation & unlock
  await closeAll()
  resetApi({ active: [], recent: [makeJob({ job_id: 'j-err', interrupted: true, save_recovery_available: true })] }, { failCode: 409, failMsg: '模拟保存冲突：请检查详情' })
  await openPinned()
  trig = await cdp.eval(`window.__queueTest.buttonRect('#distill-queue-popover button', '恢复保存')`)
  await cdp.mouseClick(trig.x, trig.y)
  await sleep(100)
  const cfErr = await cdp.eval(`window.__queueTest.buttonRect('[data-slot="dialog-footer"] button', '恢复保存')`)
  await cdp.mouseClick(cfErr.x, cfErr.y)
  await sleep(220)
  const errSt = await cdp.eval('window.__queueTest.getState()')
  assert.equal(requests.length, 1)
  assert(errSt.toasts.some(t => t.includes('模拟保存冲突')), `Error toast missing: ${JSON.stringify(errSt.toasts)}`)
  assert.equal(errSt.popoverVisible, true)
  matrixResults.push({ case: 'backend_error_toast', request_count: requests.length, toasts: errSt.toasts, ok: true })

  const summary = {
    ok: true,
    total_cases: matrixResults.length,
    browser_path: browserPath,
    css_loaded_bytes: cssContent.length,
    cases: matrixResults,
  }
  if (outJsonPath) {
    writeFileSync(outJsonPath, JSON.stringify(summary, null, 2), 'utf8')
  }
  console.log(`PASS: distill-queue-dialogs matrix (${matrixResults.length} cases)`)
} finally {
  cdp?.close()
  if (browserProc) {
    try { browserProc.kill() } catch {}
    await sleep(300)
  }
  server?.close()
  try {
    rmSync(dir, { recursive: true, force: true, maxRetries: 6, retryDelay: 300 })
  } catch {
    // Headless Edge child may still release profile files asynchronously on Windows.
  }
}
