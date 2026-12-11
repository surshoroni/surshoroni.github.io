/* Sur Shoroni service worker (web parity v9).
   Strategy: network-first for pages so updates always arrive.
   Only the app shell (page, manifest, icons) is cached, and only as an
   offline fallback. Supabase Auth/API calls and YouTube/Facebook embeds
   are NEVER cached: songs need the internet and must not appear to play
   offline.

   Notifications: while the PWA is installed/open the page runs the
   ~3h Sur Shoroni AI checks; Periodic Background Sync (where the
   browser offers it) can also wake this worker every few hours.
   Honest limit: with the browser fully closed and no push server
   (free GitHub Pages hosting) pop-ups cannot fire — there is no
   server to wake the browser. The native Android app covers the
   always-on case. */
var CACHE = 'sur-shoroni-shell-v9';
var CACHE_PREFIX = 'sur-shoroni-shell-';
var STATE_CACHE = 'sur-shoroni-state-v1';
var SHELL = [
  './',
  './index.html',
  './manifest.webmanifest',
  './icons/icon-192.png',
  './icons/icon-512.png',
  './icons/icon-maskable-512.png',
  './icons/apple-touch-icon.png',
  './privacy.html',
  './delete-account.html',
  './version.json',
  './guard-lists.json'
];
var SB = 'https://yrxyylgmocryszxdvsmq.supabase.co';
var KEY = 'sb_publishable_Y7GFD8dQ9TL3guPFccaaYw_bjZPS-GX';

self.addEventListener('install', function (event) {
  event.waitUntil(
    caches.open(CACHE).then(function (cache) {
      /* Cache each shell file individually: one missing file must never
         fail the whole install (that silently removes Chrome's
         install offer). */
      return Promise.all(SHELL.map(function (url) {
        return cache.add(url).catch(function () { return null; });
      }));
    }).then(function () { return self.skipWaiting(); })
  );
});

self.addEventListener('activate', function (event) {
  event.waitUntil(
    caches.keys().then(function (keys) {
      /* Delete only this app's older shell caches. The Creator app
         shares this origin; wiping every cache would erase its shell
         too and break its install. */
      return Promise.all(keys.map(function (key) {
        return (key.indexOf(CACHE_PREFIX) === 0 && key !== CACHE)
          ? caches.delete(key) : null;
      }));
    }).then(function () { return self.clients.claim(); })
  );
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

/* The page posts its notification state (toggle, signed-out, last
   pop-up time, follows) so background wakes respect the same rules. */
self.addEventListener('message', function (event) {
  var data = event.data || {};
  if (data.type === 'SP_SKIP_WAITING') self.skipWaiting();
  if (data.type === 'SP_STATE') {
    event.waitUntil(
      caches.open(STATE_CACHE).then(function (cache) {
        return cache.put('./sp-state.json', new Response(JSON.stringify(data.state || {}), { headers: { 'Content-Type': 'application/json' } }));
      }).catch(function () {})
    );
  }
});

function readState() {
  return caches.open(STATE_CACHE).then(function (cache) {
    return cache.match('./sp-state.json');
  }).then(function (res) {
    return res ? res.json() : {};
  }).catch(function () { return {}; });
}

function auHash(str) {
  var h = 0, s = String(str || '');
  for (var i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) | 0;
  return 'au' + Math.abs(h).toString(36);
}

/* ~3h AI pick (ReminderAI mirror, simplified): newest approved
   songs, verified creators boosted (+10), followed channels +6.
   Never fires when a page is visible (the page handles it), when
   the toggle is off, after an explicit logout, or inside the
   30-minute minimum gap. */
function aiPickAndNotify() {
  return readState().then(function (state) {
    var now = Date.now();
    if (state.toggleOff) return null;
    if (state.signedOut) return null;
    if (state.lastAny && now - state.lastAny < 30 * 60 * 1000) return null;
    if (state.lastAny && now - state.lastAny < 3 * 60 * 60 * 1000 && !state.hasFresh) return null;
    return self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(function (clientsList) {
      var visible = clientsList.some(function (c) { return c.visibilityState === 'visible'; });
      if (visible) return null;
      var headers = { apikey: KEY, Authorization: 'Bearer ' + KEY };
      return fetch(SB + '/rest/v1/posts?select=title,singer,submitter_name,audio_url,created_at&status=eq.approved&order=created_at.desc&limit=30', { headers: headers })
        .then(function (res) { return res.ok ? res.json() : []; })
        .then(function (posts) {
          if (!posts.length) return null;
          return fetch(SB + '/rest/v1/profiles_public?select=name,handle,verified&limit=1000', { headers: headers })
            .then(function (r) { return r.ok ? r.json() : []; })
            .catch(function () { return []; })
            .then(function (profs) {
              var verifiedNames = {};
              profs.forEach(function (p) {
                if (p.verified) {
                  verifiedNames[String(p.name || '').toLowerCase()] = true;
                  verifiedNames[String(p.handle || '').toLowerCase()] = true;
                }
              });
              var follows = state.follows || {};
              var scored = posts.map(function (p, i) {
                var score = posts.length - i;
                var singer = String(p.singer || p.submitter_name || '').toLowerCase();
                if (verifiedNames[singer]) score += 10;
                if (follows[singer]) score += 6;
                return { p: p, score: score };
              }).sort(function (a, b) { return b.score - a.score; });
              var pick = scored[0].p;
              var key = auHash(pick.audio_url || pick.title);
              return self.registration.showNotification('Sur Shoroni AI picked this for you', {
                body: '“' + pick.title + '” by ' + (pick.singer || pick.submitter_name || 'Sur Shoroni'),
                icon: 'icons/icon-192.png',
                badge: 'icons/icon-192.png',
                tag: 'sur-shoroni-ai',
                data: { url: './?song=' + encodeURIComponent(key) }
              }).then(function () {
                state.lastAny = now;
                return caches.open(STATE_CACHE).then(function (cache) {
                  return cache.put('./sp-state.json', new Response(JSON.stringify(state), { headers: { 'Content-Type': 'application/json' } }));
                });
              });
            });
        });
    });
  }).catch(function () {});
}

self.addEventListener('periodicsync', function (event) {
  if (event.tag === 'sur-shoroni-ai') event.waitUntil(aiPickAndNotify());
});
self.addEventListener('sync', function (event) {
  if (event.tag === 'sur-shoroni-check') event.waitUntil(aiPickAndNotify());
});

/* No push server exists on free hosting; if a push ever arrives
   (future server), show it rather than dropping it silently. */
self.addEventListener('push', function (event) {
  var payload = { title: 'Sur Shoroni', body: 'New songs are waiting for you.', url: './' };
  try { if (event.data) payload = Object.assign(payload, event.data.json()); } catch (e) {}
  event.waitUntil(self.registration.showNotification(payload.title, {
    body: payload.body, icon: 'icons/icon-192.png', badge: 'icons/icon-192.png',
    data: { url: payload.url }
  }));
});

self.addEventListener('notificationclick', function (event) {
  event.notification.close();
  var target = (event.notification.data && event.notification.data.url) || './';
  event.waitUntil(
    self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(function (clientsList) {
      for (var i = 0; i < clientsList.length; i++) {
        var client = clientsList[i];
        if ('focus' in client) {
          if (client.navigate) client.navigate(target).catch(function () {});
          return client.focus();
        }
      }
      return self.clients.openWindow(target);
    })
  );
});
