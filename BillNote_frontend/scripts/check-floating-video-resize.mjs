import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const require = createRequire(import.meta.url)
const { build } = createRequire(require.resolve('vite/package.json'))('esbuild')

const bundled = await build({
  entryPoints: [fileURLToPath(new URL('../src/utils/floatingVideoLayout.ts', import.meta.url))],
  bundle: true,
  write: false,
  platform: 'node',
  format: 'esm',
  logLevel: 'warning',
})
const mod = await import(`data:text/javascript;base64,${Buffer.from(bundled.outputFiles[0].text).toString('base64')}`)

// 1. 大屏尺寸上限放宽至 [800, 960]
const wideBounds = { width: 1280, height: 800, bottomClearance: 16 }
const limits = mod.computeVideoSizeLimits(wideBounds)
assert.ok(
  limits.maxWidth >= 800 && limits.maxWidth <= 960,
  `Expected wide maxWidth in [800, 960], got ${limits.maxWidth}`,
)
assert.equal(mod.FLOATING_VIDEO_MAX_WIDTH, 960, 'FLOATING_VIDEO_MAX_WIDTH should be 960')

// 2. 四角跨 45° 斜拖连续无跳变（每 1° 宽度变化量 <= 6px）
for (const corner of ['nw', 'ne', 'sw', 'se']) {
  const signX = corner === 'ne' || corner === 'se' ? 1 : -1
  const signY = corner === 'sw' || corner === 'se' ? 1 : -1
  const radius = 120
  let prevWidth = null
  for (let deg = 30; deg <= 60; deg += 1) {
    const rad = (deg * Math.PI) / 180
    const deltaX = Math.cos(rad) * radius * signX
    const deltaY = Math.sin(rad) * radius * signY
    const rect = mod.computeResizedFloatingRect({
      corner,
      startLeft: 320,
      startTop: 220,
      startWidth: 400,
      deltaX,
      deltaY,
      bounds: wideBounds,
    })
    if (prevWidth !== null) {
      const jump = Math.abs(rect.width - prevWidth)
      assert.ok(
        jump <= 6,
        `Corner ${corner} jumped ${jump}px between ${deg - 1}° and ${deg}° (${prevWidth} -> ${rect.width})`,
      )
    }
    prevWidth = rect.width
  }
}

// 3. 四边等比缩放且对侧边锚定不动
{
  const start = { startLeft: 300, startTop: 200, startWidth: 400, bounds: wideBounds }
  const startH = mod.videoHeightForWidth(start.startWidth)

  const rightDrag = mod.computeResizedFloatingRect({ ...start, corner: 'e', deltaX: 80, deltaY: 30 })
  assert.equal(rightDrag.width, 480)
  assert.equal(rightDrag.left, 300, 'Dragging east edge must keep left edge anchored')

  const leftDrag = mod.computeResizedFloatingRect({ ...start, corner: 'w', deltaX: -80, deltaY: -20 })
  assert.equal(leftDrag.width, 480)
  assert.equal(leftDrag.left + leftDrag.width, 300 + 400, 'Dragging west edge must keep right edge anchored')

  const topDrag = mod.computeResizedFloatingRect({ ...start, corner: 'n', deltaX: 15, deltaY: -45, dockX: 'left' })
  assert.equal(topDrag.width, 480)
  assert.equal(
    topDrag.top + mod.videoHeightForWidth(topDrag.width),
    start.startTop + startH,
    'Dragging north edge must keep bottom edge anchored',
  )
  assert.equal(topDrag.left, 300, 'Dragging north edge while docked left keeps left edge anchored')

  const bottomDrag = mod.computeResizedFloatingRect({ ...start, corner: 's', deltaX: -15, deltaY: 45, dockX: 'right' })
  assert.equal(bottomDrag.width, 480)
  assert.equal(bottomDrag.top, 200, 'Dragging south edge must keep top edge anchored')
  assert.equal(bottomDrag.left + bottomDrag.width, 300 + 400, 'Dragging south edge while docked right keeps right edge anchored')
}

// 4. Review Focus #1：窄容器边界夹紧不溢出 + 缩放结束分支原地落位（不再调用 snapVideoPosition）
{
  const narrowBounds = { width: 480, height: 600, bottomClearance: 16 }
  const clampedWidth = mod.clampVideoWidth(900, narrowBounds)
  assert.ok(clampedWidth <= narrowBounds.width - mod.FLOATING_VIDEO_EDGE_MARGIN * 2, `Clamped width ${clampedWidth} overflowed narrow container`)
  const clampedPos = mod.clampVideoPosition(300, 500, clampedWidth, narrowBounds)
  assert.ok(clampedPos.left >= mod.FLOATING_VIDEO_EDGE_MARGIN)
  assert.ok(clampedPos.left + clampedWidth <= narrowBounds.width - mod.FLOATING_VIDEO_EDGE_MARGIN)
  assert.ok(clampedPos.top + mod.videoHeightForWidth(clampedWidth) <= narrowBounds.height - narrowBounds.bottomClearance)

  const playerSrc = readFileSync(
    fileURLToPath(new URL('../src/pages/HomePage/components/MiniMediaPlayer.tsx', import.meta.url)),
    'utf8',
  )
  const resizeEndIdx = playerSrc.indexOf('// 缩放结束')
  assert.ok(resizeEndIdx >= 0, 'MiniMediaPlayer.tsx should keep a clear resize-end settlement block')
  const resizeEndSnippet = playerSrc.slice(resizeEndIdx, resizeEndIdx + 650)
  assert.ok(
    resizeEndSnippet.includes('clampVideoPosition') && !resizeEndSnippet.includes('snapVideoPosition'),
    'Resize end must settle in place with clampVideoPosition instead of snapVideoPosition',
  )
  for (const edge of ["'n'", "'s'", "'e'", "'w'"]) {
    assert.ok(playerSrc.includes(edge), `MiniMediaPlayer.tsx should wire edge resize handle ${edge}`)
  }
}

console.log('PASS: floating-video-resize (limits, 45° continuity, 8 handles, narrow bounds & in-place drop)')
