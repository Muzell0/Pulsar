// Keeps the app shell available so Pulsar opens instantly from the home screen.
// Music and API calls always go to the network (the server is the source of truth).
const SHELL = "pulsar-shell-v23";
const FILES = [
  "./", "index.html", "styles.css", "manifest.webmanifest", "icon.svg",
  "js/main.js", "js/api.js", "js/engine.js", "js/ui.js", "js/store.js", "js/views.js", "js/library.js", "js/panels.js", "js/video.js", "js/theme.js", "js/customize.js", "js/syncui.js", "js/tint.js", "js/loudness.js", "js/eq.js", "js/crossfade.js", "fonts/figtree.woff2",
  "fonts/unbounded.woff2", "fonts/instrument-sans.woff2", "icons/icon-192.png",
];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(SHELL).then((c) => c.addAll(FILES)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== SHELL).map((k) => caches.delete(k)))).then(() => self.clients.claim()));
});

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.pathname.startsWith("/api/")) return;
  // Network first so updates show up right away; fall back to the cached shell.
  e.respondWith(
    fetch(e.request)
      .then((res) => {
        if (res.ok && url.origin === location.origin) {
          const copy = res.clone();
          caches.open(SHELL).then((c) => c.put(e.request, copy));
        }
        return res;
      })
      .catch(() => caches.match(e.request).then((hit) => hit || caches.match("index.html")))
  );
});
