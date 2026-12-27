import { RefreshCw, Loader2 } from 'lucide-react'
import { useState, useEffect, useCallback } from 'react'
import { getDeployStatus, DeployStatus } from '@/services/system'
import { hasLocalWhisper, quickTranscriberTypes } from '@/utils/edition'
import FfmpegInstallPanel from '@/components/FfmpegInstallPanel'
import { SettingsRowsSkeleton } from '@/components/skeletons'

export default function RuntimeStatus() {
  const [status, setStatus] = useState<DeployStatus | null>(null)
  const [loading, setLoading] = useState(true)
  const [failed, setFailed] = useState(false)
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null)

  const fetchStatus = useCallback(async () => {
    try {
      setLoading(true)
      setStatus(await getDeployStatus())
      setFailed(false)
      setLastUpdated(new Date())
    } catch {
      setFailed(true)
      setStatus(null)
    } finally { setLoading(false) }
  }, [])

  useEffect(() => {
    fetchStatus()
    const interval = setInterval(fetchStatus, 30000)
    return () => clearInterval(interval)
  }, [fetchStatus])

  const isLocal = hasLocalWhisper && (status?.whisper.transcriber_type === 'fast-whisper' || status?.whisper.transcriber_type === 'mlx-whisper')
  const engine = !hasLocalWhisper && !quickTranscriberTypes.includes(status?.whisper.transcriber_type || '') ? '' : status?.whisper.transcriber_type
  const hasEngine = Boolean(engine?.trim())
  return <>
    <div className="settings-section-header" data-setting-target="monitor-services">
      <h2 className="settings-section-title">运行状态</h2>
      <button type="button" className="inline-flex items-center gap-1.5" title={`${lastUpdated ? `更新于 ${lastUpdated.toLocaleTimeString()}，` : ''}每 30 秒自动刷新`} onClick={fetchStatus} disabled={loading}>
        {loading ? <Loader2 size={13} className="animate-spin" /> : <RefreshCw size={13} />}刷新
      </button>
    </div>
    <section className="settings-card" aria-label="运行状态">
      {!status && !failed && <SettingsRowsSkeleton rows={hasLocalWhisper ? 4 : 3} label="正在读取运行状态" />}
      {!status && failed && <div className="settings-row" role="alert"><div><h2>后端 FastAPI</h2><p>无法连接到后端服务</p></div><span className="runtime-state runtime-state--error">未连接</span></div>}
      {status && <>
        <div className="settings-row"><div><h2>后端 FastAPI</h2><p>{status.simulated ? '当前为界面模拟，未探测真实服务。' : `服务端口：${status.backend.port}`}</p></div><span className={`runtime-state runtime-state--${status.simulated ? 'info' : status.backend.status === 'running' ? 'ok' : 'error'}`}>{status.backend.status === 'running' ? '运行中' : status.backend.status || '状态未知'}</span></div>
        {hasLocalWhisper && <div className="settings-row"><div><h2>CUDA GPU</h2><p>{status.cuda.available ? `GPU：${status.cuda.gpu_name} · CUDA 版本：${status.cuda.version}` : 'CUDA 不可用，将使用 CPU 模式。'}</p></div><span className={`runtime-state runtime-state--${status.cuda.available ? 'ok' : 'warning'}`}>{status.cuda.available ? '已启用' : '未启用'}</span></div>}
        <div className="settings-row"><div><h2>转写引擎</h2><p>当前引擎：{engine || '未配置'}{isLocal && ` · 模型大小：${status.whisper.model_size}`}{isLocal && !status.whisper.downloaded && ' · 首次转写时下载'}</p></div><span className={`runtime-state runtime-state--${!hasEngine ? 'warning' : isLocal ? status.whisper.downloaded ? 'ok' : 'warning' : 'info'}`}>{!hasEngine ? '未配置' : isLocal ? status.whisper.downloaded ? '已下载' : '未下载' : '在线引擎 · 未检测连接'}</span></div>
        <div className="settings-row" data-setting-target="monitor-dependencies"><div><h2>FFmpeg</h2><p>{status.ffmpeg.available ? '已安装，可用于视频和音频处理。' : '未安装，下载视频和截图需要它。'}</p></div><span className={`runtime-state runtime-state--${status.ffmpeg.available ? 'ok' : 'error'}`}>{status.ffmpeg.available ? '可用' : '不可用'}</span></div>
        {!status.ffmpeg.available && !status.simulated && <FfmpegInstallPanel onInstalled={fetchStatus} />}
      </>}
    </section>
  </>
}
