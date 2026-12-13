import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const require = createRequire(import.meta.url)
const { build } = createRequire(require.resolve('vite/package.json'))('esbuild')

const bundled = await build({
  entryPoints: [fileURLToPath(new URL('../src/utils/collectionOverview.ts', import.meta.url))],
  bundle: true,
  write: false,
  platform: 'node',
  format: 'esm',
  logLevel: 'warning',
})
const {
  COLLECTION_OVERVIEW_KIND,
  defaultOverviewTitle,
  isCollectionOverview,
  noteLinkTarget,
  overviewSelectionProblem,
  overviewSourceNotes,
} = await import(`data:text/javascript;base64,${Buffer.from(bundled.outputFiles[0].text).toString('base64')}`)

// Must match backend app/services/collection_overview.py KIND and its link format.
assert.equal(COLLECTION_OVERVIEW_KIND, 'collection_overview')
assert.equal(noteLinkTarget('#note/0f8c2b1e-1a2b-4c3d-9e8f-001122334455'), '0f8c2b1e-1a2b-4c3d-9e8f-001122334455')
assert.equal(noteLinkTarget('#note/abc%5Fdef'), 'abc_def')
assert.equal(noteLinkTarget('#chapter-1'), null)
assert.equal(noteLinkTarget('https://example.com/#note/abc'), null)
assert.equal(noteLinkTarget('#note/../x'), null)
assert.equal(noteLinkTarget('#note/%E0'), null)
assert.equal(noteLinkTarget(undefined), null)

assert.equal(isCollectionOverview({ formData: { kind: 'collection_overview' } }), true)
assert.equal(isCollectionOverview({ formData: {} }), false)
assert.equal(isCollectionOverview(null), false)

const tasks = [
  { id: 'c', status: 'SUCCESS', createdAt: '2026-01-03', audioMeta: { title: 'P3' } },
  { id: 'a', status: 'SUCCESS', createdAt: '2026-01-01', audioMeta: { title: 'P1' } },
  { id: 'p', status: 'PENDING', createdAt: '2026-01-02', audioMeta: { title: 'P2' } },
  { id: 'o', status: 'SUCCESS', createdAt: '2026-01-04', formData: { kind: 'collection_overview' } },
  { id: 'x10', status: 'SUCCESS', createdAt: '2026-01-05', audioMeta: { title: '第10集' } },
  { id: 'x9', status: 'SUCCESS', createdAt: '2026-01-05', audioMeta: { title: '第9集' } },
  { id: 'n', status: 'SUCCESS', createdAt: '2026-01-00' },
]
assert.deepEqual(overviewSourceNotes(tasks, ['c', 'a', 'p', 'o', 'x10', 'x9']).map(task => task.id), ['a', 'c', 'x9', 'x10'])
assert.equal(overviewSelectionProblem(1), '至少选中 2 篇已生成完成的笔记')
assert.equal(overviewSelectionProblem(2), null)
assert.match(overviewSelectionProblem(201), /最多 200/)
assert.equal(defaultOverviewTitle('Python 入门', false), 'Python 入门')
assert.equal(defaultOverviewTitle('默认文件夹', true), '我的课程')
console.log('collection overview checks passed')
