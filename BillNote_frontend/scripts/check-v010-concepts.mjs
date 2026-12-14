import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const require = createRequire(import.meta.url)
const { build } = createRequire(require.resolve('vite/package.json'))('esbuild')
async function loadTs(relPath) {
  const bundled = await build({
    entryPoints: [fileURLToPath(new URL(relPath, import.meta.url))],
    bundle: true, write: false, platform: 'node', format: 'esm', logLevel: 'warning',
  })
  return import(`data:text/javascript;base64,${Buffer.from(bundled.outputFiles[0].text).toString('base64')}`)
}
const { parseNoteLinkTarget: parse, noteLinkTarget: id } = await loadTs('../src/utils/collectionOverview.ts')
for (const [href, target] of [
  ['#note/a_B-1', { taskId: 'a_B-1' }],
  ['#note/%41?t=0', { taskId: 'A', timestamp: 0 }],
  ['#note/a?t=125', { taskId: 'a', timestamp: 125 }],
  ['#note/a#sec-1', { taskId: 'a', sectionId: 'sec-1' }],
  ['#note/a?t=3.25#sec-1', { taskId: 'a', timestamp: 3.25, sectionId: 'sec-1' }],
]) {
  assert.deepEqual(parse(href), target)
  assert.equal(id(href), target.taskId)
}
for (const href of [undefined, null, '', '#note/', '#note/%', '#note/../a', '#note/a%2Fb',
  'https://example.test/#note/a', '#note/a#', '#note/a#x#x', '#note/a#%2f', '#note/a?t=',
  '#note/a?t=-1', '#note/a?t=NaN', '#note/a?t=Infinity', '#note/a?t=1&t=2',
  '#note/a?t=1.2.3', '#note/a?t=' + '9'.repeat(400), '#note/' + 'x'.repeat(81)]) {
  assert.equal(parse(href), null)
  assert.equal(id(href), null)
}
console.log('v0.10 concept links: OK')
