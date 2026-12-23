import type { StructuredNoteDocument } from '../types/structuredNote.ts'
import { getStudioAuthHeaders } from './studioAuth.ts'

export const MAX_EXPORT_IMAGE_BYTES = 8 * 1024 * 1024
export const MAX_EXPORT_TOTAL_BYTES = 32 * 1024 * 1024
export const WINDOWS_RESERVED_NAME_RE = /^(con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])(?:\.|$)/i

export function isWindowsReservedName(name: string): boolean {
  return WINDOWS_RESERVED_NAME_RE.test(name)
}

export class ExportSizeLimitError extends Error {
  constructor() {
    super('IMAGE_TOO_LARGE')
    this.name = 'ExportSizeLimitError'
  }
}

/** Trusted current-note inventory supplied by the host, never derived from screenshot blocks.
 * Each loader is bound to ONE authorized asset; no document-controlled URL is fetched here.
 * The host must forbid redirects and enforce response size limits while reading network data.
 */
export type AssetInventory = ReadonlyMap<string, (options?: { maxBytes?: number }) => Promise<Blob>>
export type ExportAsset = { path: string; bytes: Uint8Array; mime: string }
export type MissingShotRef = {
  ref: string
  sectionTitle: string
  label: string
  caption: string
  reason: 'not_allowed' | 'unavailable' | 'limit' | 'corrupt'
}
export type ExportMedia = {
  assets: Map<string, ExportAsset>
  missing: Map<string, MissingShotRef['reason']>
  missingDetails: MissingShotRef[]
}

const inventoryScopes = new WeakMap<AssetInventory, string>()

function isValidAssetFilename(name: string): boolean {
  return name.length <= 255 && !name.includes('..') && !isWindowsReservedName(name) &&
    /^[\p{L}\p{N}_ .-]+\.(png|jpe?g|webp|gif)$/iu.test(name)
}

export function canonicalControlledAsset(value: unknown, taskId?: string): string | null {
  if (typeof value !== 'string' || value.length > 512 || value.includes('\\')) return null
  const relative = /^(?:\.\.\/)?images\/([^/]+)$/u.exec(value)
  const api = /^\/api\/notes\/([^/]+)\/assets\/images\/([^/]+)$/u.exec(value)
  if (!relative && !api) return null
  try {
    if (api) {
      const id = decodeURIComponent(api[1])
      if (!id || /[/\\%?#]/.test(id) || Array.from(id).some(ch => ch.charCodeAt(0) <= 0x1f) || id === '.' || id === '..' ||
          (taskId !== undefined && id !== taskId)) return null
    }
    const name = decodeURIComponent((relative || api)![relative ? 1 : 2])
    return isValidAssetFilename(name) ? 'images/' + name : null
  } catch { return null }
}

export const normalizeControlledAssetPath = canonicalControlledAsset

export function controlledImageRef(value: unknown): value is string {
  if (typeof value !== 'string' || value.length > 512) return false
  if (/^(?:\/api\/notes\/|(?:\.\.\/)?images\/)/.test(value)) return canonicalControlledAsset(value) !== null
  const parts = (value.startsWith('/') ? value.slice(1) : value).split('/')
  return parts.every(p => /^[\p{L}\p{N}_-][\p{L}\p{N}_ .-]{0,127}$/u.test(p) &&
    !/[. ]$/.test(p) && !isWindowsReservedName(p)) &&
    /\.(png|jpe?g|webp|gif)$/i.test(value)
}

export function collectMediaRefs(doc: StructuredNoteDocument | null): string[] {
  const refs = new Set<string>()
  for (const section of doc?.sections || []) for (const block of section.blocks || []) {
    if (block.type === 'screenshot' && typeof block.image_url === 'string') refs.add(block.image_url)
  }
  return [...refs]
}

export function collectShotLocations(doc: StructuredNoteDocument | null): Array<{
  ref: string
  sectionTitle: string
  label: string
  caption: string
}> {
  const list: Array<{ ref: string; sectionTitle: string; label: string; caption: string }> = []
  for (const section of doc?.sections || []) {
    for (const block of section.blocks || []) {
      if (block.type === 'screenshot' && typeof block.image_url === 'string') {
        list.push({
          ref: block.image_url,
          sectionTitle: section.title || '未命名章节',
          label: block.label || '',
          caption: (block.caption || '').trim(),
        })
      }
    }
  }
  return list
}

export function encodeRelativeMediaPath(path: string): string {
  if (path.startsWith('/') || path.includes('..') || !controlledImageRef(path)) {
    throw new Error('Invalid export image path')
  }
  return path.split('/').map(encodeURIComponent).join('/')
}

function identify(bytes: Uint8Array): [string, string] | null {
  if ([137, 80, 78, 71, 13, 10, 26, 10].every((b, i) => bytes[i] === b)) return ['image/png', 'png']
  if (bytes[0] === 255 && bytes[1] === 216 && bytes[2] === 255) return ['image/jpeg', 'jpg']
  if ([71, 73, 70, 56].every((b, i) => bytes[i] === b) && (bytes[4] === 55 || bytes[4] === 57) && bytes[5] === 97) {
    return ['image/gif', 'gif']
  }
  const tag = (i: number) => String.fromCharCode(...bytes.subarray(i, i + 4))
  return tag(0) === 'RIFF' && tag(8) === 'WEBP' ? ['image/webp', 'webp'] : null
}

const crcTable = Uint32Array.from({ length: 256 }, (_, value) => {
  let crc = value
  for (let bit = 0; bit < 8; bit++) crc = (crc >>> 1) ^ ((crc & 1) ? 0xedb88320 : 0)
  return crc >>> 0
})

function validateRasterStructure(b: Uint8Array, mime: string): boolean {
  const v = new DataView(b.buffer, b.byteOffset, b.length)
  const tag = (i: number) => String.fromCharCode(...b.subarray(i, i + 4))
  if (mime === 'image/png') {
    let data = false
    for (let i = 8; i + 12 <= b.length;) {
      const n = v.getUint32(i), t = tag(i + 4), end = i + 8 + n
      if (end + 4 > b.length || (i === 8 && t !== 'IHDR')) return false
      if (t === 'IHDR' && (i !== 8 || n !== 13 || !v.getUint32(i + 8) || !v.getUint32(i + 12))) return false
      let crc = 0xffffffff
      for (let j = i + 4; j < end; j++) crc = crcTable[(crc ^ b[j]) & 255] ^ (crc >>> 8)
      if (((crc ^ 0xffffffff) >>> 0) !== v.getUint32(end)) return false
      if (t === 'IDAT' && n > 0) data = true
      if (t === 'IEND') return data && n === 0 && end + 4 === b.length
      i = end + 4
    }
    return false
  }
  if (mime === 'image/jpeg') {
    let i = 2, frame = false, scan = false, entropy = false
    while (i < b.length) {
      if (entropy) while (i < b.length && b[i] !== 255) i++
      if (b[i++] !== 255) return false
      while (i < b.length && b[i] === 255) i++
      if (i >= b.length) return false
      const marker = b[i++]
      if (entropy && (marker === 0 || (marker >= 0xd0 && marker <= 0xd7))) continue
      entropy = false
      if (marker === 0xd9) return frame && scan && i === b.length
      if (!marker || marker === 0xd8 || i + 2 > b.length) return false
      const n = v.getUint16(i)
      if (n < 2 || i + n > b.length) return false
      if ((marker >= 0xc0 && marker <= 0xcf) && ![0xc4, 0xc8, 0xcc].includes(marker)) {
        if (n < 11 || !v.getUint16(i + 3) || !v.getUint16(i + 5) || n !== 8 + 3 * b[i + 7]) return false
        frame = true
      }
      if (marker === 0xda) {
        if (!frame || n < 8 || n !== 6 + 2 * b[i + 2]) return false
        scan = entropy = true
      }
      i += n
    }
    return false
  }
  if (mime === 'image/gif') return b.length >= 14 && v.getUint16(6, true) > 0 &&
    v.getUint16(8, true) > 0 && b[b.length - 1] === 0x3b
  if (mime !== 'image/webp' || b.length < 20 || v.getUint32(4, true) !== b.length - 8) return false
  let pixels = false
  for (let i = 12; i < b.length;) {
    if (i + 8 > b.length) return false
    const t = tag(i), n = v.getUint32(i + 4, true), p = i + 8
    i = p + n + (n % 2)
    if (i > b.length) return false
    if (t === 'VP8X' && n !== 10) return false
    if (t === 'VP8 ' || t === 'VP8L' || t === 'ANMF') {
      if (t === 'VP8 ' && (n < 10 || b[p + 3] !== 0x9d || b[p + 4] !== 1 || b[p + 5] !== 0x2a)) return false
      if (t === 'VP8L' && (n < 5 || b[p] !== 0x2f)) return false
      if (t === 'ANMF' && n < 24) return false
      pixels = true
    }
  }
  return pixels
}

async function canDecode(blob: Blob, bytes: Uint8Array, mime: string): Promise<boolean> {
  if (!validateRasterStructure(bytes, mime)) return false
  if (typeof createImageBitmap !== 'function') return true
  try {
    const bitmap = await createImageBitmap(blob)
    try { return bitmap.width > 0 && bitmap.height > 0 } finally { bitmap.close() }
  } catch { return false }
}

async function readResponseBlobWithLimit(resp: Response, maxBytes: number): Promise<Blob> {
  const headerVal = resp.headers.get('content-length')
  const declared = headerVal ? Number(headerVal) : NaN
  if (Number.isFinite(declared) && declared > maxBytes) {
    await resp.body?.cancel?.().catch(() => {})
    throw new ExportSizeLimitError()
  }
  if (resp.body && typeof resp.body.getReader === 'function') {
    const reader = resp.body.getReader()
    const chunks: BlobPart[] = []
    let received = 0
    try {
      while (true) {
        const { done, value } = await reader.read()
        if (done) break
        if (!value || value.byteLength === 0) continue
        received += value.byteLength
        if (received > maxBytes) {
          await reader.cancel().catch(() => {})
          throw new ExportSizeLimitError()
        }
        chunks.push(new Uint8Array(value))
      }
    } finally {
      reader.releaseLock()
    }
    return new Blob(chunks, { type: resp.headers.get('content-type') || '' })
  }
  const blob = await resp.blob()
  if (blob.size > maxBytes) throw new ExportSizeLimitError()
  return blob
}

/** 从后端受控 `/api/notes/{taskId}/assets/images/{name}` 读取当前笔记图片清单。 */
export function buildNoteAssetInventory(
  doc: StructuredNoteDocument | null,
  taskId: string,
  apiBase?: string,
  signal?: AbortSignal,
): AssetInventory {
  const base = (apiBase || (typeof import.meta !== 'undefined' && import.meta.env?.VITE_API_BASE_URL) || '/api').replace(/\/$/, '')
  const map = new Map<string, (options?: { maxBytes?: number }) => Promise<Blob>>()
  for (const ref of collectMediaRefs(doc)) {
    const rel = normalizeControlledAssetPath(ref, taskId)
    if (!rel) continue
    const encodedRel = rel.split('/').map(encodeURIComponent).join('/')
    const endpoint = base.endsWith('/api')
      ? `${base}/notes/${encodeURIComponent(taskId)}/assets/${encodedRel}`
      : `${base}/api/notes/${encodeURIComponent(taskId)}/assets/${encodedRel}`
    map.set(ref, async options => {
      const cap = Math.min(MAX_EXPORT_IMAGE_BYTES, Math.max(0, options?.maxBytes ?? MAX_EXPORT_IMAGE_BYTES))
      const headers = await getStudioAuthHeaders()
      const resp = await fetch(endpoint, {
        headers,
        credentials: 'omit',
        cache: 'no-store',
        redirect: 'error',
        signal,
      })
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
      return await readResponseBlobWithLimit(resp, cap)
    })
  }
  inventoryScopes.set(map, taskId)
  return map
}

export async function prepareExportMedia(doc: StructuredNoteDocument | null, inventory: AssetInventory): Promise<ExportMedia> {
  const media: ExportMedia = { assets: new Map(), missing: new Map(), missingDetails: [] }
  let total = 0
  let reads = 0, imageCount = 0
  const firstRef = new Map<string, string>()
  const scope = inventoryScopes.get(inventory)
  for (const ref of collectMediaRefs(doc)) {
    const load = controlledImageRef(ref) ? inventory.get(ref) : undefined
    if (!load) { media.missing.set(ref, 'not_allowed'); continue }
    // An alias never grants access: inspect the exact inventory entry before sharing bytes.
    const key = (scope !== undefined ? canonicalControlledAsset(ref, scope) : null) ?? ref
    const earlier = firstRef.get(key)
    if (earlier !== undefined) {
      const asset = media.assets.get(earlier)
      if (asset) media.assets.set(ref, asset)
      else media.missing.set(ref, media.missing.get(earlier)!)
      continue
    }
    firstRef.set(key, ref)
    if (reads >= 128) { media.missing.set(ref, 'limit'); continue }
    const remaining = MAX_EXPORT_TOTAL_BYTES - total
    if (remaining <= 0) { media.missing.set(ref, 'limit'); continue }
    const maxBytes = Math.min(MAX_EXPORT_IMAGE_BYTES, remaining)
    try {
      reads++
      const blob = await load({ maxBytes })
      if (blob.size > maxBytes) { media.missing.set(ref, 'limit'); continue }
      const bytes = new Uint8Array(await blob.arrayBuffer())
      if (bytes.byteLength > maxBytes) { media.missing.set(ref, 'limit'); continue }
      const kind = identify(bytes)
      if (!kind || !(await canDecode(blob, bytes, kind[0]))) { media.missing.set(ref, 'corrupt'); continue }
      total += bytes.byteLength
      media.assets.set(ref, { bytes, mime: kind[0], path: 'assets/image-' + (++imageCount) + '.' + kind[1] })
    } catch (err) {
      const isLimit = err instanceof ExportSizeLimitError || (err instanceof Error && err.message === 'IMAGE_TOO_LARGE')
      media.missing.set(ref, isLimit ? 'limit' : 'unavailable')
    }
  }
  for (const loc of collectShotLocations(doc)) {
    const reason = media.missing.get(loc.ref)
    if (reason) {
      media.missingDetails.push({ ...loc, reason })
    }
  }
  return media
}

export function inlineImage(asset: ExportAsset): string {
  let base64 = ''
  // Non-final pieces must contain a multiple of three bytes.
  for (let i = 0; i < asset.bytes.length; i += 12288)
    base64 += btoa(String.fromCharCode(...asset.bytes.subarray(i, i + 12288)))
  return 'data:' + asset.mime + ';base64,' + base64
}

export function makeObsidianAttachments(media: ExportMedia, taskId?: string) {
  const tokens = new Map<string, string>()
  const bySource = new Map<string, string>()
  const attachments: Array<{ token: string; source: string }> = []
  for (const ref of media.assets.keys()) {
    const source = normalizeControlledAssetPath(ref, taskId) || ref
    let token = bySource.get(source)
    if (!token) {
      token = 'bilinote-asset:' + attachments.length
      bySource.set(source, token)
      attachments.push({ token, source })
    }
    tokens.set(ref, token)
  }
  return { tokens, attachments }
}