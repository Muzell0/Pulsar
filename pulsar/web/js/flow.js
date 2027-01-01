// Other ways to play (#/ways): music for a drive, scenes, a path between two songs, a year on the radio, cards to
// swipe, the songs inside a DJ set with your own flags, and practising a part at a slower speed.

import { api, post, streamUrl } from "./api.js";
import * as store from "./store.js";
import { applyTheme } from "./theme.js";
import { loadSound } from "./sound.js";
import { loadEq } from "./eq.js";
import { $, $$, artists, ask, attempt, clock, coverHTML, esc, openDialog, plural, toast, undoToast } from "./ui.js";

let ctx;
export const init = (k) => { ctx = { ...ctx, ...k }; };
const icon = (id) => `<svg aria-hidden="true"><use href="#${id}"/></svg>`;
const closer = `<button type="button" class="ghost" data-close>Cancel</button>`;
const songRow = (t) => `${coverHTML(t.cover)}<span><b>${esc(t.title)}</b><small>${esc(artists(t))}</small></span>`;
const seek = (v) => attempt(() => post("/api/player/seek", { value: v }));

// ---------- the page with all of them ----------
const WAYS = [
  ["#/swipe", "i-heart", "Swipe to discover", "15 seconds of something new. Keep it or never see it again."],
  ["#/year", "i-radio", "Year radio", "What you had then, the hits, and what you missed"],
  [() => pathFrom(), "i-link", "From this song to that one", "Your own songs, step by step between two moods"],
  [() => drive(), "i-car", "Fit my drive", "A queue that ends as you arrive, on a song you love"],
  [() => scenes(), "i-image", "Scenes", "Keep a whole moment and bring it back in one tap"],
  ["#/globe", "i-compass", "Spin the globe", "Tap a country and hear what they play there"],
  ["#/coming", "i-calendar", "Coming soon", "Announced albums, with a countdown"],
  ["#/festival", "i-ticket", "Festival planner", "Paste a lineup, learn it before you go"],
  ["#/picture", "i-image", "Read a picture", "A screenshot of a playlist becomes one"],
  ["#/records", "i-disc", "Records you own", "Scan a barcode, or copy a CD"],
  ["#/mygenres", "i-tag", "Your genres", "Everything you have, by what it sounds like"],
  ["#/mood", "i-paint", "Pick a mood", "Point at how you feel"],
  ["#/words", "i-book", "Words to learn", "A language, one lyric at a time"],
  ["#/day", "i-calendar", "Your day as a soundtrack", "Calm before an exam, loud before the gym"],
  ["#/run", "i-clock", "Running mode", "Every beat lands on a step"],
  ["#/intervals", "i-heart", "Interval workout", "Loud to work, quiet to rest"],
  ["#/cards", "i-image", "Cards you can scan", "Point a phone at one and the album plays"],
  ["#/games", "i-dice", "Games", "With your own music"],
  ["#/breathe", "i-moon", "Breathing", "A few quiet minutes"],
  ["#/lines", "i-book", "Lines you love", "Lyrics you kept"],
];
export function ways(main) {
  main.innerHTML = `<div class="page"><h1 class="page-title">More ways to play</h1><div class="game-doors">${WAYS.map(([to, i, name, says], n) =>
    `<a href="${typeof to === "string" ? to : "#/ways"}" data-way="${n}">${icon(i)}<b>${name}</b><small>${says}</small></a>`).join("")}</div></div>`;
  $$("[data-way]", main).forEach((a) => a.addEventListener("click", (e) => { const to = WAYS[a.dataset.way][0]; if (typeof to !== "string") { e.preventDefault(); to(); } }));
}

// ---------- fit my drive ----------
export function drive() {
  const d = openDialog("drive-dialog", "sift-dialog"), lists = store.summary.playlists.filter((p) => p.count > 15);
  d.innerHTML = `<form method="dialog"><h2>Fit my drive</h2><p class="page-sub">The music ends when you arrive, on a song you love.</p>
    <div class="chips">${[10, 15, 25, 40, 60, 90].map((m) => `<button type="button" class="chip" data-min="${m}">${m} min</button>`).join("")}</div>
    <label class="field">Minutes<input name="minutes" type="number" inputmode="numeric" min="5" max="600" value="25" required></label>
    <label class="field">Songs from<select name="source"><option value="liked">Liked Songs</option>${lists.map((p) => `<option value="playlist:${esc(p.id)}">${esc(p.name)}</option>`).join("")}</select></label>
    <div class="dialog-actions">${closer}<button class="pill">Let's go</button></div></form>`;
  const f = $("form", d);
  d.onclick = (e) => { const b = e.target.closest("button"); if (b?.dataset.min) f.minutes.value = b.dataset.min; if (b?.dataset.close !== undefined) d.close(); };
  f.onsubmit = async (e) => {
    e.preventDefault();
    const r = await attempt(() => post("/api/player/drive", { minutes: Number(f.minutes.value), source: f.source.value }));
    if (!r) return;
    d.close();
    const said = `${plural(r.songs, "song")}, done at ${new Date(r.ends * 1000).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" })}. It ends on ${r.last}.`;
    r.undo ? undoToast(said, r.undo) : toast(said);
  };
  d.showModal();
}

// ---------- scenes ----------
const DEVICE = ["pulsar.sound", "pulsar.eq", "pulsar.look"];
export async function scenes() {
  const d = openDialog("scenes-dialog", "sift-dialog");
  const draw = async () => {
    const r = await attempt(() => api("/api/scenes"));
    if (!r) return;
    d.innerHTML = `<form method="dialog"><h2>Scenes</h2><p class="page-sub">A scene keeps the queue, the spot, the speaker, the volume and speed, and this device's sound and design.</p>
      ${r.scenes.length ? `<ul class="scene-list">${r.scenes.map((s) => `<li><button type="button" data-go="${esc(s.id)}">${coverHTML(s.track?.cover)}<span><b>${esc(s.name)}</b><small>${esc(s.track?.title ?? "")}, ${clock(s.position)}${s.speaker ? ` • ${esc(s.speaker)}` : ""}</small></span></button>
        <button type="button" class="icon-btn" data-drop="${esc(s.id)}" aria-label="Remove ${esc(s.name)}">${icon("i-trash")}</button></li>`).join("")}</ul>` : ""}
      <label class="field">Save this moment as<input name="name" maxlength="60" placeholder="Rainy Sunday" autocomplete="off"></label>
      <div class="dialog-actions"><button type="button" class="ghost" data-close>Close</button><button class="pill">Save</button></div></form>`;
    $("form", d).onsubmit = async (e) => {
      e.preventDefault();
      const name = e.target.name.value.trim(), device = {};
      if (!name) return e.target.name.focus();
      for (const k of DEVICE) { device[k] = localStorage.getItem(k) ?? ""; }  // "": the way it comes
      if (await attempt(() => post("/api/scenes", { name, device }))) { toast(`${name} is saved`); draw(); }
    };
  };
  d.onclick = async (e) => {
    const b = e.target.closest("button");
    if (b?.dataset.close !== undefined) d.close();
    if (b?.dataset.go) { const r = await attempt(() => post(`/api/scenes/${b.dataset.go}/play`)); if (r) { d.close(); wear(r); } }
    if (b?.dataset.drop) { const r = await attempt(() => api(`/api/scenes/${b.dataset.drop}`, { method: "DELETE" })); if (r) { undoToast("Scene removed", r.undo); draw(); } }
  };
  await draw();
  d.showModal();
}
function wear(r) {
  for (const k of DEVICE) if (k in r.device) try { r.device[k] ? localStorage.setItem(k, r.device[k]) : localStorage.removeItem(k); } catch { /* private window */ }
  dispatchEvent(new CustomEvent("pulsar:sound", { detail: loadSound() }));
  dispatchEvent(new CustomEvent("pulsar:eq", { detail: loadEq() }));
  applyTheme();
  const said = r.missing ? `${r.name}. ${r.missing} isn't connected, so it plays here.` : r.name;
  r.undo ? undoToast(said, r.undo) : toast(said);
}

// ---------- from this song to that one ----------
/** Find one of your songs. Resolves to the song, or null. */
export async function pickSong(title, text, not = null) {
  const { tracks } = await attempt(() => api("/api/likes")) ?? {};
  if (!tracks) return null;
  const d = openDialog("pick-dialog", "sift-dialog");
  d.innerHTML = `<form method="dialog"><h2>${esc(title)}</h2><p class="page-sub">${esc(text)}</p><input type="search" class="merge-find copy-field" placeholder="Find in your likes" aria-label="Find in your likes"><ul class="scene-list pick-songs"></ul><div class="dialog-actions">${closer}</div></form>`;
  let shown = [];
  const draw = () => {
    const q = $("input", d).value.toLowerCase();
    shown = tracks.filter((t) => t.id !== not && !t.spoken && `${t.title} ${artists(t)}`.toLowerCase().includes(q)).slice(0, 60);
    $("ul", d).innerHTML = shown.map((t, i) => `<li><button type="button" data-i="${i}">${songRow(t)}</button></li>`).join("");
  };
  $("input", d).oninput = draw;
  draw();
  d.showModal();
  return new Promise((done) => {
    let got = null;
    d.onclick = (e) => { const b = e.target.closest("button"); if (b?.dataset.i) { got = shown[b.dataset.i]; d.close(); } if (b?.dataset.close !== undefined) d.close(); };
    d.addEventListener("close", () => done(got), { once: true });
  });
}
export async function pathFrom(a = null) {
  a ??= await pickSong("Where does it start?", "The song to start with.");
  if (!a) return;
  const b = await pickSong("Where does it go?", `From ${a.title} to the song you pick, one step at a time.`, a.id);
  if (!b) return;
  const r = await attempt(() => post("/api/path", { a: store.clean(a), b: store.clean(b), count: 12 }));
  if (!r) return;
  const d = openDialog("path-dialog", "sift-dialog");
  d.innerHTML = `<form method="dialog"><h2>${esc(a.title)} to ${esc(b.title)}</h2><ol class="path-list">${r.tracks.map((t) => `<li>${songRow(t)}</li>`).join("")}</ol>
    <div class="dialog-actions"><button type="button" class="ghost" data-save>Save as playlist</button><button class="pill">Play</button></div></form>`;
  $("[data-save]", d).onclick = async () => {
    const p = await attempt(() => post("/api/playlists", { name: `${a.title} to ${b.title}`, tracks: r.tracks.map(store.clean) }));
    if (p) { d.close(); await store.refreshLibrary(); toast("Saved", { action: "Open it", run: () => (location.hash = `#/playlist/${p.id}`) }); }
  };
  $("form", d).onsubmit = () => ctx.play(r.tracks, 0, { source: null, shuffle: false });
  d.showModal();
}

// ---------- year radio ----------
export async function year(main, arg, alive) {
  const now = new Date().getFullYear(), y = Number(arg);
  if (!y) {
    const decades = [];
    for (let d = Math.floor(now / 10) * 10; d >= 1950; d -= 10) decades.push(d);
    main.innerHTML = `<div class="page"><h1 class="page-title">Year radio</h1><p class="lede">Pick a year and hear it: what you had then, the hits, and what you missed.</p>
      ${decades.map((d) => `<h2 class="shelf-title">${d}s</h2><div class="year-grid">${Array.from({ length: 10 }, (_, i) => d + i).filter((x) => x <= now).map((x) => `<a href="#/year/${x}">${x}</a>`).join("")}</div>`).join("")}</div>`;
    return;
  }
  main.innerHTML = `<div class="page"><h1 class="page-title">${y}</h1><p class="empty">Tuning in…</p></div>`;
  const r = await api(`/api/year/${y}`);
  if (!alive()) return;
  const parts = [["then", `What you played in ${y}`], ["missed", "Hits you missed"], ["out", `Yours that came out in ${y}`]].filter(([k]) => r[k].length);
  main.innerHTML = `<div class="page year-page"><div class="year-head"><a class="icon-btn" href="#/year/${y - 1}" aria-label="${y - 1}">${icon("i-chev-left")}</a><h1>${y}</h1><a class="icon-btn" href="#/year/${y + 1}" aria-label="${y + 1}"${y >= now ? " hidden" : ""}>${icon("i-chev-right")}</a></div>
    ${r.mix.length ? `<p class="centered-row"><button class="pill" data-tune>Play ${y}</button><a class="ghost" href="#/year">Another year</a></p>` : `<p class="empty">${r.failed ? "YouTube Music didn't answer, and you have nothing from this year yet." : "Nothing found for this year."}</p>`}
    ${r.failed && r.mix.length ? `<p class="page-sub centered-row">YouTube Music didn't answer, so this is only your own music.</p>` : ""}${parts.map(([k, t]) => `<h2 class="shelf-title">${t}</h2><div data-list="${k}"></div>`).join("")}</div>`;
  store.absorb(r.mix);
  const source = { href: `#/year/${y}`, title: `${y} radio`, kind: "Radio" };
  $("[data-tune]", main)?.addEventListener("click", () => ctx.play(r.mix, 0, { source, shuffle: false }));
  parts.forEach(([k]) => new ctx.TrackList($(`[data-list="${k}"]`, main), store.absorb(r[k]), {}));
}

// ---------- swipe to discover ----------
const CLIP = 15;
export async function swipe(main, _, alive, cleanup) {
  const audio = new Audio();
  let cards = [], kept = 0, playlist = null, loading = null, busy = false, stopAt = null, failed = null;
  cleanup(() => { audio.pause(); audio.src = ""; removeEventListener("keydown", keys, true); });
  const more = () => (loading ??= api("/api/discover/cards").then((r) => { failed = null; const have = new Set(cards.map((c) => c.id)); cards.push(...r.cards.filter((c) => !have.has(c.id))); return true; }, (e) => { failed = e; throw e; }).finally(() => { loading = null; }));
  main.innerHTML = `<div class="page guess"><h1 class="page-title">Swipe to discover</h1><p class="lede">Songs you don't have, 15 seconds each. Right keeps it, left never shows it again.</p><p><button class="pill" data-start>Start</button></p></div>`;
  const clip = () => {
    const t = cards[0], at = t.duration ? Math.min(t.duration * 0.3, 60) : 0;
    clearTimeout(stopAt);
    audio.src = streamUrl(t.id);
    audio.onloadedmetadata = () => { if (at && audio.seekable.length && audio.seekable.end(0) >= at) audio.currentTime = at; };
    audio.onplaying = () => { const ring = $(".swipe-card.front i.run", main); ring?.classList.add("go"); clearTimeout(stopAt); stopAt = setTimeout(() => audio.pause(), CLIP * 1000); };
    audio.play().catch(() => {});
  };
  const draw = () => {
    if (!alive()) return;
    if (!cards.length) audio.pause();
    if (!cards.length && failed) { main.innerHTML = `<div class="page guess"><p class="empty">Pulsar couldn't get more songs. ${esc(failed.message)}</p><p><button class="pill" data-start>Try again</button></p>${done()}</div>`; return; }
    if (!cards.length) { main.innerHTML = `<div class="page guess"><p class="empty">That's all for now. Like or play something else and there will be more.</p>${done()}</div>`; return; }
    main.innerHTML = `<div class="page guess swipe-page"><div class="swipe-deck">${cards.slice(0, 3).reverse().map((t, i, a) => `<article class="swipe-card${i === a.length - 1 ? " front" : ""}" style="--back:${a.length - 1 - i}">${coverHTML(t.cover)}<i class="run"></i><b>${esc(t.title)}</b><small>${esc(artists(t))}</small><small class="why">${t.because ? `Because of ${esc(t.because)}` : ""}</small><span class="yes">Keep</span><span class="no">Never</span></article>`).join("")}</div>
      <div class="swipe-acts"><button data-no aria-label="Never show it again">${icon("i-x")}</button><button data-again aria-label="Play it again">${icon("i-play")}</button><button data-yes aria-label="Keep it">${icon("i-heart")}</button></div>${done()}</div>`;
    drag($(".swipe-card.front", main));
    clip();
  };
  const done = () => (kept ? `<p class="page-sub">${plural(kept, "song")} kept in <a href="#/playlist/${playlist}"><b>Keepers</b></a></p>` : `<p class="page-sub">Keepers land in their own playlist.</p>`);
  const decide = async (keep) => {
    if (busy || !cards.length) return;
    busy = true;
    const t = cards[0], el = $(".swipe-card.front", main);
    el.classList.add(keep ? "gone-yes" : "gone-no");
    const r = await attempt(() => post("/api/discover", { track: store.clean(t), keep }));
    await new Promise((go) => setTimeout(go, 220));
    busy = false;
    if (!alive()) return;
    if (!r) { el.className = "swipe-card front"; el.style.transform = ""; return; }
    cards.shift();
    if (keep) { kept += 1; playlist = r.playlist; store.refreshLibrary(); }
    if (cards.length < 4) { const wait = more().catch(() => {}); if (!cards.length) { main.innerHTML = `<div class="page guess"><p class="empty"><span class="spinner" aria-hidden="true"></span> Finding more songs…</p></div>`; await wait; } }
    draw();
  };
  const drag = (el) => {
    let from = null, dx = 0;
    el.onpointerdown = (e) => { from = e.clientX; el.setPointerCapture(e.pointerId); el.classList.add("held"); };
    el.onpointermove = (e) => { if (from === null) return; dx = e.clientX - from; el.style.transform = `translateX(${dx}px) rotate(${dx / 22}deg)`; el.dataset.side = dx > 50 ? "yes" : dx < -50 ? "no" : ""; };
    el.onpointerup = el.onpointercancel = () => { if (from === null) return; from = null; el.classList.remove("held"); Math.abs(dx) > 90 ? decide(dx > 0) : (el.style.transform = "", el.dataset.side = ""); dx = 0; };
  };
  const keys = (e) => { if (e.target.closest?.("input, dialog") || !cards.length) return; if (e.key === "ArrowRight" || e.key === "ArrowLeft") { e.preventDefault(); e.stopPropagation(); decide(e.key === "ArrowRight"); } };
  addEventListener("keydown", keys, true);
  main.onclick = async (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.start !== undefined) {
      const words = b.textContent;
      b.disabled = true; b.textContent = "Finding songs…";
      audio.play().catch(() => {});  // from this tap on, the phone lets it play
      ctx.pause();
      if (await attempt(more)) draw(); else if (alive()) { b.disabled = false; b.textContent = words; }
    }
    if (b.dataset.yes !== undefined) decide(true);
    if (b.dataset.no !== undefined) decide(false);
    if (b.dataset.again !== undefined) clip();
  };
}

// ---------- long mixes: the songs inside, and your flags ----------
const isMix = (t) => !!t && !t.spoken && (t.duration || 0) >= 1200;
let mix = { id: null, parts: [], marks: [] }, drawnMix = "";
const partAt = (at) => mix.parts.findLastIndex((p) => p.start <= at + 0.3);
export async function follow(t) {
  const el = $("#np-mix");
  if (!el) return;
  el.hidden = !isMix(t);
  if (!isMix(t)) { if (mix.id) { mix = { id: null, parts: [], marks: [] }; flags(); } return; }
  if (mix.id === t.id) return;
  mix = { id: t.id, parts: [], marks: [] };
  drawnMix = ""; el.innerHTML = ""; flags(); tick();
  const id = encodeURIComponent(t.id), still = () => mix.id === t.id;
  api(`/api/spoken/${id}`).then((r) => { if (still()) { mix.marks = r.marks; if (r.chapters.length && !mix.parts.length) mix.parts = r.chapters.map((c) => ({ ...c, song: "" })); flags(); tick(true); } }).catch(() => {});
  api(`/api/set/${id}?duration=${t.duration}`).then((r) => { if (still() && r.parts.length) { mix.parts = r.parts; flags(); tick(true); } }).catch(() => {});
}
/** Little lines on the seek bar: where songs change, and your flags. */
function flags() {
  const t = ctx.current(), dur = t?.duration || 1;
  for (const input of [$("#seek"), $("#m-seek")]) {
    const box = input?.parentElement;
    if (!box) continue;
    let el = $(".seek-flags", box);
    if (!mix.parts.length && !mix.marks.length) { el?.remove(); continue; }
    if (!el) { el = Object.assign(document.createElement("div"), { className: "seek-flags" }); box.append(el); }
    el.style.left = `${input.offsetLeft}px`;
    el.style.width = `${input.offsetWidth}px`;
    el.innerHTML = mix.parts.slice(1).map((p) => `<i style="left:${(p.start / dur) * 100}%"></i>`).join("") + mix.marks.map((m, i) => `<button data-flag="${i}" style="left:${(m.position / dur) * 100}%" title="${esc(m.note || clock(m.position))}" aria-label="Go to ${esc(m.note || clock(m.position))}"></button>`).join("");
    el.onclick = (e) => { const b = e.target.closest("[data-flag]"); if (b) seek(mix.marks[b.dataset.flag].position); };
  }
}
addEventListener("resize", () => mix.id && flags());
export function tick(now = false) {
  const el = $("#np-mix");
  if (!el || el.hidden || !mix.id) return;
  const i = partAt(ctx.position()), key = `${i} ${mix.parts.length} ${mix.marks.length}`;
  if (key === drawnMix && !now) return;
  drawnMix = key;
  const p = mix.parts[Math.max(0, i)];
  el.innerHTML = `${p ? `<button class="ghost small np-chapter" data-mix>${icon("i-list")}<span>${esc(p.title)}</span></button>${p.song ? `<button class="ghost small" data-love="${Math.max(0, i)}" aria-label="Like ${esc(p.title)}">${icon("i-heart")}</button>` : ""}` : ""}<button class="ghost small" data-drop-flag>${icon("i-pin")}Flag</button>${p ? "" : `<button class="ghost small" data-mix>${icon("i-list")}Songs in it</button>`}`;
}
document.addEventListener("click", (e) => {
  const b = e.target.closest("#np-mix button");
  if (!b) return;
  if (b.dataset.mix !== undefined) mixDialog();
  if (b.dataset.dropFlag !== undefined) flag();
  if (b.dataset.love) love(Number(b.dataset.love));
});
async function flag() {
  const id = mix.id, position = ctx.position(), note = await ask({ title: "Drop a flag here", text: `At ${clock(position)}`, placeholder: "The big drop", ok: "Drop it" });
  if (note === null || note === undefined) return;
  const m = await attempt(() => post("/api/bookmarks", { track: id, position, note }));
  if (m && mix.id === id) { mix.marks = [...mix.marks, m].sort((a, b) => a.position - b.position); flags(); tick(true); toast(`Flag at ${clock(position)}`); }
}
async function love(i) {
  const p = mix.parts[i], r = await attempt(() => post("/api/set-song", { artist: p.artist, song: p.song }));
  if (!r) return;
  const [t] = store.absorb([r.track]);
  if (store.liked.has(t.id) || r.track.liked) return toast(`You already like ${t.title}`);
  await store.toggleLike(t);
}
export function mixDialog() {
  const d = openDialog("mix-dialog", "sift-dialog"), t = ctx.current();
  const draw = () => {
    const now = partAt(ctx.position());
    d.innerHTML = `<form method="dialog"><h2>${esc(t.title)}</h2>${mix.marks.length ? `<h3>Your flags</h3><ul class="mix-list">${mix.marks.map((m, i) => `<li><button type="button" data-mark="${i}"><time>${clock(m.position)}</time><span>${esc(m.note || "Flag")}</span></button><button type="button" class="icon-btn" data-unflag="${i}" aria-label="Remove this flag">${icon("i-trash")}</button></li>`).join("")}</ul>` : ""}
      ${mix.parts.length ? `<h3>Songs in it</h3><ul class="mix-list">${mix.parts.map((p, i) => `<li${i === now ? ' class="on"' : ""}><button type="button" data-part="${i}"><time>${clock(p.start)}</time><span>${esc(p.title)}</span></button>${p.song ? `<button type="button" class="icon-btn" data-love="${i}" aria-label="Like ${esc(p.title)}">${icon("i-heart")}</button>` : ""}</li>`).join("")}</ul>` : `<p class="page-sub">There's no list of songs under this one. If you have it, paste it here, one song a line with its time.</p>`}
      <details${mix.parts.length ? "" : " open"}><summary>${mix.parts.length ? "Paste another list" : "Paste the list"}</summary><textarea rows="5" placeholder="0:00 Artist - Song&#10;4:15 Artist - Song" aria-label="Songs with their times"></textarea><button type="button" class="ghost small" data-paste>Use this list</button></details>
      <div class="dialog-actions"><button class="pill">Done</button></div></form>`;
    $(".on", d)?.scrollIntoView({ block: "center" });
  };
  d.onclick = async (e) => {
    const b = e.target.closest("button"), x = b?.dataset ?? {};
    if (x.mark) seek(mix.marks[x.mark].position);
    if (x.part) { await seek(mix.parts[x.part].start); $$("li.on", d).forEach((l) => l.classList.remove("on")); b.closest("li").classList.add("on"); }
    if (x.love) love(Number(x.love));
    if (x.unflag && await attempt(() => api(`/api/bookmarks/${mix.marks[x.unflag].id}`, { method: "DELETE" }))) { mix.marks.splice(x.unflag, 1); flags(); tick(true); draw(); }
    if (x.paste !== undefined) { const r = await attempt(() => api(`/api/set/${encodeURIComponent(t.id)}`, { method: "PUT", body: { text: $("textarea", d).value, duration: t.duration } })); if (r) { mix.parts = r.parts; flags(); tick(true); draw(); } }
  };
  draw();
  d.showModal();
}
export const mixRows = (t) => (isMix(t) ? [{ text: "Songs in this mix, and flags", icon: "i-list", run: mixDialog }] : []);

// ---------- practice ----------
let practising = null;
export function practise() {
  const s = ctx.state(), t = s.current;
  if (!s.loop) return toast("Loop a section first, then practise it");
  // What the speed was: back to that afterwards, for this kind of track (long ones remember theirs).
  const was = practising?.was ?? s.speed ?? 1, long = !!t.spoken || (t.duration || 0) >= 1200;
  practising?.stop();
  const el = Object.assign(document.createElement("div"), { className: "practice" });
  el.setAttribute("role", "group"); el.setAttribute("aria-label", "Practice");
  let speed = 0.7, passes = 0, last = ctx.position(), auto = true;
  const set = (v) => { speed = Math.round(Math.max(0.5, Math.min(1, v)) * 100) / 100; passes = 0; attempt(() => post("/api/player/speed", { speed, long })); draw(); };
  const draw = () => {
    el.innerHTML = `<b>${Math.round(speed * 100)}%</b><div class="practice-bar"><i style="width:${((speed - 0.5) / 0.5) * 100}%"></i></div><button class="ghost small" data-slow>Slower</button><button class="pill small" data-got>${speed >= 1 ? "Full speed" : "Got it"}</button>
      <label class="switch"><input type="checkbox"${auto ? " checked" : ""}>Speed up every 3 times</label><button class="icon-btn" data-x aria-label="Stop practising">${icon("i-x")}</button><span class="practice-dots" aria-hidden="true">${"<i></i>".repeat(passes)}</span>`;
  };
  const stop = () => { clearInterval(watch); el.remove(); practising = null; post("/api/player/speed", { speed: was, long }).catch(() => {}); };
  const watch = setInterval(() => {
    const now = ctx.state();
    if (now?.current?.id !== t.id || !now.loop) return stop();
    const at = ctx.position();
    if (at < last - 0.5 && now.playing) { passes += 1; if (auto && passes >= 3 && speed < 1) set(speed + 0.05); else { passes %= 3; draw(); } }
    last = at;
  }, 150);
  el.onclick = (e) => { const b = e.target.closest("button")?.dataset; if (!b) return; if (b.slow !== undefined) set(speed - 0.05); if (b.got !== undefined && speed < 1) set(speed + 0.05); if (b.x !== undefined) stop(); };
  el.onchange = (e) => { auto = e.target.checked; };
  document.body.append(el);
  practising = { stop, was };
  set(0.7);
}
