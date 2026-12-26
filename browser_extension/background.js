import {
  DEFAULT_STUDIO_BASE,
  StudioError,
  buildPrefetchedTranscript,
  detectPageInfo,
  parsePairingInput,
  studio,
  terminalState,
} from './lib/extractors.js'

const local = chrome.storage.local
const session = chrome.storage?.session || null
const ready = Promise.all([
  local.setAccessLevel({accessLevel:'TRUSTED_CONTEXTS'}),
  session?.setAccessLevel?.({accessLevel:'TRUSTED_CONTEXTS'}).catch(() => {}),
])
const alarm = 'studio-jobs'
const NATIVE_HOST = 'com.bilinote.studio'
const NATIVE_REVISION = 'native'
const NATIVE_RETRY_MS = 5 * 60_000
const NATIVE_RETRY_MAX_MS = 60 * 60_000

let memNativeSession = null
let nativeBootstrapUnsupported = false
let memNativeRetry = null

async function config() {
  await ready
  return (await local.get('config')).config
}
async function getNativeSession() {
  await ready
  if (session) {
    const stored = (await session.get('nativeSession')).nativeSession
    if (stored?.base && stored?.token) {
      memNativeSession = stored
      return stored
    }
  }
  return memNativeSession
}
async function setNativeSession(next) {
  await ready
  memNativeSession = next
  if (session) await session.set({nativeSession:next})
}
async function clearNativeSession() {
  await ready
  memNativeSession = null
  if (session) await session.remove('nativeSession')
}
async function setUiCache(cache) {
  await ready
  if (session) await session.set({uiCache:cache})
}
async function clearUiCache() {
  await ready
  if (session) await session.remove('uiCache')
}
async function nativeTracked() {
  await ready
  const rows = (await local.get('nativeTracked')).nativeTracked
  return Array.isArray(rows) ? rows : []
}
async function saveNativeTracked(rows) {
  await ready
  await local.set({nativeTracked:rows.slice(-100)})
}
// Kept in session storage because the service worker is unloaded between alarms.
async function getNativeRetry() {
  await ready
  return (session ? (await session.get('nativeRetry')).nativeRetry : memNativeRetry) || {failures:0, at:0}
}
async function setNativeRetry(next) {
  await ready
  memNativeRetry = next
  if (!session) return
  if (next) await session.set({nativeRetry:next})
  else await session.remove('nativeRetry')
}
async function callNative(payload) {
  if (!chrome.runtime?.sendNativeMessage) {
    throw new StudioError('NATIVE_UNAVAILABLE', '当前浏览器不支持原生直连通道')
  }
  let res
  try {
    res = await chrome.runtime.sendNativeMessage(NATIVE_HOST, payload)
  } catch (err) {
    const msg = String(err?.message || '')
    if (/not found|forbidden|exited|host/i.test(msg)) {
      throw new StudioError('NATIVE_UNAVAILABLE', '尚未注册本机免配直连通道')
    }
    throw new StudioError('NATIVE_UNAVAILABLE', '无法连接本机原生直连通道')
  }
  if (!res || typeof res !== 'object') {
    throw new StudioError('NATIVE_UNAVAILABLE', '本机原生直连通道未响应')
  }
  if (!res.ok) {
    throw new StudioError(res.code || 'NATIVE_ERROR', res.error || '本机直连请求失败')
  }
  return res
}
async function bootstrapNative() {
  try {
    const res = await callNative({op:'bootstrap'})
    const base = res.data?.base || DEFAULT_STUDIO_BASE
    const token = res.data?.token || ''
    if (!token) {
      throw new StudioError('DISABLED', '桌面端尚未开启浏览器扩展接入，请在「设置 → 连接与集成」开启')
    }
    const next = {base, token, revision:NATIVE_REVISION}
    await setNativeSession(next)
    return next
  } catch (err) {
    if (err instanceof StudioError && (
      err.code === 'DISABLED' ||
      err.code === 'OFFLINE' ||
      err.code === 'UNAUTHORIZED' ||
      err.code === 'NATIVE_UNAVAILABLE'
    )) {
      await clearNativeSession()
      await clearUiCache()
    }
    throw err
  }
}
async function callNativeFallback(kind, arg) {
  if (kind === 'lookup') return callNative({op:'lookup', url:arg})
  if (kind === 'submit') return callNative({op:'submit', payload:arg})
  return callNative({op:kind})
}
async function nativeApi(kind, arg, forceRefresh = false) {
  if (nativeBootstrapUnsupported && !forceRefresh) {
    const res = await callNativeFallback(kind, arg)
    return {data:res.data, base:res.base || DEFAULT_STUDIO_BASE}
  }
  let sess = forceRefresh ? null : await getNativeSession()
  let bootstrappedNow = false
  if (!sess) {
    try {
      sess = await bootstrapNative()
      nativeBootstrapUnsupported = false
      bootstrappedNow = true
    } catch (err) {
      if (err instanceof StudioError && err.code === 'BAD_OP') {
        nativeBootstrapUnsupported = true
        const res = await callNativeFallback(kind, arg)
        return {data:res.data, base:res.base || DEFAULT_STUDIO_BASE}
      }
      throw err
    }
  }
  try {
    return {data:await studio(sess, kind, arg), base:sess.base}
  } catch (err) {
    const isAuthOrNet = err instanceof StudioError && (err.code === 'UNAUTHORIZED' || err.code === 'NETWORK')
    if (!isAuthOrNet) throw err

    if (!bootstrappedNow) {
      await clearNativeSession()
      const fresh = await bootstrapNative()
      try {
        return {data:await studio(fresh, kind, arg), base:fresh.base}
      } catch (retryErr) {
        if (retryErr instanceof StudioError && retryErr.code === 'NETWORK') {
          const res = await callNativeFallback(kind, arg)
          return {data:res.data, base:res.base || fresh.base}
        }
        throw retryErr
      }
    }
    if (err.code === 'NETWORK') {
      const res = await callNativeFallback(kind, arg)
      return {data:res.data, base:res.base || sess.base}
    }
    throw err
  }
}
// Each native call starts the backend exe, so the alarm must not repeat it every minute while
// the app is closed. The last session is kept: a plain request notices the app coming back.
async function nativeApiFromAlarm(kind, hasTracked) {
  const sess = await getNativeSession()
  if (sess) {
    try {
      const data = await studio(sess, kind)
      const retry = await getNativeRetry()
      if (retry.failures > 0 || retry.at > 0) await setNativeRetry(null)
      return {data, base:sess.base}
    } catch (err) {
      if (!(err instanceof StudioError) || (err.code !== 'UNAUTHORIZED' && err.code !== 'NETWORK')) throw err
    }
  }
  const retry = await getNativeRetry()
  if (Date.now() < retry.at) return null
  try {
    const res = await nativeApi(kind, null, !!sess)
    await setNativeRetry(null)
    return res
  } catch (err) {
    const failures = retry.failures + 1
    const delay = hasTracked ? NATIVE_RETRY_MS : Math.min(NATIVE_RETRY_MS * 2 ** (failures - 1), NATIVE_RETRY_MAX_MS)
    await setNativeRetry({failures, at:Date.now() + delay})
    if (sess && err instanceof StudioError && err.code === 'OFFLINE') await setNativeSession(sess)
    throw err
  }
}
async function schedule(nativePaired = false) {
  const hasManual = !!(await config())
  let hasNative = false
  if (!hasManual) {
    const enabled = (await local.get('nativeEnabled')).nativeEnabled === true
    hasNative = enabled || nativePaired || !!(await getNativeSession())
    if (hasNative && !enabled) await local.set({nativeEnabled:true})
  }
  if ((hasManual || hasNative) && !await chrome.alarms.get(alarm)) {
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
function summarizeStatus(status, mode, revision) {
  const model = modelOf(status)
  return {
    mode,
    count:status.active_jobs_count,
    model:model?.model_name || '',
    modelLabel:model?.display_name || model?.model_name || '',
    provider:model?.provider_id || '',
    revision,
  }
}
async function dispatch(msg) {
  const cfg = await config()
  if (msg.op === 'snapshot') {
    const pagePromise = inspect().catch(() => null)
    const useNative = !cfg
    let statusRaw
    let base = cfg?.base || DEFAULT_STUDIO_BASE
    try {
      if (useNative) {
        const res = await nativeApi('status', null, !!msg.forceRefresh)
        statusRaw = res.data
        base = res.base
      } else {
        statusRaw = await studio(cfg, 'status')
      }
    } catch (err) {
      if (useNative && err instanceof StudioError && err.code === 'NATIVE_UNAVAILABLE') {
        await clearUiCache()
        return {paired:false, mode:'manual', base:DEFAULT_STUDIO_BASE, nativeAvailable:false}
      }
      const sess = useNative ? await getNativeSession() : null
      return {
        paired:true,
        mode:useNative ? 'native' : 'manual',
        base:sess?.base || base,
        offline:true,
        errorCode:err instanceof StudioError ? err.code : 'OFFLINE',
        errorMessage:err instanceof StudioError ? err.message : '请确认 BiliNote Studio 桌面端已启动',
      }
    }

    const mode = useNative ? 'native' : 'manual'
    const revision = useNative ? NATIVE_REVISION : cfg.revision
    const status = summarizeStatus(statusRaw, mode, revision)
    await chrome.action.setBadgeText({text:status.count ? String(status.count) : ''})
    if (useNative) await setNativeRetry(null)
    await schedule(useNative)
    await setUiCache({paired:true, mode, base, ...status, updatedAt:Date.now()})

    const page = await pagePromise
    if (!page) {
      return {paired:true, mode, base, offline:false, status, page:null, found:null}
    }

    const {prefetched_transcript, ...pageSummary} = page
    const summary = {...pageSummary, subtitle:!!prefetched_transcript}
    let found = null
    let lookupError = ''
    try {
      const lookupRes = useNative
        ? (await nativeApi('lookup', page.url)).data
        : await studio(cfg, 'lookup', page.url)
      if (typeof lookupRes?.found !== 'boolean') {
        throw new StudioError('BAD_RESPONSE', '收录状态返回异常')
      }
      found = lookupRes.found
    } catch (err) {
      lookupError = err instanceof StudioError ? err.message : '查询收录状态失败'
    }
    return {paired:true, mode, base, offline:false, status, page:summary, found, lookupError}
  }
  if (msg.op === 'init') {
    if (cfg) return {mode:'manual', base:cfg.base || DEFAULT_STUDIO_BASE, paired:true, nativeAvailable:false}
    try {
      const sess = (await getNativeSession()) || (await bootstrapNative())
      await schedule()
      return {mode:'native', base:sess.base, paired:true, nativeAvailable:true, nativeEnabled:true}
    } catch (err) {
      if (err instanceof StudioError && (
        err.code === 'DISABLED' ||
        err.code === 'OFFLINE' ||
        err.code === 'UNAUTHORIZED'
      )) {
        return {mode:'native', base:DEFAULT_STUDIO_BASE, paired:true, nativeAvailable:true, nativeEnabled:err.code !== 'DISABLED'}
      }
      return {mode:'manual', base:DEFAULT_STUDIO_BASE, paired:false, nativeAvailable:false}
    }
  }
  if (msg.op === 'clear') {
    await local.remove('config')
    await local.remove('nativeEnabled')
    await clearNativeSession()
    await clearUiCache()
    await chrome.alarms.clear(alarm)
    await chrome.action.setBadgeText({text:''})
    return {}
  }
  if (msg.op === 'save') {
    const parsed = parsePairingInput(msg.token, msg.base)
    const next = {base:parsed.base,token:parsed.token,revision:crypto.randomUUID(),tracked:[]}
    const statusRaw = await studio(next,'status')
    if (!statusRaw.paired) throw new StudioError('UNAUTHORIZED', '桌面端未确认配对状态，请重试')
    await local.set({config:next})
    await local.remove('nativeEnabled')
    await clearNativeSession()
    const status = summarizeStatus(statusRaw, 'manual', next.revision)
    await setUiCache({paired:true, mode:'manual', base:next.base, ...status, updatedAt:Date.now()})
    await chrome.action.setBadgeText({text:status.count ? String(status.count) : ''})
    await schedule()
    return {base:next.base}
  }
  if (msg.op === 'page') {
    const page = await inspect()
    const {prefetched_transcript,...summary} = page
    return {...summary,subtitle:!!prefetched_transcript}
  }

  const useNative = !cfg
  if (msg.op === 'status') {
    const statusRaw = useNative ? (await nativeApi('status')).data : await studio(cfg,'status')
    return summarizeStatus(statusRaw, useNative ? 'native' : 'manual', useNative ? NATIVE_REVISION : cfg.revision)
  }
  if (msg.op === 'lookup') {
    const {page,tab} = await current()
    if (msg.url !== page.url || msg.tabId !== tab.id) throw new StudioError('TAB_CHANGED', '当前标签页已切换，请重新打开弹窗')
    const {found} = useNative
      ? (await nativeApi('lookup', page.url)).data
      : await studio(cfg,'lookup',page.url)
    if (typeof found !== 'boolean') throw new StudioError('BAD_RESPONSE', '收录状态返回异常')
    return {found}
  }
  const expectedRevision = useNative ? NATIVE_REVISION : cfg.revision
  if (msg.op !== 'submit' || msg.revision !== expectedRevision) {
    throw new StudioError('STALE', '连接状态已变化，请重新打开弹窗')
  }
  const latestStatus = useNative ? (await nativeApi('status')).data : await studio(cfg,'status')
  const model = modelOf(latestStatus)
  if (!model || model.model_name !== msg.model || model.provider_id !== msg.provider) {
    throw new StudioError('MODEL_CHANGED', '桌面端默认模型已变更，请重新打开弹窗')
  }
  const page = await inspect()
  if (page.url !== msg.url || page.tabId !== msg.tabId) {
    throw new StudioError('TAB_CHANGED', '当前标签页已切换，未提交任务')
  }
  const submitPayload = {
    task_id:crypto.randomUUID(),
    video_url:page.url,
    platform:page.platform,
    quality:'medium',
    provider_id:model.provider_id,
    model_name:model.model_name,
    request_id:crypto.randomUUID(),
    prefetched_transcript:msg.subtitle ? page.prefetched_transcript : null,
  }
  const result = useNative
    ? (await nativeApi('submit', submitPayload)).data
    : await studio(cfg,'submit',submitPayload)
  if (!result.task_id) throw new StudioError('BAD_RESPONSE', '提交成功但未返回任务编号')
  if (useNative) {
    const tracked = await nativeTracked()
    await saveNativeTracked([...new Set([...tracked, result.task_id])])
  } else {
    cfg.tracked = [...new Set([...cfg.tracked,result.task_id])].slice(-100)
    await local.set({config:cfg})
  }
  return {submitted:true}
}

async function poll() {
  const cfg = await config()
  const useNative = !cfg
  const tracked = useNative ? await nativeTracked() : [...cfg.tracked]
  const hasTracked = tracked.length > 0
  let status
  try {
    if (useNative) {
      const res = await nativeApiFromAlarm('status', hasTracked)
      if (!res) return
      status = res.data
    } else {
      status = await studio(cfg,'status')
    }
  } catch (err) {
    if (useNative && err instanceof StudioError && (
      err.code === 'NATIVE_UNAVAILABLE' ||
      err.code === 'DISABLED' ||
      err.code === 'OFFLINE'
    )) {
      await chrome.action.setBadgeText({text:''})
      return
    }
    throw err
  }
  const count = status.active_jobs_count
  if (!Number.isInteger(count) || count < 0) throw Error()
  await chrome.action.setBadgeText({text:count ? String(count) : ''})
  if (!hasTracked) return
  const jobs = useNative ? await nativeApiFromAlarm('jobs', hasTracked) : {data:await studio(cfg,'jobs')}
  if (!jobs) return
  const data = jobs.data
  let changed = false
  const remaining = [...tracked]
  for (const id of tracked) {
    const state = terminalState(data,id)
    if (!state) continue
    await chrome.notifications.create('studio-'+id,{type:'basic',title:'BiliNote Studio',
      iconUrl:'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAIAAAAlC+aJAAAAv0lEQVR4nO2YwQ3CQAwECUoNUAylhPJSChRDF/z4+/B5ZN3MO9F6dPJlle12vC6dudID/IsCNArQKECjAI0CNArQtBfYoy98zseMOX7cn+/Q87ETmD39QERAoGD6gaD2O7CSQHS9hgkFxU6gwCEasflXAkYBGgVo2gvYRrOxjXZjJQHb6JQI2yiNAjQK0LQXqG6j6V+S6jaa3giBNprr0H4HVhLI2r/cPa5uo+m3kG2URgEaBWgUoFGARgEaBWi+WogyV/2GlAoAAAAASUVORK5CYII=',
      message:state === 'failure' ? '笔记生成失败或已取消。' : '笔记已生成。'})
    const idx = remaining.indexOf(id)
    if (idx >= 0) remaining.splice(idx, 1)
    changed = true
  }
  if (changed) {
    if (useNative) {
      await saveNativeTracked(remaining)
    } else {
      cfg.tracked = remaining
      await local.set({config:cfg})
    }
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
  run(() => dispatch(msg)).then(
    data => reply({ok:true,data}),
    err => reply({
      ok:false,
      code:err instanceof StudioError ? err.code : 'UNKNOWN',
      error:err instanceof StudioError ? err.message : '操作未完成，请重试',
    })
  )
  return true
})
chrome.alarms.onAlarm.addListener(a => {
  if (a.name === alarm) run(async () => {
    try { await poll() } catch { await chrome.action.setBadgeText({text:'!'}) }
  })
})
chrome.runtime.onStartup.addListener(() => run(schedule))
chrome.runtime.onInstalled.addListener(() => run(schedule))
