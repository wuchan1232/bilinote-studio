import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
import { readFileSync } from 'node:fs'

const require = createRequire(import.meta.url)
const { build } = createRequire(require.resolve('vite/package.json'))('esbuild')
async function loadTs(relPath) {
  const bundled = await build({
    entryPoints: [fileURLToPath(new URL(relPath, import.meta.url))],
    bundle: true, write: false, platform: 'node', format: 'esm', logLevel: 'warning',
  })
  return import(`data:text/javascript;base64,${Buffer.from(bundled.outputFiles[0].text).toString('base64')}`)
}
const api = await loadTs('../src/mobile/api.ts')
const cache = await loadTs('../src/mobile/audioCache.ts')
const text = path => readFileSync(new URL(path, import.meta.url), 'utf8')
const desktop = text('../src/services/audioStudy.ts')
const app = text('../src/mobile/MobileApp.tsx')
const mobile = text('../src/mobile/api.ts').split('export function mobileApi')[1]
for (const src of [mobile, desktop, app]) {
  assert.doesNotMatch(src, /[?&](?:x[-_])?(?:studio[-_]|companion[-_])?token\s*=|\/stream\?|searchParams\.(?:set|append)\(['"][^'"]*token/i)
}
assert.match(desktop, /getStudioAuthHeaders\s*\(/)
assert.match(desktop, /URL\.createObjectURL/)
assert.match(app, /<audio controls/)
assert.match(app, /URL\.revokeObjectURL/)
assert.doesNotMatch(mobile, /audio-study\/(?:generate|config)/)
const token = 'bnm_' + 'a'.repeat(48)
let expired = 0
const client = api.mobileApi(token, () => { expired++ })
assert.deepEqual(Object.keys(client).sort(), ['deck', 'note', 'notes', 'ping', 'rate', 'search', 'trackBlob', 'tracks'])
const blob = new Blob(['sound'], { type: 'audio/mpeg' })
assert.equal(await cache.saveCachedAudio({ track_id: 'one', title: 'one' }, blob), false)
assert.equal(await cache.getCachedAudio('one'), null)
assert.deepEqual(await cache.listCachedAudioIds(), [])
assert.equal(await cache.removeCachedAudio('one'), false)
const original = globalThis.fetch
const calls = []
let status = 403
try {
  globalThis.fetch = async (url, options) => {
    calls.push({ url, options })
    return new Response(blob, { status })
  }
  const denied = n => err => err instanceof api.ApiError && err.status === n
  for (const id of ['../bad', '?x', 'a/b', 'a#b', '%2f', '', token, 'a'.repeat(129)]) {
    await assert.rejects(client.trackBlob(id), denied(400))
  }
  await assert.rejects(api.mobileApi('bad', () => {}).trackBlob('one'), denied(403))
  assert.equal(calls.length, 0)
  await assert.rejects(client.trackBlob('one'), denied(403))
  assert.equal(expired, 1)
  status = 200
  assert.equal(await (await client.trackBlob('one')).text(), 'sound')
  for (const { url, options } of calls) {
    assert.equal(url, '/api/audio-study/tracks/one/stream')
    assert.deepEqual(options.headers, { 'X-Companion-Token': token })
    assert.equal(options.mode, 'same-origin')
    assert.equal(options.credentials, 'omit')
    assert.equal(options.redirect, 'error')
    assert.equal(options.cache, 'no-store')
    assert.equal(options.referrerPolicy, 'no-referrer')
  }
} finally { globalThis.fetch = original }
console.log('check-v010-audio: ok')
