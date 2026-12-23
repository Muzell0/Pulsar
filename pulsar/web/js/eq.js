// The equalizer: 10 bands, presets, and this device's choice (each device keeps its own,
// like the theme, so the PC speakers and phone earbuds can sound different).
// engine.js builds the filters from filterSpecs() and listens for "pulsar:eq" changes.

export const BANDS = [31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000];  // Hz
export const RANGE = 12;  // dB up or down per band
const KEY = "pulsar.eq";
const Q = 1.1;            // how wide each middle band is (about an octave)

const flat = () => BANDS.map(() => 0);
export const PRESETS = [
  { id: "flat", name: "Flat", gains: flat() },
  { id: "bass", name: "Bass boost", gains: [6, 5, 4, 2, 0, 0, 0, 0, 0, 0] },
  { id: "bass-cut", name: "Less bass", gains: [-6, -5, -3, -1, 0, 0, 0, 0, 0, 0] },
  { id: "treble", name: "Treble boost", gains: [0, 0, 0, 0, 0, 1, 2, 4, 5, 6] },
  { id: "vocal", name: "Vocals", gains: [-2, -2, -1, 0, 2, 4, 4, 3, 1, 0] },
  { id: "pop", name: "Pop", gains: [-1, 0, 2, 3, 4, 3, 1, 0, 0, 0] },
  { id: "rock", name: "Rock", gains: [5, 4, 2, 0, -1, -1, 1, 3, 4, 5] },
  { id: "hiphop", name: "Hip-hop", gains: [5, 5, 3, 1, -1, -1, 1, 0, 1, 2] },
  { id: "electronic", name: "Electronic", gains: [5, 4, 1, 0, -2, 1, 0, 1, 4, 5] },
  { id: "acoustic", name: "Acoustic", gains: [3, 3, 2, 1, 1, 1, 2, 3, 2, 1] },
  { id: "late", name: "Late night", gains: [-3, -2, -1, 0, 1, 1, 0, -2, -4, -5] },
  { id: "small", name: "Small speakers", gains: [-4, -2, 4, 4, 2, 1, 0, 1, 2, 2] },
];

const clamp = (v) => Math.max(-RANGE, Math.min(RANGE, Math.round((Number(v) || 0) * 2) / 2));

// This device's equalizer: { on, preset, gains }. preset is "custom" after dragging a slider.
export function loadEq() {
  try {
    const s = JSON.parse(localStorage.getItem(KEY) || "null");
    if (s && Array.isArray(s.gains) && s.gains.length === BANDS.length) {
      return { on: !!s.on, preset: String(s.preset || "custom"), gains: s.gains.map(clamp) };
    }
  } catch {}
  return { on: false, preset: "flat", gains: flat() };
}

export function saveEq(eq) {
  const clean = { on: !!eq.on, preset: eq.preset || "custom", gains: (eq.gains || flat()).map(clamp) };
  try { localStorage.setItem(KEY, JSON.stringify(clean)); } catch {}
  try { window.dispatchEvent(new CustomEvent("pulsar:eq", { detail: clean })); } catch {}
  return clean;
}

// A playlist can have its own equalizer on this device. Kept by its address ("#/playlist/ab12").
const LISTS = "pulsar.eq.lists";
export function listEqs() {
  try { return JSON.parse(localStorage.getItem(LISTS) || "{}") || {}; } catch { return {}; }
}
export function saveListEq(href, eq) {
  const all = listEqs();
  if (eq) all[href] = { on: true, preset: eq.preset || "custom", gains: (eq.gains || flat()).map(clamp) };
  else delete all[href];
  try { localStorage.setItem(LISTS, JSON.stringify(all)); } catch {}
  try { window.dispatchEvent(new CustomEvent("pulsar:eq")); } catch {}
}
/** What a song played from `href` should sound like: that playlist's own equalizer, or the usual one. */
export const eqFor = (href) => (href && listEqs()[href]) || loadEq();

export const presetGains = (id) => (PRESETS.find((p) => p.id === id)?.gains || flat()).slice();
// The preset these settings match, or "custom".
export const matchPreset = (gains) => PRESETS.find((p) => p.gains.every((g, i) => g === gains[i]))?.id || "custom";

// One filter per band: shelves at the two ends, bells in between. Off = all flat.
export function filterSpecs(eq) {
  const on = !!eq?.on;
  return BANDS.map((freq, i) => ({
    type: i === 0 ? "lowshelf" : i === BANDS.length - 1 ? "highshelf" : "peaking",
    freq,
    gain: on ? clamp(eq.gains?.[i]) : 0,
    Q,
  }));
}

// Turning bands up can push the music past full scale and crackle. Turn everything down by
// the biggest boost first, so it can't.
export function preampDb(eq) {
  if (!eq?.on) return 0;
  const top = Math.max(0, ...(eq.gains || []).map(clamp));
  return -top;
}

export const bandLabel = (f) => (f >= 1000 ? `${f / 1000}k` : String(f));
