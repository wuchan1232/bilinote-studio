import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
import fs from 'node:fs'
import path from 'node:path'
import { spawnSync } from 'node:child_process'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const organizerPageSource = fs.readFileSync(path.join(root, 'src/pages/OrganizerPage/index.tsx'), 'utf8')
if (organizerPageSource.includes('OrganizerScopePicker')) {
  console.error('FAIL: OrganizerPage/index.tsx 仍残留常驻 OrganizerScopePicker')
  process.exit(1)
}
if (organizerPageSource.includes('setInterval')) {
  console.error('FAIL: OrganizerPage/index.tsx 仍残留 setInterval 轮询')
  process.exit(1)
}
const videoCardPath = path.join(root, 'src/pages/OrganizerPage/VideoCandidatesCard.tsx')
const planCardPath = path.join(root, 'src/pages/OrganizerPage/PlanActionCard.tsx')
if (!fs.existsSync(videoCardPath)) {
  console.error('FAIL: 缺少 VideoCandidatesCard.tsx')
  process.exit(1)
}
if (!fs.existsSync(planCardPath)) {
  console.error('FAIL: 缺少 PlanActionCard.tsx')
  process.exit(1)
}
const videoCardSource = fs.readFileSync(videoCardPath, 'utf8')
if (!videoCardSource.includes('defaults.generation') || videoCardSource.includes('defaults.organizer')) {
  console.error('FAIL: VideoCandidatesCard 必须仅以 defaults.generation 作为初始生成模型，严禁回退 defaults.organizer (2A)')
  process.exit(1)
}
if (!videoCardSource.includes('candidate_ids') || /\burl\s*:/.test(videoCardSource.slice(videoCardSource.indexOf('enqueueOrganizerCandidates')))) {
  console.error('FAIL: VideoCandidatesCard 入队载荷必须只提交 candidate_ids，禁止提交 url')
  process.exit(1)
}
const planCardSource = fs.readFileSync(planCardPath, 'utf8')
if (!planCardSource.includes('tag_diffs') && !planCardSource.includes('previous_tags')) {
  console.error('FAIL: PlanActionCard 必须为 set_tags 渲染变更前后标签对照')
  process.exit(1)
}
if (!organizerPageSource.includes('VideoCandidatesCard') || !organizerPageSource.includes('PlanActionCard') || !organizerPageSource.includes('saveOrganizerNote')) {
  console.error('FAIL: OrganizerPage/index.tsx 尚未完整接入三类卡片与存为新笔记按钮')
  process.exit(1)
}
const require = createRequire(import.meta.url)
const { build } = createRequire(require.resolve('vite/package.json'))('esbuild')
for (const name of ['organizer-session', 'organizer-retention']) {
  const outfile = path.join(root, `.cache/${name}-check.cjs`)
  await build({ entryPoints: [path.join(root, `tests/${name}.ts`)], outfile, bundle: true, platform: 'node', format: 'cjs', plugins: [{ name: 'fixture-urls', setup(build) { build.onResolve({ filter: /\.svg\?url/ }, args => ({ path: args.path, namespace: 'fixture-url' })); build.onLoad({ filter: /.*/, namespace: 'fixture-url' }, args => ({ contents: `export default ${JSON.stringify(args.path)}`, loader: 'js' })) } }], alias: { '@': path.join(root, 'src'), 'react-hot-toast': path.join(root, 'tests/shims/toast.ts') }, define: { 'import.meta.env': '{}' }, logLevel: 'warning' })
  const result = spawnSync(process.execPath, [outfile], { stdio: 'inherit', cwd: root })
  if (result.status !== 0) { process.exitCode = result.status ?? 1; break }
}
