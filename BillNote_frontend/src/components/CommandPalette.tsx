import { useCallback, useEffect, useId, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'
import { useTheme } from 'next-themes'
import toast from 'react-hot-toast'
import {
  BookMarked,
  BotMessageSquare,
  FileText,
  HardDrive,
  Hash,
  Loader2,
  Moon,
  PlusCircle,
  Search,
  Settings2,
  Sparkles,
  Sun,
} from 'lucide-react'
import { isQuickEdition } from '@/utils/edition'
import { useTaskStore } from '@/store/taskStore'
import { useCreateNoteDraftStore } from '@/store/createNoteDraftStore'
import { searchLibrary, type LibrarySearchHit } from '@/services/librarySearch'
import { readSystemClipboardText } from '@/hooks/useQuickCapture'
import { extractShareInput } from '@/utils/sourceUrl'
import { scrollToChapter } from '@/utils/noteOutline'
import { scrollMotion } from '@/utils/motion'
import { openNoteSource } from '@/utils/openNoteSource'
import { plainExcerpt } from '@/utils/plainExcerpt'
import {
  createAsyncRequestGuard,
  dedupePaletteNoteHits,
  isImeComposing,
  libraryHitToNavigationSource,
  paletteNoteItemId,
  resolveActiveItemId,
  selectVisibleSearchHits,
  stepActiveItemId,
  type ScopedSearchHits,
} from '@/utils/librarySearchNavigation'
import './command-palette.css'
import { noteSearchText, noteTitle } from '@/utils/noteTitle'

interface PaletteItem {
  id: string
  group: 'actions' | 'chapters' | 'notes' | 'content'
  label: string
  subtitle?: string
  keywords?: string
  icon: ReactNode
  run: () => void | Promise<void>
}

interface Props {
  open: boolean
  onOpenChange: (open: boolean) => void
}

const GROUP_TITLES: Record<PaletteItem['group'], string> = {
  actions: '快捷指令',
  chapters: '当前笔记章节',
  notes: '本地笔记',
  content: '全库搜索命中',
}

export default function CommandPalette({ open, onOpenChange }: Props) {
  const navigate = useNavigate()
  const { resolvedTheme, setTheme } = useTheme()
  const tasks = useTaskStore(state => state.tasks)
  const currentTaskId = useTaskStore(state => state.currentTaskId)
  const [query, setQuery] = useState('')
  const [activeId, setActiveId] = useState<string | null>(null)
  const [scopedHits, setScopedHits] = useState<ScopedSearchHits<LibrarySearchHit>>({ token: 0, hits: [] })
  const [openingId, setOpeningId] = useState<string | null>(null)
  const inputRef = useRef<HTMLInputElement>(null)
  const itemRefs = useRef(new Map<string, HTMLButtonElement>())
  const focusedItemIdRef = useRef<string | null>(null)
  const openRef = useRef(open)
  const searchGuardRef = useRef(createAsyncRequestGuard())
  const openGuardRef = useRef(createAsyncRequestGuard())
  const keyboardNavRef = useRef(false)
  const listId = useId()

  openRef.current = open

  useEffect(() => {
    openGuardRef.current.invalidate()
    setOpeningId(null)
    focusedItemIdRef.current = null
    const nextToken = searchGuardRef.current.next()
    setScopedHits({ token: nextToken, hits: [] })
    if (!open) {
      return
    }
    setQuery('')
    setActiveId(null)
    requestAnimationFrame(() => inputRef.current?.focus())
  }, [open])

  const handleQueryChange = useCallback((nextQuery: string) => {
    const nextToken = searchGuardRef.current.next()
    openGuardRef.current.invalidate()
    focusedItemIdRef.current = null
    setOpeningId(null)
    setScopedHits({ token: nextToken, hits: [] })
    setQuery(nextQuery)
  }, [])

  useEffect(() => {
    const token = searchGuardRef.current.current()
    const trimmed = query.trim()
    if (!open || trimmed.length < 2) {
      return
    }
    const ctrl = new AbortController()
    const timer = window.setTimeout(() => {
      void searchLibrary({ query: trimmed, scope: 'all', offset: 0, limit: 6 }, ctrl.signal)
        .then(page => {
          if (!ctrl.signal.aborted && searchGuardRef.current.isLatest(token)) {
            setScopedHits({ token, hits: page.results || [] })
          }
        })
        .catch(() => {
          if (!ctrl.signal.aborted && searchGuardRef.current.isLatest(token)) {
            setScopedHits({ token, hits: [] })
          }
        })
    }, 180)
    return () => {
      window.clearTimeout(timer)
      ctrl.abort()
    }
  }, [open, query])

  const close = useCallback(() => {
    openGuardRef.current.invalidate()
    focusedItemIdRef.current = null
    setOpeningId(null)
    onOpenChange(false)
  }, [onOpenChange])

  const openCreateWithClipboard = useCallback(async () => {
    close()
    const clip = await readSystemClipboardText()
    const parsed = clip ? extractShareInput(clip) : null
    if (parsed?.url && parsed.platform) {
      const prev = useCreateNoteDraftStore.getState()
      prev.update({
        values: { ...prev.values, video_url: parsed.url, platform: parsed.platform },
      })
    }
    navigate('/?view=create')
  }, [close, navigate])

  const chapterItems = useMemo<PaletteItem[]>(() => {
    if (!open || typeof document === 'undefined') return []
    const nodes = Array.from(document.querySelectorAll<HTMLElement>('.markdown-body [data-note-heading]'))
    return nodes.slice(0, 24).map((el, idx) => {
      const label = (el.dataset.noteLabel || el.textContent || `章节 ${idx + 1}`).trim()
      return {
        id: `chapter:${el.id || idx}`,
        group: 'chapters',
        label,
        subtitle: '跳转到当前笔记章节',
        keywords: `章节 ${label}`,
        icon: <Hash size={13} strokeWidth={1.7} />,
        run: () => {
          close()
          scrollToChapter(el, scrollMotion())
        },
      }
    })
  }, [open, currentTaskId, close])

  const actionItems = useMemo<PaletteItem[]>(() => {
    const isDark = resolvedTheme === 'dark'
    return [
      {
        id: 'action:new-note',
        group: 'actions',
        label: '新建笔记（自动识别剪贴板链接）',
        subtitle: '支持 B 站 / YouTube / X / 小宇宙 / 网页 / 本地文档',
        keywords: 'new create 新建 粘贴 剪贴板 蒸馏',
        icon: <PlusCircle size={14} strokeWidth={1.7} />,
        run: openCreateWithClipboard,
      },
      ...(!isQuickEdition ? [{
        id: 'action:assistant',
        group: 'actions' as const,
        label: '打开知识助手',
        subtitle: '跨笔记检索问答、发现学习视频与整理资料库',
        keywords: 'assistant organizer chat 知识助手 整理 搜索视频',
        icon: <BotMessageSquare size={14} strokeWidth={1.7} />,
        run: () => {
          close()
          navigate('/assistant')
        },
      }] : []),
      {
        id: 'action:review-bank',
        group: 'actions',
        label: '打开复习本（错题与高频避坑）',
        subtitle: '查看今日到期复习或发起专题小测',
        keywords: 'review srs 复习 错题 避坑 自测',
        icon: <BookMarked size={14} strokeWidth={1.7} />,
        run: () => {
          close()
          navigate('/?view=read')
          window.setTimeout(() => window.dispatchEvent(new CustomEvent('bilinote-open-review-bank')), 40)
        },
      },
      {
        id: 'action:toggle-theme',
        group: 'actions',
        label: isDark ? '切换为浅色模式' : '切换为深色模式',
        subtitle: '立即切换外观深浅主题',
        keywords: 'theme dark light 主题 浅色 深色 外观',
        icon: isDark ? <Sun size={14} strokeWidth={1.7} /> : <Moon size={14} strokeWidth={1.7} />,
        run: () => {
          setTheme(isDark ? 'light' : 'dark')
          close()
        },
      },
      {
        id: 'action:storage',
        group: 'actions',
        label: '打开存储与维护（清理缓存 / 整库备份）',
        subtitle: '查看空间占用、导出 .zip 备份或恢复',
        keywords: 'storage backup restore cache 存储 清理 备份 恢复',
        icon: <HardDrive size={14} strokeWidth={1.7} />,
        run: () => {
          close()
          navigate('/settings/storage')
        },
      },
      {
        id: 'action:settings',
        group: 'actions',
        label: '打开设置',
        subtitle: '模型、语言、下载与常规偏好',
        keywords: 'settings config 设置 模型 常规',
        icon: <Settings2 size={14} strokeWidth={1.7} />,
        run: () => {
          close()
          navigate('/settings/general')
        },
      },
    ]
  }, [close, navigate, openCreateWithClipboard, resolvedTheme, setTheme])

  const openPaletteSource = useCallback(async (source: ReturnType<typeof libraryHitToNavigationSource>, itemId: string) => {
    if (openingId) return
    const searchToken = searchGuardRef.current.current()
    const openToken = openGuardRef.current.next()
    setOpeningId(itemId)
    const isStillCurrent = () =>
      openRef.current
      && openGuardRef.current.isLatest(openToken)
      && searchGuardRef.current.isLatest(searchToken)
    try {
      const opened = await openNoteSource(source, isStillCurrent)
      if (opened) {
        close()
        navigate('/?view=read')
      }
    } catch (error) {
      const item = error as { msg?: string; message?: string }
      if (isStillCurrent()) {
        toast.error(item?.msg || item?.message || '来源已删除或不可读取，请重新查找')
      }
    } finally {
      if (openGuardRef.current.isLatest(openToken)) {
        setOpeningId(null)
      }
    }
  }, [close, navigate, openingId])

  const visibleContentHits = selectVisibleSearchHits(scopedHits, searchGuardRef.current.current())
  const { remote: dedupedRemoteHits, supersededLocalIds } = useMemo(
    () => dedupePaletteNoteHits(visibleContentHits),
    [visibleContentHits],
  )

  const noteItems = useMemo<PaletteItem[]>(() => {
    const q = query.trim().toLowerCase()
    const activeNotes = tasks.filter(t => !t.archived_at && !supersededLocalIds.has(t.id))
    const matched = q
      ? activeNotes.filter(t => {
          const title = (noteSearchText(t) || t.id).toLowerCase()
          const platform = (t.audioMeta?.platform || t.formData?.platform || '').toLowerCase()
          return title.includes(q) || platform.includes(q)
        })
      : activeNotes
    return matched.slice(0, q ? 12 : 6).map(t => {
      const itemId = paletteNoteItemId(t.id)
      return {
        id: itemId,
        group: 'notes',
        label: noteTitle(t, t.id),
        subtitle: t.audioMeta?.platform || t.formData?.platform || '笔记',
        icon: openingId === itemId
          ? <Loader2 size={13} className="animate-spin" />
          : <FileText size={13} strokeWidth={1.65} />,
        run: () => openPaletteSource({ source_type: 'note', note_id: t.id, metadata_only: true }, itemId),
      }
    })
  }, [tasks, query, supersededLocalIds, openingId, openPaletteSource])

  const filteredItems = useMemo<PaletteItem[]>(() => {
    const q = query.trim().toLowerCase()
    const matchText = (item: PaletteItem) =>
      !q
      || item.label.toLowerCase().includes(q)
      || (item.subtitle || '').toLowerCase().includes(q)
      || (item.keywords || '').toLowerCase().includes(q)

    const actions = actionItems.filter(matchText)
    const chapters = chapterItems.filter(matchText).slice(0, 8)
    const content: PaletteItem[] = dedupedRemoteHits.map(hit => {
      const itemId = paletteNoteItemId(hit.note_id)
      const metaTags = `${hit.folder_name}${hit.archived ? ' · 已归档' : ''}`
      const excerptText = plainExcerpt(hit.excerpt || hit.text)
      const sectionPrefix = hit.section_title && !excerptText.startsWith(hit.section_title)
        ? `${hit.section_title} · `
        : ''
      const subtitle = hit.match_kind === 'body'
        ? `${sectionPrefix}${hit.archived ? '已归档 · ' : ''}${excerptText}`
        : `${metaTags} · 标题命中`
      return {
        id: itemId,
        group: 'content',
        label: hit.title || hit.note_id,
        subtitle,
        icon: openingId === itemId
          ? <Loader2 size={13} className="animate-spin" />
          : hit.match_kind === 'body'
            ? <Sparkles size={13} strokeWidth={1.65} />
            : <FileText size={13} strokeWidth={1.65} />,
        run: () => openPaletteSource(libraryHitToNavigationSource(hit), itemId),
      }
    })

    return [...(q ? [] : actions), ...chapters, ...content, ...noteItems, ...(q ? actions : [])]
  }, [actionItems, chapterItems, dedupedRemoteHits, noteItems, openingId, openPaletteSource, query])

  const itemIds = useMemo(() => filteredItems.map(item => item.id), [filteredItems])
  const resolvedActiveId = useMemo(
    () => resolveActiveItemId(itemIds, activeId),
    [itemIds, activeId],
  )

  useEffect(() => {
    setActiveId(resolvedActiveId)
  }, [resolvedActiveId])

  useEffect(() => {
    if (!keyboardNavRef.current || !resolvedActiveId) return
    keyboardNavRef.current = false
    itemRefs.current.get(resolvedActiveId)?.scrollIntoView({ block: 'nearest' })
  }, [resolvedActiveId])

  // Restore DOM focus when a Tab-focused local note item moves to the remote content group with the same note:<id>.
  useLayoutEffect(() => {
    if (!open || !focusedItemIdRef.current) return
    const targetId = focusedItemIdRef.current
    const nextBtn = itemRefs.current.get(targetId)
    if (!nextBtn) {
      focusedItemIdRef.current = null
      return
    }
    if (document.activeElement !== nextBtn && document.activeElement !== inputRef.current) {
      nextBtn.focus({ preventScroll: true })
    }
  }, [open, filteredItems])

  if (!open) return null

  const groups: Array<{ group: PaletteItem['group']; items: PaletteItem[] }> = []
  filteredItems.forEach(item => {
    let bucket = groups.find(g => g.group === item.group)
    if (!bucket) {
      bucket = { group: item.group, items: [] }
      groups.push(bucket)
    }
    bucket.items.push(item)
  })
  const activeOptionDomId = resolvedActiveId ? `${listId}-opt-${itemIds.indexOf(resolvedActiveId)}` : undefined

  return (
    <div
      className="cmd-palette-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="全局命令面板"
      onClick={close}
    >
      <div className="cmd-palette-shell" onClick={e => e.stopPropagation()}>
        <div className="cmd-palette-input-row">
          <Search size={16} strokeWidth={1.7} className="shrink-0 text-muted-foreground" />
          <input
            ref={inputRef}
            type="text"
            role="combobox"
            aria-expanded="true"
            aria-controls={listId}
            aria-activedescendant={activeOptionDomId}
            className="cmd-palette-input"
            placeholder="搜索笔记、正文片段、当前章节或输入指令…"
            value={query}
            onFocus={() => { focusedItemIdRef.current = null }}
            onChange={e => handleQueryChange(e.target.value)}
            onKeyDown={event => {
              if (isImeComposing(event)) return
              if (event.key === 'Escape') {
                event.preventDefault()
                close()
              } else if (event.key === 'ArrowDown') {
                event.preventDefault()
                keyboardNavRef.current = true
                setActiveId(prev => stepActiveItemId(itemIds, resolveActiveItemId(itemIds, prev), 1))
              } else if (event.key === 'ArrowUp') {
                event.preventDefault()
                keyboardNavRef.current = true
                setActiveId(prev => stepActiveItemId(itemIds, resolveActiveItemId(itemIds, prev), -1))
              } else if (event.key === 'Enter' && resolvedActiveId && !openingId) {
                const target = filteredItems.find(item => item.id === resolvedActiveId)
                if (target) {
                  event.preventDefault()
                  void target.run()
                }
              }
            }}
          />
          <kbd className="cmd-palette-kbd">Esc</kbd>
        </div>

        <div id={listId} className="cmd-palette-list" role="listbox" aria-label="命令与搜索结果">
          {filteredItems.length === 0 ? (
            <p className="py-10 text-center text-xs text-muted-foreground">没有匹配的笔记或快捷指令</p>
          ) : (
            groups.map(({ group, items }) => (
              <div key={group} className="mb-1.5 last:mb-0">
                <div className="cmd-palette-group-title">{GROUP_TITLES[group]}</div>
                {items.map(item => {
                  const isActive = item.id === resolvedActiveId
                  const domId = `${listId}-opt-${itemIds.indexOf(item.id)}`
                  return (
                    <button
                      key={item.id}
                      id={domId}
                      ref={el => {
                        if (el) {
                          itemRefs.current.set(item.id, el)
                          return () => {
                            if (itemRefs.current.get(item.id) === el) {
                              itemRefs.current.delete(item.id)
                            }
                          }
                        }
                        return undefined
                      }}
                      type="button"
                      role="option"
                      aria-selected={isActive}
                      data-palette-item={item.id}
                      disabled={Boolean(openingId)}
                      className={`cmd-palette-item${isActive ? ' is-active' : ''}`}
                      onMouseEnter={() => setActiveId(item.id)}
                      onFocus={() => { focusedItemIdRef.current = item.id; setActiveId(item.id) }}
                      onBlur={event => {
                        const nextTarget = event.relatedTarget as HTMLElement | null
                        if (nextTarget && nextTarget !== document.body && !nextTarget.hasAttribute('data-palette-item')) {
                          focusedItemIdRef.current = null
                        }
                      }}
                      onClick={() => void item.run()}
                    >
                      <span className="cmd-palette-item-main">
                        <span className="cmd-palette-item-icon">{item.icon}</span>
                        <span className="cmd-palette-item-text">
                          <span className="cmd-palette-item-label">{item.label}</span>
                          {item.subtitle && <span className="cmd-palette-item-sub">{item.subtitle}</span>}
                        </span>
                      </span>
                    </button>
                  )
                })}
              </div>
            ))
          )}
        </div>

        <div className="cmd-palette-footer">
          <span>↑↓ 移动 · Enter 执行 · Esc 关闭</span>
          <span>Ctrl+K / Cmd+K</span>
        </div>
      </div>
    </div>
  )
}
