// Studio 核心目录静态类型门禁（零网络、零外部服务，纳入 pnpm test:release）
import { existsSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { spawnSync } from 'node:child_process'

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const tscEntry = path.join(frontendRoot, 'node_modules', 'typescript', 'bin', 'tsc')
const tsconfigPath = path.join(frontendRoot, 'tsconfig.studio.json')

if (!existsSync(tscEntry)) {
  console.error(`Missing TypeScript compiler binary: ${tscEntry}`)
  process.exit(1)
}
if (!existsSync(tsconfigPath)) {
  console.error(`Missing Studio tsconfig: ${tsconfigPath}`)
  process.exit(1)
}

const result = spawnSync(process.execPath, [tscEntry, '-p', tsconfigPath, '--noEmit'], {
  cwd: frontendRoot,
  stdio: 'inherit',
})

if (result.status !== 0) {
  process.exit(result.status ?? 1)
}

console.log('Studio TypeScript checks passed (tsconfig.studio.json).')
