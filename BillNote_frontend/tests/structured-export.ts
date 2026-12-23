import assert from 'node:assert/strict'
import { test } from 'node:test'
import { buildOriginTimeUrl, type StructuredNoteDocument } from '../src/types/structuredNote.ts'
import {
  buildNoteAssetInventory,
  encodeRelativeMediaPath,
  makeObsidianAttachments,
  MAX_EXPORT_IMAGE_BYTES,
  prepareExportMedia,
} from '../src/utils/exportMedia.ts'
import { buildMarkdownZip, renderEnhancedMarkdown, renderObsidianMarkdown, renderInteractiveHtml } from '../src/utils/structuredExport.ts'

const good = '/frames/课程 1.png'
const foreign = 'https://invalid.example/private.png'
const doc: StructuredNoteDocument = {
  schema_version: 1, note_style: 'knowledge', title: '课程', sections: [{
    id: '1', title: '标题', level: 2, time_ranges: [], annotations: [], core_takeaways: [], quiz: null,
    blocks: [good,good,foreign,'/frames/not-in-note.png','/frames/broken.png'].map(image_url =>
      ({type: 'screenshot', image_url, timestamp: 8, caption: '看这里 <b>'})),
  }],
}
const png = Uint8Array.from(atob('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR42mNgYGAAAAAEAAHI6uv5AAAAAElFTkSuQmCC'), c => c.charCodeAt(0))
const jpeg = Uint8Array.from(atob('/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0aHBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/2wBDAQkJCQwLDBgNDRgyIRwhMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjL/wAARCAABAAEDASIAAhEBAxEB/8QAFQABAQAAAAAAAAAAAAAAAAAAAAj/xAAUEAEAAAAAAAAAAAAAAAAAAAAA/8QAFAEBAAAAAAAAAAAAAAAAAAAAAP/EABQRAQAAAAAAAAAAAAAAAAAAAAD/2gAMAwEAAhEDEQA/AJ/AB//Z'), c => c.charCodeAt(0))

// A valid ancillary chunk keeps the stream-limit fixture large without corrupting the raster.
function paddedPng(size: number): Uint8Array<ArrayBuffer> {
  const out = new Uint8Array(size), view = new DataView(out.buffer)
  const off = png.length - 12, n = size - png.length - 12
  out.set(png.subarray(0, off))
  view.setUint32(off, n)
  out.set([0x70, 0x61, 0x44, 0x64], off + 4)
  let crc = 0xffffffff
  for (let j = off + 4; j < off + 8 + n; j++) {
    crc ^= out[j]
    for (let k = 0; k < 8; k++) crc = (crc >>> 1) ^ ((crc & 1) ? 0xedb88320 : 0)
  }
  view.setUint32(off + 8 + n, (crc ^ 0xffffffff) >>> 0)
  out.set(png.subarray(off), size - 12)
  return out
}
const image = () => Promise.resolve(new Blob([png],{type:'image/png'}))

test('canonical Bilibili timestamps keep only the matching source part; ID suffix wins', () => {
  const url = 'https://www.bilibili.com/video/BVabc?p=3&tracking=hidden#hash'
  assert.equal(buildOriginTimeUrl('bilibili','BVabc',url,9.9),'https://www.bilibili.com/video/BVabc?p=3&t=9')
  assert.match(buildOriginTimeUrl('bilibili','BVabc_p2',url,9)!, /[?]p=2&t=9$/)
  assert.equal(buildOriginTimeUrl('bilibili','BVother',url,9),'https://www.bilibili.com/video/BVother?t=9')
})

test('one authorized read per reference; external, unlisted and non-image records become placeholders', async () => {
  let count = 0, untrustedCalls = 0
  const media = await prepareExportMedia(doc, new Map([
    [good, () => { count++; return image() }],
    [foreign, () => { untrustedCalls++; return image() }],
    ['/frames/broken.png', () => Promise.resolve(new Blob(['not an image']))],
  ]))
  assert.equal(count,1)
  assert.equal(untrustedCalls,0)
  assert.equal(media.assets.size,1)
  assert.equal(media.missing.size,3)
  assert.equal(encodeRelativeMediaPath('assets/课程 1.png'), 'assets/%E8%AF%BE%E7%A8%8B%201.png')
  for (const path of ['../x.png','/absolute.png','assets/CON.png','assets/%2f.png'])
    assert.throws(() => encodeRelativeMediaPath(path))
  const { tokens, attachments } = makeObsidianAttachments(media)
  assert.deepEqual(attachments,[{token:'bilinote-asset:0',source:good}])
  const markdown = renderEnhancedMarkdown(doc,'',{media})
  const obsidian = renderObsidianMarkdown(doc,'',{}, {media,obsidianAttachments:tokens})
  const html = renderInteractiveHtml(doc,'','',{media})
  for (const output of [markdown,obsidian,html]) {
    assert.equal(output.includes(foreign),false)
    assert.equal(output.split('【截图缺失】').length - 1,3)
  }
  assert.match(markdown,/\(assets\/image-1.png\)/)
  assert.match(obsidian,/\(bilinote-asset:0\)/)
  assert.match(html,/data:image\/png;base64,iVBORw0KGgo/)
  assert.match(html,/看这里 &lt;b&gt;/)
  assert.match(renderEnhancedMarkdown(doc,''),/【截图缺失】/)
})

test('authorized aliases share one read and token; disallowed aliases never borrow a result', async () => {
  const prefix = '/api/notes/test-id/assets/images/'
  const refs = [prefix + '%E5%9B%BE%201.png', prefix + '图 1.png', '../images/图 1.png']
  const invalid = ['/api/notes/other/assets/images/图 1.png', prefix + '%E0%A4%A', prefix + '%2F.png']
  const all = [...refs, ...invalid]
  const d: StructuredNoteDocument = { ...doc, sections: [{ ...doc.sections[0], blocks: all.map((image_url, i) =>
    ({ type: 'screenshot', image_url, caption: '图注' + i, timestamp: i })) }] }
  const original = globalThis.fetch
  let reads = 0
  globalThis.fetch = async input => {
    reads++
    assert.equal(String(input), 'https://example.invalid' + prefix + '%E5%9B%BE%201.png')
    return new Response(png)
  }
  try {
    const m = await prepareExportMedia(d, buildNoteAssetInventory(d, 'test-id', 'https://example.invalid/api'))
    assert.equal(reads, 1)
    for (const ref of refs) { assert.ok(m.assets.has(ref)); assert.equal(m.assets.get(ref), m.assets.get(refs[0])); assert.ok(!m.missing.has(ref)) }
    assert.deepEqual(invalid.map(ref => m.missing.get(ref)), invalid.map(() => 'not_allowed'))
    const { tokens, attachments } = makeObsidianAttachments(m, 'test-id')
    assert.deepEqual(attachments, [{ token: 'bilinote-asset:0', source: 'images/图 1.png' }])
    assert.deepEqual(refs.map(ref => tokens.get(ref)), refs.map(() => 'bilinote-asset:0'))
    const md = renderEnhancedMarkdown(d, '', { media: m })
    let pos = -1
    for (let i = 0; i < all.length; i++) { const next = md.indexOf('图注' + i, pos + 1); assert.ok(next > pos); pos = next }
  } finally { globalThis.fetch = original }
})

test('truncated rasters degrade per location in HTML, Obsidian write and both ZIP formats', async () => {
  const refs = ['short.png','cut.png','cut.jpg','valid.jpg'].map(s => 'images/' + s)
  const d: StructuredNoteDocument = { ...doc, sections: [{ ...doc.sections[0], blocks: refs.map((image_url, i) =>
    ({ type: 'screenshot', image_url, caption: '保留图注' + i, timestamp: i })) }] }
  const bodies = [png.slice(0,8), png.slice(0,-3), jpeg.slice(0,-2), jpeg]
  const inventory = new Map(refs.map((ref,i) => [ref, async () => new Blob([bodies[i]])] as const))
  const media = await prepareExportMedia(d, inventory)
  assert.deepEqual(media.missingDetails.map(x => [x.ref,x.reason,x.caption]),
    refs.slice(0,3).map((r,i) => [r,'corrupt','保留图注'+i]))
  assert.equal(media.assets.get(refs[3])?.mime, 'image/jpeg')
  const { tokens, attachments } = makeObsidianAttachments(media)
  assert.equal(attachments.length, 1)
  const outputs = [renderInteractiveHtml(d, '', '', { media }), renderObsidianMarkdown(d,'',{}, { media, obsidianAttachments: tokens })]
  const { default: JSZip } = await import('jszip')
  for (const format of ['markdown','obsidian'] as const) {
    const { blob } = await buildMarkdownZip(d, '', format, inventory)
    const zip = await JSZip.loadAsync(await blob.arrayBuffer())
    assert.deepEqual(Object.keys(zip.files).filter(k => !zip.files[k].dir && k.startsWith('assets/')), ['assets/image-1.jpg'])
    outputs.push(await zip.file('课程.md')!.async('string'))
  }
  for (const output of outputs) {
    assert.equal(output.split('【截图缺失】').length - 1, 3)
    for (let i = 0; i < 3; i++) assert.ok(output.includes('保留图注' + i))
  }
})

test('ZIP contains exactly the referenced raster and a readable note in both formats', async () => {
  const { default: JSZip } = await import('jszip')
  for (const format of ['markdown','obsidian'] as const) {
    const { blob, missing } = await buildMarkdownZip(doc,'',format,new Map([[good,image]]))
    const zip = await JSZip.loadAsync(await blob.arrayBuffer())
    assert.deepEqual(Object.keys(zip.files).filter(k => !zip.files[k].dir).sort(), ['assets/image-1.png', '课程.md'])
    assert.deepEqual(await zip.file('assets/image-1.png')!.async('uint8array'), png)
    assert.match(await zip.file('课程.md')!.async('string'), /\(assets\/image-1\.png\)/)
    assert.equal(missing.size,3)
  }
})

test('ZIP markdown member names avoid Windows reserved device names and trailing dots/spaces', async () => {
  const { default: JSZip } = await import('jszip')
  const cases: Array<[string, string]> = [
    ['CON', '_CON.md'],
    ['NUL', '_NUL.md'],
    ['LPT1.md', '_LPT1.md.md'],
    ['COM¹', '_COM¹.md'],
    ['LPT²', '_LPT².md'],
    ['  note...  ', 'note.md'],
  ]
  for (const [rawTitle, expectedName] of cases) {
    const titledDoc: StructuredNoteDocument = { ...doc, title: rawTitle }
    const { blob } = await buildMarkdownZip(titledDoc, '', 'markdown', new Map())
    const zip = await JSZip.loadAsync(await blob.arrayBuffer())
    const mdFiles = Object.keys(zip.files).filter(k => !zip.files[k].dir && k.endsWith('.md'))
    assert.deepEqual(mdFiles, [expectedName])
  }
})

test('malformed encoded image ref degrades to single-item missing without aborting export', async () => {
  const badEncoded = '/api/notes/task-1/assets/images/%E0%A4%A'
  const okRef = '/api/notes/task-1/assets/images/ok.png'
  const mixedDoc: StructuredNoteDocument = {
    schema_version: 1,
    note_style: 'knowledge',
    title: '畸形编码测试',
    sections: [{
      id: '1', title: 'S', level: 2, time_ranges: [], annotations: [], core_takeaways: [], quiz: null,
      blocks: [badEncoded, okRef].map(image_url => ({ type: 'screenshot', image_url, timestamp: 1, caption: '' })),
    }],
  }
  const origFetch = globalThis.fetch
  globalThis.fetch = (async () => new Response(png, { status: 200, headers: { 'content-type': 'image/png' } })) as typeof fetch
  try {
    const inventory = buildNoteAssetInventory(mixedDoc, 'task-1', 'http://127.0.0.1:19498/api')
    const media = await prepareExportMedia(mixedDoc, inventory)
    assert.equal(media.missing.get(badEncoded), 'not_allowed')
    assert.equal(media.assets.size, 1)
    assert.equal(media.assets.get(okRef)?.mime, 'image/png')
  } finally {
    globalThis.fetch = origFetch
  }
})

test('streaming download enforces per-image and remaining total byte caps even with missing or lying content-length', async () => {
  const makeChunkedStream = (totalChunks: number, chunkSize: number, tracker: { pulled: number; cancelled: boolean }) =>
    new ReadableStream<Uint8Array>({
      pull(controller) {
        if (tracker.pulled >= totalChunks) {
          controller.close()
          return
        }
        tracker.pulled++
        const chunk = new Uint8Array(chunkSize)
        if (tracker.pulled === 1) chunk.set(png, 0)
        controller.enqueue(chunk)
      },
      cancel() {
        tracker.cancelled = true
      },
    })

  const chunkSize = 1024 * 1024
  const noLenTracker = { pulled: 0, cancelled: false }
  const lyingLenTracker = { pulled: 0, cancelled: false }
  const okRefs = ['a.png', 'b.png', 'c.png', 'd.png'].map(name => `/api/notes/task-2/assets/images/${name}`)
  const remTracker = { pulled: 0, cancelled: false }
  const noLenRef = '/api/notes/task-2/assets/images/no-len.png'
  const lyingRef = '/api/notes/task-2/assets/images/lying.png'
  const fifthRef = '/api/notes/task-2/assets/images/fifth.png'
  const streamDoc: StructuredNoteDocument = {
    schema_version: 1,
    note_style: 'knowledge',
    title: '流式限量测试',
    sections: [{
      id: '1', title: 'S', level: 2, time_ranges: [], annotations: [], core_takeaways: [], quiz: null,
      blocks: [noLenRef, lyingRef, ...okRefs, fifthRef].map(image_url => ({
        type: 'screenshot', image_url, timestamp: 1, caption: '',
      })),
    }],
  }

  const origFetch = globalThis.fetch
  globalThis.fetch = (async input => {
    const url = String(input)
    if (url.endsWith('/no-len.png')) {
      return new Response(makeChunkedStream(20, chunkSize, noLenTracker), {
        status: 200,
        headers: { 'content-type': 'image/png' },
      })
    }
    if (url.endsWith('/lying.png')) {
      return new Response(makeChunkedStream(20, chunkSize, lyingLenTracker), {
        status: 200,
        headers: { 'content-type': 'image/png', 'content-length': '100' },
      })
    }
    if (url.endsWith('/fifth.png')) {
      return new Response(makeChunkedStream(10, chunkSize, remTracker), {
        status: 200,
        headers: { 'content-type': 'image/png' },
      })
    }
    const payload = paddedPng(MAX_EXPORT_IMAGE_BYTES - 1024 * 1024)
    return new Response(payload, { status: 200, headers: { 'content-type': 'image/png' } })
  }) as typeof fetch

  try {
    const inventory = buildNoteAssetInventory(streamDoc, 'task-2', 'http://127.0.0.1:19498/api')
    const media = await prepareExportMedia(streamDoc, inventory)
    assert.equal(media.missing.get(noLenRef), 'limit')
    assert.equal(noLenTracker.cancelled, true)
    assert.ok(noLenTracker.pulled <= 10 && noLenTracker.pulled < 20)
    assert.equal(media.missing.get(lyingRef), 'limit')
    assert.equal(lyingLenTracker.cancelled, true)
    assert.ok(lyingLenTracker.pulled <= 10 && lyingLenTracker.pulled < 20)
    assert.equal(media.assets.size, 4)
    assert.equal(media.missing.get(fifthRef), 'limit')
    assert.equal(remTracker.cancelled, true)
    assert.ok(remTracker.pulled <= 6 && remTracker.pulled < 10)
  } finally {
    globalThis.fetch = origFetch
  }
})