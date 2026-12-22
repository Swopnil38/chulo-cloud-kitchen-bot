/* Chulo web store service worker. Caches only the static shell (store CSS/JS, app icons,
   menu photos) so the app opens fast on a slow connection. Pages, the cart quote API, checkout
   and order tracking always go to the network: prices and order status are never stale. */
var CACHE = 'chulo-static-__VERSION__';
var STATIC = ['/static/store/', '/static/icons/', '/static/menu/'];

self.addEventListener('install', function (event) {
  event.waitUntil(caches.open(CACHE).then(function (cache) {
    return cache.addAll(['/static/icons/icon-192.png']);
  }).then(function () { return self.skipWaiting(); }));
});

self.addEventListener('activate', function (event) {
  event.waitUntil(caches.keys().then(function (keys) {
    return Promise.all(keys.filter(function (k) { return k.indexOf('chulo-static-') === 0 && k !== CACHE; })
      .map(function (k) { return caches.delete(k); }));
  }).then(function () { return self.clients.claim(); }));
});

self.addEventListener('fetch', function (event) {
  var req = event.request;
  if (req.method !== 'GET') return;
  var url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  var isStatic = STATIC.some(function (p) { return url.pathname.indexOf(p) === 0; });
  if (!isStatic) return;   // pages and APIs: straight to the network, never cached
  event.respondWith(caches.open(CACHE).then(function (cache) {
    return cache.match(req).then(function (hit) {
      if (hit) return hit;
      return fetch(req).then(function (res) {
        if (res.ok) cache.put(req, res.clone());
        return res;
      });
    });
  }));
});
