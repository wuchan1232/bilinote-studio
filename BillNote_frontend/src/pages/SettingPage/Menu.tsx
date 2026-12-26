import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { ArrowLeft, Blocks, Captions, ChevronRight, Cpu, HardDrive, HardDriveDownload, Info, Activity, Search, Palette, Settings2, X } from 'lucide-react'
import MenuBar, { type IMenuProps } from './components/menuBar'
import { isTauriDesktop } from '@/hooks/useQuickCapture'
import { hasLocalWhisper, isQuickEdition } from '@/utils/edition'
import { getSettingSearchItems, matchSettingSearchItems, type SettingSearchItem } from './settingsSearchIndex'

const groups: { name: string; items: IMenuProps[] }[] = [
  { name: '个人', items: [
    { id: 'general', name: '常规', icon: <Settings2 strokeWidth={1.6} />, path: '/settings/general' },
    { id: 'model', name: '模型与 API', icon: <Cpu strokeWidth={1.6} />, path: '/settings/model' },
    { id: 'appearance', name: '外观', icon: <Palette strokeWidth={1.6} />, path: '/settings/appearance' },
  ] },
  { name: '媒体与下载', items: [
    { id: 'transcriber', name: '音频转写', icon: <Captions strokeWidth={1.6} />, path: '/settings/transcriber' },
    { id: 'download', name: '视频下载', icon: <HardDriveDownload strokeWidth={1.6} />, path: '/settings/download' },
  ] },
  { name: '应用', items: [
    { id: 'integrations', name: '连接与集成', icon: <Blocks strokeWidth={1.6} />, path: '/settings/integrations' },
    { id: 'storage', name: '存储与维护', icon: <HardDrive strokeWidth={1.6} />, path: '/settings/storage' },
    { id: 'monitor', name: '运行状态', icon: <Activity strokeWidth={1.6} />, path: '/settings/monitor' },
    { id: 'about', name: '关于', icon: <Info strokeWidth={1.6} />, path: '/settings/about' },
  ] },
]

export default function Menu() {
  const navigate = useNavigate()
  const [search, setSearch] = useState('')
  const [activeIndex, setActiveIndex] = useState(0)
  const resultRefs = useRef<(HTMLButtonElement | null)[]>([])
  const isDesktop = isTauriDesktop()

  const searchableItems = useMemo(
    () => getSettingSearchItems({ isDesktop, isQuickEdition, hasLocalWhisper }),
    [isDesktop],
  )
  const query = search.trim()
  const results = useMemo(
    () => (query ? matchSettingSearchItems(searchableItems, query) : []),
    [searchableItems, query],
  )
  const safeActiveIndex = results.length ? Math.min(activeIndex, results.length - 1) : 0
  const activeOptionId = query && results[safeActiveIndex] ? `settings-search-option-${results[safeActiveIndex].id}` : undefined

  useEffect(() => {
    if (!query || !results.length) return
    resultRefs.current[safeActiveIndex]?.scrollIntoView({ block: 'nearest' })
  }, [query, results.length, safeActiveIndex])

  const jumpTo = (item: SettingSearchItem) => {
    const params = new URLSearchParams({ focus: item.targetId, t: String(Date.now()) })
    navigate(`${item.path}?${params.toString()}`)
  }

  return <div className="settings-menu">
    <Link className="settings-return" to="/"><ArrowLeft size={15} strokeWidth={1.6} aria-hidden="true" />返回工作区</Link>
    <h1>设置</h1>
    <label className="settings-search">
      <Search size={15} strokeWidth={1.6} aria-hidden="true" />
      <input
        role="combobox"
        aria-label="搜索设置"
        aria-expanded={Boolean(query && results.length > 0)}
        aria-controls={query && results.length > 0 ? 'settings-search-listbox' : undefined}
        aria-activedescendant={activeOptionId}
        placeholder="搜索设置项…"
        value={search}
        onChange={event => {
          setSearch(event.target.value)
          setActiveIndex(0)
        }}
        onKeyDown={event => {
          if (event.nativeEvent.isComposing || event.keyCode === 229) return
          if (event.key === 'Escape' && search) {
            event.preventDefault()
            setSearch('')
            setActiveIndex(0)
            return
          }
          if (!results.length) return
          if (event.key === 'ArrowDown') {
            event.preventDefault()
            setActiveIndex(index => (index + 1) % results.length)
          } else if (event.key === 'ArrowUp') {
            event.preventDefault()
            setActiveIndex(index => (index - 1 + results.length) % results.length)
          } else if (event.key === 'Enter') {
            event.preventDefault()
            const target = results[safeActiveIndex]
            if (target) jumpTo(target)
          }
        }}
      />
      {search && (
        <button
          type="button"
          className="settings-search-clear"
          aria-label="清空搜索"
          onClick={() => {
            setSearch('')
            setActiveIndex(0)
          }}
        >
          <X size={13} strokeWidth={1.8} aria-hidden="true" />
        </button>
      )}
    </label>
    <div className="settings-menu-scroll">
      {query ? (
        results.length > 0 ? (
          <div id="settings-search-listbox" className="settings-search-results" role="listbox" aria-label="匹配的设置项">
            {results.map((item, idx) => (
              <button
                key={item.id}
                id={`settings-search-option-${item.id}`}
                ref={el => { resultRefs.current[idx] = el }}
                type="button"
                role="option"
                aria-selected={idx === safeActiveIndex}
                className={`settings-search-result${idx === safeActiveIndex ? ' is-selected' : ''}`}
                onMouseEnter={() => setActiveIndex(idx)}
                onClick={() => jumpTo(item)}
              >
                <span className="settings-search-result-copy">
                  <span className="settings-search-result-title">{item.title}</span>
                  <span className="settings-search-result-section">{item.section}</span>
                </span>
                <ChevronRight size={13} strokeWidth={1.7} className="settings-search-result-arrow" aria-hidden="true" />
              </button>
            ))}
          </div>
        ) : (
          <p className="settings-muted settings-search-empty">没有匹配的设置项</p>
        )
      ) : (
        groups.map(group => <section key={group.name}><h2>{group.name}</h2>{group.items.map(item => <MenuBar key={item.id} menuItem={item} />)}</section>)
      )}
    </div>
  </div>
}
