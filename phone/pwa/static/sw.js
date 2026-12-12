/* 음성 PWA 서비스워커 — 네트워크 우선, 실패할 때만 캐시.
   API(/api/)는 절대 캐시하지 않는다(오래된 답변이 되살아나는 것을 막는다). */
const CACHE = "michel-voice-v77";
const SHELL = ["./", "manifest.json", "icon-192.png"];   // index.html은 캐시하지 않는다(서버 패치가 즉시 반영돼야 함)

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).catch(() => {}).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(
    // 우리 셸 캐시(michel-voice-*)만 정리한다. 전체를 지우면 transformers.js의
    // 모델 캐시(394MB)가 함께 날아가 폰이 모델을 처음부터 다시 받는다.
    caches.keys().then((ks) => Promise.all(
      ks.filter((k) => k.startsWith("michel-voice-") && k !== CACHE)
        .map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (e) => {
  const req = e.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.pathname.includes("/api/")) return;          // API는 손대지 않는다
  // 모델(수십 MB)·wasm은 브라우저 HTTP 캐시에 맡긴다(서비스워커 캐시에 중복 저장하지 않는다)
  if (url.pathname.includes("/models/") || url.pathname.includes("/vendor/")) return;
  e.respondWith(
    fetch(req)
      .then((r) => {
        const copy = r.clone();
        caches.open(CACHE).then((c) => c.put(req, copy)).catch(() => {});
        return r;
      })
      .catch(() => caches.match(req))
  );
});
