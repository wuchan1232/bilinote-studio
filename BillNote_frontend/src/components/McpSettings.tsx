import { useEffect, useState } from 'react'
import { Check, Copy } from 'lucide-react'
import toast from 'react-hot-toast'
import ChoiceSelect from '@/components/ChoiceSelect'
import { getMcpConfig, updateMcpConfig, type McpConfig } from '@/services/mcp'

const knownTools = new Set([
  'search_video_notes',
  'get_note_outline',
  'read_note_section',
  'list_due_reviews',
  'enqueue_video_note',
])

export default function McpSettings() {
  const [cfg, setCfg] = useState<McpConfig | null>(null)
  const [busy, setBusy] = useState(false)
  const [copied, setCopied] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => {
    let live = true
    void getMcpConfig().then(next => {
      if (!live) return
      if (!Array.isArray(next.tools) || !next.tools.length || next.tools.some(t => !knownTools.has(t.name))) {
        setError('后端 MCP 工具列表版本不匹配，请重启桌面服务后重试。')
      } else {
        setCfg(next)
      }
    }).catch((e: { code?: number; detail?: string; response?: { status?: number } }) => {
      if (live) setError(e?.code === 403 || e?.response?.status === 403 || e?.detail === '需要桌面会话令牌'
        ? 'MCP 配置仅在桌面安全模式（启用会话令牌）下开放。' : '暂时无法读取 MCP 配置，请重新打开设置。')
    })
    return () => { live = false }
  }, [])
  const toggleEnqueue = async (allow: boolean) => {
    if (!cfg || busy) return
    setBusy(true)
    try {
      const updated = await updateMcpConfig({ allow_enqueue: allow })
      setCfg(updated)
      toast.success(allow ? '已允许外部 AI 触发视频入队' : '已切换为仅只读查询')
    } catch {
      toast.error('保存 MCP 策略失败')
    } finally {
      setBusy(false)
    }
  }
  const copyConfigJson = async () => {
    if (!cfg) return
    try {
      await navigator.clipboard.writeText(cfg.client_config_json)
      setCopied(true)
      toast.success('已复制配置 JSON')
      window.setTimeout(() => setCopied(false), 1800)
    } catch {
      toast.error('复制失败，请手动选中代码复制')
    }
  }
  return <>
    <div className="settings-row">
      <div>
        <h2>允许外部 AI 触发视频入队</h2>
        <p>{cfg?.allow_enqueue ? '已开启：外部工具可按默认生成模型将公开链接加入本地队列。' : '默认关闭：外部工具仅能查询笔记与到期卡片。'}</p>
      </div>
      <ChoiceSelect
        label="允许外部 AI 触发视频入队"
        disabled={busy || !cfg}
        value={cfg?.allow_enqueue ? 'on' : 'off'}
        options={[{ value: 'off', label: '关闭（仅只读）' }, { value: 'on', label: '开启入队' }]}
        onChange={value => void toggleEnqueue(value === 'on')}
      />
    </div>
    {cfg && (
      <details className="settings-search-advanced">
        <summary>客户端配置 JSON（{cfg.tools.length} 个工具）</summary>
        <div className="settings-mcp-panel">
          <div className="settings-code-panel">
            <div className="settings-code-panel-head">
              <span className="settings-code-panel-note">包含本机路径，仅复制到可信客户端</span>
              <button
                type="button"
                className="settings-button is-primary settings-button-sm"
                onClick={() => void copyConfigJson()}
              >
                {copied ? <><Check size={13} /> 已复制</> : <><Copy size={13} /> 复制配置 JSON</>}
              </button>
            </div>
            <pre className="settings-code-pre" aria-label="MCP 配置 JSON">
              <code>{cfg.client_config_json}</code>
            </pre>
          </div>
          <ul className="settings-mcp-tools" aria-label="可用 MCP 工具">
            {cfg.tools.map(tool => (
              <li key={tool.name} className="settings-mcp-tool">
                <code>{tool.name}</code>
                <span>{tool.description || tool.name}</span>
              </li>
            ))}
          </ul>
        </div>
      </details>
    )}
    {error && <p className="organizer-error" role="alert">{error}</p>}
  </>
}
