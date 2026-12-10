// SACCO Member Portal -- service worker (Phase 8.5a).
//
// 8.5a scope: installability + app-shell cache. Caches /portal/login
// and the PWA assets on install. Network-first for all navigations
// and data; cache fallback when offline. API responses are never
// cached (PII-bearing and quickly stale).
//
// 8.5b adds IndexedDB queue capture for POST /portal/api/loans when
// offline; 8.5c drains the queue on the `online` event. Bump
// CACHE_VERSION on every SW change to force cache invalidation.

const CACHE_VERSION = 'sacco-portal-v1';
const SHELL = [
  '/portal/login',
  '/portal/manifest.json',
  '/portal/static/icon-192.png',
  '/portal/static/icon-512.png',
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_VERSION)
      .then((cache) => cache.addAll(SHELL))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) =>
        Promise.all(
          keys.filter((k) => k !== CACHE_VERSION).map((k) => caches.delete(k))
        )
      )
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (event) => {
  const url = new URL(event.request.url);

  // Never cache API responses. Network-only.
  if (url.pathname.startsWith('/portal/api/')) {
    return;
  }

  // Network-first. Cache fallback when offline.
  event.respondWith(
    fetch(event.request)
      .then((response) => {
        if (event.request.method === 'GET' && response.ok) {
          const clone = response.clone();
          caches.open(CACHE_VERSION).then((cache) => cache.put(event.request, clone));
        }
        return response;
      })
      .catch(() => caches.match(event.request).then((r) => r || Response.error()))
  );
});
