import { Component, type ReactNode } from 'react'
import { pruneSingleEntryEditHistories } from '../utils/noteEditHistory'

export default class RootErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false }

  static getDerivedStateFromError() {
    return { failed: true }
  }

  render() {
    if (!this.state.failed) return this.props.children
    return (
      <main role="alert">
        <h1>页面未能正常显示</h1>
        <p>可重新加载，或先清理无用的编辑历史缓存。已有多版本历史会保留。</p>
        <button type="button" onClick={() => window.location.reload()}>重新加载</button>
        <button type="button" onClick={() => {
          pruneSingleEntryEditHistories()
          window.location.reload()
        }}>清理编辑历史缓存并重载</button>
      </main>
    )
  }
}
