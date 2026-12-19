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


/* ================= إشعارات الجهاز (Web Push) =================
   بتوصل حتى لو الموقع/المتصفح مقفول. لو الموقع مفتوح قدّامك بنسيبه يعرض التوست والصوت بنفسه. */
self.addEventListener('push', function (e) {
  var d = {};
  try { d = e.data ? e.data.json() : {}; } catch (x) { d = { body: e.data ? e.data.text() : '' }; }
  var title = d.title || 'اطلب القنطرة';
  e.waitUntil(self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(function (cs) {
    cs.forEach(function (c) { try { c.postMessage({ type: 'push', data: d }); } catch (x) {} });   // الصفحة المفتوحة تشغّل صوتها
    var seen = cs.some(function (c) { return c.visibilityState === 'visible' && c.focused; });
    if (seen) return;   // المستخدم قدّام الصفحة: التوست والصوت كفاية
    return self.registration.showNotification(title, {
      body: d.body || '',
      icon: '/static/img/icon-192.png',
      badge: '/static/img/badge-96.png',
      tag: d.tag || 'atlob',
      renotify: true,                 // نفس المحادثة: كل رسالة جديدة تنبّه تاني (بصوت واهتزاز)
      vibrate: [200, 100, 200],
      silent: false,                  // صوت الجهاز الافتراضي للإشعارات
      dir: 'rtl', lang: 'ar',
      timestamp: Date.now(),
      data: { url: d.url || '/' }
    });
  }));
});

self.addEventListener('notificationclick', function (e) {
  e.notification.close();
  var url = (e.notification.data && e.notification.data.url) || '/';
  if (url.charAt(0) !== '/' || url.charAt(1) === '/') url = '/';   // نفس الموقع بس
  e.waitUntil(self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(function (cs) {
    for (var i = 0; i < cs.length; i++) {
      var c = cs[i];
      if ('focus' in c) return c.focus().then(function (w) { return ('navigate' in w) ? w.navigate(url) : w; });
    }
    return self.clients.openWindow(url);
  }));
});
