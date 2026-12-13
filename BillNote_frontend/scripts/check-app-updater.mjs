import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const require = createRequire(import.meta.url)
const { build } = createRequire(require.resolve('vite/package.json'))('esbuild')

const bundled = await build({
  entryPoints: [fileURLToPath(new URL('../src/utils/appUpdater.ts', import.meta.url))],
  bundle: true,
  write: false,
  platform: 'node',
  format: 'esm',
  logLevel: 'warning',
})
const {
  APP_UPDATE_PROGRESS_EVENT,
  describeUpdaterError,
  formatUpdateProgress,
  installableVersion,
  updateProgressPercent,
} = await import(`data:text/javascript;base64,${Buffer.from(bundled.outputFiles[0].text).toString('base64')}`)

const MB = 1024 * 1024
// 事件名必须和 src-tauri/src/app_updater.rs 的 PROGRESS_EVENT 一致。
assert.equal(APP_UPDATE_PROGRESS_EVENT, 'app-update-progress')

assert.equal(updateProgressPercent(null), null)
assert.equal(updateProgressPercent({ phase: 'downloading', downloaded: 5 * MB, total: null }), null)
assert.equal(updateProgressPercent({ phase: 'downloading', downloaded: 25 * MB, total: 100 * MB }), 25)
assert.equal(updateProgressPercent({ phase: 'downloading', downloaded: 120 * MB, total: 100 * MB }), 100)
assert.equal(updateProgressPercent({ phase: 'installing', downloaded: 100 * MB, total: 100 * MB }), 100)

assert.equal(formatUpdateProgress(null), '准备下载…')
assert.equal(
  formatUpdateProgress({ phase: 'downloading', downloaded: 25 * MB, total: 100 * MB }),
  '已下载 25.0 / 100.0 MB（25%）',
)
assert.equal(formatUpdateProgress({ phase: 'downloading', downloaded: 3 * MB }), '已下载 3.0 MB')
assert.match(formatUpdateProgress({ phase: 'installing', downloaded: 1, total: 1 }), /安装程序/)

const native = { available: true, currentVersion: '0.6.2', version: '0.6.3', notes: '' }
assert.equal(installableVersion(null), null)
assert.equal(installableVersion({ available: false, currentVersion: '0.6.2' }), null)
assert.equal(installableVersion(native), '0.6.3')
assert.equal(installableVersion(native, '0.6.3'), '0.6.3')
assert.equal(installableVersion(native, 'v0.6.3'), '0.6.3')
// 发布页和更新清单版本不一致时不提供一键安装，只留发布页链接。
assert.equal(installableVersion(native, '0.6.4'), null)

assert.equal(describeUpdaterError('下载更新失败：超时'), '下载更新失败：超时')
assert.equal(describeUpdaterError(new Error('boom')), 'boom')
assert.equal(describeUpdaterError(undefined), '更新失败，请稍后重试')
assert.equal(describeUpdaterError({}, '自定义'), '自定义')

console.log('app updater checks passed')
