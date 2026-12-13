const shellCache = 'bilinote-mobile-shell-090-1'
const files = ['/mobile.html', '/mobile-manifest.webmanifest', '/studio-icon.svg']
self.addEventListener('install', event => {
  event.waitUntil(caches.open(shellCache).then(cache => cache.addAll(files)))
})
self.addEventListener('activate', event => {
  event.waitUntil(caches.keys().then(keys => Promise.all(keys
    .filter(k => k.startsWith('bilinote-mobile-shell-') && k !== shellCache)
    .map(k => caches.delete(k)))).then(() => self.clients.claim()))
})
self.addEventListener('fetch', event => {
  const request = event.request
  const url = new URL(request.url)
  if (request.method !== 'GET' || url.origin !== self.location.origin || url.search || url.hash ||
      url.pathname.startsWith('/api/') || url.pathname.startsWith('/static/') ||
      request.headers.has('X-Companion-Token') || request.headers.has('Authorization') ||
      request.headers.has('X-Studio-Token') || request.headers.has('X-Extension-Token')) return
  if (!files.includes(url.pathname) && !/^\/assets\/[a-zA-Z0-9_-]+\.(js|css|svg)$/.test(url.pathname)) return
  event.respondWith((async () => {
    const cache = await caches.open(shellCache)
    try {
      const reply = await fetch(request, { redirect: 'error', credentials: 'omit' })
      if (reply.ok && reply.type === 'basic' && reply.url === url.href &&
          !reply.headers.has('Content-Range') && !/private/i.test(reply.headers.get('Cache-Control') || '') &&
          /^(?:text\/(?:javascript|html|css)|application\/(?:manifest\+json|json|javascript)|image\/svg\+xml)\b/i.test(reply.headers.get('Content-Type') || '')) {
        await cache.put(url.href, reply.clone()).catch(() => undefined)
      }
      return reply
    } catch {
      return (await cache.match(url.href)) || Response.error()
    }
  })())
})
