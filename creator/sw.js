/* Sur Shoroni Creator service worker.
   Strategy: network-first for pages so updates always arrive.
   Only the app shell (page, manifest, icons) is cached, and only as an
   offline fallback. Supabase Auth/API calls and YouTube/Facebook embeds
   are NEVER cached: songs need the internet and must not appear to play
   offline. */
var CACHE = 'sur-shoroni-creator-shell-v4';
var CACHE_PREFIX = 'sur-shoroni-creator-shell-';
var SHELL = [
  './',
  './index.html',
  './manifest.webmanifest',
  './icons/icon-192.png',
  './icons/icon-512.png',
  './icons/icon-maskable-512.png',
  './icons/apple-touch-icon.png'
];

self.addEventListener('install', function (event) {
  event.waitUntil(
    caches.open(CACHE).then(function (cache) {
      /* Cache each shell file on its own: one failed file must never
         fail the whole service-worker install, because without an
         active worker Chrome never offers "Install app". */
      return Promise.all(SHELL.map(function (url) {
        return cache.add(url).catch(function () { return null; });
      }));
    }).then(function () { return self.skipWaiting(); })
  );
});

self.addEventListener('activate', function (event) {
  event.waitUntil(
    caches.keys().then(function (keys) {
      /* Delete only this app's older shell caches. The main Sur Shoroni
         app shares this origin; wiping every cache would erase its
         shell too and break its install. */
      return Promise.all(keys.map(function (key) {
        return (key.indexOf(CACHE_PREFIX) === 0 && key !== CACHE)
          ? caches.delete(key) : null;
      }));
    }).then(function () { return self.clients.claim(); })
  );
});

/* The page asks a waiting worker to take over immediately so a stale
   cached shell cannot keep a dead install button. */
self.addEventListener('message', function (event) {
  if (event.data && event.data.type === 'SKIP_WAITING') {
    self.skipWaiting();
  }
});

self.addEventListener('fetch', function (event) {
  var request = event.request;
  if (request.method !== 'GET') return;

  var url = new URL(request.url);

  /* Never touch other origins: Supabase Auth/API, YouTube and Facebook
     embeds, Brevo, analytics — always straight to the network. */
  if (url.origin !== self.location.origin) return;

  /* Page navigations: network-first so the newest build always loads;
     fall back to the cached shell only when truly offline. */
  if (request.mode === 'navigate') {
    event.respondWith(
      fetch(request).then(function (response) {
        var copy = response.clone();
        caches.open(CACHE).then(function (cache) {
          cache.put('./index.html', copy);
        });
        return response;
      }).catch(function () {
        return caches.match('./index.html');
      })
    );
    return;
  }

  /* Same-origin shell files (manifest, icons, sw.js): cache-first,
     refreshed in the background. */
  event.respondWith(
    caches.match(request).then(function (cached) {
      var network = fetch(request).then(function (response) {
        if (response && response.ok) {
          var copy = response.clone();
          caches.open(CACHE).then(function (cache) {
            cache.put(request, copy);
          });
        }
        return response;
      }).catch(function () { return cached; });
      return cached || network;
    })
  );
});
