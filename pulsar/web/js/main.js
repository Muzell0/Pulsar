// Pulsar app shell: live player state, the bar, now playing + queue, menus,
// routing, keyboard and media keys.

import { curve } from "./loudness.js";
import { api, post, clientId, connectEvents, setToken, streamUrl, getToken, ApiError } from "./api.js";
import { Engine } from "./engine.js";
import { $, $$, esc, artists, art, pic, clock, coverHTML, toast, notice, undoToast, attempt, openMenu, ask, copyText, plural } from "./ui.js";
import * as store from "./store.js";
import * as safe from "./safe.js";
import * as views from "./views.js";
import { createMenu } from "./library.js";
import { look, motion as moves, rememberThemes, playingFrom } from "./theme.js";
import "./panels.js";
import * as video from "./video.js";
import { rememberBack } from "./syncui.js";
import { tintOf } from "./tint.js";
import * as motion from "./motion.js";
import * as nowlyrics from "./nowlyrics.js";
import * as stage from "./stage.js";
import * as aura from "./aura.js";
import * as wave from "./wave.js";
import * as speakers from "./speakers.js";
import * as access from "./access.js";
import "./layout.js";
import * as origins from "./origins.js";
import * as guests from "./guests.js";
import * as places from "./places.js";
import "./designs.js";
import { shell, markTab } from "./shell.js";
import * as nowpage from "./nowpage.js";
import * as account from "./account.js";
import * as you from "./you.js";
import * as people from "./people.js";
import { credits } from "./credits.js";
import "./dress.js";
import * as connect from "./connect.js";
import "./window.js";
import * as around from "./around.js";
import * as phone from "./phone.js";
import * as assist from "./assist.js";
import * as plugins from "./plugins.js";
import * as platforms from "./platforms.js";
import * as touch from "./touch.js";
import { buzz } from "./swipe.js";
import * as tune from "./tune.js";
import * as spoken from "./spoken.js";
import * as marks from "./marks.js";
import * as find from "./find.js";
import { dropZone } from "./drop.js";
import { keepAll, setup, use } from "./later.js";
import * as mood from "./mood.js";
import * as timing from "./timing.js";
import * as pc from "./pc.js";
import * as command from "./command.js";
import * as car from "./car.js";
import * as tour from "./tour.js";
import * as trace from "./trace.js";
import * as sift from "./sift.js";
import * as lore from "./lore.js";
import * as calm from "./calm.js";
import * as flow from "./flow.js";
import * as shape from "./shape.js";
import * as ambient from "./ambient.js";
import * as watch from "./watch.js";
import * as desk from "./desk.js";
import * as gamepad from "./gamepad.js";
import * as day from "./day.js";
import * as ears from "./ears.js";
import * as sharein from "./sharein.js";
import { menu as designMenu } from "./designs.js";

// A theme you saved may have been changed on another device: pick up its new colors.
if (look().theme.startsWith("mine:")) api("/api/themes").then((r) => rememberThemes(r.themes)).catch(() => {});

const app = $(".app");
const audio = $("#audio");
rememberBack();  // opened from another PC (sync.py): remember the way back

let state = null;      // last full player state from the server
let stateAt = 0;       // when it arrived (to animate remote progress)
let seeking = false;

const isOutput = () => state?.output?.id === clientId;

// ---------- actions every page uses ----------
// start: which song first; null = from the top (a random song when shuffle is on).
// opts.shuffle: true/false also turns shuffle on or off (the Shuffle play button).
// When this replaced a queue you'd built up, a message offers to bring it back (message: what to say).
// What the page on screen is, so Recents can say which playlist or album songs were played from.
const PLAYED_FROM = ["playlist", "smart", "album", "artist", "mix", "ytplaylist", "liked", "local", "downloads", "folder", "podcast", "book"];
function pageSource() {
  const title = PLAYED_FROM.includes(shownPage?.split("/")[0]) && $("#main .hero h1")?.textContent.trim();
  return title ? { href: `#/${shownPage}`, title, kind: $("#main .hero-kind")?.textContent.trim() ?? "" } : null;
}

async function play(tracks, start = 0, opts = {}, message = "") {
  if (!tracks?.length) return;
  if (start !== null && tracks[start]?.blocked) { if (!desk.warn(tracks, start, () => play(tracks, start, opts, message))) toast(tracks[start].blocked); return; }
  opts = { source: pageSource(), ...opts };
  if (tracks.some((t) => t.lookup)) {  // some are only names from another app's history
    const got = await store.withNames(tracks, start, opts.shuffle ?? state?.shuffle);
    if (!got) return;
    ({ tracks, start } = got);
    if (got.later.length) {
      opts.later = got.later;
      message = `${message ? `${message}. ` : ""}Looking up ${plural(got.later.length, "more song")}`;
    }
  }
  const r = await attempt(() => post("/api/player/play", { tracks: tracks.map(store.clean), start, ...opts }));
  if (r?.undo) undoToast(message || "Playing a new list. Undo brings back your old queue.", r.undo);
  else if (r && message) toast(message);
  return r;
}

async function radio(t) {
  if (t.source !== "youtube") return toast("Radio works for YouTube songs");
  const data = await attempt(() => api(`/api/radio/${encodeURIComponent(t.id)}?title=${encodeURIComponent(t.title)}&artist=${encodeURIComponent((t.artists ?? [])[0] ?? "")}`));
  if (!data) return;
  await play([t, ...store.absorb(data.tracks)], 0, { source: null }, `Radio started from ${t.title}`);
}

// Keep a song, or everything by an artist, out of radio (Settings lists them to take back).
async function hideFromRadio(kind, key, label) {
  const r = await attempt(() => api("/api/radio-hidden", { method: "PUT", body: { kind, key, label } }));
  if (r) undoToast(`Radio won't play ${label} anymore`, r.undo);
}

// Thumbs down (the designs that have it): out of radio, and on to the next song.
async function dislike() {
  const t = state?.current;
  if (!t) return;
  await hideFromRadio("song", t.id, `${t.title} (${artists(t)})`);
  controls.next();
}
$$(".dislike").forEach((b) => b.addEventListener("click", dislike));

// next: right after the song playing (Play next), otherwise at the end of the queue.
async function enqueue(t, next = false) {
  t = await store.real(t);
  if (!t) return;
  return attempt(async () => {
    await post(next ? "/api/player/next-up" : "/api/player/add", { tracks: [store.clean(t)] });
    toast(next ? `${t.title} plays next` : `Added ${t.title} to the queue`);
  });
}

function trackMenu(anchor, t, { at, extra = [] } = {}) {
  if (!t) return;
  const isSaved = store.saved.has(t.id);
  const items = [
    { text: "Play next", icon: "i-next", run: () => enqueue(t, true) },
    { text: "Add to queue", icon: "i-plus", run: () => enqueue(t) },
    { text: "Add to playlist", icon: "i-library", sub: () => store.playlistMenu([t]) },
    ...(t.spoken || t.lookup ? [] : [{ text: "Where does this go?", icon: "i-compass", run: () => shape.where(t) }]),
    ...sift.songRows(t, state),
    ...(t.spoken ? [] : [{ text: store.liked.has(t.id) ? "Remove from Liked Songs" : "Save to Liked Songs", icon: "i-heart", run: () => store.toggleLike(t) }]),
    ...(t.source !== "local" ? [isSaved
      ? { text: "Remove download", icon: "i-down-done", run: () => store.removeDownload(t) }
      : { text: "Download", icon: "i-down", run: () => store.download([t]) }] : []),
    { sep: true },
    ...(t.source === "youtube" ? [{ text: "Start radio", icon: "i-radio", run: () => radio(t) },
      { text: "Radio options", icon: "i-tune", sub: () => [
        { text: "Tune the radio", icon: "i-tune", run: mood.tuneRadio }, { sep: true }, { label: "Keep out of radio" },
        { text: `This song: ${t.title}`, run: () => hideFromRadio("song", t.id, `${t.title} (${artists(t)})`) },
        ...(t.artists ?? []).slice(0, 3).map((a) => ({ text: `Everything by ${a}`, run: () => hideFromRadio("artist", a, a) })),
      ] }] : []),
    ...(!t.spoken && !t.lookup ? [{ text: "Path to another song", icon: "i-link", run: () => flow.pathFrom(t) }] : []),
    ...(t.artist_id ? [{ text: "Go to artist", icon: "i-person", run: () => (location.hash = `#/artist/${t.artist_id}`) }] : []),
    ...(t.album_id ? [{ text: "Go to album", icon: "i-disc", run: () => (location.hash = `#/album/${t.album_id}`) }] : []),
    ...(t.spoken ? spoken.trackRows(t) : [{ text: "Tags, stars and note", icon: "i-tag", run: () => marks.edit(t) },
    { text: "About this song", icon: "i-info", sub: () => [
      { text: "The story of this song", icon: "i-book", run: () => lore.open(t) },
      { text: "Credits", icon: "i-people", run: () => credits(t) },
      { text: "Samples and covers", icon: "i-link", run: () => origins.kin(t) },
      { text: "Why this song?", icon: "i-info", run: () => find.why(t) },
      ...(t.lookup ? [] : [{ text: "Find a better copy", icon: "i-repeat", run: () => use("tidy", (m) => m.copies(t)) }]),
      ...(t.lookup ? [] : [{ text: "Fix its details", icon: "i-paint", run: () => shape.fix(t) }]),
      { text: "Dates", icon: "i-clock", run: () => platforms.songDates(anchor, t, at) },
      { text: "Where it starts and ends", icon: "i-cut", run: () => tune.songEnds(t) },
      { text: "Sound format", icon: "i-tune", run: () => tune.hearing(t) },
    ] }, ...spoken.bookRow(t)]),
    ...(!t.spoken && people.sendMenu(t).length ? [{ text: "Send to a friend", icon: "i-send", sub: () => people.sendMenu(t) }] : []),
    ...(!t.spoken ? [{ text: "Clip for a story", icon: "i-image", run: () => use("clip", (m) => m.open(t, state?.current?.id === t.id ? currentPosition() : 0)) }] : []),
    ...(t.spoken ? [] : desk.songRow(t)),
    ...(t.url ? [{ text: "Copy link", icon: "i-link", run: () => copyText(t.url, "Link copied") }] : []),
    ...(extra.length ? [{ sep: true }, ...extra] : []),
  ];
  openMenu(anchor, items, at, t);
}

views.init({
  play, radio, trackMenu, enqueue,
  menu: openMenu,
  currentId: () => state?.current?.id,
  isPlaying: () => !!state?.playing,
  toggle: () => controls.play(),
  current: () => state?.current,
  position: () => currentPosition(),
  seek: (seconds) => attempt(() => post("/api/player/seek", { value: seconds })),
  crossfade: () => state?.crossfade ?? 0,
  smartFade: () => !!state?.smart_fade,
  skipSilence: () => !!state?.skip_silence,
  autoplay: () => state?.autoplay ?? true,
  normalize: () => state?.normalize ?? "normal",
  go: () => route(),
  isPrivate: () => !!state?.private,
  sleepMenu: (el) => sleepMenu(el),
  sleepWords: () => (state?.sleep ? sleepWords() : ""),
});
account.init({ state: () => state, clientId, playOn: (id) => playOn(id) });
motion.init();
nowpage.init({
  play: (tracks, start, opts) => play(tracks, start, { source: null, ...opts }), enqueue,
  position: () => currentPosition(),
  seek: (seconds) => attempt(() => post("/api/player/seek", { value: seconds })),
});

// ---------- routing ----------
function route() {
  const hash = location.hash.replace(/^#\/?/, "") || "home";
  const parts = hash.split("/");
  // Now playing (phones, narrow windows) opens over whatever page you were on; that page stays as it is.
  const opened = parts[0] === "now" ? motion.playerOpens() : null;
  app.classList.toggle("now-open", parts[0] === "now");
  opened?.();
  if (parts[0] === "now" && state) { followLyrics(); nowpage.follow(state.current); }
  if (parts[0] === "now") {
    if (!shownPage) { shownPage = "home"; views.render(["home"]); }  // opened straight on the player: Home goes under it
    return;
  }
  const tab = ["home", "search", "library", "settings", "explore", "feed", "new", "history", "stats", "liked", "downloads", "local", "friends", "messages", "concerts", "podcasts", "books"].includes(parts[0]) ? parts[0] : "page";
  app.dataset.tab = tab;
  markTab(tab);
  parts[0] === "lyrics" ? $("#btn-lyrics").setAttribute("aria-current", "page") : $("#btn-lyrics").removeAttribute("aria-current");
  // The search box only holds a search while you're on Search (it comes back when you return).
  const box = $("#search-input");
  if (tab === "search") { if (!box.value) box.value = views.searchQuery(); }
  else box.value = "";
  // Closing Now playing lands on the page that was already there: leave it alone, don't reload it.
  if (hash === shownPage && cameFromNow && $("#main").childElementCount) { cameFromNow = false; return; }
  cameFromNow = false;
  shownPage = hash;
  motion.pageStart(parts);
  access.pageChanged(views.render(parts));
}
let shownPage = null;      // the page drawn in the main panel
let cameFromNow = false;   // the last thing on screen was Now playing
window.addEventListener("hashchange", route);
// A design with another layout was picked: draw the page again (not Settings, where you pick them).
window.addEventListener("pulsar:shell", () => { if (state && app.dataset.tab !== "settings") { shownPage = null; route(); } });

// Create in the tabs opens the same menu as the button beside Your Library.
document.addEventListener("click", (e) => {
  const a = e.target.closest('a[href="#/create"]');
  if (a) { e.preventDefault(); createMenu(a); }
});

$("#nav-back").addEventListener("click", () => history.back());
$("#nav-fwd").addEventListener("click", () => history.forward());

// The search box lives in the top bar (like Spotify). Typing searches as you go.
const searchInput = $("#search-input");
let typeTimer;
searchInput.addEventListener("input", () => {
  clearTimeout(typeTimer);
  const q = searchInput.value.trim();
  if (/^(https?:\/\/|spotify:)/i.test(q)) return; // links open on Enter
  typeTimer = setTimeout(() => views.search(q), 450);
});
searchInput.addEventListener("focus", () => { if (!location.hash.startsWith("#/search")) location.hash = "#/search"; });
$("#top-search").addEventListener("submit", (e) => {
  e.preventDefault();
  clearTimeout(typeTimer);
  const q = searchInput.value.trim();
  if (/^(https?:\/\/|spotify:)/i.test(q)) return views.openLink(q);
  views.rememberSearch(q);
  views.search(q, true);
});

// Now playing view: show/hide, remembered per device (like Spotify's button).
const NP_KEY = "pulsar.npHidden";
function setNp(hidden) {
  app.classList.toggle("np-off", hidden);
  try { localStorage.setItem(NP_KEY, hidden ? "1" : ""); } catch {}
}
setNp((() => { try { return !!localStorage.getItem(NP_KEY); } catch { return false; } })());
// The button lights up while what it opens is open: the panel, the full player or the queue window.
const syncNpButton = () => {
  const on = shell().queue === "popup" ? app.classList.contains("queue-open") : nowpage.isPage() ? nowpage.isOpen() : !app.classList.contains("np-off");
  if ($("#btn-np").getAttribute("aria-pressed") !== String(on)) $("#btn-np").setAttribute("aria-pressed", String(on));
};
new MutationObserver(syncNpButton).observe(app, { attributes: true, attributeFilter: ["class", "data-player"] });
syncNpButton();
// The queue (or lyrics) beside the page. Its button again closes it.
function sidePanel(tab) {
  const same = app.classList.contains("queue-open") && nowpage.current() === tab;
  app.classList.toggle("queue-open", !same);
  if (same) return;
  nowpage.show(tab);
  nowpage.follow(state?.current);
}
const openPlayer = () => { app.classList.remove("queue-open"); location.hash = "#/now"; };
$("#btn-np").addEventListener("click", () => {
  if (shell().queue === "popup") {
    if (nowpage.isOpen()) return nowpage.show("queue");
    return sidePanel("queue");
  }
  if (nowpage.isPage()) return nowpage.isOpen() ? closeNow() : openPlayer();
  setNp(!app.classList.contains("np-off"));
});
// Designs with a full-page player: clicking the song opens it, and clicking again closes it.
$(".bar-open").addEventListener("click", (e) => {
  app.classList.remove("queue-open");
  if (nowpage.isOpen()) { e.preventDefault(); closeNow(); }
});
// where closing Now playing (on phones) goes back to
let lastPage = /^#\/(now|lyrics)/.test(location.hash) || !location.hash ? "#/home" : location.hash;
window.addEventListener("hashchange", () => {
  if (!/^#\/(now|lyrics)/.test(location.hash)) lastPage = location.hash || "#/home";
});
function closeNow() {
  if (!location.hash.startsWith("#/now")) return;
  cameFromNow = true;
  location.replace(lastPage); // replace: back doesn't bring it back
}
$("#np-close").addEventListener("click", () => {
  if (app.classList.contains("queue-open")) return app.classList.remove("queue-open");
  if (nowpage.isPage() || nowpage.both()) return closeNow();
  if (matchMedia("(max-width: 1060px)").matches) return closeNow();
  setNp(true);
});

// Phones: swipe Now playing down to close it, like Spotify.
(() => {
  const np = $(".np"), scroller = $(".np-scroll");
  const skip = (by) => { buzz(); by < 0 ? controls.next() : post("/api/player/previous").catch(() => {}); };  // like a page: pulled left, the next one comes
  let startY = null, dy = 0;
  np.addEventListener("touchstart", (e) => {
    if (!location.hash.startsWith("#/now") || e.touches.length !== 1) return;
    if (e.target.closest("input[type=range], .queue, .np-controls")) return; // sliders and the queue scroll on their own
    if (scroller.scrollTop > 0) return;
    startY = e.touches[0].clientY; dy = 0;
    np.classList.remove("snap-back");
  }, { passive: true });
  np.addEventListener("touchmove", (e) => {
    if (startY === null) return;
    dy = Math.max(0, e.touches[0].clientY - startY);
    if (dy > 4) { np.classList.add("dragging-down"); np.style.transform = `translateY(${dy}px)`; }
  }, { passive: true });
  // Swipe the cover sideways: next or previous song.
  const orb = $("#orb");
  let from = null, dx = 0;
  orb.addEventListener("touchstart", (e) => { from = e.touches.length === 1 && state?.current ? [e.touches[0].clientX, e.touches[0].clientY] : null; dx = 0; }, { passive: true });
  orb.addEventListener("touchmove", (e) => {
    if (!from) return;
    const x = e.touches[0].clientX - from[0], y = e.touches[0].clientY - from[1];
    if (!dx && Math.abs(y) > Math.abs(x)) { if (Math.abs(y) > 8) from = null; return; }  // that's closing the player
    if (Math.abs(x) < 8 && !dx) return;
    dx = x;
    startY = null;
    np.classList.remove("dragging-down");
    np.style.transform = "";
    orb.style.transform = `translateX(${dx}px)`;
  }, { passive: true });
  const letGo = () => {
    if (!from) return;
    from = null;
    orb.style.transform = "";
    if (Math.abs(dx) > 70) skip(dx);
    dx = 0;
  };
  orb.addEventListener("touchend", letGo);
  orb.addEventListener("touchcancel", letGo);

  // The same on the small player at the bottom.
  const mini = $(".bar-open");
  let start = null, by = 0;
  mini.addEventListener("touchstart", (e) => { start = e.touches.length === 1 && state?.current && matchMedia("(max-width: 720px)").matches ? e.touches[0].clientX : null; by = 0; }, { passive: true });
  mini.addEventListener("touchmove", (e) => {
    if (start === null) return;
    by = e.touches[0].clientX - start;
    if (Math.abs(by) > 8) mini.style.transform = `translateX(${by * 0.6}px)`;
  }, { passive: true });
  for (const ev of ["touchend", "touchcancel"]) mini.addEventListener(ev, () => {
    if (start === null) return;
    start = null;
    mini.style.transform = "";
    if (ev === "touchend" && Math.abs(by) > 60) skip(by);
  });

  const end = () => {
    if (startY === null) return;
    startY = null;
    np.classList.remove("dragging-down");
    if (dy > 110) { // carries on sliding down from where your finger left it
      np.style.transform = "translateY(100%)";
      closeNow();
      setTimeout(() => { np.style.transform = ""; }, 340);
      return;
    }
    np.classList.add("snap-back");
    np.style.transform = "";
  };
  np.addEventListener("touchend", end);
  np.addEventListener("touchcancel", end);
})();

$("#new-playlist").addEventListener("click", (e) => createMenu(e.currentTarget, views.sidebarFolder()));


// ---------- engine (only does anything on the speaker device) ----------
let failuresInARow = 0;  // songs in a row that wouldn't play (see songFailed)
const engine = new Engine(audio, {
  onBlocked: () => ($("#unlock").hidden = false),
  onError: () => songFailed(),
  onNoEffects: (e) => trace.note("sound", `The equalizer and even volume couldn't start: ${e.message}`, "warn"),
  onEnergy: motion.beat,
  wantsEnergy: motion.beats,
  onPlaying: () => { failuresInARow = 0; },
});
for (const el of engine.players()) trace.watchAudio(el, () => engine.active && engine.audio === el);
$("#unlock").addEventListener("click", () => { $("#unlock").hidden = true; engine.play(); });

/** Open Settings at one block (a phone opens just the part that has it). */
function openSettings(part, block) {
  location.hash = `#/settings/${part}`;
  let tries = 0;
  const look = setInterval(() => {
    const el = $(block);
    if (el || ++tries > 40) clearInterval(look);
    el?.scrollIntoView({ block: "start", behavior: "smooth" });
  }, 100);
}
const FIX = [["YouTube sign-in", () => openSettings("devices", "#youtube-block")], ["Test YouTube", () => openSettings("about", "#trouble-block")]];

// When a song won't play: say why, skip it, but stop after 3 in a row instead of burning the queue.
async function songFailed() {
  const t = state?.current;
  let reason = "";
  if (t) {
    try { // ask the server what went wrong with this song's audio
      const res = await fetch(streamUrl(t.id), { headers: { Range: "bytes=0-1" } });
      if (!res.ok) reason = (await res.json().catch(() => ({}))).detail || `error ${res.status}`;
    } catch { reason = "Pulsar didn't answer"; }
    if (state?.external || state?.current?.id !== t.id) return;  // Spotify plays it now, or you went on yourself
  }
  failuresInARow += 1;
  if (/not a bot/.test(reason)) { // every song would fail the same way, so stop instead of skipping
    await post("/api/player/pause").catch(() => {});
    notice(`Couldn't play ${t?.title ?? "that song"}`, `${reason}. The music is paused, because the next songs would stop the same way.`, FIX);
    failuresInARow = 0;
    return;
  }
  if (failuresInARow >= 3) {
    await post("/api/player/pause").catch(() => {});
    notice("3 songs in a row wouldn't play", `${reason ? `${reason}. ` : ""}The music is paused. Test YouTube shows which step breaks.`, [FIX[1]]);
    failuresInARow = 0;
    return;
  }
  notice(`Skipped ${t?.title ?? "a song"}`, reason ? `It wouldn't play: ${reason}.` : "It wouldn't play.", t ? [["Find another copy", () => use("tidy", (m) => m.copies(t))]] : []);
  setTimeout(() => { if (state?.current?.id === t?.id) post("/api/player/next").catch(() => {}); }, 1500);
}

// ---------- player bar ----------
// Play/pause answers instantly on this device, then tells the server (which tells the rest).
function setPlaying(want) {
  if (!state?.current) return attempt(() => post("/api/player/toggle"));
  state.playing = want;
  drawPlayButtons();
  app.classList.toggle("is-playing", want);
  if (isOutput() && !state.external) engine.setPlaying(want);
  return attempt(() => post(want ? "/api/player/resume" : "/api/player/pause"));
}

const controls = {
  play: () => setPlaying(!state?.playing),
  next: () => (state?.current?.spoken && !state.external ? spoken.skip(spoken.FORWARD) : attempt(() => post("/api/player/next"))),
  prev: () => (state?.current?.spoken && !state.external ? spoken.skip(-spoken.BACK) : attempt(() => post("/api/player/previous"))),
  // Off, shuffle, smart shuffle (similar songs mixed in), and off again.
  shuffle: async () => {
    const was = { shuffle: !!state?.shuffle, smart_shuffle: !!state?.smart_shuffle };
    const now = !was.shuffle ? { shuffle: true, smart_shuffle: false } : { shuffle: !was.smart_shuffle, smart_shuffle: !was.smart_shuffle };
    if (state) { Object.assign(state, now); drawShuffle(); }  // answers instantly; the server confirms
    const r = await attempt(() => post("/api/player/shuffle", { on: now.shuffle, smart: now.smart_shuffle }));
    if (r) toast(now.smart_shuffle ? "Smart shuffle: similar songs mixed in with yours" : now.shuffle ? "Shuffle on" : "Shuffle off. Back to the original order.");
    else if (state) { Object.assign(state, was); drawShuffle(); }
  },
  sleep: (el) => sleepMenu(el),
  tune: (el) => tune.menu(el),
  stop: () => (state?.current ? tune.stopAfter() : toast("Play something first")),
  repeat: async () => {
    const mode = { off: "all", all: "one", one: "off" }[state?.repeat ?? "off"];
    if (await attempt(() => post("/api/player/repeat", { mode }))) {
      toast({ all: "Repeating the whole queue", one: "Repeating this song", off: "Repeat off" }[mode]);
    }
  },
  device: () => connect.open(),
};
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-ctl]");
  if (b && controls[b.dataset.ctl]) { e.preventDefault(); controls[b.dataset.ctl](b); }
});
$("#btn-stage").addEventListener("click", () => stage.toggle(() => stage.draw(state)));
$("#btn-lyrics").addEventListener("click", (e) => {
  if (nowpage.isPage()) {  // lyrics are a tab in the player there
    e.preventDefault();
    if (app.dataset.full && shell().queue === "popup" && !nowpage.isOpen()) return sidePanel("lyrics");
    if (nowpage.isOpen() && $(".np").dataset.tab === "lyrics") return closeNow();
    nowpage.show("lyrics");
    return openPlayer();
  }
  if (location.hash.startsWith("#/lyrics")) { e.preventDefault(); history.length > 1 ? history.back() : (location.hash = "#/home"); }
});
let drawnOther = "";
function drawOther(o) {
  const key = JSON.stringify(o ?? null), el = $("#other-queue");
  if (key === drawnOther) return;
  drawnOther = key;
  el.hidden = !o;
  el.innerHTML = o ? `${coverHTML(o.cover)}<span><b>${esc(o.from || "Your other queue")}</b><small>${esc(o.song)}${o.count > 1 ? `, then ${o.count - 1} more` : ""}</small></span>
    <button class="ghost small" data-swap>Swap</button><button class="icon-btn" data-drop aria-label="Throw the other queue away"><svg><use href="#i-x"/></svg></button>` : "";
}
$("#other-queue").addEventListener("click", async (e) => {
  if (e.target.closest("[data-swap]")) return tune.swapQueues();
  if (!e.target.closest("[data-drop]")) return;
  const r = await attempt(() => api("/api/player/queues/other", { method: "DELETE" }));
  if (r) undoToast("The other queue is gone", r.undo);
});
$("#q-clear").addEventListener("click", async () => {
  const r = await attempt(() => post("/api/player/clear"));
  if (r) undoToast("Cleared the queue", r.undo);
});
$("#q-save").addEventListener("click", async () => {
  if (!state?.queue?.length) return;
  const day = new Date().toLocaleDateString(undefined, { month: "short", day: "numeric" });
  const name = await ask({ title: "Save the queue as a playlist", text: "Every song in the queue, in the order it plays.", value: `Queue, ${day}`, ok: "Save" });
  if (!name) return;
  const r = await attempt(() => post("/api/player/save-queue", { name }));
  if (!r) return;
  await store.refreshLibrary();
  toast(`Saved ${r.count === 1 ? "1 song" : `${r.count.toLocaleString()} songs`} to ${r.name}`, { action: "Open", run: () => (location.hash = `#/playlist/${r.id}`) });
});
$("#np-like").addEventListener("click", () => store.toggleLike(state?.current));
$("#bar-like").addEventListener("click", () => store.toggleLike(state?.current));
$("#np-more").addEventListener("click", (e) => trackMenu(e.currentTarget, state?.current));

const seek = $("#seek");
const seekers = [[seek, $("#t-pos")], [$("#m-seek"), $("#m-pos")], [$("#w-seek"), $("#w-pos")]];
for (const [input, label] of seekers) {
  input.addEventListener("input", () => { seeking = true; setFill(input); label.textContent = clock(Number(input.value)); if (input.id === "w-seek") nowpage.tick(Number(input.value)); });
  input.addEventListener("change", () => { seeking = false; attempt(() => post("/api/player/seek", { value: Number(input.value) })); });
}

const vol = $("#volume");
// The volume slider in the phone player (the designs that have one). iPhones don't let a web
// app change their own volume, so there it only shows while another device is playing.
const phoneVol = $("#m-volume");
const canSetVolume = (() => { const a = new Audio(); a.volume = 0.5; return a.volume === 0.5; })();
phoneVol.addEventListener("input", () => { setFill(phoneVol); vol.value = phoneVol.value; vol.dispatchEvent(new Event("input")); });
function showPhoneVolume() {
  phoneVol.parentElement.hidden = isOutput() && !canSetVolume;
  if (document.activeElement !== phoneVol) { phoneVol.value = vol.value; setFill(phoneVol); }
}
let volTimer;
vol.addEventListener("input", () => {
  setFill(vol);
  stage.volume(Number(vol.value), isOutput() && !canSetVolume);
  if (isOutput()) engine.setVolume(Number(vol.value));
  clearTimeout(volTimer);
  volTimer = setTimeout(() => attempt(() => post("/api/player/volume", { value: Number(vol.value) })), 150);
});

function setFill(input) {
  const at = Number(input.value) / (Number(input.max) || 1);
  input.style.setProperty("--fill", at ? `calc(6px + (100% - 12px) * ${at.toFixed(4)})` : "0%");  // up to the middle of the knob (12px), which stops short of both ends
}

const playOn = (id) => attempt(() => post("/api/player/output", { client: id }));
connect.init({
  state: () => state, clientId, playOn, canSetVolume,
  setVolume: (v) => { vol.value = v; vol.dispatchEvent(new Event("input")); },
  control: (what) => (what === "play" ? setPlaying(!state?.playing) : attempt(() => post(`/api/player/${what === "next" ? "next" : "previous"}`))),
});

mood.init({ play });
command.HERE.push(["something's wrong", "Mark this moment, so it can be found later", () => use("debug", (m) => m.mark())], ["background sounds", "Rain, a fireplace, a café and more", () => ambient.open()], ["sleep sounds", "They fade away while you fall asleep", () => ambient.open({ sleep: true })],
  ["fit my drive", "Music that ends when you arrive", flow.drive], ["scenes", "Bring back a whole moment", flow.scenes], ["songs in this mix", "And your flags", () => state?.current && flow.mixDialog()], ["path between songs", "From this song to that one", () => flow.pathFrom(state?.current)],
  ["nightstand clock", "A dim clock with your alarm", calm.nightstand], ["wall of covers", "Your covers across the screen", calm.wall], ["midnight countdown", "A song's best second, right on time", () => calm.countdownDialog()]);
flow.init({ play, state: () => state, current: () => state?.current, position: () => currentPosition(), pause: () => state?.playing && post("/api/player/pause").catch(() => {}) });
calm.init({ big: () => stage.toggle(() => stage.draw(state), true), play, state: () => state, current: () => state?.current, position: () => currentPosition() });
watch.init({ openLink: views.openLink, playing: () => !!state?.playing });
desk.init({ refresh: () => route(), duck: (on) => { if (isOutput()) engine.setVolume((state?.volume ?? 1) * (on ? 0.39 : 1)); } });
const hush = () => { if (state?.playing) post("/api/player/pause").catch(() => {}); };
ears.init({ pause: hush, cap: (c) => engine.setCap(c), quieter: () => nudgeVolume(-0.15),
  playing: () => (isOutput() && state?.playing && !state.external ? { volume: canSetVolume ? curve(Math.min(state.volume, engine.cap ?? 1)) : 1, lufs: engine.levels.get(state.current?.id)?.lufs == null ? null : engine.levels.get(state.current.id).lufs + (canSetVolume ? engine.audio.pulsarDb || 0 : 0) } : null) });
setup("blind", (m) => m.init({ pause: hush, current: () => (state?.current?.spoken ? null : state?.current), queue: () => state?.queue ?? [], source: () => state?.source }));
let loudWas = null;  // what the volume was before a workout turned it down
setup("run", (m) => m.init({ loud: (g) => { if (isOutput()) engine.setQuiet(g); else post("/api/player/volume", { value: Math.max(0.02, (loudWas ??= state?.volume ?? 1) * g) }).then(() => { if (g === 1) loudWas = null; }).catch(() => {}); } }));
gamepad.init({ smooth: () => moves() === "full", toggle: () => controls.play(), next: () => controls.next(), prev: () => controls.prev(), like: () => store.toggleLike(state?.current), seek: (by) => nudgeSeek(by), volume: (by) => nudgeVolume(by),
  search: () => focusSearch(), full: () => stage.toggle(() => stage.draw(state)), fullscreen: () => stage.isFull() });
stage.init(() => {
  const t = state?.current, pos = currentPosition(), dur = t?.duration || 1, peaks = t && wave.peaksOf(t.id);
  return {
    bins: engine.spectrum(), pos, playing: !!state?.playing, bpm: t?.sound?.bpm ?? 118,
    loud: peaks ? (peaks[Math.min(peaks.length - 1, Math.floor((pos / dur) * peaks.length))] ?? 50) / 100 : 0.55,
    dur, hue: Number(/hsl\((\d+)/.exec(app.style.getPropertyValue("--song-tint"))?.[1] ?? 210),
  };
}, (t) => attempt(() => post("/api/player/seek", { value: t })), (v) => { vol.value = v; vol.dispatchEvent(new Event("input")); });
aura.init({ state: () => state, hear: () => stage.heard(), surprise: () => find.surprise() });
views.usePlayer({ dock: (box) => stage.dock(box, () => stage.draw(state)), undock: stage.undock });
setup("vinyl", (m) => m.init({ play }));
origins.init({ play, current: () => state?.current });
setup("quiz", (m) => m.init({ play, pause: () => state?.playing && post("/api/player/pause").catch(() => {}) }));
setup("guess", (m) => m.init({ play, pause: () => state?.playing && post("/api/player/pause").catch(() => {}) }));
places.init({ play, speaker: () => !!state?.playing && isOutput() });
setup("gadgets", (m) => m.init({
  volume: () => state?.volume ?? 1, setVolume: (v) => { vol.value = v; vol.dispatchEvent(new Event("input")); },
  seek: (x) => attempt(() => post("/api/player/seek", { value: x * (state?.current?.duration ?? 0) })),
  lists: () => (store.summary.playlists ?? []).filter((p) => p.count),
  playList: async (id) => {
    const r = await attempt(() => api(id === "liked" ? "/api/likes" : `/api/playlists/${encodeURIComponent(id)}`));
    const all = store.songsOf(r);
    if (all.length) play(store.absorb(all), 0, { shuffle: id === "liked", source: { href: id === "liked" ? "#/liked" : `#/playlist/${id}`, title: r.name ?? "Liked Songs", kind: "Playlist" } });
  },
  seekBy: (d) => attempt(() => post("/api/player/seek", { value: Math.max(0, currentPosition() + d) })),
  jump: (i) => attempt(() => post("/api/player/jump", { index: i })), close: () => stage.close(),
}));
addEventListener("pulsar:buttons", () => { drawPlayButtons(); if (state) $$('[data-ctl="repeat"]').forEach((b) => { b.dataset.mode = state.repeat; }); });
timing.init({ go: () => route(), position: () => currentPosition(), current: () => state?.current, playing: () => !!state?.playing, toggle: () => post("/api/player/toggle"), seek: (v) => attempt(() => post("/api/player/seek", { value: v })) });
spoken.init({ state: () => state, position: () => currentPosition(), play, go: () => route() });
tune.init({ state: () => state, mine: () => isOutput() && !state?.external, position: () => currentPosition(), setSleep: (body, said) => setSleep(body, said), openSettings, mini: pc.mini, visuals: () => { stage.toggle(() => stage.draw(state)); stage.choose(); }, car: () => car.open(() => state),
  flow,
  calm: { ambient: ambient.row, countdown: () => calm.countdownDialog(), nightstand: calm.nightstand },
  focus: { words: pc.focusWords, stop: pc.focusStop } });
$("#btn-mini").addEventListener("click", pc.mini);
// Holding a song to hear it: what's playing on this device goes quiet meanwhile.
assist.init({ state: () => state, mine: () => isOutput() && !state?.external, duck: (on) => { if (isOutput()) engine.setVolume((state?.volume ?? 1) * (on ? 0.47 : 1)); } });
touch.init({ duck: (on) => { if (!canSetVolume) return engine.hold(on && isOutput()); if (isOutput()) engine.setVolume((state?.volume ?? 1) * (on ? 0.35 : 1)); } });
touch.enableDoubleTap($("#orb"), (by) => nudgeSeek(by));

// ---------- sleep timer ----------
// The timer lives on the server, so every device shows it and it works whichever one plays.
let sleepEnds = null;  // performance.now() when a timed sleep ends (null: no timed sleep)
function sleepLeft() {
  const sl = state?.sleep;
  if (!sl) return null;
  if (sl.end_of_song) {
    const dur = state.current?.duration;
    return dur ? Math.max(0, dur - currentPosition()) / (state.speed || 1) : null;
  }
  return sleepEnds === null ? null : Math.max(0, (sleepEnds - performance.now()) / 1000);
}
function sleepWords(short = false) {
  const sl = state?.sleep;
  if (!sl) return "";
  if (sl.end_of_song) return short ? "End of song" : "Stops when this song ends";
  const left = sleepLeft() ?? 0;
  const m = Math.ceil(left / 60);
  if (short) return left < 60 ? `${Math.ceil(left)}s` : m >= 60 ? `${Math.floor(m / 60)}h ${String(m % 60).padStart(2, "0")}m` : `${m}m`;
  return left < 60 ? "Stops in less than a minute" : `Stops in ${m >= 60 ? `${Math.floor(m / 60)} hr ${m % 60} min` : `${m} min`}`;
}
function drawSleep() {
  const on = !!state?.sleep;
  const short = sleepWords(true), long = sleepWords();
  $$('[data-ctl="sleep"]').forEach((b) => {
    b.classList.toggle("on", on);
    b.classList.toggle("at-end", !!state?.sleep?.end_of_song);
    b.setAttribute("aria-label", on ? `Sleep timer: ${long}` : "Sleep timer");
    b.title = on ? `Sleep timer: ${long}` : "Sleep timer";
    const label = $(".sleep-left", b);
    if (label) { label.hidden = !on; label.textContent = short; }
  });
}
async function setSleep(body, said) {
  if (await attempt(() => post("/api/player/sleep", body))) toast(said);
}
function sleepMenu(el) {
  const sl = state?.sleep;
  const mins = [[5, "5 minutes"], [15, "15 minutes"], [30, "30 minutes"], [45, "45 minutes"], [60, "1 hour"], [90, "1 hour 30 minutes"]];
  openMenu(el, [
    { label: sl ? `Sleep timer: ${sleepWords().toLowerCase()}` : "Stop the music in" },
    ...mins.map(([m, text]) => ({ text, run: () => setSleep({ minutes: m }, `Sleep timer set. The music stops in ${text}.`) })),
    ...(state?.current?.spoken && spoken.chapterLeft() ? [{ text: "End of this chapter", run: () => setSleep({ minutes: spoken.chapterLeft() / 60 }, "Sleep timer set. It stops at the end of this chapter.") }] : []),
    { text: state?.current?.spoken ? "When this one ends" : "End of this song", checked: !!sl?.end_of_song, run: () => setSleep({ end_of_song: true }, "The music stops when this song ends.") },
    { sep: true },
    pc.focusOn() ? { text: "Stop the focus timer", icon: "i-x", run: pc.focusStop } : { text: "Focus timer", icon: "i-clock", run: pc.focusDialog },
    { text: "Kitchen timer", icon: "i-clock", run: sift.timer },
    { text: "Fit my drive", icon: "i-car", run: flow.drive },
    { text: "Sleep sounds", icon: "i-volume", run: () => ambient.open({ sleep: true }) },
    { text: "Nightstand clock", icon: "i-moon", run: calm.nightstand },
    { text: "Breathing", icon: "i-heart", run: () => (location.hash = "#/breathe") },
    ...(sl ? [{ text: "Turn off sleep timer", icon: "i-x", run: () => setSleep({}, "Sleep timer off") }] : []),
  ]);
}
// The last seconds of a timed sleep fade out on the speaker instead of cutting off.
const FADE_SECONDS = 10;
function sleepFade() {
  if (!isOutput() || state?.external || !state?.sleep || state.sleep.end_of_song || !state.playing) return;
  const left = sleepLeft();
  if (left !== null) engine.setDusk(Math.min(1, Math.max(0, left / FADE_SECONDS)));
}

// ---------- queue ----------
const queueEl = $("#queue");
queueEl.addEventListener("click", (e) => {
  if (e.target.closest("[data-past]")) return showPast();
  const li = e.target.closest(".q-item");
  if (!li) return;
  if (li.dataset.old) return attempt(() => post("/api/player/next-up", { tracks: [store.clean(before[li.dataset.old])] })).then((r) => r && controls.next());
  const i = Number(li.dataset.i);
  if (e.target.closest("[data-act=remove]")) {
    const t = state.queue[i];
    return attempt(() => post("/api/player/remove", { index: i })).then((r) => r && undoToast(t ? `Removed ${t.title} from the queue` : "Removed from the queue", r.undo));
  }
  attempt(() => post("/api/player/jump", { index: i }));
});
queueEl.addEventListener("contextmenu", (e) => {
  const li = e.target.closest(".q-item");
  if (!li) return;
  e.preventDefault();
  trackMenu(li, li.dataset.old ? before[li.dataset.old] : state.queue[Number(li.dataset.i)], { at: { x: e.clientX, y: e.clientY } });
});
let dragFrom = null;
queueEl.addEventListener("dragstart", (e) => { dragFrom = Number(e.target.closest(".q-item")?.dataset.i); });
queueEl.addEventListener("dragover", (e) => {
  const li = e.target.closest(".q-item");
  if (dragFrom === null || !li) return;
  e.preventDefault();
  $$(".drop-before", queueEl).forEach((x) => x.classList.remove("drop-before"));
  li.classList.add("drop-before");
});
queueEl.addEventListener("drop", (e) => {
  const li = e.target.closest(".q-item");
  $$(".drop-before", queueEl).forEach((x) => x.classList.remove("drop-before"));
  if (dragFrom === null || !li) return;
  e.preventDefault();
  let to = Number(li.dataset.i);
  if (to > dragFrom) to -= 1;
  if (to !== dragFrom) attempt(() => post("/api/player/move", { src: dragFrom, dst: to }));
  dragFrom = null;
});

const QUEUE_BEHIND = 10, QUEUE_AHEAD = 150; // big queues only draw what's near the current song
let behind = 0;       // songs before this one on show ("Already played")
let before = null;    // what played before this queue, once you asked for it
let older = null;     // and where the history goes on before that (null: that's all of it)
let pastOf = null;    // the queue these three are about
async function showPast() {
  if (behind < state.index) behind += behind ? 50 : QUEUE_BEHIND;
  else {
    const r = await attempt(() => api(`/api/history?limit=60${older ? `&before=${older}` : ""}`));
    if (!r || pastOf !== state.queue_id) return;
    const seen = new Set([...state.queue, ...(before ?? [])].map((t) => t.id));
    before = [...store.absorb(r.tracks).filter((t) => !seen.has(t.id) && seen.add(t.id)).reverse(), ...(before ?? [])];
    older = r.next;
    if (!before.length && !older) toast("Nothing played before this queue");
  }
  drawnQueue = "";
  const from = queueEl.scrollHeight - queueEl.scrollTop;
  renderQueue(true);
  queueEl.scrollTop = queueEl.scrollHeight - from;  // what you were looking at stays put
}
let drawnQueue = "";
const drawEnds = () => { $("#queue-ends").textContent = state ? sift.endWords(state, currentPosition(), new Date(), state.sleep && !state.sleep.end_of_song ? sleepLeft() : null) : ""; };
setInterval(drawEnds, 20000);
function renderQueue(stay = false) {
  const s = state;
  drawEnds();
  drawOther(s.other_queue);
  if (s.queue_id !== pastOf) [pastOf, before, older, behind] = [s.queue_id, null, null, 0];
  const drawKey = `${s.queue_id}:${s.queue_rev}:${s.index}:${s.shuffle}:${s.smart_shuffle}`;
  if (drawKey === drawnQueue) return; // play/pause, volume etc. don't touch the queue
  drawnQueue = drawKey;
  $("#q-clear").hidden = s.queue.length - Math.max(s.index, 0) < 2; // nothing after this song: nothing to clear
  $("#q-save").hidden = !s.queue.length;
  if (!s.queue.length) { queueEl.innerHTML = `<li class="q-empty">The queue is empty. Play something and it lands here.</li>`; return; }
  const why = (i) => s.suggested?.[s.queue[i]?.id];  // "auto" (autoplay) or "smart" (smart shuffle)
  const label = (i) => (i === s.index ? `<li class="q-label">Now playing</li>`
    : i > s.index && why(i) === "auto" && (i === s.index + 1 || why(i - 1) !== "auto") ? `<li class="q-label">Autoplay: similar songs</li>`
    : i === s.index + 1 ? `<li class="q-label">${s.smart_shuffle ? "Next up, smart shuffle" : s.shuffle ? "Next up, shuffled" : "Next up"}</li>` : "");
  if (s.index < behind - 50) behind = 0;
  const from = Math.max(0, s.index - behind), to = Math.min(s.queue.length, Math.max(s.index, 0) + QUEUE_AHEAD);
  const more = s.queue.length - to;
  queueEl.classList.toggle("show-past", behind > 0);
  const button = from || !before || older ? `<li><button class="q-more" data-past>${from ? `Show what played before (${from.toLocaleString()})` : before ? "Show more" : "Show what played before this queue"}</button></li>` : "";
  const past = button + (from || !before?.length ? "" : `<li class="q-label">Before this queue</li>${before.map((t, i) => `<li class="q-item q-old" data-old="${i}">
      ${t.cover ? `<img class="thumb" ${pic(t.cover)} alt="" loading="lazy">` : `<div class="thumb blank"><svg><use href="#i-pulsar"/></svg></div>`}
      <div class="r-main"><div class="r-title">${esc(t.title)}</div><div class="r-sub"><span>${esc(artists(t))}</span></div></div></li>`).join("")}`);
  queueEl.innerHTML = past + s.queue.slice(from, to).map((t, j) => [t, j + from]).map(([t, i]) => `${label(i)}
    <li class="q-item${i === s.index ? " is-current" : ""}${i < s.index ? " is-past" : ""}" data-i="${i}" draggable="true">
      ${t.cover ? `<img class="thumb" ${pic(t.cover)} alt="" loading="lazy">` : `<div class="thumb blank"><svg><use href="#i-pulsar"/></svg></div>`}
      <div class="r-main"><div class="r-title">${esc(t.title)}</div><div class="r-sub">${why(i) === "smart" ? '<i class="spark" title="Added by smart shuffle">✦</i>' : ""}<span>${esc(artists(t))}</span></div></div>
      <button class="icon-btn" data-act="remove" aria-label="Remove ${esc(t.title)} from the queue"><svg><use href="#i-x"/></svg></button>
    </li>`).join("") + (more > 0 ? `<li class="q-empty">and ${more.toLocaleString()} more</li>` : "");
  const cur = queueEl.querySelector(".is-current");
  if (cur && !stay) { // keep the playing song in view without moving anything else
    const top = cur.offsetTop; // .queue is position: relative
    if (top < queueEl.scrollTop || top + cur.offsetHeight > queueEl.scrollTop + queueEl.clientHeight) queueEl.scrollTop = top - 8;
  }
}

// ---------- drawing player state ----------
function drawPlayButtons() {
  const playing = !!state?.playing;
  $$('[data-ctl="play"]').forEach((b) => {
    motion.swapIcon($("svg", b), playing ? "#i-pause" : "#i-play");
    b.setAttribute("aria-label", playing ? "Pause" : "Play");
  });
}

function render(prev) {
  const s = state;
  const t = s.current;
  app.classList.toggle("is-playing", s.playing);
  drawPlayButtons();

  if (!prev || prev.current?.id !== t?.id) {
    $("#np-title").textContent = t ? t.title : "Nothing playing";
    $("#np-artist").innerHTML = t
      ? (t.artist_id ? `<a href="#/artist/${esc(t.artist_id)}">${esc(artists(t))}</a>` : esc(artists(t)))
      : "Pick a song to start";
    $("#bar-title").textContent = t ? t.title : "Nothing playing";
    $("#bar-artist").textContent = t ? artists(t) : "";
    for (const id of ["#np-art", "#bar-art"]) {
      const img = $(id);
      if (t?.cover) motion.changeCover(img, art(t.cover));
      img.hidden = !t?.cover;
    }
    // The player takes on the color of the cover (phone player, mini player, lyrics, Now playing).
    tintOf(art(t?.cover)).then((c) => {
      if (state?.current?.id !== t?.id) return;
      motion.songColor(app, c, t?.cover ? art(t.cover) : null);
    });
    motion.newSong(!prev);
    spoken.draw(s.external ? null : t);
    flow.follow(s.external ? null : t);
    $("#np-blank").hidden = !!t?.cover;
    $("#np-like").disabled = $("#np-more").disabled = $("#bar-like").disabled = !t;
    $$(".dislike").forEach((b) => (b.disabled = !t));
    $("#np-head-title").textContent = t ? (t.album || artists(t)) : "Now playing";
    document.title = t ? `${t.title} · Pulsar` : "Pulsar";
    views.highlight(t?.id);
    updateMediaSession(t);
    nowpage.follow(t);
    views.playing(t);
    if (location.hash.startsWith("#/lyrics")) route(); // new song: show its lyrics
  }
  syncLikeButtons();

  $$('[data-ctl="repeat"]').forEach((b) => { b.dataset.mode = s.repeat; b.setAttribute("aria-label", `Repeat: ${s.repeat}`); });
  drawShuffle();
  drawSleep();
  tune.draw(s);
  if (document.activeElement !== vol) { vol.value = s.volume; setFill(vol); }
  showPhoneVolume();
  stage.volume(Number(vol.value), isOutput() && !canSetVolume);
  you.drawTiles();

  const out = s.output;
  const here = out?.id === clientId;
  const ext = s.external ? (s.external_label || "Spotify") : null;
  $$(".device-line").forEach((el) => (el.textContent = ext ? `Playing in ${ext}` : !out ? "No speaker picked" : here ? "This device" : `Playing on ${out.name}`));
  $$('[data-ctl="device"]').forEach((el) => el.classList.toggle("is-elsewhere", !!ext || (!!out && !here)));
  connect.update(s);

  for (const [input] of seekers) { input.max = t?.duration || 1; input.disabled = !t; }
  renderQueue();
  aura.follow(s.external && !t ? null : t);
  aura.drawCard();
  stage.draw(s);
  car.draw(s);
  ambient.follow(!!s?.playing);
  followLyrics();
}

// The lyrics card only looks songs up while something on screen shows it.
function followLyrics() {
  if (stage.isOpen() || $(".np").offsetParent !== null || app.classList.contains("now-open")) nowlyrics.load(state?.current);
}

function drawShuffle() {
  const on = !!state?.shuffle, smart = on && !!state?.smart_shuffle;
  $$('[data-ctl="shuffle"]').forEach((b) => {
    b.setAttribute("aria-pressed", String(on));
    b.classList.toggle("smart", smart);
    b.setAttribute("aria-label", smart ? "Smart shuffle is on. Turn shuffle off" : on ? "Shuffle is on. Turn on smart shuffle" : "Turn on shuffle");
    b.title = smart ? "Smart shuffle: on" : on ? "Shuffle: on" : "Shuffle: off";
  });
}

function syncLikeButtons() {
  const on = String(!!state?.current && store.liked.has(state.current.id));
  // the server knows best (it also spots other copies of a liked song)
  $("#np-like").setAttribute("aria-pressed", on);
  $("#bar-like").setAttribute("aria-pressed", on);
}
store.onChange((what) => { if (what === "likes") { syncLikeButtons(); aura.drawCard(); } });

video.setClock(() => currentPosition());
function currentPosition() {
  if (!state?.current) return 0;
  if (isOutput() && !state.external && engine.hasSource) return engine.position;
  let at = state.position + (state.playing ? ((performance.now() - stateAt) / 1000) * (state.external ? 1 : state.speed || 1) : 0);
  const l = state.loop;
  if (l && state.position < l.end && at >= l.end) at = l.start + ((at - l.end) % (l.end - l.start));
  return at;
}

setInterval(() => {
  if (!state || seeking) return;
  if (state.sleep) sleepFade();
  if (document.hidden) return;  // nobody's looking: the rest is only drawing
  const pos = Math.min(currentPosition(), Number(seek.max));
  const dur = state.current?.duration ?? 0;
  for (const [input, label] of seekers) { input.value = pos; setFill(input); label.textContent = clock(pos); }
  $("#t-dur").textContent = $("#m-dur").textContent = $("#w-dur").textContent = clock(dur);
  $("#mini-fill").style.width = dur ? `${Math.min(100, (pos / dur) * 100)}%` : "0";
  nowlyrics.tick(pos);
  spoken.tick();
  flow.tick();
  nowpage.tick(pos, dur);
  views.tick(pos, dur);
  stage.tick(pos, dur);
  if (state.sleep) drawSleep();
}, 250);

// ---------- media keys / lock screen ----------
function updateMediaSession(t) {
  if (!("mediaSession" in navigator)) return;
  navigator.mediaSession.metadata = t ? new MediaMetadata({
    title: t.title, artist: artists(t), album: t.album ?? "",
    artwork: t.cover ? [{ src: new URL(art(t.cover), location.href).href, sizes: "512x512" }] : [],
  }) : null;
}
if ("mediaSession" in navigator) {
  const ms = navigator.mediaSession;
  ms.setActionHandler("play", () => setPlaying(true));
  ms.setActionHandler("pause", () => setPlaying(false));
  ms.setActionHandler("nexttrack", () => post("/api/player/next").catch(() => {}));
  ms.setActionHandler("previoustrack", () => post("/api/player/previous").catch(() => {}));
  for (const [k, by] of [["seekbackward", -spoken.BACK], ["seekforward", spoken.FORWARD]]) try { ms.setActionHandler(k, () => spoken.skip(by)); } catch {}
  try { ms.setActionHandler("seekto", (d) => post("/api/player/seek", { value: d.seekTime }).catch(() => {})); } catch {}
}

// ---------- keyboard ----------
// Same keys as Spotify where it has them: Ctrl+K or Ctrl+L search, Ctrl+Right/Left next and
// previous, Ctrl+Up/Down volume, Shift+Right/Left jump 5 seconds.
const focusSearch = () => { location.hash = "#/search"; setTimeout(() => { searchInput.focus(); searchInput.select(); }, 0); };
function nudgeVolume(by) {
  vol.value = Math.min(1, Math.max(0, Number(vol.value) + by));
  vol.dispatchEvent(new Event("input"));
}
function nudgeSeek(by) {
  if (!state?.current) return;
  const end = state.current.duration;  // not every song says how long it is
  const to = Math.max(0, Math.min(currentPosition() + by, end ? end - 1 : Infinity));
  attempt(() => post("/api/player/seek", { value: to }));
}
document.addEventListener("keydown", (e) => {
  if ($("dialog[open]") || e.altKey) return;
  const mod = e.ctrlKey || e.metaKey;
  if (mod && !e.shiftKey && e.key === "k") { e.preventDefault(); return command.open(); }
  if (mod && e.shiftKey && e.key.toLowerCase() === "d") { e.preventDefault(); return void use("debug", (m) => m.mark()); }
  if (mod && !e.shiftKey && e.key === "l") { e.preventDefault(); return focusSearch(); }
  const typing = e.target.closest("input, textarea, [contenteditable]") && e.target.type !== "range";
  if (typing) return;
  if (mod && !e.shiftKey) {
    const act = { ArrowRight: () => controls.next(), ArrowLeft: () => controls.prev(), ArrowUp: () => nudgeVolume(0.05), ArrowDown: () => nudgeVolume(-0.05) }[e.key];
    if (act) { e.preventDefault(); act(); }
    return;
  }
  if (e.shiftKey && !mod && (e.key === "ArrowRight" || e.key === "ArrowLeft")) { e.preventDefault(); return nudgeSeek(e.key === "ArrowRight" ? 5 : -5); }
  if (mod) return;
  if (e.key === "/") { e.preventDefault(); focusSearch(); }
  else if (e.key === " " && !e.target.closest("button, a, .row, .card")) { e.preventDefault(); controls.play(); }
  else if (e.key === "n") $("#btn-next").click();
  else if (e.key === "p") $("#btn-prev").click();
  else if (e.key === "f") stage.toggle(() => stage.draw(state));
  else if (e.key.toLowerCase() === "v" && stage.isOpen()) stage.nextScene(e.shiftKey);
  else if (e.key === "Escape") { if (stage.isFull()) stage.close(); else if (app.classList.contains("queue-open")) app.classList.remove("queue-open"); else if (nowpage.isOpen()) closeNow(); }
  else if (e.key === "l") store.toggleLike(state?.current);
});

// ---------- live connection ----------
function onEvent(msg) {
  if (msg.type === "hello" || msg.type === "state") {
    const prev = state;
    if (msg.type === "hello") drawnQueue = "";
    if (!msg.state.queue) {
      // The server only sends the queue when it changed. If we somehow missed that, ask for it.
      msg.state.suggested = prev?.suggested ?? {};
      if (prev && prev.queue_rev === msg.state.queue_rev) msg.state.queue = prev.queue;
      else {
        msg.state.queue = prev?.queue ?? [];
        api("/api/player").then((full) => { if (full.queue_rev >= (state?.queue_rev ?? 0)) { state.queue = full.queue; state.suggested = full.suggested; state.queue_rev = full.queue_rev; drawnQueue = ""; renderQueue(); } }).catch(() => {});
      }
    }
    state = msg.state;
    playingFrom(state.source?.href?.match(/^#\/playlist\/([^/?]+)$/)?.[1] ?? null);  // a playlist can have its own design
    sleepEnds = state.sleep && !state.sleep.end_of_song ? performance.now() + state.sleep.remaining * 1000 : null;
    if (msg.slept) toast("Sleep timer stopped the music. Sleep well.");
    if (msg.resumed) toast(`Picking up where you left off, at ${clock(msg.resumed)}`);
    if (state.current) state.current_liked ? store.liked.add(state.current.id) : store.liked.delete(state.current.id);
    stateAt = performance.now();
    if (isOutput() && state.playing && state.current && !state.external) trace.wanted(state.current.id);
    render(prev);
    engine.sync(state, isOutput() && !state.external, msg.seek);
    if (prev?.current?.id !== state.current?.id && state.playing) people.sameTime(state.current);
    access.songChanged(state.current, state.playing);
    if (prev?.current?.id !== state.current?.id) store.loadPercents();  // the last one counted as a play or a skip
    assist.onState(state);
    video.follow(state);
  } else if (msg.type === "incoming") {
    platforms.onIncoming(msg);
  } else if (msg.type === "speaker") {
    around.onSpeaker(msg);
  } else if (msg.type === "disc") {
    use("records", (m) => m.onEvent(msg));
  } else if (msg.type === "out-now") {
    use("scout", (m) => m.outNow(msg));
  } else if (msg.type === "podcasts") {
    spoken.onEvent(msg);
  } else if (msg.type === "releases") {
    // New albums or singles from artists you follow (or someone looked at What's new).
    views.setNewDot(msg.unseen);
    const f = msg.found ?? [];
    if (f.length === 1) toast(`New ${(f[0].kind || "release").toLowerCase()} from ${f[0].artist}: ${f[0].title}`);
    else if (f.length > 1) toast(`${f.length} new releases from artists and labels you follow. Open What's new (the bell) to see them.`);
  } else if (msg.type === "follows" || msg.type === "synced") {
    store.refreshLibrary();
  } else if (["gaming", "back", "copied"].includes(msg.type)) {
    watch.onEvent(msg);
  } else if (msg.type === "steps") {  // something went wrong on the PC, or someone marked this moment
    trace.keep();
    trace.send();
  } else if (msg.type === "pad") {
    gamepad.remote(msg);
  } else if (msg.type === "onair" || msg.type === "game") {
    desk.onEvent(msg);
  } else if (msg.type === "day") {
    day.onEvent(msg);
  } else if (msg.type === "countdown") {
    calm.onCountdown(msg);
  } else if (msg.type === "call") {
    speakers.onCall(msg);
  } else if (["health", "alarm", "focus"].includes(msg.type)) {
    pc.onEvent(msg);
    if (state) tune.draw(state);
  } else if (["profile", "profiles", "friends", "concerts"].includes(msg.type)) {
    people.onEvent(msg);
  } else if (msg.type === "guests") {
    guests.onEvent(msg);
  } else if (msg.type === "finished") {
    sift.finished(msg, isOutput());
  } else if (msg.type === "stand-in") {
    toast(msg.where === "Spotify" ? `Nothing else would play ${msg.title}, so it plays in the Spotify app` : `YouTube wouldn't play ${msg.title}, so this copy is from ${msg.where}`);
  } else if (msg.type === "milestone") {
    toast(`${msg.title}: your ${msg.plays.toLocaleString()}th play`, { action: "Look back", run: () => (location.hash = "#/look") });
  } else if (msg.type === "signin") { // the Sign in here window finished
    toast(msg.message);
    if (location.hash.startsWith("#/settings")) route();
  } else if (msg.type === "position" && state) {
    state.position = msg.position;
    state.playing = msg.playing;
    stateAt = performance.now();
  }
}

window.addEventListener("pulsar:locked", async () => {
  if ($("#prompt-dialog").open) return;
  let note = "On your PC, open Pulsar's Settings. Under \"Your phone and other devices\" there's a 6-digit code. Type it here.";
  for (;;) {
    const v = await ask({ title: "Connect this device", text: note, value: "", ok: "Connect", placeholder: "6-digit code" });
    if (!v) return;
    const code = v.replace(/\s/g, "");
    if (!/^\d{6}$/.test(code)) { setToken(v.trim()); return location.reload(); } // a full token works too
    try {
      const res = await fetch("/api/pair", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ code }) });
      const data = await res.json();
      if (res.ok) { setToken(data.token); return location.reload(); }
      note = data.detail || "That code didn't work.";
    } catch {
      note = "Couldn't reach Pulsar. Is your PC on with Pulsar open?";
    }
  }
});

// ---------- update button (top right, only on the computer running Pulsar) ----------
const upBtn = $("#btn-update");
let update = null;
function drawUpdate() {
  const n = update?.behind ?? 0;
  upBtn.classList.toggle("ready", n > 0);
  const label = n > 0 ? `Update ready (${n} change${n === 1 ? "" : "s"})` : "Check for updates";
  upBtn.title = label;
  upBtn.setAttribute("aria-label", label);
}
async function refreshUpdate(check = false) {
  const u = await (check ? post("/api/update/check") : api("/api/update")).catch(() => null);
  if (u) { update = u; drawUpdate(); }
  return u;
}
window.addEventListener("pulsar:update", (e) => { update = e.detail; drawUpdate(); });
async function installUpdate() {
  upBtn.classList.add("busy");
  toast("Updating Pulsar. It restarts itself in a moment.");
  const r = await views.applyUpdate();
  if (r?.will_restart) return; // the page reloads when the new version is up
  upBtn.classList.remove("busy");
  refreshUpdate();
}
upBtn.addEventListener("click", async () => {
  if (!(update?.behind > 0)) {
    upBtn.classList.add("busy");
    const u = await refreshUpdate(true);
    upBtn.classList.remove("busy");
    if (!u) return toast("Couldn't check for updates. Is Pulsar still running?");
    if (u.error) return toast(`Couldn't check for updates: ${u.error}`);
    if (!u.behind) return toast(`You're up to date (version ${u.version})`);
  }
  const n = update.behind;
  openMenu(upBtn, [
    { label: `Update ready: ${n} change${n === 1 ? "" : "s"}` },
    ...update.incoming.slice(0, 4).map((m) => ({ label: m })),
    ...(update.incoming.length > 4 ? [{ label: `and ${update.incoming.length - 4} more` }] : []),
    { sep: true },
    { text: "Update and restart", icon: "i-update", run: installUpdate },
    { text: "Version history", icon: "i-list", run: () => (location.hash = "#/settings/history") },
  ]);
});

// Spotify's ••• menu: what the other designs have as buttons along the top.
setTimeout(() => state?.current && aura.offer(toast), 20000);  // once ever, and only while something plays
$("#btn-dots").addEventListener("click", (e) => openMenu(e.currentTarget, [
  { text: "Change the design", icon: "i-paint", run: () => designMenu($("#btn-dots")) },
  { text: "Import music", icon: "i-import", run: () => (location.hash = "#/import") },
  { text: "Player page", icon: "i-disc", run: () => (location.hash = "#/player") },
  { text: "Full screen", icon: "i-full", run: () => stage.toggle(() => stage.draw(state)) },
  { text: "Mini player", icon: "i-mini", run: pc.mini },
  { text: "Type a command (Ctrl + K)", icon: "i-search", run: command.open },
  { sep: true },
  ...(upBtn.hidden ? [] : [{ text: update?.behind ? "Update Pulsar" : "Check for updates", icon: "i-update", run: () => upBtn.click() }]),
  { text: "Settings", icon: "i-gear", run: () => (location.hash = "#/settings") },
]));

setInterval(() => { if (state && pc.focusOn()) tune.draw(state); }, 20000);  // the minutes left

let wasDown = false;
async function start() {
  let gone = false;
  const slow = setTimeout(() => phone.away(), 9000);  // out of reach can also mean no answer at all
  const looks = safe.moveIn(), library = Promise.all([store.refreshLibrary(), people.loadProfiles()]);  // all at once: each is a wait
  const info = await api("/api/info").catch((e) => { gone = !(e instanceof ApiError); return null; });
  clearTimeout(slow);
  if (gone && await phone.away()) return;
  if (!info) return; // locked: the token prompt is up
  if (await looks) return location.reload();  // this window's look, from your old PC
  await library;
  route();
  people.load();
  pc.init();
  plugins.init({ play });
  phone.init({ play, tokenQuery: () => (getToken() ? `?token=${encodeURIComponent(getToken())}` : "") });
  speakers.init({ engine, state: () => state, mine: () => isOutput() && !state?.external, redraw: connect.redraw });
  dropZone(play, (id) => { if (location.hash === `#/playlist/${id}`) route(); });
  api("/api/focus").then((r) => { pc.onFocus(r.focus); if (state) tune.draw(state); }).catch(() => {});
  api("/api/alarm").then((a) => a.ringing && pc.onAlarm({ ringing: true, snooze: a.snooze_minutes })).catch(() => {});
  tour.maybe(!info.used && !store.summary.liked && !store.summary.playlists?.length);
  if (info.can_update) {
    upBtn.hidden = false;
    update = { behind: info.update_available ? 1 : 0, incoming: [] };
    drawUpdate();
    refreshUpdate();
    setTimeout(refreshUpdate, 40000);          // Pulsar looks for updates shortly after it starts
    setInterval(refreshUpdate, 15 * 60000);    // and the button lights up when one lands
  }
  if (info.update_available) toast(info.can_update ? "A Pulsar update is ready. Click the update button at the top right." : "A Pulsar update is ready. Install it on your PC.");
  api("/api/releases").then((r) => views.setNewDot(r.unseen)).catch(() => {});  // the dot on the bell
  trace.ready();
  sharein.arrive();  // another app shared something
  connectEvents(onEvent, (up) => {
    if (!up || wasDown) trace.connection(up);
    if (!up && !wasDown) { wasDown = true; toast("Lost the connection to Pulsar. Reconnecting…"); }
    if (up && wasDown) { wasDown = false; toast("Reconnected"); }
  });
  if ("serviceWorker" in navigator && window.isSecureContext) navigator.serviceWorker.register("sw.js").then(() => setTimeout(keepAll, 20000)).catch((e) => trace.note("page", `Pulsar can't be kept on this device: ${e.message}`, "warn"));
}
start();
