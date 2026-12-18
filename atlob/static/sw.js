/* كاش الصور والملفات الثابتة على جهاز العميل/المتجر.
   - الصور (/media/products و /media/stores) والملفات (/static): بتتحمّل مرة وبعدها من الجهاز مباشرة.
   - مابيلمسش الصفحات ولا الطلبات ولا الرصيد ولا صور التحويل (دي دايماً من السيرفر). */
var IMG = 'atlob-img-v1', ASSETS = 'atlob-assets-v1', MAX_IMG = 300, MAX_ASSETS = 40;

self.addEventListener('install', function () { self.skipWaiting(); });
self.addEventListener('activate', function (e) {
  e.waitUntil(caches.keys().then(function (keys) {
    return Promise.all(keys.filter(function (k) { return k !== IMG && k !== ASSETS; }).map(function (k) { return caches.delete(k); }));
  }).then(function () { return self.clients.claim(); }));
});

function trim(cache, max) {
  return cache.keys().then(function (keys) {
    return keys.length > max ? Promise.all(keys.slice(0, keys.length - max).map(function (k) { return cache.delete(k); })) : null;
  });
}

function cacheFirst(req, name, max) {
  return caches.open(name).then(function (cache) {
    return cache.match(req, { ignoreVary: true }).then(function (hit) {
      if (hit) return hit;
      return fetch(req).then(function (res) {
        if (res && res.status === 200 && res.type === 'basic') {
          cache.put(req, res.clone()).then(function () { return trim(cache, max); });
        }
        return res;
      });
    });
  });
}

self.addEventListener('fetch', function (e) {
  var r = e.request;
  if (r.method !== 'GET' || r.headers.has('range')) return;
  var u = new URL(r.url);
  if (u.origin !== self.location.origin) return;
  if (/^\/media\/(products|stores)\/[0-9a-f]{32}\.jpg$/.test(u.pathname)) return e.respondWith(cacheFirst(r, IMG, MAX_IMG));
  if (u.pathname.indexOf('/static/') === 0 && u.search.indexOf('v=') !== -1) return e.respondWith(cacheFirst(r, ASSETS, MAX_ASSETS));  // ?v=<وقت التعديل> بيخلي أي تعديل يتحمّل
});
