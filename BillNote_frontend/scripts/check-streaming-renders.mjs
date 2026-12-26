import { createRequire } from 'node:module'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { spawn } from 'node:child_process'
import { buildHeadlessBrowserArgs, resolveBrowserExecutable } from './browser-helper.mjs'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const require = createRequire(import.meta.url)
const { build } = createRequire(require.resolve('vite/package.json'))('esbuild')

const browserPath = resolveBrowserExecutable()
if (!browserPath) {
  throw new Error('未找到可用的本地 Chrome/Chromium/Edge 浏览器，无法统计流式回答的重绘次数')
}

const dir = mkdtempSync(path.join(tmpdir(), 'bilinote-streaming-'))
try {
  const bundlePath = path.join(dir, 'bundle.js')
  await build({
    entryPoints: [path.join(root, 'tests/streaming-renders.browser.tsx')],
    outfile: bundlePath,
    bundle: true,
    platform: 'browser',
    format: 'iife',
    jsx: 'automatic',
    loader: { '.css': 'empty', '.svg': 'dataurl', '.png': 'dataurl' },
    alias: {
      '@': path.join(root, 'src'),
      '@/utils/recordStorageDriver': path.join(root, 'tests/shims/recordStorageDriver.ts'),
      'react-markdown': path.join(root, 'tests/shims/counted-markdown.tsx'),
      'react-hot-toast': path.join(root, 'tests/shims/toast.ts'),
    },
    define: {
      'import.meta.env': JSON.stringify({ VITE_API_BASE_URL: '/api' }),
      'process.env.NODE_ENV': '"development"',
      __APP_VERSION__: '"test"',
    },
    logLevel: 'warning',
  })

  const htmlPath = path.join(dir, 'index.html')
  writeFileSync(
    htmlPath,
    `<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"></head><body><script src="${pathToFileURL(bundlePath).href}"></script></body></html>`,
  )

  const proc = spawn(
    browserPath,
    buildHeadlessBrowserArgs({
      profileDir: path.join(dir, 'profile'),
      url: pathToFileURL(htmlPath).href,
      extraArgs: ['--virtual-time-budget=25000'],
    }),
    { windowsHide: true },
  )

  let out = ''
  let err = ''
  proc.stdout.setEncoding('utf8').on('data', chunk => { out += chunk })
  proc.stderr.setEncoding('utf8').on('data', chunk => { err += chunk })
  const code = await new Promise((resolve, reject) => {
    proc.on('close', resolve)
    proc.on('error', reject)
  })
  const match = out.match(/<pre id="streaming-renders-result">([\s\S]*?)<\/pre>/)
  if (code || !match) {
    throw new Error(`Browser runner failed (exit ${code}): ${err.slice(-2000)}\n${out.slice(-2000)}`)
  }
  const decoded = match[1]
    .replaceAll('&quot;', '"')
    .replaceAll('&lt;', '<')
    .replaceAll('&gt;', '>')
    .replaceAll('&amp;', '&')
  const payload = JSON.parse(decoded)
  if (!payload.ok) {
    throw new Error(payload.error || 'Streaming render test failed')
  }
  for (const line of payload.results) {
    console.log(line)
  }
  console.log('PASS: streaming renders')
} finally {
  rmSync(dir, { recursive: true, force: true, maxRetries: 6, retryDelay: 300 })
}
