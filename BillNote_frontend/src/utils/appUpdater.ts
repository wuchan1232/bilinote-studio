// 应用内更新的纯逻辑：进度文案、错误文案、是否可以一键安装。
// 和 Tauri 打交道的部分在 services/appUpdater.ts。

export const APP_UPDATE_PROGRESS_EVENT = 'app-update-progress'

export interface NativeUpdateInfo {
  available: boolean
  currentVersion: string
  version?: string | null
  notes?: string | null
}

export interface AppUpdateProgress {
  phase: 'downloading' | 'installing'
  downloaded: number
  total?: number | null
}

const MB = 1024 * 1024

function formatMegabytes(bytes: number): string {
  return (Math.max(0, bytes) / MB).toFixed(1)
}

/** 下载进度百分比（0-100），总大小未知时返回 null。 */
export function updateProgressPercent(progress: AppUpdateProgress | null): number | null {
  if (!progress) return null
  if (progress.phase === 'installing') return 100
  if (!progress.total || progress.total <= 0) return null
  return Math.min(100, Math.max(0, Math.round((progress.downloaded / progress.total) * 100)))
}

export function formatUpdateProgress(progress: AppUpdateProgress | null): string {
  if (!progress) return '准备下载…'
  if (progress.phase === 'installing') return '下载完成，正在启动安装程序，应用会自动关闭并在安装后重新打开…'
  const percent = updateProgressPercent(progress)
  if (percent === null) return `已下载 ${formatMegabytes(progress.downloaded)} MB`
  return `已下载 ${formatMegabytes(progress.downloaded)} / ${formatMegabytes(progress.total || 0)} MB（${percent}%）`
}

/** 原生检查发现的新版本，和发布页检查到的版本一致（或发布页检查失败）时才提供一键安装。 */
export function installableVersion(native: NativeUpdateInfo | null, releaseVersion?: string | null): string | null {
  if (!native?.available || !native.version) return null
  const normalize = (value: string) => value.trim().replace(/^v/i, '')
  if (releaseVersion && normalize(releaseVersion) !== normalize(native.version)) return null
  return native.version
}

export function describeUpdaterError(error: unknown, fallback = '更新失败，请稍后重试'): string {
  if (typeof error === 'string' && error.trim()) return error.trim()
  if (error && typeof error === 'object') {
    const message = (error as { message?: unknown }).message
    if (typeof message === 'string' && message.trim()) return message.trim()
  }
  return fallback
}
