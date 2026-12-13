import {terminalState,studio,studioBase,detectPageInfo,buildPrefetchedTranscript} from './lib/extractors.js'

const local = chrome.storage.local
const ready = local.setAccessLevel({accessLevel:'TRUSTED_CONTEXTS'})
const alarm = 'studio-jobs'
async function config() {
  await ready
  return (await local.get('config')).config
}
async function schedule() {
  if (await config() && !await chrome.alarms.get(alarm)) {
    await chrome.alarms.create(alarm,{periodInMinutes:1})
  }
}
async function current() {
  const [tab] = await chrome.tabs.query({active:true,lastFocusedWindow:true})
  const page = detectPageInfo(tab?.url)
  if (!page || tab.pendingUrl) throw Error()
  return {tab,page}
}
async function inspect() {
  const {tab,page} = await current()
  let snapshot
  try {
    const [frame] = await chrome.scripting.executeScript({target:{tabId:tab.id},files:['content.js']})
    snapshot = frame.result
  } catch { /* activeTab permission may be unavailable; URL-only fallback */ }
  if (snapshot && detectPageInfo(snapshot.href)?.url !== page.url) throw Error()
  return {...page,tabId:tab.id,title:snapshot?.title || tab.title || page.id,
    collection:page.collection || snapshot?.collection,
    prefetched_transcript:buildPrefetchedTranscript(snapshot?.rows,snapshot?.language)}
}
function modelOf(status) {
  if (!status.paired || !Array.isArray(status.models)) throw Error()
  return status.models.find(m => m.provider_id === status.default_provider_id &&
    m.model_name === status.default_model_name && m.provider_id && m.model_name)
}
async function dispatch(msg) {
  const cfg = await config()
  if (msg.op === 'init') return {base:cfg?.base || '',paired:!!cfg}
  if (msg.op === 'clear') {
    await local.remove('config')
    await chrome.alarms.clear(alarm)
    await chrome.action.setBadgeText({text:''})
    return {}
  }
  if (msg.op === 'save') {
    const next = {base:msg.base,token:msg.token,revision:crypto.randomUUID(),tracked:[]}
    studioBase(next.base)
    if (!(await studio(next,'status')).paired) throw Error()
    await local.set({config:next})
    await schedule()
    return {}
  }
  if (msg.op === 'page') {
    const page = await inspect()
    const {prefetched_transcript,...summary} = page
    return {...summary,subtitle:!!prefetched_transcript}
  }
  if (!cfg) throw Error()
  if (msg.op === 'status') {
    const status = await studio(cfg,'status')
    const model = modelOf(status)
    return {count:status.active_jobs_count,model:model?.model_name,provider:model?.provider_id,revision:cfg.revision}
  }
  if (msg.op === 'lookup') {
    const {page,tab} = await current()
    if (msg.url !== page.url || msg.tabId !== tab.id) throw Error()
    const {found} = await studio(cfg,'lookup',page.url)
    if (typeof found !== 'boolean') throw Error()
    return {found}
  }
  if (msg.op !== 'submit' || msg.revision !== cfg.revision) throw Error()
  const model = modelOf(await studio(cfg,'status'))
  if (!model || model.model_name !== msg.model || model.provider_id !== msg.provider) throw Error()
  const page = await inspect()
  if (page.url !== msg.url || page.tabId !== msg.tabId) throw Error()
  const result = await studio(cfg,'submit',{video_url:page.url,platform:page.platform,quality:'medium',
    provider_id:model.provider_id,model_name:model.model_name,request_id:crypto.randomUUID(),
    prefetched_transcript:msg.subtitle ? page.prefetched_transcript : null})
  if (!result.task_id) throw Error()
  cfg.tracked = [...new Set([...cfg.tracked,result.task_id])].slice(-100)
  await local.set({config:cfg})
  return {submitted:true}
}

async function poll() {
  const cfg = await config()
  if (!cfg) return
  const status = await studio(cfg,'status')
  const count = status.active_jobs_count
  if (!Number.isInteger(count) || count < 0) throw Error()
  await chrome.action.setBadgeText({text:count ? String(count) : ''})
  const data = await studio(cfg,'jobs')
  for (const id of [...cfg.tracked]) {
    const state = terminalState(data,id)
    if (!state) continue
    await chrome.notifications.create('studio-'+id,{type:'basic',title:'BiliNote Studio',
      iconUrl:'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAIAAAAlC+aJAAAAv0lEQVR4nO2YwQ3CQAwECUoNUAylhPJSChRDF/z4+/B5ZN3MO9F6dPJlle12vC6dudID/IsCNArQKECjAI0CNArQtBfYoy98zseMOX7cn+/Q87ETmD39QERAoGD6gaD2O7CSQHS9hgkFxU6gwCEasflXAkYBGgVo2gvYRrOxjXZjJQHb6JQI2yiNAjQK0LQXqG6j6V+S6jaa3giBNprr0H4HVhLI2r/cPa5uo+m3kG2URgEaBWgUoFGARgEaBWi+WogyV/2GlAoAAAAASUVORK5CYII=',
      message:state === 'failure' ? '笔记生成失败或已取消。' : '笔记已生成。'})
    cfg.tracked = cfg.tracked.filter(task => task !== id)
    await local.set({config:cfg})
  }
}

// Serialize pairing changes, tracked job updates and alarms.
let tail = Promise.resolve()
function run(fn) {
  const next = tail.then(fn)
  tail = next.catch(() => {})
  return next
}
chrome.runtime.onMessage.addListener((msg,sender,reply) => {
  if (sender.id !== chrome.runtime.id || sender.url !== chrome.runtime.getURL('popup.html')) return false
  run(() => dispatch(msg)).then(data => reply({ok:true,data}),() => reply({ok:false}))
  return true
})
chrome.alarms.onAlarm.addListener(a => {
  if (a.name === alarm) run(async () => {
    try { await poll() } catch { await chrome.action.setBadgeText({text:'!'}) }
  })
})
chrome.runtime.onStartup.addListener(() => run(schedule))
chrome.runtime.onInstalled.addListener(() => run(schedule))
