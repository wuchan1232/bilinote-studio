// 在样例数据预览里用真实鼠标键盘事件检查界面稳定性：不连后端、不请求模型。
// 只跑部分用例：node scripts/check-ui-stability.mjs quiz select
// 复用已启动的预览：UI_PREVIEW_ORIGIN=http://127.0.0.1:21483 node scripts/check-ui-stability.mjs
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { existsSync, mkdtempSync, readFileSync, rmSync } from 'node:fs'
import { createServer } from 'node:http'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { resolveBrowserExecutable } from './browser-helper.mjs'
import { cases } from '../tests/ui-stability.cases.mjs'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const browserPath = resolveBrowserExecutable()
if (!browserPath) throw new Error('未找到可用的本地 Chrome/Chromium/Edge 浏览器，无法检查界面稳定性')

const sleep = ms => new Promise(resolve => setTimeout(resolve, ms))
const dir = mkdtempSync(path.join(tmpdir(), 'bilinote-ui-'))
const mime = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.png': 'image/png', '.woff2': 'font/woff2' }

async function startPreview() {
  if (process.env.UI_PREVIEW_ORIGIN) return { origin: process.env.UI_PREVIEW_ORIGIN, close: () => {} }
  const dist = path.join(dir, 'dist')
  const { build } = await import('vite')
  await build({ root, configFile: path.join(root, 'vite.ui-preview.config.ts'), logLevel: 'error', build: { outDir: dist, emptyOutDir: true, minify: false, reportCompressedSize: false } })
  const server = createServer((req, res) => {
    const file = path.join(dist, path.normalize(decodeURIComponent(new URL(req.url, 'http://local').pathname)))
    if (!file.startsWith(dist) || !existsSync(file) || !path.extname(file)) { res.writeHead(404).end(); return }
    res.writeHead(200, { 'Content-Type': mime[path.extname(file)] || 'application/octet-stream' }).end(readFileSync(file))
  })
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve))
  return { origin: `http://127.0.0.1:${server.address().port}`, close: () => server.close() }
}

async function startBrowser() {
  const profile = path.join(dir, 'profile')
  const args = ['--headless', '--disable-gpu', '--disable-extensions', '--disable-background-networking', '--no-first-run', '--no-default-browser-check', '--hide-scrollbars',
    // 无头环境没有鼠标设备，默认会按触屏处理悬停样式
    '--blink-settings=primaryHoverType=2,availableHoverTypes=2,primaryPointerType=4,availablePointerTypes=4', '--remote-debugging-port=0', `--user-data-dir=${profile}`]
  if (process.platform === 'linux') args.push('--no-sandbox', '--disable-dev-shm-usage')
  const proc = spawn(browserPath, [...args, 'about:blank'], { windowsHide: true, stdio: 'ignore' })
  const portFile = path.join(profile, 'DevToolsActivePort')
  for (let i = 0; i < 150 && !(existsSync(portFile) && readFileSync(portFile, 'utf8').includes('\n')); i += 1) await sleep(100)
  const [port, wsPath] = readFileSync(portFile, 'utf8').trim().split('\n')
  const socket = new WebSocket(`ws://127.0.0.1:${port}${wsPath}`)
  await new Promise((resolve, reject) => { socket.onopen = resolve; socket.onerror = reject })
  let seq = 0
  const waiting = new Map()
  socket.onmessage = event => {
    const message = JSON.parse(event.data)
    const entry = waiting.get(message.id)
    if (!entry) return
    waiting.delete(message.id)
    if (message.error) entry.reject(new Error(message.error.message))
    else entry.resolve(message.result)
  }
  const send = (method, params = {}, sessionId) => new Promise((resolve, reject) => {
    const id = ++seq
    waiting.set(id, { resolve, reject })
    socket.send(JSON.stringify({ id, method, params, sessionId }))
  })
  const close = async () => {
    const exited = new Promise(resolve => proc.once('exit', resolve))
    await send('Browser.close').catch(() => undefined)
    await Promise.race([exited, sleep(4000)])
    if (proc.exitCode === null) proc.kill()
  }
  return { send, close }
}

async function openPage(browser, origin, { query = '', width = 1440, height = 900 }) {
  const { browserContextId } = await browser.send('Target.createBrowserContext')
  const { targetId } = await browser.send('Target.createTarget', { url: 'about:blank', browserContextId, width, height })
  const { sessionId } = await browser.send('Target.attachToTarget', { targetId, flatten: true })
  const send = (method, params) => browser.send(method, params, sessionId)
  await send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: false })
  await send('Emulation.setFocusEmulationEnabled', { enabled: true })
  await send('Page.enable')

  // 传给页面的函数会被序列化，不能引用外部变量
  const evaluate = async (fn, ...params) => {
    const { result, exceptionDetails } = await send('Runtime.evaluate', { expression: `(${fn})(...${JSON.stringify(params)})`, awaitPromise: true, returnByValue: true })
    if (exceptionDetails) throw new Error(exceptionDetails.exception?.description || exceptionDetails.text)
    return result.value
  }
  const waitFor = async (selector, timeout = 12000) => {
    for (const end = Date.now() + timeout; Date.now() < end; await sleep(50)) {
      if (await evaluate(s => Boolean(document.querySelector(s)?.getClientRects().length), selector)) return
    }
    throw new Error(`等待超时：${selector}`)
  }
  const mouse = (type, x, y, button) => send('Input.dispatchMouseEvent', { type, x, y, button, clickCount: button === 'none' ? 0 : 1 })
  const clickAt = async (x, y, button = 'left') => {
    await mouse('mouseMoved', x, y, 'none')
    await mouse('mousePressed', x, y, button)
    // 真人点一下约按住 80 毫秒；按下后布局若移动，这次点击就会落空
    await sleep(80)
    await mouse('mouseReleased', x, y, button)
  }
  const click = async selector => {
    await waitFor(selector)
    const [x, y] = await evaluate(s => {
      const element = document.querySelector(s)
      element.scrollIntoView({ block: 'nearest' })
      const r = element.getBoundingClientRect()
      return [r.left + r.width / 2, r.top + r.height / 2]
    }, selector)
    await clickAt(x, y)
  }
  const key = async (name, code = name) => {
    const text = name === 'Enter' ? '\r' : undefined
    await send('Input.dispatchKeyEvent', { type: 'keyDown', key: name, code, text, windowsVirtualKeyCode: { Enter: 13, Escape: 27 }[name] })
    await send('Input.dispatchKeyEvent', { type: 'keyUp', key: name, code, windowsVirtualKeyCode: { Enter: 13, Escape: 27 }[name] })
  }
  const type = text => send('Input.insertText', { text })
  /** 执行 action 期间逐帧记录 probe 的返回值，返回去重后的序列。 */
  const record = async (probe, action, ms = 900) => {
    await evaluate(`(ms => {
      const probe = ${probe}
      const out = [], started = performance.now()
      window.__frames = new Promise(resolve => {
        const step = () => {
          const value = JSON.stringify(probe())
          if (out[out.length - 1] !== value) out.push(value)
          if (performance.now() - started < ms) requestAnimationFrame(step)
          else resolve(out.map(item => item === undefined ? null : JSON.parse(item)))
        }
        step()
      })
    })`, ms + 200)
    await action()
    return evaluate(() => window.__frames)
  }

  await send('Page.navigate', { url: `${origin}/ui-preview.html${query}` })
  await waitFor('.workspace-topbar', 30000)
  await sleep(1200)
  return { evaluate, waitFor, click, clickAt, key, type, record, sleep, close: () => browser.send('Target.disposeBrowserContext', { browserContextId }) }
}

const wanted = process.argv.slice(2)
const selected = cases.filter(item => !wanted.length || wanted.some(word => item.id.includes(word)))
assert.ok(selected.length, '没有匹配的用例')
const failures = []
let preview, browser
try {
  preview = await startPreview()
  browser = await startBrowser()
  const runCase = async item => {
    let page
    try {
      page = await openPage(browser, preview.origin, item)
      await item.run(page, assert)
      console.log(`ok   ${item.id} ${item.title}`)
    } catch (error) {
      failures.push(item.id)
      console.error(`FAIL ${item.id} ${item.title}\n     ${String(error.message).split('\n').slice(0, 6).join('\n     ')}`)
    } finally {
      await page?.close()
    }
  }
  const queue = [...selected]
  const work = async () => { while (queue.length) await runCase(queue.shift()) }
  await Promise.all(Array.from({ length: 3 }, work))
} finally {
  await browser?.close()
  preview?.close()
  rmSync(dir, { recursive: true, force: true, maxRetries: 6, retryDelay: 300 })
}
if (failures.length) {
  console.error(`界面稳定性检查未通过：${failures.join('、')}`)
  process.exit(1)
}
console.log(`PASS: ui stability (${selected.length})`)
