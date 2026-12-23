// The full-page player some designs open when you click the song (shell.js, player: "page"):
// tabs for the queue, the whole lyrics and similar songs, and the big waveform.
// The cover, song title and queue are the same elements the side panel uses.

import { api, post } from "./api.js";
import { $, $$, esc, art, artists } from "./ui.js";
import { spell } from "./words.js";
import * as nowlyrics from "./nowlyrics.js";
import * as karaoke from "./karaoke.js";
import * as store from "./store.js";
import * as wave from "./wave.js";
import { shell } from "./shell.js";

const app = $(".app"), np = $(".np"), box = $("#np-full"), tabs = $("#np-tabs");
let ctx;             // { play, enqueue, seek, position }
let song = null;
let tab = "queue";
let similar = { id: null, tracks: [], error: "" };
let drawnFor = "";   // what's in the box now
let line = null;     // the lyric lit up now
let heldUntil = 0;   // you scrolled the lyrics yourself: don't pull them back for a bit

export const isPage = () => app.dataset.player === "page";
export const isOpen = () => isPage() && app.classList.contains("now-open");
// Tablets: the panel designs show the whole lyrics beside the queue (extras.css, "tablets").
const TABLET = matchMedia("(min-width: 721px) and (max-width: 1060px), (min-width: 721px) and (pointer: coarse)");
export const both = () => !isPage() && TABLET.matches && app.classList.contains("now-open");
/** On screen: the full page, or the panel some designs open from the player bar. */
const showing = () => both() || (isPage() && (isOpen() || app.classList.contains("queue-open")));

export function init(context) {
  ctx = context;
  tabs.addEventListener("click", (e) => {
    const b = e.target.closest("[data-np-tab]");
    if (b) show(b.dataset.npTab);
  });
  tabs.addEventListener("keydown", (e) => {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
    if (!step) return;
    e.preventDefault();
    e.stopPropagation();
    const all = $$("[data-np-tab]", tabs), at = all.findIndex((b) => b.dataset.npTab === tab);
    const to = all[(at + step + all.length) % all.length];
    show(to.dataset.npTab);
    to.focus();
  });
  box.addEventListener("click", (e) => {
    const lyric = e.target.closest(".lyric[data-t]");
    if (lyric) { heldUntil = 0; return ctx.seek(Number(lyric.dataset.t)); }
    const row = e.target.closest("[data-similar]");
    if (!row) return;
    const t = similar.tracks[Number(row.dataset.similar)];
    e.target.closest("[data-add]") ? ctx.enqueue(t) : ctx.play(similar.tracks, similar.tracks.indexOf(t));
  });
  for (const ev of ["wheel", "touchmove"]) box.addEventListener(ev, () => { heldUntil = performance.now() + 3500; }, { passive: true });
  nowlyrics.onLoad(() => { if (tab === "lyrics" || both()) draw(true); });
  TABLET.addEventListener?.("change", () => follow(song));
  window.addEventListener("resize", () => drawWave());
  window.addEventListener("pulsar:shell", () => { drawnFor = ""; show(); });
  show();
}

export function show(name) {
  const tabsHere = shell().npTabs.map(([id]) => id);
  tab = tabsHere.includes(name) ? name : tabsHere[0] ?? "queue";
  np.dataset.tab = tab;
  $$("[data-np-tab]", tabs).forEach((b) => {
    b.setAttribute("aria-selected", String(b.dataset.npTab === tab));
    b.tabIndex = b.dataset.npTab === tab ? 0 : -1;
  });
  draw();
}

export const current = () => tab;

/** The song changed, or the page was opened. */
export function follow(t) {
  song = t ?? null;
  drawWave();
  if (both()) return draw();
  if (!isPage()) return;
  draw();
  if (shell().waves && song) {
    const id = song.id;
    wave.load(id, () => song?.id === id).then(() => { if (song?.id === id) drawWave(); });
  }
}

function draw(force = false) {
  const words = both();
  if (!ctx || (!words && (!isPage() || tab === "queue"))) return;
  const key = `${words ? "lyrics" : tab}:${song?.id}`;
  if (!force && key === drawnFor) return;
  drawnFor = key;
  line = null;
  box.scrollTop = 0;
  words || tab === "lyrics" ? drawLyrics() : drawSimilar();
}

const note = (text) => `<p class="empty">${text}</p>`;
function drawLyrics() {
  if (!song) { box.innerHTML = note("Play something and its lyrics show up here."); return; }
  const d = nowlyrics.current(song.id);
  if (!d) { box.innerHTML = note("Finding lyrics…"); if (showing()) nowlyrics.load(song); return; }
  if (d.status === "synced") {
    box.innerHTML = `<div class="np-words">${d.lines.map((l) => `<p class="lyric${l.text ? "" : " gap"}" data-t="${l.t}">${esc(l.text)}</p>`).join("")}</div>`;
    spell(song.id, [...box.querySelectorAll(".lyric")], d.lines.map((l) => l.text));
    tick(ctx.position());
  } else if (d.status === "plain") {
    box.innerHTML = `<div class="np-words plain">${(d.plain || "").split("\n").map((l) => `<p class="lyric">${esc(l) || "&nbsp;"}</p>`).join("")}</div>`;
    spell(song.id, [...box.querySelectorAll(".lyric")], (d.plain || "").split("\n"));
  } else if (d.status === "instrumental") box.innerHTML = note("It's an instrumental. No words in this one.");
  else box.innerHTML = note(`No lyrics for this one yet. <a class="ghost small" href="#/lyrics">Ways to get them</a>`);
}

async function drawSimilar() {
  if (!song) { box.innerHTML = note("Play something and similar songs show up here."); return; }
  if (song.source !== "youtube") { box.innerHTML = note("Similar songs work for songs from YouTube Music."); return; }
  const id = song.id;
  if (similar.id !== id) {
    box.innerHTML = note("Finding similar songs…");
    const r = await api(`/api/radio/${encodeURIComponent(id)}`).catch((e) => ({ tracks: [], error: e.message }));
    if (song?.id !== id) return;
    similar = { id, tracks: store.absorb(r.tracks).filter((t) => t.id !== id), error: r.error ?? "" };
    if (tab !== "related") return;
  }
  box.innerHTML = similar.tracks.length ? `<ol class="queue-like">${similar.tracks.map((t, i) => `<li class="q-item" data-similar="${i}">
      ${t.cover ? `<img class="thumb" src="${esc(art(t.cover))}" alt="" loading="lazy">` : `<div class="thumb blank"><svg><use href="#i-pulsar"/></svg></div>`}
      <button class="r-main" aria-label="Play ${esc(t.title)}"><span class="r-title">${esc(t.title)}</span><span class="r-sub"><span>${esc(artists(t))}</span></span></button>
      <button class="icon-btn" data-add aria-label="Add ${esc(t.title)} to the queue" title="Add to queue"><svg><use href="#i-plus"/></svg></button></li>`).join("")}</ol>`
    : note(similar.error ? `Couldn't get similar songs: ${esc(similar.error)}` : "Nothing similar turned up for this one.");
  if (similar.error) similar.id = null;  // ask again next time
}

const canvas = $("#np-wave canvas");
let done = 0;
function drawWave() {
  if (isPage() && shell().waves && canvas.offsetParent !== null) wave.draw(canvas, song && wave.peaksOf(song.id), done);
}

/** Every quarter second, and while you drag along the waveform. */
export function tick(pos, dur = song?.duration ?? 0) {
  if (!showing()) return;
  done = dur ? Math.min(1, pos / dur) : 0;
  drawWave();
  if ((tab !== "lyrics" && !both()) || !song) return;
  const lines = nowlyrics.current(song.id)?.lines;
  if (!lines?.length) return;
  const i = nowlyrics.lineAt(lines, pos);
  const rows = $$(".lyric", box);
  if (karaoke.on() && i >= 0 && rows[i]) karaoke.sing(rows[i], lines[i], lines[i + 1], pos + 0.1);
  if (i === line) return;
  if (line >= 0 && rows[line]) karaoke.stop(rows[line]);
  line = i;
  rows.forEach((r, k) => { r.classList.toggle("now", k === i); r.classList.toggle("past", k < i); });
  if (i >= 0 && performance.now() > heldUntil && box.scrollHeight > box.clientHeight) {
    const smooth = !matchMedia("(prefers-reduced-motion: reduce)").matches;
    box.scrollTo({ top: rows[i].offsetTop - box.clientHeight / 2 + rows[i].offsetHeight / 2, behavior: smooth ? "smooth" : "auto" });
  }
}
