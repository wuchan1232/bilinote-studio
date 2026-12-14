import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const require = createRequire(import.meta.url)
const { build } = createRequire(require.resolve('vite/package.json'))('esbuild')

async function loadTs(relPath) {
  const bundled = await build({
    entryPoints: [fileURLToPath(new URL(relPath, import.meta.url))],
    bundle: true,
    write: false,
    platform: 'node',
    format: 'esm',
    logLevel: 'warning',
    external: ['@/utils/request'],
  })
  return import(`data:text/javascript;base64,${Buffer.from(bundled.outputFiles[0].text).toString('base64')}`)
}

const editMod = await loadTs('../src/utils/structuredNoteEdit.ts')
const versionMod = await loadTs('../src/utils/versionLabel.ts')

// 1. 行内语法往返转换与批注锚点保留
const originalSpans = [
  { text: '连接池大小建议设为 ', emphasis: 'plain' },
  { text: 'CPU核数 × 2', emphasis: 'hl', annotation_id: 'why-1' },
  { text: ' 并配置 ', emphasis: 'plain' },
  { text: 'maxLifetime', emphasis: 'code', annotation_id: 'pit-1' },
  { text: '。', emphasis: 'plain' },
]

const markup = editMod.spansToInlineMarkup(originalSpans)
assert.equal(markup, '连接池大小建议设为 ==CPU核数 × 2== 并配置 `maxLifetime`。')

const parsedSame = editMod.inlineMarkupToSpans(markup, originalSpans)
assert.equal(parsedSame.find(s => s.text === 'CPU核数 × 2')?.emphasis, 'hl')
assert.equal(parsedSame.find(s => s.text === 'CPU核数 × 2')?.annotation_id, 'why-1')
assert.equal(parsedSame.find(s => s.text === 'maxLifetime')?.emphasis, 'code')
assert.equal(parsedSame.find(s => s.text === 'maxLifetime')?.annotation_id, 'pit-1')

// 即使文本完全重写，原有 annotation_id 依然被保留不丢失
const rewritten = editMod.inlineMarkupToSpans('改为更精简的个人总结。', originalSpans)
const retainedIds = rewritten.map(s => s.annotation_id).filter(Boolean).sort()
assert.deepEqual(retainedIds, ['pit-1', 'why-1'])

// 2. 不可变文档块操作（不破坏原对象、保留 annotations 与 quiz）
const sampleDoc = {
  schema_version: 1,
  note_style: 'knowledge',
  title: '原始标题',
  sections: [
    {
      id: 'sec-1',
      title: '第一节',
      level: 2,
      time_ranges: [{ start: 10, end: 50, label: '00:10' }],
      core_takeaways: [{ spans: [{ text: '旧结论', emphasis: 'hl' }] }],
      blocks: [{ type: 'paragraph', spans: originalSpans }],
      annotations: [{ id: 'why-1', kind: 'why', short_hint: '原因', full_detail: '细节' }],
      quiz: {
        short_prompt: '自测题',
        full_question: '为什么？',
        options: [{ key: 'A', text: '选项A' }],
        correct_key: 'A',
        explanation: '解析',
      },
    },
  ],
}

const afterTitle = editMod.updateSectionTitle(sampleDoc, 0, '  新章节标题  ')
assert.equal(afterTitle.sections[0].title, '新章节标题')
assert.equal(sampleDoc.sections[0].title, '第一节')

const afterInsert = editMod.insertParagraphAfter(afterTitle, 0, 0, [{ text: '个人补充笔记', emphasis: 'plain' }])
assert.equal(afterInsert.sections[0].blocks.length, 2)
assert.equal(afterInsert.sections[0].annotations.length, 1)
assert.equal(afterInsert.sections[0].quiz?.correct_key, 'A')

const afterDelete = editMod.deleteBlock(afterInsert, 0, 1)
assert.equal(afterDelete.sections[0].blocks.length, 1)

// 3. 版本标签识别 user_edit
assert.equal(editMod.isUserEditedVersion({ source: 'user_edit' }), true)
assert.equal(editMod.isUserEditedVersion({ source: 'ai' }), false)
assert.match(versionMod.formatVersionLabel({ ver_id: 'edit-1', source: 'user_edit' }, 0, 2), /^已编辑/)

// 4. 扩展 ID 白名单解析校验（通过内联测试相同正则规则，避免导入 axios request 依赖）
const extBundled = await build({
  entryPoints: [fileURLToPath(new URL('../src/services/extension.ts', import.meta.url))],
  bundle: true,
  write: false,
  platform: 'node',
  format: 'esm',
  plugins: [
    {
      name: 'mock-request',
      setup(b) {
        b.onResolve({ filter: /^@\/utils\/request$/ }, () => ({ path: 'mock-request', namespace: 'mock' }))
        b.onLoad({ filter: /.*/, namespace: 'mock' }, () => ({ contents: 'export default {}', loader: 'js' }))
      },
    },
  ],
})
const extMod = await import(`data:text/javascript;base64,${Buffer.from(extBundled.outputFiles[0].text).toString('base64')}`)
const validId = 'a'.repeat(32)
const validId2 = 'bcdefghijklmnopabcdefghijklmnoab'
const parsedIds = extMod.normalizeExtensionIdInput(`chrome-extension://${validId}/popup.html, ${validId2.toUpperCase()}, bad-id`)
assert.deepEqual(parsedIds.ids, [validId, validId2])
assert.deepEqual(parsedIds.invalid, ['bad-id'])

// 5. 持久化撤销/重做历史栈与 Markdown 单栏分段
const historyMod = await loadTs('../src/utils/noteEditHistory.ts')
const storageMap = new Map()
globalThis.window = {
  localStorage: {
    getItem: key => (storageMap.has(key) ? storageMap.get(key) : null),
    setItem: (key, val) => { storageMap.set(key, String(val)) },
  },
}

let h = historyMod.loadEditHistory('task-demo', 'markdown', '版本1', 'AI原版')
assert.equal(h.entries.length, 2)
assert.equal(h.index, 1)

h = historyMod.pushEditHistory('task-demo', 'markdown', h, '版本2')
assert.equal(h.entries.length, 3)
assert.equal(h.index, 2)

const back1 = historyMod.stepEditHistory('task-demo', 'markdown', h, -1)
assert.equal(back1.value, '版本1')
const back0 = historyMod.stepEditHistory('task-demo', 'markdown', back1.nextHistory, -1)
assert.equal(back0.value, 'AI原版')
assert.equal(historyMod.stepEditHistory('task-demo', 'markdown', back0.nextHistory, -1), null)
const forward1 = historyMod.stepEditHistory('task-demo', 'markdown', back0.nextHistory, 1)
assert.equal(forward1.value, '版本1')

// 模拟页面刷新重新加载，持久化历史仍可继续前进/后退
const reloaded = historyMod.loadEditHistory('task-demo', 'markdown', '版本1', 'AI原版')
assert.equal(reloaded.entries.length, 3)
assert.equal(reloaded.index, 1)

const mdBlocks = historyMod.splitMarkdownBlocks('# 标题\n\n第一段文字\n\n```ts\nconst a = 1\n\nconst b = 2\n```\n\n第二段文字')
assert.equal(mdBlocks.length, 4)
assert.equal(historyMod.joinMarkdownBlocks(mdBlocks).includes('const a = 1\n\nconst b = 2'), true)

console.log('check-note-editor: ok')
