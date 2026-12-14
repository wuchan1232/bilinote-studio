import { validTrackId } from './api'

type Saved = { track_id: string; title: string; mime_type: string; blob: Blob; saved_at: number }
const scopeKey = 'bilinote-audio-session-v1'

// Independent random namespace, never derived from the pairing credential.
function scope(create = false) {
  try {
    const current = sessionStorage.getItem(scopeKey)
    if (current && /^[a-f0-9]{32}$/.test(current)) return current
    if (create) {
      const id = Array.from(crypto.getRandomValues(new Uint8Array(16)), b => b.toString(16).padStart(2, '0')).join('')
      sessionStorage.setItem(scopeKey, id)
      return id
    }
  } catch { /* private browsing */ }
  return ''
}

function transact<T>(owner: string, write: boolean, fallback: T,
  run: (store: IDBObjectStore, set: (value: T) => void) => void): Promise<T> {
  return new Promise<T>(resolve => {
    const fail = () => resolve(fallback)
    try {
      if (!owner || typeof indexedDB === 'undefined') return fail()
      const request = indexedDB.open('bilinote-mobile-audio-v1', 1)
      let blocked = false
      request.onblocked = () => { blocked = true; fail() }
      request.onerror = fail
      request.onupgradeneeded = () => { request.result.createObjectStore('tracks') }
      request.onsuccess = () => {
        const db = request.result
        try {
          if (blocked || owner !== scope()) return fail()
          let result = fallback
          const tx = db.transaction('tracks', write ? 'readwrite' : 'readonly')
          tx.onabort = tx.onerror = fail
          tx.oncomplete = () => resolve(owner === scope() ? result : fallback)
          run(tx.objectStore('tracks'), value => { result = value })
        } catch { fail() } finally { db.close() }
      }
    } catch { fail() }
  })
}

const range = (owner: string) => IDBKeyRange.bound([owner, ''], [owner, '\uffff'])

export async function saveCachedAudio(track: Pick<Saved, 'track_id' | 'title'>, blob: Blob) {
  if (!validTrackId(track?.track_id) || !blob?.size ||
    !/^audio\//i.test(blob.type) || blob.size > 128 * 1024 * 1024) return false
  const owner = scope(true)
  const title = String(track.title || '').replace(/bnm_[a-f0-9]{48}/gi, '').slice(0, 256)
  const mime_type = blob.type.split(';')[0]
  if (!/^audio\/[a-z0-9.+-]+$/i.test(mime_type)) return false
  const item: Saved = { track_id: track.track_id, title, mime_type, blob: blob.slice(0, blob.size, mime_type), saved_at: Date.now() }
  return transact<boolean>(owner, true, false, (store, set) => {
    store.put(item, [owner, item.track_id])
    set(true)
  })
}

export async function getCachedAudio(id: string) {
  const owner = scope()
  if (!validTrackId(id)) return null
  return transact<Saved | null>(owner, false, null, (store, set) => {
    const read = store.get([owner, id])
    read.onsuccess = () => {
      const item = read.result as Saved | undefined
      if (item?.track_id === id && typeof item.title === 'string' && item.blob instanceof Blob &&
        item.blob.size && /^audio\//i.test(item.blob.type)) set(item)
    }
  })
}

export function listCachedAudioIds() {
  const owner = scope()
  return transact<string[]>(owner, false, [], (store, set) => {
    const read = store.getAllKeys(range(owner))
    read.onsuccess = () => set(read.result.map(k => Array.isArray(k) ? k[1] : null).filter(validTrackId))
  })
}

export async function removeCachedAudio(id: string) {
  const owner = scope()
  if (!validTrackId(id)) return false
  return transact<boolean>(owner, true, false, (store, set) => {
    store.delete([owner, id])
    set(true)
  })
}

export function forgetAudioSession() {
  const owner = scope()
  sessionStorage.removeItem(scopeKey)
  if (!owner) return
  try {
    const request = indexedDB.open('bilinote-mobile-audio-v1', 1)
    request.onupgradeneeded = () => request.transaction?.abort()
    request.onsuccess = () => {
      const db = request.result
      try { db.transaction('tracks', 'readwrite').objectStore('tracks').delete(range(owner)) }
      catch { /* namespace already detached */ } finally { db.close() }
    }
  } catch { /* storage unavailable */ }
}
