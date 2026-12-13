const el = id => document.getElementById(id)
const notice = text => { el('notice').textContent = text }
let selection
async function call(op, fields={}) {
  const result = await chrome.runtime.sendMessage({...fields,op})
  if (!result?.ok) throw Error()
  return result.data
}
async function refresh() {
  selection = null
  el('submit').disabled = true
  const cfg = await call('init')
  el('base').value = cfg.base
  el('settings').open = !cfg.paired
  const page = await call('page').catch(() => null)
  el('title').textContent = page?.title || '请打开 B 站或 YouTube 视频页'
  el('parts').textContent = page?.collection ? (page.part ? '第 '+page.part+' P · ' : '')+'合集仅提交当前视频' : ''
  el('sub').disabled = !page?.subtitle
  el('sub').checked = false
  el('caption').textContent = page?.subtitle ? '已预取字幕，提交时使用' : '未预取字幕，交由 Studio 处理'
  el('jobs').textContent = cfg.paired ? '连接中…' : '未配对'
  el('lookup').textContent = ''
  if (!cfg.paired) return
  const status = await call('status')
  el('jobs').textContent = '活跃任务 '+status.count
  if (!page) return
  const {found} = await call('lookup',{url:page.url,tabId:page.tabId})
  el('lookup').textContent = found ? '已收录' : '尚未收录'
  if (!status.model) return notice('请先在 Studio 设置可用的默认模型。')
  selection = {tabId:page.tabId,url:page.url,revision:status.revision,model:status.model,provider:status.provider}
  el('submit').textContent = (found ? '另建笔记' : '加入队列')+' · '+status.model
  el('submit').disabled = false
}
function busy(value) {
  for (const input of document.querySelectorAll('form input, form button, #clear')) input.disabled = value
  if (value) el('submit').disabled = true
}
async function configure(action) {
  busy(true)
  notice('')
  try {
    if (action) await action()
    await refresh()
  } catch {
    notice('请检查本机地址、令牌、扩展 ID 及 Studio 状态，再重新打开。')
  } finally {
    el('token').value = ''
    busy(false)
  }
}
el('ext').textContent = chrome.runtime.id
el('copy').onclick = async () => {
  try { await navigator.clipboard.writeText(chrome.runtime.id); notice('已复制扩展 ID。') }
  catch { notice('请手动复制扩展 ID。') }
}
el('pair').onsubmit = async event => {
  event.preventDefault()
  await configure(() => call('save',{base:el('base').value.trim(),token:el('token').value.trim()}))
}
el('clear').onclick = async () => configure(() => call('clear'))
el('submit').onclick = async () => {
  if (!selection) return
  busy(true)
  notice('提交中…')
  try {
    await call('submit',{...selection,subtitle:el('sub').checked})
    notice('已加入队列。')
  } catch { notice('未确认提交结果。请先检查 Studio 队列，避免重复提交。') }
  finally { selection = null; busy(false) }
}
await configure()
