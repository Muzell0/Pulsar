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

// The other way to set it: a curve, made of up to ten points you put where you want them.
export const TYPES = { peaking: "Bump", lowshelf: "All the lows", highshelf: "All the highs" };
export const F_MIN = 20, F_MAX = 20000;
const within = (v, lo, hi, or) => Math.max(lo, Math.min(hi, Number.isFinite(Number(v)) ? Number(v) : or));
export const point = (p) => ({ type: TYPES[p?.type] ? p.type : "peaking", freq: Math.round(within(p?.freq, F_MIN, F_MAX, 1000)),
  gain: Math.round(within(p?.gain, -RANGE, RANGE, 0) * 10) / 10, q: Math.round(within(p?.q, 0.2, 10, 1) * 100) / 100 });

const tidy = (s) => ({ on: !!s.on, preset: String(s.preset || "custom"), gains: (s.gains || flat()).map(clamp),
  ...(s.mode === "curve" ? { mode: "curve" } : {}), ...(Array.isArray(s.curve) ? { curve: s.curve.slice(0, BANDS.length).map(point) } : {}),
  ...(s.headphones ? { headphones: String(s.headphones) } : {}) });

// This device's equalizer: { on, preset, gains }, and with a curve { mode: "curve", curve: [points], headphones }.
// preset is "custom" after dragging a slider.
export function loadEq() {
  try {
    const s = JSON.parse(localStorage.getItem(KEY) || "null");
    if (s && Array.isArray(s.gains) && s.gains.length === BANDS.length) return tidy(s);
  } catch {}
  return { on: false, preset: "flat", gains: flat() };
}

export function saveEq(eq) {
  const clean = tidy(eq);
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
  if (eq) all[href] = tidy({ ...eq, on: true });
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
  if (on && eq.mode === "curve") {
    const own = (eq.curve ?? []).map((p) => ({ type: p.type, freq: p.freq, gain: p.gain, Q: p.q }));
    return BANDS.map((freq, i) => own[i] ?? { type: "peaking", freq, gain: 0, Q });
  }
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
  if (eq.mode === "curve") {
    const specs = filterSpecs(eq);
    let most = 0;
    for (let i = 0; i <= 120; i++) most = Math.max(most, curveDb(specs, F_MIN * (F_MAX / F_MIN) ** (i / 120)));
    return -Math.round(most * 10) / 10 || 0;
  }
  const top = Math.max(0, ...(eq.gains || []).map(clamp));
  return -top;
}

/** How many dB these filters change one frequency by. The same sums the browser's filters use. */
export function curveDb(specs, freq, rate = 48000) {
  let db = 0;
  for (const s of specs) {
    if (!s.gain) continue;
    const A = 10 ** (s.gain / 40), w0 = (2 * Math.PI * Math.min(s.freq, rate / 2.1)) / rate, c = Math.cos(w0), sn = Math.sin(w0);
    let b, a;
    if (s.type === "peaking") {
      const al = sn / (2 * s.Q);
      b = [1 + al * A, -2 * c, 1 - al * A]; a = [1 + al / A, -2 * c, 1 - al / A];
    } else {  // Web Audio's shelves have one fixed slope
      const k = s.type === "lowshelf" ? 1 : -1, r = 2 * Math.sqrt(A) * (sn / 2) * Math.SQRT2;
      b = [A * (A + 1 - k * (A - 1) * c + r), 2 * k * A * (A - 1 - k * (A + 1) * c), A * (A + 1 - k * (A - 1) * c - r)];
      a = [A + 1 + k * (A - 1) * c + r, -2 * k * (A - 1 + k * (A + 1) * c), A + 1 + k * (A - 1) * c - r];
    }
    const w = (2 * Math.PI * freq) / rate, power = ([x, y, z]) => (x + y * Math.cos(w) + z * Math.cos(2 * w)) ** 2 + (y * Math.sin(w) + z * Math.sin(2 * w)) ** 2;
    db += 10 * Math.log10(power(b) / power(a));
  }
  return db;
}

export const bandLabel = (f) => (f >= 1000 ? `${f / 1000}k` : String(f));
