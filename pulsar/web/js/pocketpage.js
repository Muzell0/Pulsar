// The page that plays the songs kept on this phone (pocket.html). It never needs the PC.

import * as pocket from "./pocket.js";

const $ = (s, root = document) => root.querySelector(s), sound = $("#sound");
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const by = (t) => (t.artists ?? []).join(", ") || "Unknown artist";
const clock = (s) => `${Math.floor((s || 0) / 60)}:${String(Math.floor((s || 0) % 60)).padStart(2, "0")}`;
const P = { play: '<svg viewBox="0 0 24 24" class="solid"><path class="solid" d="M8 4.500v15l12-7.500z"/></svg>', pause: '<svg viewBox="0 0 24 24"><path class="solid" d="M6 5h4.200v14H6zM13.8 5H18v14h-4.200z"/></svg>',
  next: '<svg viewBox="0 0 24 24"><path class="solid" d="M5 5v14l11-7zM16.5 5H19v14h-2.500z"/></svg>', prev: '<svg viewBox="0 0 24 24"><path class="solid" d="M19 5v14L8 12zM5 5h2.500v14H5z"/></svg>',
  mix: '<svg viewBox="0 0 24 24"><path d="M16.5 4H20v3.500M20 4l-6.5 6.500M16.5 20H20v-3.500M20 20 4 4M4 20l5.5-5.5"/></svg>', again: '<svg viewBox="0 0 24 24"><path d="M17 3.5 20 6.500l-3 3M4 11.500v-1a4 4 0 0 1 4-4h12M7 20.500l-3-3 3-3M20 12.500v1a4 4 0 0 1-4 4H4"/></svg>', down: '<svg viewBox="0 0 24 24"><path d="m6 9 6 6 6-6"/></svg>' };

const pics = new Map();
async function pic(id) {
  if (!pics.has(id)) pics.set(id, pocket.cover(id));
  return pics.get(id);
}
const art = (id) => `<i data-pic="${esc(id)}" aria-hidden="true">♪</i>`;
function fillPics(root) {
  root.querySelectorAll("i[data-pic]").forEach(async (i) => {
    const u = await pic(i.dataset.pic);
    if (u && i.isConnected) i.replaceWith(Object.assign(new Image(), { src: u, alt: "" }));
  });
}

// ---------- playing ----------
let queue = [], order = [], at = 0, mix = false, again = false, ahead = null, url = "", counted = false;
const now = () => queue[order[at]];
const shuffled = (n, first) => { const o = [...Array(n).keys()].filter((i) => i !== first); for (let i = o.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [o[i], o[j]] = [o[j], o[i]]; } return first === null ? o : [first, ...o]; };
const nextAt = () => (at + 1 < order.length ? at + 1 : again ? 0 : -1);

function start(tracks, first = null) {
  queue = tracks;
  order = mix ? shuffled(tracks.length, first) : [...tracks.keys()];
  go(mix ? 0 : first ?? 0);
}
async function go(i, silent = false) {
  if (!order[i] && order[i] !== 0) return;
  at = i;
  counted = false;
  const t = now(), ready = ahead?.id === t.id ? ahead.url : await pocket.audio(t.id);
  if (ahead && ahead.id !== t.id) URL.revokeObjectURL(ahead.url);
  ahead = null;
  if (now() !== t) return;
  if (!ready) return nextAt() > at ? go(nextAt()) : undefined;
  const old = url;
  sound.src = url = ready;
  if (old) URL.revokeObjectURL(old);
  if (!silent) sound.play().catch(() => {});
  draw();
  lockScreen(t);
  const n = queue[order[nextAt()]];  // ready before it's needed: a locked phone gives no time to look
  if (n && n.id !== t.id) pocket.audio(n.id).then((u) => { if (u && queue[order[nextAt()]] === n && !ahead) ahead = { id: n.id, url: u }; });
}
const next = () => { const n = nextAt(); n >= 0 ? go(n) : (sound.pause(), (sound.currentTime = 0)); };
const back = () => (sound.currentTime > 3 || at === 0 ? (sound.currentTime = 0) : go(at - 1));
const toggle = () => (sound.paused ? sound.play().catch(() => {}) : sound.pause());

async function lockScreen(t) {
  if (!("mediaSession" in navigator)) return;
  const u = await pic(t.id);
  if (now() !== t) return;
  navigator.mediaSession.metadata = new MediaMetadata({ title: t.title, artist: by(t), album: t.album ?? "", artwork: u ? [{ src: u, sizes: "512x512" }] : [] });
}
if ("mediaSession" in navigator) for (const [k, f] of Object.entries({ play: toggle, pause: toggle, nexttrack: next, previoustrack: back, seekto: (e) => { sound.currentTime = e.seekTime; } })) try { navigator.mediaSession.setActionHandler(k, f); } catch {}

sound.addEventListener("ended", next);
sound.addEventListener("error", () => { if (sound.src && nextAt() > at) next(); });
for (const e of ["play", "pause"]) sound.addEventListener(e, draw);
sound.addEventListener("timeupdate", () => {
  const t = now(), long = sound.duration;
  if (t && !counted && sound.currentTime > Math.min(30, (long || 60) / 2)) { counted = true; pocket.played(t); }
  const s = $("#now input");
  if (s && !$("#now").hidden && !s.matches(":active")) { s.max = long || t?.duration || 0; s.value = sound.currentTime; $("#now .times").innerHTML = `<span>${clock(sound.currentTime)}</span><span>${clock(long || t?.duration)}</span>`; }
});

// ---------- the page ----------
let list = null;  // the open list's key
const row = (t, i) => `<button class="row${now()?.id === t.id ? " on" : ""}" data-song="${i}">${art(t.id)}<span><b>${esc(t.title)}</b><small>${esc(by(t))}</small></span></button>`;
const songs = () => (list === "*" ? Object.values(pocket.book.songs).map((s) => s.track) : pocket.tracksOf(list));

function drawPage() {
  const lists = Object.entries(pocket.book.lists), all = Object.keys(pocket.book.songs).length;
  $("header h1").textContent = list ? (list === "*" ? "All songs" : pocket.book.lists[list]?.name ?? "") : "On this phone";
  $("#back").hidden = !list;
  const page = $("#page");
  if (!all) page.innerHTML = `<p class="empty">No songs are saved on this phone yet. When Pulsar is in reach, open a playlist's menu and pick Save on this phone.</p>`;
  else if (list) { const t = songs(); page.innerHTML = `<div class="start"><button class="main" data-all>Play</button><button data-mix>Shuffle</button></div>${t.map(row).join("")}`; }
  else page.innerHTML = [...(lists.length > 1 ? [["*", { name: "All songs" }]] : []), ...lists].map(([k, l]) => {
    const t = k === "*" ? Object.values(pocket.book.songs).map((s) => s.track) : pocket.tracksOf(k);
    return `<button class="row" data-list="${esc(k)}">${art(t[0]?.id ?? "")}<span><b>${esc(l.name)}</b><small>${t.length} song${t.length === 1 ? "" : "s"}</small></span></button>`;
  }).join("");
  fillPics(page);
}
function draw() {
  const t = now(), bar = $("#bar"), full = $("#now");
  bar.hidden = !t;
  if (!t) return;
  document.querySelectorAll(".row[data-song]").forEach((r) => r.classList.toggle("on", songs()[r.dataset.song]?.id === t.id));
  const key = sound.paused ? P.play : P.pause, word = sound.paused ? "Play" : "Pause";
  bar.innerHTML = `<button class="open" aria-label="Open Now playing">${art(t.id)}<span><b>${esc(t.title)}</b><small>${esc(by(t))}</small></span></button><button class="go" data-do="toggle" aria-label="${word}">${key}</button><button class="go" data-do="next" aria-label="Next">${P.next}</button>`;
  fillPics(bar);
  if (full.hidden) return;
  full.innerHTML = `<button class="down" data-do="close" aria-label="Close">${P.down}</button><div class="art">${art(t.id)}</div><div><h2>${esc(t.title)}</h2><small>${esc(by(t))}</small></div>
    <div><input type="range" min="0" max="${sound.duration || t.duration || 0}" step="0.5" value="${sound.currentTime}" aria-label="Where in the song"><div class="times"><span>${clock(sound.currentTime)}</span><span>${clock(sound.duration || t.duration)}</span></div></div>
    <div class="keys"><button data-do="mix" class="${mix ? "on" : ""}" aria-pressed="${mix}" aria-label="Shuffle">${P.mix}</button><button data-do="back" aria-label="Previous">${P.prev}</button><button class="big" data-do="toggle" aria-label="${word}">${key}</button><button data-do="next" aria-label="Next">${P.next}</button><button data-do="again" class="${again ? "on" : ""}" aria-pressed="${again}" aria-label="Repeat">${P.again}</button></div>`;
  fillPics(full);
}
const actions = {
  toggle, next, back, close: () => { $("#now").hidden = true; },
  mix: () => { mix = !mix; const i = order[at]; order = mix ? shuffled(queue.length, i) : [...queue.keys()]; at = mix ? 0 : i; draw(); },
  again: () => { again = !again; draw(); },
};
document.addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  if (b.dataset.do) actions[b.dataset.do]();
  else if (b.dataset.list) { list = b.dataset.list; drawPage(); scrollTo(0, 0); }
  else if (b.dataset.song) start(songs(), +b.dataset.song);
  else if (b.dataset.all !== undefined) { mix = false; start(songs()); }
  else if (b.dataset.mix !== undefined) { mix = true; start(songs()); }
  else if (b.id === "back") { list = null; drawPage(); }
  else if (b.classList.contains("open")) { $("#now").hidden = false; draw(); }
});
$("#now").addEventListener("input", (e) => { if (e.target.matches("input")) sound.currentTime = +e.target.value; });

// ---------- back to Pulsar ----------
async function inReach() {
  const stop = new AbortController(), t = setTimeout(() => stop.abort(), 5000);
  try { return (await fetch("/api/info", { signal: stop.signal })).status < 500; } catch { return false; } finally { clearTimeout(t); }
}
async function look() {
  const up = await inReach();
  $("#why").textContent = up ? "Your PC is in reach." : "Your PC can't be reached right now, so this plays what's saved here.";
  return up;
}
$("#home").addEventListener("click", async (e) => {
  const b = e.currentTarget;
  b.disabled = true;
  b.textContent = "Looking…";
  if (await look()) return void (location.href = "./#/home");
  b.disabled = false;
  b.textContent = "Try again";
});

await pocket.open();
drawPage();
look();
document.addEventListener("visibilitychange", () => { if (!document.hidden) look(); });
