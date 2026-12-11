export interface FfmpegProgressLike {
  status: string
  downloaded: number
  total: number
  message: string
}

const RUNNING = new Set(['downloading', 'verifying', 'extracting'])

export function isFfmpegInstallRunning(state: Pick<FfmpegProgressLike, 'status'> | null | undefined): boolean {
  return Boolean(state && RUNNING.has(state.status))
}

function megabytes(bytes: number): string {
  return (bytes / 1024 / 1024).toFixed(1)
}

/** 安装进度的一行文字，例如「下载中 42%（42.0 / 100.0 MB）」。 */
export function ffmpegProgressLabel(state: FfmpegProgressLike): string {
  if (state.status === 'downloading') {
    if (state.total > 0) {
      const percent = Math.min(100, Math.floor((state.downloaded / state.total) * 100))
      return `下载中 ${percent}%（${megabytes(state.downloaded)} / ${megabytes(state.total)} MB）`
    }
    return state.downloaded > 0 ? `下载中（已下载 ${megabytes(state.downloaded)} MB）` : state.message || '正在获取下载信息'
  }
  if (state.status === 'verifying') return '正在校验文件'
  if (state.status === 'extracting') return '正在解压'
  return state.message
}
