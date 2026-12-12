/*
 * MS ERP service worker.
 *
 * SECURITY: this worker caches ONLY public, non-personal static files that
 * are listed by an explicit allow-list below (hashed build assets, icons,
 * manifest, favicon and the HTML app shell). Everything else - API calls,
 * uploaded media, documents, receipts, any request carrying credentials -
 * is never intercepted and goes straight to the network as before.
 *
 * __BUILD_ID__ is replaced at build time (see vite.config.ts) so every
 * deployment produces a new worker, which purges the previous caches.
 */
const BUILD_ID = '__BUILD_ID__';
const CACHE_NAME = `ms-erp-static-${BUILD_ID}`;
const SHELL_URL = '/index.html';
const PRECACHE = [
  SHELL_URL,
  '/manifest.webmanifest',
  '/favicon.png',
  '/icons/icon-192.png',
  '/icons/icon-512.png',
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches
      .open(CACHE_NAME)
      .then((cache) => cache.addAll(PRECACHE.map((u) => new Request(u, { cache: 'reload' }))))
      .catch(() => undefined)
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys
            .filter((k) => k.startsWith('ms-erp-') && k !== CACHE_NAME)
            .map((k) => caches.delete(k))
        )
      )
      .then(() => self.clients.claim())
  );
});

// The page asks a waiting worker to take over when the user accepts an update.
self.addEventListener('message', (event) => {
  if (event.data && event.data.type === 'SKIP_WAITING') {
    self.skipWaiting();
  }
});

const isHashedAsset = (url) => url.pathname.startsWith('/assets/');
const isPublicStatic = (url) =>
  url.pathname.startsWith('/icons/') ||
  url.pathname === '/favicon.png' ||
  url.pathname === '/manifest.webmanifest';

const cacheable = (res) => res && res.ok && res.type === 'basic';

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;

  const url = new URL(req.url);
  // Cross-origin (fonts, external API hosts): never touch.
  if (url.origin !== self.location.origin) return;
  // Credentialed or data requests: never touch, never cache.
  if (
    req.headers.has('Authorization') ||
    url.pathname.includes('/api/') ||
    url.pathname.startsWith('/uploads/') ||
    url.pathname.startsWith('/Media/')
  ) {
    return;
  }

  // App navigation: always network-first so new deployments and server-side
  // session handling are seen immediately. The cached shell is used only
  // when the device is offline.
  if (req.mode === 'navigate') {
    event.respondWith(
      fetch(req)
        .then((res) => {
          if (cacheable(res) && url.pathname === '/') {
            const copy = res.clone();
            caches.open(CACHE_NAME).then((c) => c.put(SHELL_URL, copy));
          }
          return res;
        })
        .catch(() => caches.match(SHELL_URL).then((r) => r || Response.error()))
    );
    return;
  }

  // Content-hashed build output never changes for a given URL: cache-first.
  if (isHashedAsset(url)) {
    event.respondWith(
      caches.match(req).then(
        (cached) =>
          cached ||
          fetch(req).then((res) => {
            if (cacheable(res)) {
              const copy = res.clone();
              caches.open(CACHE_NAME).then((c) => c.put(req, copy));
            }
            return res;
          })
      )
    );
    return;
  }

  // Icons / manifest / favicon: stale-while-revalidate.
  if (isPublicStatic(url)) {
    event.respondWith(
      caches.match(req).then((cached) => {
        const network = fetch(req)
          .then((res) => {
            if (cacheable(res)) {
              const copy = res.clone();
              caches.open(CACHE_NAME).then((c) => c.put(req, copy));
            }
            return res;
          })
          .catch(() => cached);
        return cached || network;
      })
    );
  }
  // Anything else: not intercepted (browser default behaviour).
});
