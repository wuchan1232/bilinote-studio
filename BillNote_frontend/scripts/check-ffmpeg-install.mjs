import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const require = createRequire(import.meta.url)
const { build } = createRequire(require.resolve('vite/package.json'))('esbuild')

const bundled = await build({
  entryPoints: [fileURLToPath(new URL('../src/utils/ffmpegInstall.ts', import.meta.url))],
  bundle: true,
  write: false,
  platform: 'node',
  format: 'esm',
  logLevel: 'warning',
})
const { ffmpegProgressLabel, isFfmpegInstallRunning } = await import(
  `data:text/javascript;base64,${Buffer.from(bundled.outputFiles[0].text).toString('base64')}`
)

const MB = 1024 * 1024
assert.equal(isFfmpegInstallRunning(null), false)
assert.equal(isFfmpegInstallRunning({ status: 'idle' }), false)
assert.equal(isFfmpegInstallRunning({ status: 'downloading' }), true)
assert.equal(isFfmpegInstallRunning({ status: 'extracting' }), true)
assert.equal(isFfmpegInstallRunning({ status: 'done' }), false)
assert.equal(isFfmpegInstallRunning({ status: 'error' }), false)

assert.equal(
  ffmpegProgressLabel({ status: 'downloading', downloaded: 42 * MB, total: 100 * MB, message: '' }),
  '下载中 42%（42.0 / 100.0 MB）',
)
assert.equal(
  ffmpegProgressLabel({ status: 'downloading', downloaded: 120 * MB, total: 100 * MB, message: '' }),
  '下载中 100%（120.0 / 100.0 MB）',
)
assert.equal(ffmpegProgressLabel({ status: 'downloading', downloaded: 5 * MB, total: 0, message: '' }), '下载中（已下载 5.0 MB）')
assert.equal(ffmpegProgressLabel({ status: 'downloading', downloaded: 0, total: 0, message: '正在获取下载信息' }), '正在获取下载信息')
assert.equal(ffmpegProgressLabel({ status: 'verifying', downloaded: 0, total: 0, message: '' }), '正在校验文件')
assert.equal(ffmpegProgressLabel({ status: 'extracting', downloaded: 0, total: 0, message: '' }), '正在解压')
assert.equal(ffmpegProgressLabel({ status: 'error', downloaded: 0, total: 0, message: '下载失败' }), '下载失败')

console.log('ffmpeg install checks passed')
