// Reads a cover's main color, so pages and the player can take on the color of the music
// (the way Spotify's headers do). Returns null when a cover can't be read; callers keep
// their normal color then.

import { getToken } from "./api.js";
import { art } from "./ui.js";

const cache = new Map();

function load(src, cors) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    if (cors) img.crossOrigin = "anonymous";
    img.onload = () => resolve(img);
    img.onerror = reject;
    img.src = src;
  });
}

function sample(img) {
  const n = 24;
  const c = document.createElement("canvas");
  c.width = c.height = n;
  const g = c.getContext("2d", { willReadFrequently: true });
  g.drawImage(img, 0, 0, n, n);
  const px = g.getImageData(0, 0, n, n).data; // throws when the image isn't ours to read
  let r = 0, gr = 0, b = 0, w = 0;
  for (let i = 0; i < px.length; i += 4) {
    const max = Math.max(px[i], px[i + 1], px[i + 2]), min = Math.min(px[i], px[i + 1], px[i + 2]);
    // colorful pixels count most; near-black and near-white barely count
    const weight = 0.04 + ((max - min) / 255) * (max > 40 && min < 235 ? 1 : 0.2);
    r += px[i] * weight; gr += px[i + 1] * weight; b += px[i + 2] * weight; w += weight;
  }
  return tone(r / w / 255, gr / w / 255, b / w / 255);
}

// Keep the hue, but hold it dark and calm enough that white text always reads on it.
function tone(r, g, b) {
  const max = Math.max(r, g, b), min = Math.min(r, g, b), d = max - min;
  let h = 0;
  if (d) h = max === r ? ((g - b) / d) % 6 : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
  h = Math.round((h * 60 + 360) % 360);
  const l = (max + min) / 2;
  const s = d ? d / (1 - Math.abs(2 * l - 1)) : 0;
  return `hsl(${h} ${Math.round(Math.min(s, 0.62) * 100)}% ${Math.round(Math.min(0.4, Math.max(0.27, l)) * 100)}%)`;
}

const proxied = (url) => {
  const t = getToken();
  return `/api/art?u=${encodeURIComponent(url)}${t ? `&token=${encodeURIComponent(t)}` : ""}`;
};

/** A cover's address the page may read the pixels of. */
export const readable = (url) => (!url ? null : url.startsWith("/api/") ? art(url) : url.startsWith("https://") ? proxied(url) : url);

export function tintOf(url) {
  if (!url) return Promise.resolve(null);
  if (cache.has(url)) return cache.get(url);
  const ours = url.startsWith("/") || url.startsWith("data:") || url.startsWith(location.origin);
  const tries = ours ? [[url, false]] : [[url, true], [proxied(url), false]];
  const p = (async () => {
    for (const [src, cors] of tries) {
      try { return sample(await load(src, cors)); } catch {}
    }
    return null;
  })();
  if (cache.size > 400) cache.clear();
  cache.set(url, p);
  return p;
}

/** A cover's color, bright enough for buttons and the text on them, or null for a gray cover. */
export function accentOf(tint, light = false) {
  const [, h, s] = /^hsl\((\d+) (\d+)%/.exec(tint ?? "") ?? [];
  if (!h || Number(s) < 14) return null;
  const l = light ? 38 : 66, sat = Math.max(Number(s), light ? 65 : 78) / 100;
  const f = (n) => { const k = (n + h / 30) % 12, a = sat * Math.min(l / 100, 1 - l / 100); return l / 100 - a * Math.max(-1, Math.min(k - 3, 9 - k, 1)); };
  const rgb = [f(0), f(8), f(4)];
  const bright = 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2];
  return { color: "#" + rgb.map((v) => Math.round(v * 255).toString(16).padStart(2, "0")).join(""), on: bright > 0.55 ? "#000000" : "#ffffff" };
}
