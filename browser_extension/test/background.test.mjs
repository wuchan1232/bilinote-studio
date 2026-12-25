import test from 'node:test'
import assert from 'node:assert/strict'

const token = 'bne_'+'a'.repeat(48)
const video = 'https://www.bilibili.com/video/BV1xx411c7mD'
let copies = 0

// Drives the real service worker with a stub chrome API and a manual clock.
async function start(t) {
  const app = {open:true, jobs:0, native:0, badge:'', notices:0, rows:[], submitted:null}
  const listeners = {}, alarms = new Map(), local = {}, session = {}
  let now = 1_000_000
  t.mock.method(Date, 'now', () => now)
  const area = data => ({
    setAccessLevel:async () => {}, get:async key => structuredClone({[key]:data[key]}),
    set:async value => { Object.assign(data, structuredClone(value)) }, remove:async key => { delete data[key] },
  })
  const event = name => ({addListener:fn => { listeners[name] = fn }})
  const popupUrl = 'chrome-extension://x/popup.html'
  globalThis.chrome = {
    storage:{local:area(local), session:area(session)},
    runtime:{id:'x', getURL:() => popupUrl, onMessage:event('message'), onStartup:event('startup'), onInstalled:event('installed'),
      sendNativeMessage:async () => {
        app.native++
        return app.open ? {ok:true, data:{base:'http://127.0.0.1:29999', token}} : {ok:false, code:'OFFLINE', error:'offline'}
      }},
    alarms:{get:async name => alarms.get(name), create:async (name, options) => { alarms.set(name, options) },
      clear:async name => alarms.delete(name), onAlarm:event('alarm')},
    action:{setBadgeText:async ({text}) => { app.badge = text }},
    notifications:{create:async () => { app.notices++ }},
    tabs:{query:async () => [{url:video, id:1, title:'t'}]}, scripting:{executeScript:async () => [{}]},
  }
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    if (!app.open) throw new TypeError('Failed to fetch')
    let data = {paired:true, active_jobs_count:app.jobs, default_provider_id:'p', default_model_name:'m',
      models:[{provider_id:'p', model_name:'m'}]}
    if (url.pathname.endsWith('/jobs')) data = {active:[], recent:app.rows}
    if (url.pathname.endsWith('/lookup-by-url')) data = {found:false}
    if (options.method === 'POST') { app.submitted = JSON.parse(options.body).task_id; data = {task_id:app.submitted} }
    return {ok:true, status:200, json:async () => ({code:0, data})}
  })
  // A new query string gives each test its own copy of the worker's module state.
  app.reload = () => import('../background.js?copy='+copies++)
  app.popup = message => new Promise(done => listeners.message(message, {id:'x', url:popupUrl}, done))
  app.minutes = async count => {
    const before = app.native
    for (let i = 0; i < count; i++) {
      now += 60_000
      listeners.alarm({name:'studio-jobs'})
      await new Promise(resolve => setImmediate(resolve))
    }
    return app.native - before
  }
  app.restartBrowser = async () => {
    for (const key of Object.keys(session)) delete session[key]
    await app.reload()
  }
  app.submit = async () => app.popup({op:'submit', revision:'native', model:'m', provider:'p', url:video, tabId:1})
  await app.reload()
  assert.equal((await app.popup({op:'snapshot'})).data.offline, false)
  return app
}

test('closed app with nothing tracked: the alarm backs off instead of starting the host every minute', async t => {
  const app = await start(t)
  assert.equal(await app.minutes(60), 0)
  app.jobs = 2
  await app.minutes(1)
  assert.equal(app.badge, '2')
  app.open = false
  const launches = await app.minutes(60)
  assert.ok(launches <= 5, `${launches} launches`)
  assert.equal(app.badge, '')
  await app.reload()
  assert.ok(await app.minutes(120) <= 3)
})
test('the badge returns within a minute of reopening the app, without a native call', async t => {
  const app = await start(t)
  app.open = false
  await app.minutes(200)
  app.open = true
  app.jobs = 3
  assert.equal(await app.minutes(1), 0)
  assert.equal(app.badge, '3')
})
test('after a browser restart the badge still works without opening the popup', async t => {
  const app = await start(t)
  await app.restartBrowser()
  app.jobs = 1
  assert.equal(await app.minutes(1), 1)
  assert.equal(app.badge, '1')
})
test('opening the popup connects at once during the back-off', async t => {
  const app = await start(t)
  app.open = false
  await app.minutes(200)
  await app.restartBrowser()
  await app.minutes(2)
  app.open = true
  assert.equal((await app.popup({op:'snapshot'})).data.offline, false)
})
test('closed app with a tracked job: retries every 5 minutes, then reports completion', async t => {
  const app = await start(t)
  assert.equal((await app.submit()).ok, true)
  app.open = false
  const launches = await app.minutes(60)
  assert.ok(launches >= 10 && launches <= 13, `${launches} launches`)
  app.open = true
  app.rows = [{task_id:app.submitted, status:'success'}]
  await app.minutes(1)
  assert.equal(app.notices, 1)
})
