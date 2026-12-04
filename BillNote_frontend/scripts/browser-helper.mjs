import { existsSync } from 'node:fs'
import { spawnSync } from 'node:child_process'

const WINDOWS_CANDIDATES = [
  'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
  'C:/Program Files/Microsoft/Edge/Application/msedge.exe',
  'C:/Program Files/Google/Chrome/Application/chrome.exe',
  'C:/Program Files (x86)/Google/Chrome/Application/chrome.exe',
]

const LINUX_CANDIDATES = [
  '/usr/bin/google-chrome-stable',
  '/usr/bin/google-chrome',
  '/usr/bin/microsoft-edge-stable',
  '/usr/bin/microsoft-edge',
  '/usr/bin/chromium',
  '/usr/bin/chromium-browser',
  '/snap/bin/chromium',
]

const DARWIN_CANDIDATES = [
  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
  '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge',
  '/Applications/Chromium.app/Contents/MacOS/Chromium',
]

const POSIX_BINARIES = [
  'google-chrome-stable',
  'google-chrome',
  'microsoft-edge-stable',
  'microsoft-edge',
  'chromium',
  'chromium-browser',
]

export function getBrowserCandidates(platform = process.platform, env = process.env) {
  const fromEnv = [
    env.EDGE_PATH,
    env.CHROME_PATH,
    env.CHROMIUM_PATH,
    env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH,
  ].filter(Boolean)

  const platformDefaults = platform === 'win32'
    ? WINDOWS_CANDIDATES
    : platform === 'darwin'
      ? DARWIN_CANDIDATES
      : LINUX_CANDIDATES

  return [...new Set([...fromEnv, ...platformDefaults])]
}

function findPosixBinaryOnPath(names, probe = spawnSync) {
  for (const name of names) {
    const res = probe('which', [name], { encoding: 'utf8' })
    if (res && res.status === 0 && typeof res.stdout === 'string') {
      const resolved = res.stdout.trim().split(/\r?\n/)[0]?.trim()
      if (resolved) return resolved
    }
  }
  return null
}

export function resolveBrowserExecutable({
  platform = process.platform,
  env = process.env,
  exists = existsSync,
  probe = spawnSync,
} = {}) {
  const candidates = getBrowserCandidates(platform, env)
  const hit = candidates.find(candidate => exists(candidate))
  if (hit) return hit
  if (platform !== 'win32') {
    const resolved = findPosixBinaryOnPath(POSIX_BINARIES, probe)
    if (resolved && exists(resolved)) return resolved
  }
  return null
}

export function buildHeadlessBrowserArgs({
  profileDir,
  url,
  extraArgs = [],
  platform = process.platform,
}) {
  const args = [
    '--headless',
    '--disable-gpu',
    '--disable-background-networking',
    '--disable-extensions',
    '--no-first-run',
    '--no-default-browser-check',
  ]
  if (platform === 'linux') {
    args.push('--no-sandbox', '--disable-setuid-sandbox', '--disable-dev-shm-usage')
  }
  args.push(...extraArgs, `--user-data-dir=${profileDir}`, '--dump-dom', url)
  return args
}
