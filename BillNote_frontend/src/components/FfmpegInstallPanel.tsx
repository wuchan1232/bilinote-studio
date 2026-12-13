import { useCallback, useEffect, useState } from 'react'
import { Download, Loader2 } from 'lucide-react'
import { getFfmpegInstallState, startFfmpegInstall, type FfmpegInstallState } from '@/services/system'
import { ffmpegProgressLabel, isFfmpegInstallRunning } from '@/utils/ffmpegInstall'

/** FFmpeg 不可用时的一键安装与手动安装说明。 */
export default function FfmpegInstallPanel({ onInstalled }: { onInstalled?: () => void }) {
  const [state, setState] = useState<FfmpegInstallState | null>(null)
  const [error, setError] = useState<string | null>(null)

  const refresh = useCallback(async () => {
    try {
      const next = await getFfmpegInstallState()
      setState(next)
      if (next.status === 'done') onInstalled?.()
    } catch {
      setError('无法读取 FFmpeg 安装状态')
    }
  }, [onInstalled])

  useEffect(() => {
    void refresh()
  }, [refresh])

  const running = isFfmpegInstallRunning(state)
  useEffect(() => {
    if (!running) return
    const timer = window.setInterval(() => void refresh(), 1000)
    return () => window.clearInterval(timer)
  }, [running, refresh])

  const install = async () => {
    setError(null)
    try {
      setState(await startFfmpegInstall())
    } catch (failure) {
      const msg = (failure as { msg?: unknown } | null)?.msg
      setError(typeof msg === 'string' ? msg : '无法开始安装')
    }
  }

  if (!state) return error ? <p role="alert" className="runtime-error">{error}</p> : null

  const sourceDesc = state.installable
    ? (() => {
        try {
          return `从 ${new URL(state.source).host} 下载约 200 MB，校验后放进`
        } catch {
          return '从配置下载源下载约 200 MB，校验后放进'
        }
      })()
    : ''

  return (
    <div className="settings-row">
      <div>
        <h2>安装 FFmpeg</h2>
        {state.installable ? (
          <p>{sourceDesc} <code>{state.install_dir}</code>。</p>
        ) : (
          <p>{state.guide}</p>
        )}
        {running && <p role="status">{ffmpegProgressLabel(state)}</p>}
        {state.status === 'error' && <p role="alert" className="runtime-error">{state.message}</p>}
        {state.status === 'done' && <p role="status">{state.message}</p>}
        {state.installable && state.status === 'error' && <p>也可以手动安装：{state.guide}</p>}
        {error && <p role="alert" className="runtime-error">{error}</p>}
      </div>
      {state.installable && state.status !== 'done' && (
        <button type="button" className="settings-button" onClick={() => void install()} disabled={running}>
          {running ? <Loader2 size={14} className="animate-spin" /> : <Download size={14} />}
          {running ? '安装中' : state.status === 'error' ? '重试' : '一键安装'}
        </button>
      )}
    </div>
  )
}
