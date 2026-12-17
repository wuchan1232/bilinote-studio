import { DEFAULT_STUDIO_BASE } from './lib/extractors.js'

const el = id => document.getElementById(id)

let selection = null
let pairedState = false
let connMode = 'manual'
let editingPair = false

function showNotice(text, tone = 'info') {
  const box = el('notice')
  if (!text) {
    box.hidden = true
    box.textContent = ''
    delete box.dataset.tone
    return
  }
  box.textContent = text
  box.dataset.tone = tone
  box.hidden = false
}

function setConn(state, text) {
  el('conn-badge').dataset.state = state
  el('conn-text').textContent = text
}

function updateBaseSummary(base) {
  const clean = (base || DEFAULT_STUDIO_BASE).replace(/^http:\/\//, '')
  el('base-summary').textContent = `本机接口：${clean}`
}

function syncView() {
  const showPair = !pairedState || editingPair
  el('pair-view').hidden = !showPair
  el('video-view').hidden = showPair
  el('toggle-pair').hidden = !pairedState
  el('toggle-pair').textContent = editingPair ? '返回' : (connMode === 'native' ? '连接' : '配对')
  el('pair-footer').hidden = !pairedState
  el('clear').hidden = connMode === 'native'
  el('clear').textContent = '断开手动配对'
  const tip = el('native-mode-tip')
  if (connMode === 'native') {
    tip.textContent = '当前已通过 Windows 系统通道自动免配直连；仅需连接自定义端口时才使用下方手动配对。'
    tip.hidden = false
  } else if (!pairedState) {
    tip.textContent = '安装最新版桌面端或在「设置 → 连接与集成」启用免配直连即可自动连接；也可按下方手动配对。'
    tip.hidden = false
  } else {
    tip.hidden = true
  }
}

async function call(op, fields = {}) {
  const result = await chrome.runtime.sendMessage({ ...fields, op })
  if (!result?.ok) {
    const err = new Error(result?.error || '操作失败，请重试')
    err.code = result?.code || 'UNKNOWN'
    throw err
  }
  return result.data
}

function setBusy(value, submitLabel) {
  for (const node of document.querySelectorAll('#pair input, #pair button, #clear, #retry-conn')) {
    node.disabled = value
  }
  if (submitLabel) el('save-pair').textContent = submitLabel
  if (value) el('submit').disabled = true
}

function showVideoPane(mode) {
  el('video-ready').hidden = mode !== 'ready'
  el('video-empty').hidden = mode !== 'empty'
  el('video-offline').hidden = mode !== 'offline'
}

function applyCachedHeader(cached) {
  if (!cached?.paired) return
  connMode = cached.mode || 'manual'
  pairedState = true
  const currentBase = cached.base || DEFAULT_STUDIO_BASE
  el('base').value = currentBase
  updateBaseSummary(currentBase)
  syncView()
  setConn('ok', connMode === 'native' ? '已直连' : '已连接')
  const modelText = cached.modelLabel ? `模型：${cached.modelLabel}` : '未设置默认模型'
  const jobsText = cached.count > 0 ? `${cached.count} 个任务进行中` : '队列空闲'
  el('model-info').textContent = modelText
  el('jobs-info').textContent = jobsText
  el('empty-model-info').textContent = modelText
  el('empty-jobs-info').textContent = jobsText
}

async function refresh(keepNotice = false, forceRefresh = false) {
  selection = null
  el('submit').disabled = true
  if (!keepNotice) showNotice('')

  let hadCache = false
  if (!forceRefresh && chrome.storage?.session) {
    try {
      const cached = (await chrome.storage.session.get('uiCache')).uiCache
      if (cached?.paired) {
        hadCache = true
        applyCachedHeader(cached)
      }
    } catch { /* ignore session cache read failure */ }
  }
  if (!hadCache) {
    setConn('idle', '检测中')
  }

  let snap
  try {
    snap = await call('snapshot', { forceRefresh })
  } catch (err) {
    setConn('err', '未连通')
    el('offline-desc').textContent = err.message || '请确认 BiliNote Studio 桌面端已启动'
    pairedState = true
    syncView()
    showVideoPane('offline')
    return
  }

  connMode = snap.mode || 'manual'
  pairedState = !!snap.paired
  const currentBase = snap.base || DEFAULT_STUDIO_BASE
  el('base').value = currentBase
  updateBaseSummary(currentBase)
  if (!pairedState) editingPair = false
  syncView()

  if (!pairedState) {
    setConn('idle', '未配对')
    return
  }

  if (snap.offline) {
    setConn('err', snap.errorCode === 'DISABLED' ? '未开启' : '未连通')
    el('offline-desc').textContent = snap.errorMessage || '请确认 BiliNote Studio 桌面端已启动'
    showVideoPane('offline')
    return
  }

  const status = snap.status
  setConn('ok', connMode === 'native' ? '已直连' : '已连接')
  const modelText = status.modelLabel ? `模型：${status.modelLabel}` : '未设置默认模型'
  const jobsText = status.count > 0 ? `${status.count} 个任务进行中` : '队列空闲'

  const page = snap.page
  if (!page) {
    el('empty-model-info').textContent = modelText
    el('empty-jobs-info').textContent = jobsText
    showVideoPane('empty')
    return
  }

  showVideoPane('ready')
  el('platform-tag').textContent = page.platform === 'bilibili' ? 'Bilibili' : 'YouTube'
  el('platform-tag').dataset.tone = 'accent'
  el('title').textContent = page.title
  if (page.collection) {
    el('parts-tag').textContent = page.part ? `第 ${page.part} P · 仅提交当前项` : '合集 · 仅提交当前项'
    el('parts-tag').hidden = false
  } else {
    el('parts-tag').hidden = true
  }

  el('sub').disabled = !page.subtitle
  el('sub').checked = false
  el('sub-row').dataset.disabled = String(!page.subtitle)
  el('caption').textContent = page.subtitle ? '附带页面已预取字幕' : '未检测到原生字幕（由桌面端常规转写）'
  el('model-info').textContent = modelText
  el('jobs-info').textContent = jobsText

  if (snap.lookupError || typeof snap.found !== 'boolean') {
    el('lookup-tag').textContent = '查重失败'
    delete el('lookup-tag').dataset.tone
    showNotice(snap.lookupError || '查询收录状态失败', 'warn')
    return
  }

  const found = snap.found
  el('lookup-tag').textContent = found ? '已收录' : '未收录'
  el('lookup-tag').dataset.tone = found ? 'ok' : ''

  if (!status.model) {
    showNotice('请先在桌面端「设置 → 模型与 API」配置默认笔记生成模型', 'warn')
    el('submit').textContent = '未配置默认模型'
    el('submit').disabled = true
    return
  }

  selection = {
    tabId: page.tabId,
    url: page.url,
    revision: status.revision,
    model: status.model,
    provider: status.provider,
  }
  el('submit').textContent = found ? '另建一份笔记' : '加入蒸馏队列'
  el('submit').disabled = false
}

el('ext').textContent = chrome.runtime.id

el('copy').onclick = async () => {
  try {
    await navigator.clipboard.writeText(chrome.runtime.id)
    el('copy').textContent = '已复制'
    showNotice('已复制扩展 ID，请粘贴到桌面端的「扩展 ID 白名单」并保存', 'ok')
    setTimeout(() => { el('copy').textContent = '复制' }, 1800)
  } catch {
    showNotice('复制失败，请手动选中扩展 ID 复制', 'err')
  }
}

el('toggle-base').onclick = () => {
  const editor = el('base-editor')
  editor.hidden = !editor.hidden
  el('toggle-base').textContent = editor.hidden ? '修改端口' : '收起'
  if (!editor.hidden) el('base').focus()
}

el('base').addEventListener('input', () => {
  updateBaseSummary(el('base').value.trim())
})

for (const btn of document.querySelectorAll('.preset-btn')) {
  btn.addEventListener('click', () => {
    const nextBase = btn.dataset.base || DEFAULT_STUDIO_BASE
    el('base').value = nextBase
    updateBaseSummary(nextBase)
  })
}

el('token').addEventListener('input', () => {
  const raw = el('token').value.trim()
  if (raw.includes('|')) {
    const [maybeBase] = raw.split('|')
    if (/^http:\/\/127\.0\.0\.1:[1-9]\d{0,4}\/?$/.test(maybeBase.trim())) {
      el('base').value = maybeBase.trim()
      updateBaseSummary(maybeBase.trim())
    }
  }
})

el('toggle-pair').onclick = () => {
  editingPair = !editingPair
  showNotice('')
  syncView()
}

el('back-main').onclick = () => {
  editingPair = false
  showNotice('')
  syncView()
}

el('open-pair-from-offline').onclick = () => {
  editingPair = true
  showNotice('')
  syncView()
}

el('retry-conn').onclick = () => {
  void refresh(false, true)
}

el('pair').onsubmit = async event => {
  event.preventDefault()
  setBusy(true, '正在验证连接…')
  showNotice('')
  try {
    const saved = await call('save', {
      base: el('base').value.trim() || DEFAULT_STUDIO_BASE,
      token: el('token').value.trim(),
    })
    el('token').value = ''
    el('base').value = saved.base || DEFAULT_STUDIO_BASE
    updateBaseSummary(el('base').value)
    editingPair = false
    showNotice('配对成功，已连接到本机 BiliNote Studio', 'ok')
    await refresh(true)
  } catch (err) {
    setConn('err', '配对失败')
    showNotice(err.message || '配对失败，请检查桌面端状态与令牌', 'err')
  } finally {
    setBusy(false, '验证并连接')
  }
}

el('clear').onclick = async () => {
  setBusy(true)
  try {
    await call('clear')
    el('token').value = ''
    editingPair = false
    showNotice('已断开本机配对', 'info')
    await refresh(true)
  } catch (err) {
    showNotice(err.message || '断开配对失败', 'err')
  } finally {
    setBusy(false, '验证并连接')
  }
}

el('submit').onclick = async () => {
  if (!selection) return
  el('submit').disabled = true
  const prevLabel = el('submit').textContent
  el('submit').textContent = '提交中…'
  showNotice('')
  try {
    await call('submit', { ...selection, subtitle: el('sub').checked })
    showNotice('已加入本机蒸馏队列，可在桌面端查看进度', 'ok')
    el('submit').textContent = '已加入队列'
    selection = null
    setTimeout(() => { void refresh(true) }, 600)
  } catch (err) {
    showNotice(err.message || '未确认提交结果，请先查看桌面端队列避免重复提交', 'err')
    el('submit').textContent = prevLabel
    el('submit').disabled = false
  }
}

await refresh()
