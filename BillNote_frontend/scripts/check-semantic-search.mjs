import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const require = createRequire(import.meta.url)
const { build } = createRequire(require.resolve('vite/package.json'))('esbuild')

const bundled = await build({
  entryPoints: [fileURLToPath(new URL('../src/utils/semanticSearch.ts', import.meta.url))],
  bundle: true,
  write: false,
  platform: 'node',
  format: 'esm',
  logLevel: 'warning',
})
const {
  describeSemanticStatus,
  relatedNoteToNavigationSource,
  semanticFormError,
  semanticIndexPercent,
  shouldPollSemanticStatus,
} = await import(`data:text/javascript;base64,${Buffer.from(bundled.outputFiles[0].text).toString('base64')}`)

const providers = [{ id: 'p1', name: '硅基流动', api_key_configured: true }, { id: 'p2', name: '无密钥', api_key_configured: false }]
assert.equal(semanticFormError({ enabled: false, provider_id: '', model: '' }, []), null)
assert.match(semanticFormError({ enabled: true, provider_id: '', model: 'm' }, []), /模型服务/)
assert.match(semanticFormError({ enabled: true, provider_id: '', model: 'm' }, providers), /选择/)
assert.match(semanticFormError({ enabled: true, provider_id: 'p2', model: 'm' }, providers), /无密钥 还没有填写 API Key/)
assert.match(semanticFormError({ enabled: true, provider_id: 'p1', model: '  ' }, providers), /模型名称/)
assert.equal(semanticFormError({ enabled: true, provider_id: 'p1', model: 'BAAI/bge-m3' }, providers), null)

const base = {
  enabled: true, provider_id: 'p1', model: 'm', providers,
  indexer: { status: 'idle', done: 0, total: 0, message: '', finished_at: null },
  indexed_sections: 0, indexed_notes: 0, ready: false,
}
const indexing = { ...base, indexer: { ...base.indexer, status: 'indexing', done: 12, total: 40 } }
assert.equal(describeSemanticStatus(null), '正在读取…')
assert.equal(describeSemanticStatus(indexing), '正在建立索引：12 / 40 段')
assert.equal(semanticIndexPercent(indexing), 30)
assert.equal(semanticIndexPercent(base), null)
assert.equal(shouldPollSemanticStatus(indexing), true)
assert.equal(shouldPollSemanticStatus(base), false)
assert.equal(describeSemanticStatus({ ...base, enabled: false }), '未开启')
assert.match(describeSemanticStatus({ ...base, enabled: false, indexed_notes: 3, indexed_sections: 9 }), /已关闭.*3 篇/)
assert.match(describeSemanticStatus(base), /建立索引/)
assert.equal(describeSemanticStatus({ ...base, indexed_notes: 3, indexed_sections: 9, ready: true }), '已索引 3 篇笔记（9 段）')
assert.equal(describeSemanticStatus({ ...base, indexer: { ...base.indexer, status: 'error', message: '401 invalid key' } }), '401 invalid key')

const source = relatedNoteToNavigationSource({
  note_id: 'n1', version_id: 'v2', source_id: 'note:n1:v2:s1-c1', section_id: 's1-c1', section_title: '养猫',
  title: '宠物', archived: false, folder_id: 'default', folder_name: '默认文件夹', excerpt: '小猫', score: 0.8,
})
assert.deepEqual(source, {
  source_type: 'note', note_id: 'n1', version_id: 'v2', source_id: 'note:n1:v2:s1-c1',
  section_id: 's1-c1', section_title: '养猫', title: '宠物', archived: false,
})
assert.equal('search_match' in source, false)
console.log('semantic search checks passed')
