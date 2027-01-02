// Keeps the app shell available so Pulsar opens instantly from the home screen.
// Music and API calls always go to the network (the server is the source of truth).
const SHELL = "pulsar-shell-v38";
const SONGS = "pulsar-songs";  // songs saved on this phone (js/pocket.js): never thrown away here
const FILES = [
  "./", "index.html", "styles.css", "manifest.webmanifest", "icon.svg",
  "js/main.js", "js/api.js", "js/trace.js", "js/later.js", "js/drop.js", "js/pace.js", "js/debug.js", "js/safe.js", "js/checkup.js", "js/sift.js", "js/lore.js", "js/geo.js", "js/games.js", "js/lines.js", "js/flow.js", "js/shape.js", "js/scout.js", "js/quiz.js", "js/worlds.js", "js/desk.js", "js/cards.js", "js/run.js", "js/ears.js", "js/day.js", "js/meaning.js", "js/booklet.js", "js/blind.js", "js/pad.js", "js/sharein.js", "card.html", "js/hey.js", "js/gamepad.js", "js/looks.js", "js/coverflow.js", "js/records.js", "js/charts.js", "js/gifts.js", "js/clip.js", "list.html", "js/calm.js", "js/ambient.js", "js/watch.js", "js/home.js", "world.json", "more.css", "js/answer.js", "js/around.js", "js/phone.js", "js/assist.js", "js/plugins.js", "panel.html", "panel.css", "js/fingerprint.js", "js/pocket.js", "js/pocketpage.js", "pocket.html", "pocket.css", "js/tv.js", "tv.html", "tv.css", "js/engine.js", "js/ui.js", "js/store.js", "js/views.js", "js/library.js", "js/panels.js", "js/video.js", "js/theme.js", "js/customize.js", "js/syncui.js", "js/shelves.js", "js/swipe.js", "js/touch.js", "js/tune.js", "js/marks.js", "js/titles.js", "js/past.js", "js/find.js", "js/tidy.js", "js/equalizer.js", "js/mood.js", "js/karaoke.js", "js/timing.js", "js/scenes.js", "js/gadgets.js", "js/float.js", "js/speakers.js", "js/layout.js", "js/access.js", "js/origins.js", "js/guess.js", "js/guests.js", "js/together.js", "js/spoken.js", "js/party.js", "party.html", "party.css", "js/places.js", "js/scrobble.js", "js/floats.js", "float.html", "float.css", "js/vinyl.js", "gadgets.css", "js/story.js", "js/pc.js", "js/command.js", "js/car.js", "js/tour.js", "js/mini.js", "mini.html", "mini.css", "js/sound.js", "js/listview.js", "js/nowlyrics.js", "js/stage.js", "js/players.js", "js/shore.js", "js/cinema.js", "js/aura.js", "cinema.css", "fonts/instrument-serif-italic.woff2", "fonts/caveat.woff2", "js/shell.js", "js/nowpage.js", "js/wave.js", "js/offline.js", "js/account.js", "js/you.js", "js/people.js", "js/circles.js", "js/words.js", "js/credits.js", "js/dress.js", "js/wall.js", "wall.html", "wall.css", "js/window.js", "js/platforms.js", "js/connect.js", "designs/spotify.css", "designs/pandora.css", "designs/applemusic.css", "designs/tidal.css", "designs/amazon.css", "designs/deezer.css", "designs/ytmusic.css", "designs/soundcloud.css", "js/designs.js", "js/select.js", "js/tint.js", "js/motion.js", "polish.css", "extras.css", "js/loudness.js", "js/eq.js", "js/crossfade.js", "fonts/figtree.woff2",
  "fonts/unbounded.woff2", "fonts/instrument-sans.woff2", "icons/icon-192.png",
];

// What breaks in here is written down through an open window (js/trace.js, Settings > Debugging).
const broke = async (e) => (await self.clients.matchAll({ type: "window", includeUncontrolled: true }))[0]?.postMessage({ trace: String(e?.message ?? e).slice(0, 300), stack: String(e?.stack ?? "").slice(0, 2000) });
self.addEventListener("error", (e) => broke(e.error ?? e));
self.addEventListener("unhandledrejection", (e) => broke(e.reason));

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(SHELL).then((c) => c.addAll(FILES.map((f) => new Request(f, { cache: "reload" })))).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil((async () => {
    const old = (await caches.keys()).filter((k) => k !== SHELL && k !== SONGS);
    await Promise.all(old.map((k) => caches.delete(k)));
    await self.clients.claim();
    if (!old.length) return;  // first time here: nothing out of date on screen
    // Pulsar was just updated and this window may have opened with the version before it:
    // open it again. (?v makes it a real load; the same address with a # wouldn't be.)
    for (const c of await self.clients.matchAll({ type: "window" })) {
      const url = new URL(c.url);
      url.searchParams.set("v", SHELL.split("-v")[1]);
      // Not awaited: the new page asks this worker for its files, and it only answers once
      // this activate handler is done. Waiting here would freeze both.
      c.navigate(url.href).catch(() => {});
    }
  })());
});

// Files with a version in their address (pulsar/shell.py) never change, so the kept one is always right.
const STAMPED = /^(.*\/)v\/([0-9a-f]{12})\/(.+)$/;
let stamp = "";
async function stamped(req, [, base, now, name]) {
  const c = await caches.open(SHELL), hit = await c.match(req);
  if (hit) return hit;
  const spare = () => caches.match(base + name);  // the copy from when this version was installed
  const network = fetch(req).then(async (res) => {
    if (!res.ok || !/immutable/.test(res.headers.get("cache-control") ?? "")) return res;
    await c.put(req, res.clone());
    if (stamp !== now) {
      stamp = now;
      for (const k of await c.keys()) { const m = new URL(k.url).pathname.match(STAMPED); if (m && m[2] !== now) await c.delete(k); }
    }
    return res;
  });
  const patience = new Promise((ok) => setTimeout(ok, 4000)).then(spare).then((x) => x ?? network);
  return Promise.race([network.catch(async () => (await spare()) ?? Response.error()), patience]);
}

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.pathname.startsWith("/api/")) return;
  const m = url.origin === location.origin && url.pathname.match(STAMPED);
  if (m) return e.respondWith(stamped(e.request, m));
  // Network first so updates show up right away; fall back to the cached shell.
  const network = fetch(e.request, url.origin === location.origin && e.request.mode !== "navigate" ? { cache: "no-cache" } : undefined)
    .then((res) => {
      if (res.ok && url.origin === location.origin) {
        const copy = res.clone();
        caches.open(SHELL).then((c) => c.put(e.request, copy));
      }
      return res;
    });
  const kept = () => caches.match(e.request).then((hit) => hit || (e.request.mode === "navigate" ? caches.match(url.pathname, { ignoreSearch: true }).then((h) => h || caches.match("index.html")) : undefined));
  // Out of reach can also mean no answer at all: after a few seconds the kept one will do.
  const patience = new Promise((ok) => setTimeout(ok, 4000)).then(kept).then((hit) => hit ?? network);
  e.respondWith(Promise.race([network.catch(async () => (await kept()) ?? Response.error()), patience]));
});

// ---------- notifications (pulsar/push.py) ----------
self.addEventListener("push", (e) => {
  let d = {};
  try { d = e.data.json(); } catch {}
  e.waitUntil(self.registration.showNotification(d.title || "Pulsar", { body: d.body || "", tag: d.tag, icon: "icons/icon-192.png", data: { url: d.url || "#/home" } }));
});
self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const go = String(e.notification.data?.url || "#/home");
  e.waitUntil((async () => {
    const open = (await self.clients.matchAll({ type: "window" })).find((c) => new URL(c.url).pathname.match(/\/(index\.html)?$/));
    if (!open) return self.clients.openWindow(`./${go.startsWith("#") ? go : "#/home"}`);
    open.postMessage({ go });
    return open.focus();
  })());
});
