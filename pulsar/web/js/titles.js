// Song names without YouTube's extras: "Song (Official Video) [4K]" shows as "Song". Only what you
// see changes. Everything that goes back to Pulsar carries the name the song really has.

const KEY = "pulsar.titles";
export const cleaning = () => { try { return localStorage.getItem(KEY) !== "off"; } catch { return true; } };
export const setCleaning = (on) => { try { localStorage.setItem(KEY, on ? "on" : "off"); } catch {} };

// Only when every word in the brackets is one of these: "(Live)", "(Remix)" and "(2011 Remaster)" stay.
const NOISE = /^(?:the|with|in|full|official|music|lyrics?|video|audio|visuali[sz]er|visual|clip|vid[eé]o|oficial|videoclip|officiel|clip officiel|hd|hq|uhd|4k|8k|1080p|720p|60\s?fps|m\/?v|premiere|on screen|version|high quality|\W)+$/i;
const NEEDS = /official|lyric|video|audio|visual|clip|oficial|officiel|hd|hq|4k|8k|\d+p|fps|m\/?v|quality/i;
const noise = (s) => NOISE.test(s) && NEEDS.test(s);

export function cleanTitle(title, artists = []) {
  let t = String(title ?? "");
  t = t.replace(/\s*[([【]([^()[\]【】]*)[)\]】]/g, (all, inside) => (noise(inside) ? "" : all));
  t = t.replace(/\s+[|•/–—-]+\s*([^|•–—]+)$/, (all, tail) => (noise(tail) ? "" : all));
  t = t.replace(/\s+(?:official (?:music |lyric )?(?:video|audio)|\[?4k\]?|hd|hq)\s*$/i, "");
  // "Artist - Song", when that artist is already shown under the name
  const m = t.match(/^(.+?)\s+[-–—]\s+(.+)$/);
  if (m && artists.some((a) => a && a.toLowerCase() === m[1].trim().toLowerCase())) t = m[2];
  t = t.replace(/\s{2,}/g, " ").trim();
  return t || String(title ?? "");
}

const isSong = (v) => typeof v.title === "string" && typeof v.id === "string" && v.source === "youtube";

/** Everything Pulsar sends, with cleaned names on its songs. */
export function tidyIn(v) {
  if (!cleaning() || !v || typeof v !== "object") return v;
  if (Array.isArray(v)) { for (const x of v) tidyIn(x); return v; }
  if (isSong(v) && !v.full_title) {
    const t = cleanTitle(v.title, v.artists);
    if (t !== v.title) { v.full_title = v.title; v.title = t; }
  }
  for (const k in v) if (typeof v[k] === "object") tidyIn(v[k]);
  return v;
}

/** JSON.stringify's second argument: the real names go back out. */
export const tidyOut = (_, v) => {
  if (!v || typeof v !== "object" || !v.full_title) return v;
  const { full_title, ...rest } = v;
  return { ...rest, title: full_title };
};
