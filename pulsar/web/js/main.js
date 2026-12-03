// Pulsar web player: views, the now-playing panel, the player bar, wiring.

import { api, post, clientId, connectEvents, setToken, ApiError } from "./api.js";
import { Engine } from "./engine.js";

const $ = (s, root = document) => root.querySelector(s);
const $$ = (s, root = document) => [...root.querySelectorAll(s)];

const app = $(".app");
const audio = $("#audio");

let state = null;          // last full state from the server
let stateAt = 0;           // when we got it (for interpolating remote progress)
let seeking = false;       // user is dragging the seek bar
let searchKind = "songs";
const lists = { search: [], library: [], liked: [], recent: [] };
const likedIds = new Set();

// ---------- helpers ----------
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const artists = (t) => (t.artists?.length ? t.artists.join(", ") : "Unknown artist");
const clock = (s) => {
  if (!Number.isFinite(s) || s < 0) return "0:00";
  s = Math.floor(s);
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = String(s % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${sec}` : `${m}:${sec}`;
};
const isOutput = () => state?.output?.id === clientId;

let toastTimer;
function toast(msg) {
  const el = $("#toast");
  el.textContent = msg;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (el.hidden = true), 3200);
}

async function attempt(fn) {
  try { return await fn(); } catch (e) { toast(e instanceof ApiError ? e.message : "Couldn't reach Pulsar. Is it still running?"); }
}

// ---------- engine (only does anything on the speaker device) ----------
const engine = new Engine(audio, {
  onBlocked: () => ($("#unlock").hidden = false),
  onError: () => {
    toast(`Couldn't play ${state?.current?.title ?? "that song"}. Skipping it.`);
    setTimeout(() => post("/api/player/next").catch(() => {}), 1200);
  },
  onEnergy: (e) => document.documentElement.style.setProperty("--energy", e.toFixed(3)),
});
$("#unlock").addEventListener("click", () => { $("#unlock").hidden = true; engine.play(); });

// ---------- views ----------
function go(view) {
  app.dataset.view = view;
  $$(".nav-btn").forEach((b) => (b.dataset.go === view ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current")));
  $$(".pane").forEach((p) => (p.hidden = p.dataset.pane !== view && !(view === "now" && p.dataset.pane === "search")));
  if (view === "library") loadLibrary();
  if (view === "liked") loadList("liked", "/api/likes", "Songs you like show up here. Tap the heart on any song.");
  if (view === "recent") loadList("recent", "/api/recent", "Songs you play show up here.");
}
$$(".nav-btn").forEach((b) => b.addEventListener("click", () => go(b.dataset.go)));

function rowHTML(t, i) {
  const cur = state?.current?.id === t.id;
  const thumb = t.cover
    ? `<img class="thumb" src="${esc(t.cover)}" alt="" loading="lazy">`
    : `<div class="thumb blank"><svg><use href="#i-pulsar"/></svg></div>`;
  return `<div class="row${cur ? " is-current" : ""}" data-i="${i}" role="button" tabindex="0" aria-label="Play ${esc(t.title)} by ${esc(artists(t))}">
    ${thumb}
    <div class="r-main"><div class="r-title">${esc(t.title)}</div><div class="r-sub">${esc(artists(t))}</div></div>
    <div class="r-album">${esc(t.album ?? "")}</div>
    <div class="r-time">${t.duration ? clock(t.duration) : ""}</div>
    <button class="icon-btn like" data-act="like" aria-label="Like" aria-pressed="${likedIds.has(t.id)}"><svg><use href="#i-heart"/></svg></button>
    <button class="icon-btn more" data-act="more" aria-label="More options" aria-haspopup="menu"><svg><use href="#i-more"/></svg></button>
  </div>`;
}

function renderList(name, emptyMsg) {
  const el = $(`[data-list="${name}"]`);
  const tracks = lists[name];
  el.innerHTML = tracks.length ? tracks.map(rowHTML).join("") : `<p class="empty">${esc(emptyMsg)}</p>`;
  el.dataset.empty = emptyMsg;
}

function rememberLikes(tracks) {
  tracks.forEach((t) => (t.liked ? likedIds.add(t.id) : likedIds.delete(t.id)));
}

function skeleton(name, n = 6) {
  $(`[data-list="${name}"]`).innerHTML = '<div class="skeleton"></div>'.repeat(n);
}

async function loadList(name, url, emptyMsg) {
  const data = await attempt(() => api(url));
  if (!data) return;
  lists[name] = data.tracks;
  rememberLikes(data.tracks);
  renderList(name, emptyMsg);
}

// List interactions (shared by every list): play, like, more.
$$("[data-list]").forEach((el) => {
  const name = el.dataset.list;
  el.addEventListener("click", (e) => {
    const row = e.target.closest(".row");
    if (!row) return;
    const i = Number(row.dataset.i);
    const t = lists[name][i];
    const act = e.target.closest("[data-act]")?.dataset.act;
    if (act === "like") return toggleLike(t);
    if (act === "more") return openTrackMenu(e.target.closest("[data-act]"), t);
    attempt(() => post("/api/player/play", { tracks: lists[name], start: i }));
  });
  el.addEventListener("keydown", (e) => {
    if ((e.key === "Enter" || e.key === " ") && e.target.classList.contains("row")) {
      e.preventDefault();
      e.target.click();
    }
  });
});

// ---------- search ----------
let searchSeq = 0;
$("#search-form").addEventListener("submit", (e) => { e.preventDefault(); runSearch(); });
$$(".seg button").forEach((b) => b.addEventListener("click", () => {
  searchKind = b.dataset.kind;
  $$(".seg button").forEach((x) => x.setAttribute("aria-checked", String(x === b)));
  if ($("#search-input").value.trim()) runSearch();
}));

async function runSearch() {
  const q = $("#search-input").value.trim();
  if (!q) return;
  const seq = ++searchSeq;
  skeleton("search");
  const data = await attempt(() => api(`/api/search?q=${encodeURIComponent(q)}&kind=${searchKind}`));
  if (seq !== searchSeq) return; // a newer search already started
  lists.search = data?.tracks ?? [];
  rememberLikes(lists.search);
  renderList("search", data ? `Nothing found for "${q}". Try fewer words or check the spelling.` : "Search didn't go through. Try again.");
}

// ---------- library ----------
let filterTimer;
async function loadLibrary() {
  const q = $("#library-filter").value.trim();
  const data = await attempt(() => api(`/api/library?q=${encodeURIComponent(q)}`));
  if (!data) return;
  lists.library = data.tracks;
  rememberLikes(data.tracks);
  const msg = data.total === 0
    ? "No local files yet. Add your music folders to music_dirs in pulsar.toml, then rescan."
    : `No files match "${q}".`;
  renderList("library", msg);
}
$("#library-filter").addEventListener("input", () => { clearTimeout(filterTimer); filterTimer = setTimeout(loadLibrary, 180); });
$("#rescan").addEventListener("click", async () => {
  $("#rescan").disabled = true;
  const r = await attempt(() => post("/api/library/rescan"));
  $("#rescan").disabled = false;
  if (r) { toast(`Library has ${r.total} songs.`); loadLibrary(); }
});
$("#play-liked").addEventListener("click", () => lists.liked.length && attempt(() => post("/api/player/play", { tracks: lists.liked })));

// ---------- likes ----------
async function toggleLike(t) {
  if (!t) return;
  const liked = likedIds.has(t.id);
  liked ? likedIds.delete(t.id) : likedIds.add(t.id);
  refreshLikeButtons();
  const ok = await attempt(() => (liked ? api(`/api/likes/${encodeURIComponent(t.id)}`, { method: "DELETE" }) : api("/api/likes", { method: "PUT", body: t })));
  if (!ok) { liked ? likedIds.add(t.id) : likedIds.delete(t.id); refreshLikeButtons(); }
  else toast(liked ? "Removed from Liked" : "Added to Liked");
}

function refreshLikeButtons() {
  for (const [name, tracks] of Object.entries(lists)) {
    $$(`[data-list="${name}"] .row`).forEach((row) => {
      const t = tracks[Number(row.dataset.i)];
      if (t) $(".like", row).setAttribute("aria-pressed", String(likedIds.has(t.id)));
    });
  }
  const cur = state?.current;
  $("#np-like").setAttribute("aria-pressed", String(!!cur && likedIds.has(cur.id)));
}
$("#np-like").addEventListener("click", () => toggleLike(state?.current));

// ---------- menus ----------
const menu = $("#menu");
function openMenu(anchor, items) {
  menu.innerHTML = items.map((it, i) =>
    it.label ? `<p>${esc(it.label)}</p>` : `<button role="menuitem${it.checked !== undefined ? "radio" : ""}" data-i="${i}" ${it.checked !== undefined ? `aria-checked="${it.checked}"` : ""}>${esc(it.text)}</button>`
  ).join("");
  menu.hidden = false;
  const r = anchor.getBoundingClientRect();
  const mw = menu.offsetWidth, mh = menu.offsetHeight;
  menu.style.left = `${Math.max(8, Math.min(innerWidth - mw - 8, r.right - mw))}px`;
  menu.style.top = `${r.bottom + mh + 8 > innerHeight ? r.top - mh - 6 : r.bottom + 6}px`;
  menu.onclick = (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    closeMenu();
    items[Number(b.dataset.i)].run();
  };
  $("button", menu)?.focus();
}
function closeMenu() { menu.hidden = true; }
document.addEventListener("pointerdown", (e) => { if (!menu.hidden && !menu.contains(e.target) && !e.target.closest("[aria-haspopup]")) closeMenu(); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeMenu(); });

function openTrackMenu(anchor, t) {
  const items = [
    { text: "Play next", run: () => attempt(async () => { await post("/api/player/next-up", { tracks: [t] }); toast(`${t.title} plays next`); }) },
    { text: "Add to queue", run: () => attempt(async () => { await post("/api/player/add", { tracks: [t] }); toast(`Added ${t.title} to the queue`); }) },
  ];
  if (t.source === "youtube") items.push({ text: "Start radio", run: () => startRadio(t) });
  openMenu(anchor, items);
}

async function startRadio(t) {
  const data = await attempt(() => api(`/api/radio/${encodeURIComponent(t.id)}`));
  if (!data) return;
  await attempt(() => post("/api/player/play", { tracks: [t, ...data.tracks] }));
  toast(`Radio started from ${t.title}`);
}
$("#np-radio").addEventListener("click", () => state?.current && startRadio(state.current));

$("#btn-device").addEventListener("click", () => {
  const clients = state?.clients ?? [];
  const items = [{ label: "Play on" }, ...clients.map((c) => ({
    text: c.id === clientId ? `${c.name} (this one)` : c.name,
    checked: state?.output?.id === c.id,
    run: () => attempt(() => post("/api/player/output", { client: c.id })),
  }))];
  openMenu($("#btn-device"), items);
});

// ---------- transport ----------
$("#btn-play").addEventListener("click", () => attempt(() => post("/api/player/toggle")));
$("#btn-next").addEventListener("click", () => attempt(() => post("/api/player/next")));
$("#btn-prev").addEventListener("click", () => attempt(() => post("/api/player/previous")));
$("#btn-repeat").addEventListener("click", () => {
  const next = { off: "all", all: "one", one: "off" }[$("#btn-repeat").dataset.mode];
  attempt(() => post("/api/player/repeat", { mode: next }));
});
$("#q-shuffle").addEventListener("click", () => attempt(() => post("/api/player/shuffle")));
$("#q-clear").addEventListener("click", () => attempt(() => post("/api/player/clear")));

const seek = $("#seek");
seek.addEventListener("input", () => { seeking = true; setFill(seek); $("#t-pos").textContent = clock(Number(seek.value)); });
seek.addEventListener("change", () => { seeking = false; attempt(() => post("/api/player/seek", { value: Number(seek.value) })); });

const vol = $("#volume");
let volTimer;
vol.addEventListener("input", () => {
  setFill(vol);
  if (isOutput()) audio.volume = Number(vol.value); // instant locally, synced shortly after
  clearTimeout(volTimer);
  volTimer = setTimeout(() => attempt(() => post("/api/player/volume", { value: Number(vol.value) })), 150);
});

function setFill(input) {
  const max = Number(input.max) || 1;
  input.style.setProperty("--fill", `${(Number(input.value) / max) * 100}%`);
}

// Queue clicks
$("#queue").addEventListener("click", (e) => {
  const li = e.target.closest(".q-item");
  if (!li) return;
  const i = Number(li.dataset.i);
  if (e.target.closest("[data-act=remove]")) return attempt(() => post("/api/player/remove", { index: i }));
  attempt(() => post("/api/player/jump", { index: i }));
});

// ---------- rendering state ----------
function render(prev) {
  const s = state;
  const t = s.current;
  app.classList.toggle("is-playing", s.playing);

  // play button
  $("#btn-play use").setAttribute("href", s.playing ? "#i-pause" : "#i-play");
  $("#btn-play").setAttribute("aria-label", s.playing ? "Pause" : "Play");

  // track text + art
  if (!prev || prev.current?.id !== t?.id) {
    $("#np-title").textContent = t ? t.title : "Nothing playing";
    $("#np-artist").textContent = t ? artists(t) : "Pick a song to start";
    $("#bar-title").textContent = t ? t.title : "Nothing playing";
    $("#bar-artist").textContent = t ? artists(t) : "";
    for (const id of ["#np-art", "#bar-art"]) {
      const img = $(id);
      img.hidden = !t?.cover;
      if (t?.cover) img.src = t.cover;
    }
    $("#np-blank").hidden = !!t?.cover;
    $("#np-like").disabled = !t;
    $("#np-radio").disabled = !t || t.source !== "youtube";
    document.title = t ? `${t.title} · Pulsar` : "Pulsar";
    $$(".row").forEach((row) => {
      const name = row.parentElement.dataset.list;
      row.classList.toggle("is-current", lists[name]?.[Number(row.dataset.i)]?.id === t?.id);
    });
    updateMediaSession(t);
  }
  refreshLikeButtons();

  // repeat
  $("#btn-repeat").dataset.mode = s.repeat;
  $("#btn-repeat").setAttribute("aria-label", `Repeat: ${s.repeat}`);

  // volume (don't fight the slider while it's being dragged)
  if (document.activeElement !== vol) { vol.value = s.volume; setFill(vol); }

  // speaker
  const out = s.output;
  const here = out?.id === clientId;
  const line = $("#device-line");
  line.textContent = !out ? "No speaker picked" : here ? "Playing on this device" : `Playing on ${out.name}`;
  line.classList.toggle("is-elsewhere", !!out && !here);
  $("#btn-device").classList.toggle("is-elsewhere", !!out && !here);

  // seek range
  seek.max = t?.duration || 1;
  seek.disabled = !t;

  renderQueue();
}

function renderQueue() {
  const s = state;
  const q = $("#queue");
  if (!s.queue.length) { q.innerHTML = `<li class="q-empty">The queue is empty. Play something and it lands here.</li>`; return; }
  q.innerHTML = s.queue.map((t, i) => `
    <li class="q-item${i === s.index ? " is-current" : ""}${i < s.index ? " is-past" : ""}" data-i="${i}">
      <div class="r-main"><div class="r-title">${esc(t.title)}</div><div class="r-sub">${esc(artists(t))}</div></div>
      <button class="icon-btn" data-act="remove" aria-label="Remove ${esc(t.title)} from queue"><svg><use href="#i-x"/></svg></button>
    </li>`).join("");
  q.querySelector(".is-current")?.scrollIntoView({ block: "nearest" });
}

function currentPosition() {
  if (!state?.current) return 0;
  if (isOutput() && audio.getAttribute("src")) return engine.position;
  return state.position + (state.playing ? (performance.now() - stateAt) / 1000 : 0);
}

setInterval(() => {
  if (!state || seeking) return;
  const pos = Math.min(currentPosition(), Number(seek.max));
  seek.value = pos;
  setFill(seek);
  $("#t-pos").textContent = clock(pos);
  $("#t-dur").textContent = clock(state.current?.duration ?? 0);
}, 250);

// ---------- media keys / lock screen ----------
function updateMediaSession(t) {
  if (!("mediaSession" in navigator)) return;
  navigator.mediaSession.metadata = t ? new MediaMetadata({
    title: t.title, artist: artists(t), album: t.album ?? "",
    artwork: t.cover ? [{ src: new URL(t.cover, location.href).href, sizes: "512x512" }] : [],
  }) : null;
}
if ("mediaSession" in navigator) {
  const ms = navigator.mediaSession;
  ms.setActionHandler("play", () => post("/api/player/resume").catch(() => {}));
  ms.setActionHandler("pause", () => post("/api/player/pause").catch(() => {}));
  ms.setActionHandler("nexttrack", () => post("/api/player/next").catch(() => {}));
  ms.setActionHandler("previoustrack", () => post("/api/player/previous").catch(() => {}));
  try { ms.setActionHandler("seekto", (d) => post("/api/player/seek", { value: d.seekTime }).catch(() => {})); } catch {}
}

// ---------- keyboard ----------
document.addEventListener("keydown", (e) => {
  const typing = e.target.closest("input, textarea, [contenteditable]") && e.target.type !== "range";
  if (typing || e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.key === "/") { e.preventDefault(); go("search"); $("#search-input").focus(); }
  else if (e.key === " " && !e.target.closest("button, .row")) { e.preventDefault(); $("#btn-play").click(); }
  else if (e.key === "n") $("#btn-next").click();
  else if (e.key === "p") $("#btn-prev").click();
  else if (e.key === "l") toggleLike(state?.current);
});

// ---------- auth ----------
window.addEventListener("pulsar:locked", () => { const d = $("#token-dialog"); if (!d.open) d.showModal(); });
$("#token-form").addEventListener("submit", () => {
  setToken($("#token-input").value.trim());
  location.reload();
});

// ---------- live connection ----------
function onEvent(msg) {
  if (msg.type === "hello" || msg.type === "state") {
    const prev = state;
    state = msg.state;
    stateAt = performance.now();
    render(prev);
    engine.sync(state, isOutput(), msg.seek);
  } else if (msg.type === "position" && state) {
    state.position = msg.position;
    state.playing = msg.playing;
    stateAt = performance.now();
  }
}

let wasDown = false;
async function start() {
  const info = await api("/api/info").catch(() => null);
  if (!info) return; // locked: the dialog is up
  connectEvents(onEvent, (up) => {
    if (!up && !wasDown) { wasDown = true; toast("Lost the connection to Pulsar. Reconnecting…"); }
    if (up && wasDown) { wasDown = false; toast("Reconnected"); }
  });
}

go("search");
start();
