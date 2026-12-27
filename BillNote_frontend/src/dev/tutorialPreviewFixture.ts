// 教程步骤版的预览数据：/ui-preview.html?tutorial=1。合成内容，不来自真实视频。
import type { Task } from '@/store/taskStore'
import { inlineMarkupToSpans } from '@/utils/structuredNoteEdit'
import type { InlineSpan, StructuredNoteDocument, StructuredStep } from '@/types/structuredNote'

export const tutorialPreview = new URLSearchParams(location.search).get('tutorial') === '1'

const frame = (title: string, body: string) => `data:image/svg+xml,${encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="720"><rect width="1280" height="720" fill="#3a3a3d"/><rect width="1280" height="44" fill="#2a2a2c"/><text x="24" y="30" fill="#ccc" font-size="20" font-family="sans-serif">文件 编辑 渲染 窗口 帮助</text><rect x="980" y="44" width="300" height="676" fill="#303033"/>${body}<text x="1000" y="84" fill="#ddd" font-size="22" font-family="sans-serif">${title}</text></svg>`)}`
const TRUNK = '<g fill="#8a6a4a"><rect x="455" y="220" width="70" height="330"/><rect x="525" y="220" width="22" height="330" fill="#6b5037"/></g><rect x="24" y="470" width="290" height="220" rx="6" fill="#444448"/><text x="42" y="505" fill="#eee" font-size="20" font-family="sans-serif">添加柱体</text><g font-size="19" fill="#ddd" font-family="sans-serif"><text x="42" y="550">顶点　　8</text><text x="42" y="590">半径　　0.15 m</text><text x="42" y="630">深度　　1 m</text></g>'
const TREE = '<rect x="465" y="380" width="60" height="220" fill="#8a6a4a"/><rect x="525" y="380" width="18" height="220" fill="#6b5037"/><g><polygon points="500,110 640,200 640,340 500,420 360,340 360,200" fill="#5f9e57"/><polygon points="500,110 640,200 500,250" fill="#79b96f"/><polygon points="500,110 360,200 500,250" fill="#6dac63"/><polygon points="640,200 640,340 500,250" fill="#4f8a48"/><polygon points="500,250 640,340 500,420" fill="#437a3d"/><polygon points="360,200 360,340 500,250" fill="#588f50"/><polygon points="500,250 360,340 500,420" fill="#4a8243"/></g>'
const images = {
  empty: frame('场景', ''),
  bare: frame('柱体', TRUNK.slice(0, TRUNK.indexOf('<rect x="24"'))),
  trunk: frame('柱体', TRUNK),
  tree: frame('棱角球', TREE),
}

const s = (markup: string): InlineSpan[] => inlineMarkupToSpans(markup)
const step = (id: number, start: number, end: number, action: string, rest: Partial<StructuredStep> = {}): StructuredStep =>
  ({ id: `st-${id}`, action: s(action), start, end, ...rest })
const section = (id: string, title: string, start: number, end: number) =>
  ({ id, title, level: 2 as const, time_ranges: [{ start, end, label: `${String(Math.floor(start / 60)).padStart(2, '0')}:${String(start % 60).padStart(2, '0')}` }], core_takeaways: [], annotations: [], quiz: null })

const steps: StructuredNoteDocument = {
  schema_version: 1, note_style: 'tutorial', title: '低多边形小树', platform: 'local', video_id: 'sample',
  task: {
    goal: '一棵低多边形小树',
    needs: ['Blender 4.2', '数字小键盘，或开启“模拟数字键盘”'],
    image: { timestamp: 238, label: '03:58', caption: '做好的小树', image_url: images.tree },
  },
  sections: [
    { ...section('sec-1', '准备场景与树干', 42, 130), outcome: '场景里只有一根 8 面树干', blocks: [
      { type: 'steps', items: [
        step(1, 48, 60, '选中默认立方体，按 `X` 删除'),
        step(2, 72, 78, '按 `Shift + A` → 网格 → 柱体'),
        step(3, 80, 104, '在左下角“添加柱体”面板填参数', {
          caution: s('先别点别处，点了面板会消失'),
          params: [{ name: '顶点', value: '8' }, { name: '半径', value: '0.15 m' }, { name: '深度', value: '1 m' }],
          expect: s('一根有棱角的细长柱子'), fallback: s('面板不见了，按 `F9` 重新打开'),
          screenshot: { timestamp: 96, label: '01:36', caption: '添加柱体面板的参数', image_url: images.trunk },
        }),
      ] },
    ] },
    { ...section('sec-2', '制作树冠', 130, 262), outcome: '树冠立在树干顶端', blocks: [
      { type: 'steps', items: [
        step(4, 136, 150, '按 `Shift + A` → 网格 → 棱角球', { params: [{ name: '细分', value: '2' }, { name: '半径', value: '0.6 m' }] }),
        step(5, 178, 200, '依次按 `G` `Z`，向上移到树干顶端', {
          params: [{ name: '距离', value: '1.1' }], unclear: '原片只说“大概 1.1”',
          screenshot: { timestamp: 198, label: '03:18', caption: '树冠放到树干顶端', image_url: images.tree },
        }),
        step(6, 220, 238, '编辑模式 → 网格 → 变换 → 随机', { optional: true, params: [{ name: '数量', value: '0.1' }] }),
      ] },
      { type: 'paragraph', spans: s('细分到 2 就够了，再高就==看不出棱角==。') },
    ] },
    { ...section('sec-3', '导出模型', 268, 360), blocks: [
      { type: 'steps', variant: '方案 A：导出一个文件', items: [
        step(7, 270, 280, '文件 → 导出 → glTF 2.0'),
        step(8, 284, 296, '右侧勾选“选定的物体”，点导出', { caution: s('没选中物体时会导出空文件') }),
      ] },
      { type: 'steps', variant: '方案 B：用脚本批量导出', items: [
        step(9, 310, 340, '在脚本编辑器里粘贴并运行', { code: { language: 'python', code: 'import bpy\nbpy.ops.export_scene.gltf(filepath="tree.glb", use_selection=True)' } }),
      ] },
    ] },
  ],
  gaps: [{ id: 'gap-242', start: 242, end: 262, text: '然后按 S 缩放一下，再按 Ctrl A 应用缩放' }],
}

/** 按旧提示词写成的教程笔记，用来检查“换成步骤版” */
const older: StructuredNoteDocument = {
  ...steps, task: undefined, gaps: undefined,
  sections: [{ ...section('sec-1', '准备场景与树干', 42, 130),
    core_takeaways: [{ spans: s('树干用==8 面柱体==，参数只能在刚新建后的面板里改。') }],
    blocks: [
      { type: 'list', ordered: true, items: [s('选中默认立方体，按 `X` 删除'), s('`Shift + A` → 网格 → 柱体')] },
      { type: 'screenshot', timestamp: 96, label: '01:36', caption: '添加柱体面板的参数', image_url: images.trunk },
    ] }],
}

const tutorialTask = (id: string, title: string, doc: StructuredNoteDocument): Task => ({
  id, status: 'SUCCESS', createdAt: new Date().toISOString(), archived_at: null,
  markdown: [{
    ver_id: 'tutorial-v1', content: `# ${title}`, structured: doc, style: 'tutorial', model_name: '示例模型', provider_id: 'preview-1', created_at: new Date().toISOString(),
    evidence: { frames: [{ time: 50, path: images.empty }, { time: 82, path: images.bare }, { time: 96, path: images.trunk }, { time: 198, path: images.tree }] },
  }],
  transcript: { full_text: '', language: 'zh', raw: null, segments: [
    { start: 42, end: 60, text: '先把默认的立方体删掉。' }, { start: 72, end: 104, text: '新建一个柱体，顶点改成八。' },
    { start: 178, end: 200, text: '往上移，大概一点一。' }, { start: 242, end: 262, text: '然后按 S 缩放一下，再按 Ctrl A 应用缩放' },
  ] },
  audioMeta: { title, cover_url: '', duration: 360, file_path: '', platform: 'local', raw_info: null, video_id: 'sample' },
  formData: { video_url: '/sample.mp4', platform: 'local', quality: 'medium', model_name: '示例模型', provider_id: 'preview-1', style: 'tutorial', link: false, screenshot: true },
})

export const tutorialTasks = () => [tutorialTask('ui-tutorial-1', '教程步骤版（合成示例）', steps), tutorialTask('ui-tutorial-2', '旧教程笔记（合成示例）', older)]

/** 模拟升级与补写；返回 null 时交给原来的处理 */
export function tutorialEndpoint(url: string, method: string, body: Record<string, unknown>, tasks: Task[]) {
  const match = tutorialPreview && method === 'post' && url.match(/^\/notes\/([^/]+)\/(fill-gap|upgrade-structured)$/)
  const task = match && tasks.find(item => item.id === decodeURIComponent(match[1]))
  if (!match || !task || !Array.isArray(task.markdown)) return null
  const head = task.markdown[0]
  const doc = structuredClone(match[2] === 'fill-gap' ? head.structured! : steps)
  if (match[2] === 'fill-gap') {
    const block = doc.sections[1].blocks[0]
    if (block.type === 'steps') block.items.push(step(10, 244, 256, '按 `S` 缩放，再按 `Ctrl + A` 应用缩放'))
    doc.gaps = doc.gaps?.filter(gap => gap.id !== body.gap_id)
  }
  task.markdown = [{ ...head, ver_id: `tutorial-${Date.now()}`, source: undefined, base_ver_id: undefined, evidence: undefined, structured: doc, created_at: new Date().toISOString(),
    ...(match[2] === 'fill-gap' ? { filled_gap: { parent_version: head.ver_id, start: 242, end: 262, added: 1 } } : {}) }, ...task.markdown]
  return match[2] === 'fill-gap' ? { task, added: 1 } : task
}
