import { type ReactNode, useEffect, useLayoutEffect, useRef } from 'react'
import { Outlet, useLocation, useNavigate } from 'react-router-dom'
import { ArrowLeft } from 'lucide-react'
import WorkspaceRail from './WorkspaceRail'
import { useWorkspaceShell } from './WorkspaceShellContext'
import { scrollMotion } from '@/utils/motion'
import './settings.css'
const positions = new Map<string, number>()
const sections = ['general', 'appearance', 'model', 'transcriber', 'download', 'integrations', 'storage', 'monitor', 'about']

export default function SettingLayout({ Menu }: { Menu: ReactNode }) {
  const location = useLocation()
  const navigate = useNavigate()
  const { shared } = useWorkspaceShell()
  const providerDetail = /^\/settings\/model\/[^/]+\/?$/.test(location.pathname)
  const content = useRef<HTMLElement>(null)
  const searchParams = new URLSearchParams(location.search)
  const focusTarget = searchParams.get('focus')
  const focusNonce = searchParams.get('t') || ''

  useEffect(() => {
    if (sections.some(section => location.pathname === `/settings/${section}` || location.pathname.startsWith(`/settings/${section}/`))) {
      try { sessionStorage.setItem('bilinote-last-setting', location.pathname) } catch { /* Navigation still works. */ }
    }
  }, [location.pathname])

  useLayoutEffect(() => {
    const element = content.current
    if (!element || focusTarget) return
    const position = positions.get(location.pathname) || 0
    element.scrollTop = position
    const observer = new ResizeObserver(() => { if (element.scrollTop < position) element.scrollTop = position })
    if (element.firstElementChild) observer.observe(element.firstElementChild)
    const timeout = window.setTimeout(() => observer.disconnect(), 1500)
    return () => { observer.disconnect(); clearTimeout(timeout) }
  }, [location.pathname, focusTarget])

  useEffect(() => {
    const container = content.current
    if (!container || !focusTarget) return
    let cancelled = false
    let highlightTimer: number | null = null
    let highlightedEl: HTMLElement | null = null

    const findTarget = (): HTMLElement | null => {
      const nodes = container.querySelectorAll<HTMLElement>('[data-setting-target]')
      for (const node of nodes) {
        if (node.dataset.settingTarget === focusTarget) return node
      }
      return null
    }

    const reveal = (target: HTMLElement) => {
      if (cancelled) return
      let current: HTMLElement | null = target
      while (current && current !== container) {
        if (current.tagName === 'DETAILS') {
          ;(current as HTMLDetailsElement).open = true
        }
        current = current.parentElement
      }
      requestAnimationFrame(() => {
        if (cancelled) return
        target.scrollIntoView({ behavior: scrollMotion(), block: 'center' })
        target.classList.remove('settings-jump-highlight')
        void target.offsetWidth
        target.classList.add('settings-jump-highlight')
        highlightedEl = target
        highlightTimer = window.setTimeout(() => {
          target.classList.remove('settings-jump-highlight')
        }, 1800)
      })
    }

    const immediate = findTarget()
    if (immediate) {
      reveal(immediate)
      return () => {
        cancelled = true
        if (highlightTimer !== null) window.clearTimeout(highlightTimer)
        highlightedEl?.classList.remove('settings-jump-highlight')
      }
    }

    const observer = new MutationObserver(() => {
      const found = findTarget()
      if (found) {
        observer.disconnect()
        reveal(found)
      }
    })
    observer.observe(container, { childList: true, subtree: true })
    const stopTimer = window.setTimeout(() => observer.disconnect(), 1500)
    return () => {
      cancelled = true
      observer.disconnect()
      window.clearTimeout(stopTimer)
      if (highlightTimer !== null) window.clearTimeout(highlightTimer)
      highlightedEl?.classList.remove('settings-jump-highlight')
    }
  }, [location.pathname, focusTarget, focusNonce])

  return <div className={`settings-shell${shared ? ' settings-shell--embedded' : ''}`}>
    {!shared && <WorkspaceRail active="settings" libraryLabel="返回笔记库" />}
    <div className="settings-frame workspace-route-enter">
      <aside className="settings-categories" aria-label="设置分类">{Menu}</aside>
      <div className={`settings-detail${providerDetail ? ' settings-detail--with-back' : ''}`}>
        {providerDetail && <nav className="settings-detail-navigation" aria-label="返回导航"><button type="button" className="settings-back-arrow" aria-label="返回模型与 API" title="返回模型与 API" onClick={() => navigate('/settings/model')}><ArrowLeft size={15} strokeWidth={1.6} aria-hidden="true" /><span>模型与 API</span></button></nav>}
        <main ref={content} className="settings-content" onScroll={event => positions.set(location.pathname, event.currentTarget.scrollTop)}><Outlet /></main>
      </div>
    </div>
  </div>
}
