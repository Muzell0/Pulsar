// Waveforms: the shape of a song, drawn as bars. The server reads it from the song's audio
// (loudness.py) the first time the song plays, so a song you've never played shows a flat
// line until then. Nothing here is made up.

import { api, post } from "./api.js";

const known = new Map();   // song id -> peaks
const waiting = new Map(); // song id -> promise
const TRIES = 8;

/** Peaks we already have, or null. */
export const peaksOf = (id) => known.get(id) ?? null;

/** Asks for the ones the server already has, for a page of songs. */
export async function preload(ids) {
  const ask = [...new Set(ids)].filter((id) => !known.has(id)).slice(0, 200);
  if (!ask.length) return;
  const r = await post("/api/waveforms", { ids: ask }).catch(() => null);
  for (const [id, p] of Object.entries(r?.peaks ?? {})) known.set(id, p);
}

/** One song's peaks, waiting while the server reads them. null when it can't. `still` stops the wait. */
export function load(id, still = () => true) {
  if (known.has(id)) return Promise.resolve(known.get(id));
  if (waiting.has(id)) return waiting.get(id);
  const p = (async () => {
    for (let i = 0; i < TRIES && still(); i += 1) {
      const r = await api(`/api/waveform/${encodeURIComponent(id)}`).catch(() => null);
      if (r?.peaks) { known.set(id, r.peaks); return r.peaks; }
      if (!r || r.unknown) return null;
      await new Promise((go) => setTimeout(go, 1500 + i * 1000));
    }
    return null;
  })().finally(() => waiting.delete(id));
  waiting.set(id, p);
  return p;
}

/** How high each bar is (0 to 1) when `peaks` has to fit in `count` bars. */
export function fitBars(peaks, count) {
  return Array.from({ length: count }, (_, i) => {
    const a = Math.floor((i * peaks.length) / count), b = Math.max(a + 1, Math.floor(((i + 1) * peaks.length) / count));
    return Math.max(...peaks.slice(a, b)) / 100;
  });
}

const BAR = 2, GAP = 1, TOP = 0.7;  // the bars stand on a line 70% down, with a fainter reflection under it

/** Draws into a canvas at its size on the page. done: how much has played, 0 to 1. */
export function draw(canvas, peaks, done = 0) {
  const w = canvas.clientWidth, h = canvas.clientHeight;
  if (!w || !h) return;
  const dpr = window.devicePixelRatio || 1;
  if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
  }
  const g = canvas.getContext("2d"), css = getComputedStyle(canvas);
  const on = css.getPropertyValue("--wave-on").trim() || "#f50", off = css.getPropertyValue("--wave-off").trim() || "#999";
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, w, h);
  const count = Math.floor(w / (BAR + GAP)), line = Math.round(h * TOP);
  const bars = peaks?.length ? fitBars(peaks, count) : null;
  for (let i = 0; i < count; i += 1) {
    const x = i * (BAR + GAP), up = bars ? Math.max(1, bars[i] * (line - 1)) : 1;
    g.fillStyle = (i + 0.5) / count <= done ? on : off;
    g.globalAlpha = 1;
    g.fillRect(x, line - up, BAR, up);
    if (!bars) continue;
    g.globalAlpha = 0.4;
    g.fillRect(x, line + 1, BAR, bars[i] * (h - line - 1));
  }
  g.globalAlpha = 1;
}
