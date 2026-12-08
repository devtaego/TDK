/* 키바 시연 앱 오프라인 캐시. 화면 파일만 캐시하고 /v1 API·/health는 항상 네트워크로 보낸다 */
const CACHE = 'kiba-v7';
const FILES = ['./', './index.html', './kiba.png', './kiba-face.png', './kiba-wave.png', './kiba-talk.png', './kiba-say.png', './kiba-wave2.png', './kiba-bell.png', './kiba-hello.png', './icon-192.png', './icon-512.png', './manifest.webmanifest', './fonts/PretendardVariable.woff2'];
self.addEventListener('install', e => { e.waitUntil(caches.open(CACHE).then(c => c.addAll(FILES)).then(() => self.skipWaiting())); });
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener('fetch', e => {
  const u = new URL(e.request.url);
  if (e.request.method !== 'GET' || u.origin !== location.origin || !u.pathname.startsWith(new URL('./', self.registration.scope).pathname)) return;
  // 화면은 네트워크 우선(새 버전 반영), 끊기면 캐시
  e.respondWith(fetch(e.request).then(r => { const c = r.clone(); caches.open(CACHE).then(x => x.put(e.request, c)); return r; })
    .catch(() => caches.match(e.request, { ignoreSearch: true })));
});
