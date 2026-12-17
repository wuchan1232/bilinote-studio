import test from 'node:test'
import assert from 'node:assert/strict'
import {readFile} from 'node:fs/promises'
import {detectPageInfo as detect,normalizeBilibiliSubtitle as bili,normalizeYoutubeJson3 as yt,
  buildPrefetchedTranscript as transcript,parsePairingInput,DEFAULT_STUDIO_BASE,studio,terminalState} from '../lib/extractors.js'

const video = 'https://www.bilibili.com/video/BV1xx411c7mD'
const config = {base:'http://127.0.0.1:8000',token:'bne_'+'1'.repeat(48)}
test('canonical single video and collection hints', () => {
  assert.equal(detect(video+'?p=3&tracking=x').url,video+'?p=3')
  assert.equal(detect(video+'?p=3').part,3)
  assert.equal(detect('https://youtu.be/abcdefghijk?list=xyz').collection,true)
  assert.equal(detect('https://www.youtube.com/shorts/abcdefghijk').url,'https://www.youtube.com/watch?v=abcdefghijk')
  for (const url of [video+'?p=0',video.replace('.com','.com.invalid'),video.replace('https','http'),
    'https://www.youtube.com/playlist?list=a','https://x@youtu.be/abcdefghijk']) assert.equal(detect(url),null)
})
test('Bilibili and JSON3 captions normalize into seconds', () => {
  const rows = [{start:1.2,end:2.5,text:'一 二'}]
  assert.deepEqual(bili({body:[{from:1.2,to:2.5,content:' 一 二 '},null]}),rows)
  assert.deepEqual(yt({events:[{tStartMs:1200,dDurationMs:1300,segs:[{utf8:'一 '},{utf8:'二'}]},{}]}),rows)
  assert.deepEqual(transcript(rows,'zh'),{segments:rows,language:'zh',full_text:'一 二'})
  assert.equal(transcript([]),null)
  assert.equal(transcript([{start:1,end:0,text:'bad'}]),null)
})
test('loopback-only token, no redirects, strict response envelope',async () => {
  let calls = 0
  const mock = async (url,opts) => {
    calls++
    assert.equal(url.origin,config.base)
    assert.equal(url.pathname,'/api/notes/lookup-by-url')
    assert.equal(url.searchParams.get('url'),video)
    assert.equal(opts.redirect,'error')
    assert.equal(opts.credentials,'omit')
    assert.equal(opts.headers['X-Extension-Token'],config.token)
    return {ok:true,json:async () => ({code:200,data:{found:false}})}
  }
  for (const base of ['http://127.0.0.1:8000@evil.com','http://localhost:8000',config.base+'/api']) {
    await assert.rejects(studio({...config,base},'lookup',video,mock))
  }
  await assert.rejects(studio(config,'pairing',null,mock))
  assert.deepEqual(await studio(config,'lookup',video,mock),{found:false})
  assert.equal(calls,1)
  await assert.rejects(studio(config,'status',null,async () => ({ok:true,json:async () => ({code:403,data:{}})})))
})
test('only explicit task completion can notify', () => {
  const job = {task_id:'a',status:'SUCCESS'}
  assert.equal(terminalState({jobs:[job]},'a'),'success')
  assert.equal(terminalState({active:[],recent:[job]},'a'),'success')
  assert.equal(terminalState({items:[{task_id:'a',state:'failed'}]},'a'),'failure')
  for (const payload of [[],[job,job],[{id:'a',status:'success'}],{unknown:[job]},[{task_id:'a',status:'running'}]]) {
    assert.equal(terminalState(payload,'a'),null)
  }
})
test('pairing input parses plain token and combined base|token', () => {
  const token = 'bne_' + 'a'.repeat(48)
  assert.deepEqual(parsePairingInput(token), {base: DEFAULT_STUDIO_BASE, token})
  assert.deepEqual(parsePairingInput(`http://127.0.0.1:28484|${token}`), {base: 'http://127.0.0.1:28484', token})
  assert.deepEqual(parsePairingInput(`http://127.0.0.1:28484\n${token}`), {base: 'http://127.0.0.1:28484', token})
  assert.throws(() => parsePairingInput('bad-token'))
  assert.throws(() => parsePairingInput(`http://localhost:38484|${token}`))
})
test('MV3 entry points are present and no inline scripts',async () => {
  const read = name => readFile(new URL('../'+name,import.meta.url),'utf8')
  const manifest = JSON.parse(await read('manifest.json'))
  assert.equal(manifest.manifest_version,3)
  assert.equal(manifest.host_permissions,undefined)
  assert.ok(manifest.permissions.includes('nativeMessaging'))
  assert.ok(!manifest.permissions.includes('tabs'))
  assert.ok(typeof manifest.key === 'string' && manifest.key.length > 200)
  const bg = await read(manifest.background.service_worker)
  assert.match(bg, /task_id\s*:\s*crypto\.randomUUID\(\)/)
  assert.match(bg, /request_id\s*:\s*crypto\.randomUUID\(\)/)
  const popup = await read(manifest.action.default_popup)
  assert.equal(popup.match(/<script[^>]*>[^<]*<\/script>/g)?.join(''),'<script type="module" src="popup.js"></script>')
  for (const file of [manifest.background.service_worker,'popup.js','popup.css','content.js']) assert.ok(await read(file))
})
