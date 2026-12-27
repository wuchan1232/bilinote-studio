// 教程步骤版：编号、编辑、换图、进度归属、导出和思维导图。
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const require = createRequire(import.meta.url)
const { build } = createRequire(require.resolve('vite/package.json'))('esbuild')
const source = fileURLToPath(new URL('../src', import.meta.url))
const bundled = await build({
  stdin: { contents: ["types/structuredNote", "utils/tutorialSteps", "utils/structuredExport", "utils/exportMedia", "utils/mindmap"].map(name => `export * from '@/${name}'`).join('\n'), resolveDir: source, loader: 'ts' },
  bundle: true, write: false, platform: 'node', format: 'esm', logLevel: 'warning', alias: { '@': source }, external: ['jszip'], define: { 'import.meta.env': '{}' },
})
const mod = await import(`data:text/javascript;base64,${Buffer.from(bundled.outputFiles[0].text).toString('base64')}`)

const span = (text, emphasis = 'plain') => ({ text, emphasis })
const step = (id, action, rest = {}) => ({ id, action: [span(action)], start: null, end: null, ...rest })
const section = (id, blocks, rest = {}) => ({ id, title: `段 ${id}`, level: 2, time_ranges: [], core_takeaways: [], blocks, annotations: [], quiz: null, ...rest })
const shot = (timestamp, image_url) => ({ timestamp, label: '01:20', caption: '面板', image_url })
const doc = {
  schema_version: 1, note_style: 'tutorial', title: '示例', platform: 'bilibili', video_id: 'BV1',
  task: { goal: '一段视频', needs: ['剪映 5.9', '素材'], image: shot(200, 'images/done.png') },
  gaps: [{ id: 'gap-100', start: 100, end: 130, text: '点击转场' }],
  sections: [
    section('a', [{ type: 'steps', items: [
      step('st-1', '点导出', { start: 80, end: 90, params: [{ name: '帧率', value: '30 fps' }], caution: [span('先保存')], expect: [span('出现进度条')], fallback: [span('换目录')],
        unclear: '没说码率', optional: true, code: { language: 'bash', code: 'a\nb' }, screenshot: shot(80, 'images/1.png') }),
    ] }, { type: 'screenshot', ...shot(95, 'images/2.png') }], { outcome: '得到视频' }),
    section('b', [
      { type: 'steps', variant: '方案 A：甲', items: [step('st-2', '甲一'), step('st-3', '甲二')] },
      { type: 'steps', variant: '方案 B：乙', items: [step('st-4', '乙一')] },
    ]),
    section('c', [{ type: 'steps', items: [step('st-5', '关闭')] }]),
  ],
}

// 编号与后端 step_numbers 的用例相同：方案 A、B 从同一个数开始，之后接着最大的数
const numbers = mod.stepNumbers(doc.sections)
assert.deepEqual([...numbers.values()], [1, 2, 3, 2, 4])

// 每一步都有自己的段落编号，其他块的编号方式不变
const ids = mod.structuredBlockIds(doc)
assert.deepEqual(ids[0], { sectionId: 'a', start: 0, takeawayIds: [], blockIds: ['note-block-s-1', 'note-block-s-2'], stepIds: [['note-block-s-1'], ['note-block-s-2']] })
assert.deepEqual(ids[1].stepIds, [['note-block-s-4', 'note-block-s-5'], ['note-block-s-6']])
assert.equal(ids[2].start, 7)

assert.match(mod.sectionPlainSummary(doc.sections[0]), /点导出[\s\S]*帧率：30 fps[\s\S]*注意：先保存/)

// 编辑
const first = doc.sections[0].blocks[0].items[0]
assert.deepEqual(mod.draftToStep(first, mod.stepToDraft(first)), first, '没改内容时应原样保存')
const edited = mod.draftToStep(first, { ...mod.stepToDraft(first), params: '帧率：60 fps\n16:9\n码率: 8000', caution: '', unclear: ' ' })
assert.deepEqual(edited.params, [{ name: '帧率', value: '60 fps' }, { name: '', value: '16:9' }, { name: '码率', value: '8000' }])
assert.ok(!('caution' in edited) && !('unclear' in edited), '写空的栏目应去掉')
assert.equal(mod.updateStep(doc, 'st-3', () => null).sections[1].blocks[0].items.length, 1)
assert.equal(mod.updateStep(doc, 'st-5', () => null).sections[2].blocks.length, 0, '删空的步骤块应去掉')
assert.equal(mod.updateStep(doc, 'none', () => null), doc)
assert.ok(!('outcome' in mod.updateOutcome(doc, 0, ' ').sections[0]))
assert.deepEqual(mod.updateTask(doc, '', '甲\n\n乙').task, { needs: ['甲', '乙'], image: doc.task.image })
assert.equal(mod.removeGap(doc, 'gap-100').gaps.length, 0)

// 换图：只列这一步前后的画面，当前的排第一
const frames = [10, 70, 82, 100, 500].map(time => ({ time, path: `../images/${time}.png` }))
assert.deepEqual(mod.stepShotChoices(first, frames).map(item => item.image_url), ['images/1.png', '../images/70.png', '../images/82.png', '../images/100.png'])
assert.deepEqual(mod.stepShotChoices(step('x', '无时间'), frames), [])

// 编辑版和补写版沿用最初那一版的勾选进度
const versions = [
  { ver_id: 'edit-2', source: 'user_edit', base_ver_id: 'fill' },
  { ver_id: 'fill', filled_gap: { parent_version: 'edit-1' } },
  { ver_id: 'edit-1', source: 'user_edit', base_ver_id: 'ai' },
  { ver_id: 'ai', evidence: { frames: [{ time: 3, path: '../images/a.png' }, { time: 4 }] } },
  { ver_id: 'older' },
]
for (const id of ['edit-2', 'fill', 'edit-1', 'ai']) assert.equal(mod.progressVersionId(versions, id), 'ai')
assert.equal(mod.progressVersionId(versions, 'older'), 'older')
assert.deepEqual(mod.savedFrames(versions), [{ time: 3, path: '../images/a.png' }])

// 导出
assert.deepEqual(mod.collectMediaRefs(doc), ['images/done.png', 'images/1.png', 'images/2.png'], '成品图和步骤截图也要打包')
const media = { missing: [], assets: new Map(['images/done.png', 'images/1.png', 'images/2.png'].map(ref => [ref, { path: ref, bytes: new Uint8Array([1]), mime: 'image/png' }])) }
const markdown = mod.renderEnhancedMarkdown(doc, '', { media })
for (const piece of ['**做出来**：一段视频', '- 剪映 5.9', '做完后：得到视频', '1. （可选）点导出（01:20）', '   - **注意**：先保存\n   - 帧率：`30 fps`\n   - 应看到：出现进度条\n   - 没成功：换目录\n   - 待核对：没说码率',
  '   ```bash\n   a\n   b\n   ```', '   ![01:20 · 面板](images/1.png)', '**方案 B：乙**\n\n2. 乙一', '4. 关闭', '可能漏了这些操作', '（01:40） 点击转场']) assert.ok(markdown.includes(piece), `缺少：${piece}\n${markdown}`)
const obsidian = mod.renderObsidianMarkdown(doc, '', {}, { media })
assert.ok(obsidian.includes('1. （可选）点导出 [01:20](https://www.bilibili.com/video/BV1?t=80)'), obsidian)
const html = mod.renderInteractiveHtml({ ...doc, task: { ...doc.task, goal: '<b>甲</b>' } }, '', '', { media })
assert.equal(html.match(/class="step-num"/g).length, 5)
assert.ok(html.includes('&lt;b&gt;甲&lt;/b&gt;') && html.includes('没说码率') && html.includes('可能漏了这些操作') && html.match(/<figure>/g).length === 3)

// 思维导图
const tree = mod.structuredMindmap(doc)
assert.equal(tree.children[0].children[0].text, '1. 点导出')
assert.deepEqual(tree.children[0].children[0].children.map(item => [item.tag, item.text]), [['注意', '先保存'], [undefined, '帧率：30 fps']])
assert.deepEqual(tree.children[1].children.map(item => item.text), ['方案 A：甲', '方案 B：乙'])
assert.equal(tree.children[1].children[1].children[0].target.blockId, 'note-block-s-6')

console.log('教程步骤版检查通过')
