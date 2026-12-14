import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
import { readFileSync } from 'node:fs'
import { runInNewContext } from 'node:vm'

const require = createRequire(import.meta.url)
const { build } = createRequire(require.resolve('vite/package.json'))('esbuild')
async function loadTs(relPath) {
  const bundled = await build({
    entryPoints: [fileURLToPath(new URL(relPath, import.meta.url))],
    bundle: true, write: false, platform: 'node', format: 'esm', logLevel: 'warning',
  })
  return import(`data:text/javascript;base64,${Buffer.from(bundled.outputFiles[0].text).toString('base64')}`)
}
const qr = await loadTs('../src/utils/qrSvg.ts')
const api = await loadTs('../src/mobile/api.ts')
const queue = await loadTs('../src/mobile/offlineQueue.ts')
const token = 'bnm_' + 'a'.repeat(48)
const address = 'http://192.168.0.24:38490/mobile.html'
for (const [index, len] of [1, 15, 27, 43, 63, 85, 107, 123, 153, 181].entries()) {
  const grid = qr.encodeQrMatrix('x'.repeat(len))
  const size = 21 + index * 4
  assert.equal(grid.length, size)
  assert.ok(grid.every(row => row.length === size && row.every(bit => typeof bit === 'boolean')))
  for (const [a, b] of [[0, 0], [0, size - 7], [size - 7, 0]]) {
    for (let x = 0; x < 7; x++) for (let y = 0; y < 7; y++) {
      assert.equal(grid[b + y][a + x], Math.max(Math.abs(x - 3), Math.abs(y - 3)) !== 2)
    }
  }
}
assert.throws(() => qr.encodeQrMatrix('x'.repeat(214)), RangeError)
const svg = qr.renderQrSvg(address + '#token=' + token, { fg: '" onload="alert(1)' })
assert.match(svg, /^<svg .*<rect .*<path .*<\/svg>$/)
assert.ok(!svg.includes(token) && !svg.includes('onload'))
let cleared = ''
assert.equal(api.extractAndCleanPairingToken(address + '#token=' + token, value => { cleared = value }), token)
assert.equal(cleared, '/mobile.html')
assert.equal(api.extractAndCleanPairingToken(address + '#token=' + token + '&token=x', () => {}), '')
assert.equal(api.companionAssetUrl('/api/notes/x/assets/i.png', token), '/api/notes/x/assets/i.png?companion_token=' + token)
assert.ok(api.companionAssetUrl('/static/screenshots/图.webp', token))
for (const path of ['//other/a.png', 'https://other/a.png', '/api/config', '/api/notes/x/assets/../token.png',
  '/static/screenshots/%2f.png', '/static/screenshots/x.png?x=1', '/static/screenshots/x.svg']) {
  assert.equal(api.companionAssetUrl(path, token), '')
}

const memory = new Map()
const storage = { getItem: k => memory.get(k) ?? null, setItem: (k, v) => memory.set(k, v), removeItem: k => memory.delete(k) }
const a = { task_id: 'abc', source_kind: 'qa', card_id: 'a', rating: 2 }
const b = { ...a, card_id: 'b' }
assert.equal(queue.enqueuePendingRating({ ...a, token }, storage), true)
assert.equal(queue.enqueuePendingRating(a, storage), false)
queue.enqueuePendingRating(b, storage)
assert.ok(!Array.from(memory.values()).join('').includes(token))
const calls = []
const partial = await queue.flushPendingRatings(async item => {
  calls.push(item.card_id)
  if (item.card_id === 'b') throw new Error('Unknown submission outcome')
}, storage)
assert.deepEqual(calls, ['a', 'b'])
assert.deepEqual(partial, { synced: 1, remaining: 1, dropped: 0 })
assert.equal(queue.readPendingRatings(storage)[0].uncertain, true)
assert.equal((await queue.flushPendingRatings(async () => calls.push('unsafe'), storage)).remaining, 1)
assert.deepEqual(calls, ['a', 'b'])
queue.resolveUncertainRating(true, storage)
assert.equal((await queue.flushPendingRatings(async item => calls.push(item.card_id), storage)).remaining, 0)
assert.deepEqual(calls, ['a', 'b', 'b'])
queue.enqueuePendingRating(a, storage)
queue.enqueuePendingRating(b, storage)
assert.deepEqual(await queue.flushPendingRatings(async item => {
  if (item.card_id === 'a') throw { status: 400 }
}, storage), { synced: 1, dropped: 1, remaining: 0 })
queue.enqueuePendingRating(a, storage)
queue.clearPendingRatings(storage)
assert.equal(queue.readPendingRatings(storage).length, 0)

const listeners = {}
runInNewContext(readFileSync(new URL('../public/mobile-sw.js', import.meta.url), 'utf8'), {
  self: { location: { origin: new URL(address).origin }, addEventListener: (name, fn) => { listeners[name] = fn } }, URL,
})
for (const [path, method] of [['/api/notes/private.js', 'GET'], ['/static/screenshots/image.svg', 'GET'],
  ['/mobile.html?token=test', 'GET'], ['/assets/app.js', 'POST']]) {
  listeners.fetch({ request: { method, url: new URL(path, address).href, headers: new Headers() },
    respondWith() { assert.fail('private response intercepted') } })
}
console.log('check-mobile-companion: ok')
