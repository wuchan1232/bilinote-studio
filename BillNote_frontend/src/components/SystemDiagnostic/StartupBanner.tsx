import { useEffect, useState } from 'react'

// 桌面端启动诊断横幅。监听 Tauri 侧 emit 的 backend-warning / backend-error / backend-terminated。
// 只在 Tauri 环境生效；纯 web 环境（无 window.__TAURI_INTERNALS__）下静默不挂载。

type Severity = 'info' | 'warning' | 'error'

interface DiagnosticPayload {
  exe_path?: string
  path_has_non_ascii?: boolean
  path_has_space?: boolean
  parent_writable?: boolean
  platform?: string
}

interface BannerState {
  severity: Severity
  title: string
  detail: string
  payload?: DiagnosticPayload
  dismissible: boolean
}

const isTauri = typeof window !== 'undefined' && '__TAURI_INTERNALS__' in window

function describeWarning(payload: DiagnosticPayload): { title: string; detail: string } {
  const parts: string[] = []
  if (payload.path_has_non_ascii) {
    parts.push('安装路径包含非 ASCII 字符（中文 / 日文等）')
  }
  if (payload.path_has_space) {
    parts.push('安装路径包含空格')
  }
  if (payload.parent_writable === false) {
    parts.push('安装目录不可写（缺少权限或只读）')
  }
  return {
    title: '检测到可能导致后端启动失败的安装路径',
    detail:
      `${parts.join('；')}。\n` +
      '建议把 BiliNote Studio 重新安装到一个纯英文、无空格、可写的路径下（如 C:\\BiliNote-Studio\\ 或 /Applications/）。\n' +
      `当前路径：${payload.exe_path || '未知'}`,
  }
}

function appendPathHint(baseDetail: string, diag: DiagnosticPayload | null): string {
  if (!diag) return baseDetail
  const hints: string[] = []
  if (diag.path_has_non_ascii) hints.push('安装路径含中文或非 ASCII 字符')
  if (diag.path_has_space) hints.push('安装路径含空格')
  if (diag.parent_writable === false) hints.push('数据目录不可写')
  if (hints.length === 0) return baseDetail
  return (
    `${baseDetail}\n` +
    `可能原因：${hints.join('；')}（当前路径：${diag.exe_path || '未知'}）。\n` +
    '若重启后仍失败，建议改装到纯英文、无空格目录（如 C:\\BiliNoteStudio\\）。'
  )
}

const StartupBanner = () => {
  const [banner, setBanner] = useState<BannerState | null>(null)

  useEffect(() => {
    if (!isTauri) return

    let unlisteners: Array<() => void> = []

    ;(async () => {
      const [{ listen }, { invoke }] = await Promise.all([
        import('@tauri-apps/api/event'),
        import('@tauri-apps/api/core'),
      ])
      const readPathDiag = () =>
        invoke<DiagnosticPayload>('get_install_path_diagnostics').catch(() => null)

      const offWarning = await listen<DiagnosticPayload>('backend-warning', event => {
        const { title, detail } = describeWarning(event.payload || {})
        setBanner({
          severity: 'warning',
          title,
          detail,
          payload: event.payload,
          dismissible: true,
        })
      })

      const offTerminated = await listen<number | null>('backend-terminated', async event => {
        const diag = await readPathDiag()
        const baseDetail = `退出码：${event.payload ?? '未知'}。点左侧栏的后端状态图标重启服务，或重启应用。`
        setBanner({
          severity: 'error',
          title: '后端进程已退出',
          detail: appendPathHint(baseDetail, diag),
          payload: diag ?? undefined,
          dismissible: false,
        })
      })

      const offTimeout = await listen<string>('backend-startup-timeout', async event => {
        const diag = await readPathDiag()
        const baseDetail = event.payload || '后端启动超时，请检查端口占用或重启应用。'
        setBanner({
          severity: 'error',
          title: '后端启动超时',
          detail: appendPathHint(baseDetail, diag),
          payload: diag ?? undefined,
          dismissible: true,
        })
      })

      // 后端被「重启后端」按钮拉起来后 / Rust ready-probe 检测到新 sidecar 真的就绪后，
      // 自动清掉 terminated 横幅。之前 dismissible:false + 没自动清逻辑 = banner 永远卡。
      const offRestarted = await listen('backend-restarted', () => {
        setBanner(b => (b?.severity === 'error' ? null : b))
      })
      const offReady = await listen('backend-ready', () => {
        setBanner(b => (b?.severity === 'error' ? null : b))
      })

      // backend-error 是 sidecar stderr，量大噪音多，这里不直接展示，留给 P2 的日志面板。
      unlisteners = [offWarning, offTerminated, offTimeout, offRestarted, offReady]
    })()

    return () => {
      unlisteners.forEach(fn => fn())
    }
  }, [])

  if (!banner) return null

  const colorByLevel: Record<Severity, string> = {
    info: 'bg-blue-50 border-blue-300 text-blue-900',
    warning: 'bg-amber-50 border-amber-300 text-amber-900',
    error: 'bg-red-50 border-red-300 text-red-900',
  }

  const iconByLevel: Record<Severity, string> = {
    info: 'ℹ️',
    warning: '⚠️',
    error: '✕',
  }

  return (
    <div
      className={`fixed left-0 right-0 top-0 z-[9999] flex items-start gap-3 border-b px-4 py-2 text-sm shadow-sm ${colorByLevel[banner.severity]}`}
    >
      <span className="text-lg">{iconByLevel[banner.severity]}</span>
      <div className="flex-1 min-w-0">
        <div className="font-medium">{banner.title}</div>
        <pre className="mt-0.5 whitespace-pre-wrap break-words font-sans text-xs opacity-90">
          {banner.detail}
        </pre>
      </div>
      {banner.dismissible && (
        <button
          className="shrink-0 rounded px-2 py-0.5 text-xs hover:bg-black/10"
          onClick={() => setBanner(null)}
        >
          知道了
        </button>
      )}
    </div>
  )
}

export default StartupBanner
