import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const require = createRequire(import.meta.url)
const { build } = createRequire(require.resolve('vite/package.json'))('esbuild')
const source = fileURLToPath(new URL('../src', import.meta.url))
const bundled = await build({
  stdin: { contents: "export * from '@/utils/mindmap'\nexport { structuredBlockIds } from '@/types/structuredNote'\nexport { toMarkmapTree } from '@/pages/HomePage/components/mindmapNodes'", resolveDir: source, loader: 'ts' },
  bundle: true, write: false, platform: 'node', format: 'esm', logLevel: 'warning', alias: { '@': source },
})
const { shortPhrase, textUnits, structuredMindmap, markdownMindmap, readableDepth, structuredBlockIds, toMarkmapTree } = await import(`data:text/javascript;base64,${Buffer.from(bundled.outputFiles[0].text).toString('base64')}`)
const span = (text, emphasis) => ({ text, ...(emphasis ? { emphasis } : {}) })
const texts = item => item.children.map(child => child.text)
const flat = item => [item, ...item.children.flatMap(flat)]

// 短句
assert.equal(shortPhrase('连接数不是越大越好。'), '连接数不是越大越好')
assert.equal(shortPhrase('连接数绝不是越大越好：超过磁盘并发上限后，线程上下文切换反而会拖垮整体吞吐量。'), '连接数绝不是越大越好')
assert.equal(shortPhrase('先确认慢查询日志已经打开。然后再看执行计划里有没有全表扫描，最后决定要不要加索引。'), '先确认慢查询日志已经打开')
assert.equal(shortPhrase('版本 1.0.2 之后'), '版本 1.0.2 之后', '小数点不是句号')
const long = '这是一段完全没有任何标点符号可以断开的很长很长的说明文字用来检查截断之后的长度是否仍然合适'
assert.ok(shortPhrase(long).endsWith('…') && textUnits(shortPhrase(long)) <= 44)
assert.ok(!/leakDetectionThres…/.test(shortPhrase('生产环境建议把连接泄漏检测参数打开并且设置成 leakDetectionThreshold 对应的六十秒')), '不能从英文单词中间断开')

// 结构化笔记：节点短、带正文位置、编号与正文一致
const section = (title, level, rest = {}) => ({ title, level, time_ranges: [{ start: 10, end: 20, label: '00:10' }], core_takeaways: [], blocks: [], annotations: [], quiz: null, ...rest })
const doc = { schema_version: 1, title: '标题', sections: [
  section('第一节', 2, {
    section_id: 'a',
    core_takeaways: [{ spans: [span('核心结论')] }],
    blocks: [
      { type: 'paragraph', spans: [span('这一段很长，讲了许多背景和前因后果，其中真正重要的只有'), span('连接池大小要按核数计算', 'key'), span('这一件事，其余都是铺垫，可以略过不看。')] },
      { type: 'flow_chain', steps: [[span('连接数过高')], [span('切换变多')]] },
      { type: 'table', table_kind: 'params', columns: ['参数', '推荐值'], rows: [[[span('maxLifetime')], [span('60 s')]]] },
      { type: 'code_block', language: 'sql', code: '\nEXPLAIN SELECT 1;\nSELECT 2;' },
    ],
    annotations: ['一', '二', '三'].map(name => ({ id: `pit-${name}`, kind: 'pit', short_hint: `避坑${name}`, full_detail: '' })),
  }),
  section('小节', 3, { section_id: 'b', blocks: [{ type: 'list', items: [[span('要点一')], [span('要点二')]] }] }),
  section('第二节', 2, { section_id: 'c', annotations: [{ id: 'why-1', kind: 'why', short_hint: '为什么', full_detail: '详细' }] }),
] }
const tree = structuredMindmap(doc, '我的标题')
assert.equal(tree.text, '我的标题')
assert.deepEqual(texts(tree), ['第一节', '第二节'])
assert.deepEqual(texts(tree.children[0]), ['核心结论', '连接池大小要按核数计算', '连接数过高 → 切换变多', '参数 · 1 项', 'EXPLAIN SELECT 1', '避坑 · 3 条', '小节'])
assert.deepEqual(texts(tree.children[0].children[3].children[0]), ['推荐值：60 s'])
assert.equal(tree.children[1].children[0].tag, '原理')
const ids = structuredBlockIds(doc)
assert.equal(tree.children[0].children[1].target.blockId, ids[0].blockIds[0])
assert.equal(new Set(ids.flatMap(item => [...item.takeawayIds, ...item.blockIds])).size, ids.reduce((sum, item) => sum + item.takeawayIds.length + item.blockIds.length, 0), '段落编号不能重复')
assert.equal(tree.children[0].children[5].children[1].target.annotationId, 'pit-二')
assert.ok(flat(tree).slice(1).every(item => item.target?.sectionId && textUnits(item.text) <= 46))

// 旧版笔记
const legacy = markdownMindmap(`# 总标题

## 目录
- [一](#a)

## 一、准备 [原片 @ 00:10](https://example.com/?t=10)
> 来源说明
正文第一段，**重点在这里**。

- 第一项
  - 子项 \`code\`
- [x] 第二项

| 名称 | 说明 |
| --- | --- |
| A | 解释 A |

## 一、准备
\`\`\`js
const a = 1
\`\`\`
公式 $E=mc^2$ 与 <b>标签</b>
`, '')
assert.equal(legacy.text, '总标题')
assert.deepEqual(texts(legacy), ['一、准备', '一、准备'])
assert.deepEqual(texts(legacy.children[0]), ['正文第一段，重点在这里', '第一项', '第二项', '表格 · 1 项'])
assert.deepEqual(texts(legacy.children[0].children[1]), ['子项 code'])
assert.deepEqual(legacy.children.map(item => item.target.headingIndex), [0, 1])
assert.deepEqual(texts(legacy.children[1]), ['const a = 1', '公式 $E=mc^2$ 与 标签'])
assert.equal(legacy.children[1].children[1].math, true)
assert.equal(markdownMindmap('没有标题的一句话', '名字').children[0].text, '没有标题的一句话')
assert.equal(markdownMindmap('', '名字').children.length, 0)

// 节点内容要转义，同名兄弟节点的路径不能相同
const rendered = toMarkmapTree(markdownMindmap('- `<img onerror=1>`\n- 相同\n- 相同', '标题'), () => true)
assert.ok(rendered.children.every(item => !item.content.includes('<img')))
assert.equal(new Set(rendered.children.map(item => item.payload.path)).size, 3)

// 默认展开层数：内容少时多展开，内容多时只到章节
assert.ok(readableDepth(tree, 1100, 780, 0.8) >= 3)
const big = { ...tree, children: Array.from({ length: 30 }, () => tree.children[0]) }
assert.equal(readableDepth(big, 1100, 780, 0.8), 2)
console.log('PASS: mindmap')
