import { useEffect, useState } from 'react'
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
    {cfg && <>
      <div className="settings-row"><div style={{ flex: 1, minWidth: 0 }}>
        <h2>客户端配置</h2>
        <p>包含本机路径，仅复制到可信客户端。</p>
        <textarea aria-label="MCP 配置 JSON" rows={6} readOnly value={cfg.client_config_json}
          style={{ width: '100%', resize: 'vertical', fontFamily: 'monospace', background: 'var(--surface-input)', borderRadius: 12, padding: 12 }} />
        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginTop: 8 }}>
          {cfg.tools.map(tool => <span key={tool.name} title={tool.name} className="settings-status">{tool.description || tool.name}</span>)}
        </div>
      </div></div>
      <div className="settings-row"><button type="button" onClick={async () => {
        try { await navigator.clipboard.writeText(cfg.client_config_json); toast.success('已复制配置 JSON') }
        catch { toast.error('请在文本框内手动复制') }
      }}>复制配置 JSON</button></div>
    </>}
    {error && <p className="organizer-error" role="alert">{error}</p>}
  </>
}
