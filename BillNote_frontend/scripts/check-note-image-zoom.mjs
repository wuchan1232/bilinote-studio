import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const require = createRequire(import.meta.url)
const { build } = createRequire(require.resolve('vite/package.json'))('esbuild')

const bundled = await build({
  entryPoints: [fileURLToPath(new URL('../src/utils/imageZoom.ts', import.meta.url))],
  bundle: true,
  write: false,
  platform: 'node',
  format: 'esm',
  logLevel: 'warning',
})
const mod = await import(`data:text/javascript;base64,${Buffer.from(bundled.outputFiles[0].text).toString('base64')}`)

// 1. 最小缩放下限放宽至 0.25（适应窗口的 25%）
assert.equal(mod.MIN_IMAGE_ZOOM, 0.25)
const bounds = mod.computeImageZoomBounds(0.5)
assert.equal(bounds.minZoom, 0.25)
assert.equal(bounds.maxZoom, 4)

const bigImgBounds = mod.computeImageZoomBounds(0.1)
assert.equal(bigImgBounds.minZoom, 0.25)
assert.equal(bigImgBounds.maxZoom, 10)

// 2. 从 zoom = 1 连续缩小可低于 1 且不低于 0.25
let z = 1
for (let i = 0; i < 12; i += 1) {
  z = mod.clampImageZoom(z / 1.25, bounds.minZoom, bounds.maxZoom)
}
assert.equal(z, 0.25)
assert.ok(mod.clampImageZoom(0.8, bounds.minZoom, bounds.maxZoom) < 1)
assert.equal(mod.clampImageZoom(0.05, bounds.minZoom, bounds.maxZoom), 0.25)
assert.equal(mod.clampImageZoom(20, bounds.minZoom, bounds.maxZoom), 4)

// 3. 双击闭环：缩小态复位 1、适应态放大、放大态复位 1
assert.equal(mod.nextDoubleClickZoom(0.5, 0.5, 4), 1)
assert.equal(mod.nextDoubleClickZoom(0.25, 0.5, 4), 1)
assert.equal(mod.nextDoubleClickZoom(1, 0.5, 4), 2)
assert.equal(mod.nextDoubleClickZoom(1, 0.2, 5), 5)
assert.equal(mod.nextDoubleClickZoom(2.5, 0.5, 4), 1)

// 4. 源码静态检查 Review Focus #2：缩小/适应态点空白关闭、ZoomOut 到达 minZoom 才禁用、无 Math.max(1, ...) 锁死
const src = readFileSync(
  fileURLToPath(new URL('../src/components/NoteImage.tsx', import.meta.url)),
  'utf8',
)
assert.ok(src.includes('zoom <= 1'), 'NoteImage.tsx should close on stage backdrop click when zoom <= 1')
assert.ok(src.includes('zoom <= minZoom'), 'ZoomOut button should disable only when zoom <= minZoom')
assert.ok(!src.includes('Math.max(1, Math.min(maxZoom'), 'NoteImage.tsx must not clamp zoom minimum at 1')

console.log('PASS: note-image-zoom (0.25x min zoom, double-click cycle, backdrop dismiss & ZoomOut bounds)')
