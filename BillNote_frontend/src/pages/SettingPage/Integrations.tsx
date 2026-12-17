import ExtensionPairingSettings from '@/components/ExtensionPairingSettings'
import McpSettings from '@/components/McpSettings'

export default function Integrations() {
  return (
    <article className="settings-page">
      <header className="settings-page-header">
        <h1>连接与集成</h1>
      </header>
      <h2 className="settings-section-title">浏览器扩展</h2>
      <section className="settings-card" data-setting-target="integrations-extension">
        <ExtensionPairingSettings />
      </section>
      <h2 className="settings-section-title">MCP 笔记库接入</h2>
      <section className="settings-card" data-setting-target="integrations-mcp">
        <McpSettings />
      </section>
    </article>
  )
}
