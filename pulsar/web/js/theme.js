// The look of Pulsar on this device: theme, accent, font, corners, cover shape and size.
// Each device has its own (your phone and PC can look different). Themes you make or
// download are saved in Pulsar (/api/themes) so every device can pick them.
//
// index.html applies the last look before anything draws, from LOOK_CSS, so there's no
// flash of the wrong colors. applyTheme() keeps that copy up to date.

const LOOK_KEY = "pulsar.look";       // what you picked
const LOOK_CSS = "pulsar.look.css";   // what that comes to (CSS variables), for index.html
const THEMES_KEY = "pulsar.themes";   // your saved themes, so they work before the server answers

// Built in. Their fonts, shapes and layouts live in styles.css (:root[data-theme=...]).
// app: borrows the look of another music app (offered first in the design menu, designs.js).
export const THEMES = [
  { id: "spotify", name: "Spotify", app: true, hint: "Panels with rounded corners", colors: { night: "#121212", void: "#000000", deep: "#1f1f1f", star: "#ffffff", haze: "#b3b3b3", beam: "#1ed760" } },
  { id: "ytmusic", name: "YouTube Music", app: true, hint: "Its own menu and a full-page player", colors: { night: "#030303", void: "#030303", deep: "#212121", star: "#ffffff", haze: "#aaaaaa", beam: "#ff0033", heart: "#ffffff" } },
  { id: "soundcloud", name: "SoundCloud", app: true, hint: "Waveforms, a feed, menus along the top", light: true, colors: { night: "#ffffff", void: "#f2f2f2", deep: "#f2f2f2", star: "#333333", haze: "#696969", beam: "#ff5500" } },
  { id: "pandora", name: "Pandora", app: true, hint: "Big cover, thumbs up and down", colors: { night: "#0d1b3e", void: "#081330", deep: "#172a5a", star: "#ffffff", haze: "#a9b8dc", beam: "#00a0ee", heart: "#00a0ee" } },
  { id: "applemusic", name: "Apple Music", app: true, hint: "Light, player along the top", light: true, colors: { night: "#ffffff", void: "#f5f5f7", deep: "#f2f2f4", star: "#1d1d1f", haze: "#66666b", beam: "#fa2d48" } },
  { id: "tidal", name: "TIDAL", app: true, hint: "Black, sharp corners", colors: { night: "#000000", void: "#000000", deep: "#1a1a1a", star: "#ffffff", haze: "#a6a6a6", beam: "#00ffff" } },
  { id: "amazon", name: "Amazon Music", app: true, hint: "Dark with big covers", colors: { night: "#0b0f14", void: "#000000", deep: "#182028", star: "#ffffff", haze: "#a7b0b8", beam: "#25d1da" } },
  { id: "deezer", name: "Deezer", app: true, hint: "Purple and extra round", colors: { night: "#121216", void: "#0b0b0e", deep: "#23232b", star: "#ffffff", haze: "#a9a9b8", beam: "#a238ff" } },
  { id: "pulsar", name: "Pulsar", colors: { night: "#15112d", void: "#0e0b20", deep: "#1e1a3c", star: "#eeeaff", haze: "#a39dcf", beam: "#7df3ff", heart: "#ff6fb5" } },
  { id: "midnight", name: "Midnight", colors: { night: "#0c1220", void: "#04060c", deep: "#151e33", star: "#e9eefb", haze: "#8e9dc2", beam: "#ffb454", heart: "#ff7a90" } },
];
// Built-in looks a theme of yours can be based on (its fonts and layout).
export const BASES = THEMES.map((t) => t.id);

export const ACCENTS = [
  { id: "", name: "Theme default" },
  { id: "song", name: "The song's cover" },
  { id: "#1ed760", name: "Green" },
  { id: "#7df3ff", name: "Cyan" },
  { id: "#509bf5", name: "Blue" },
  { id: "#b49bff", name: "Lavender" },
  { id: "#ff6fb5", name: "Pink" },
  { id: "#f15e6c", name: "Red" },
  { id: "#ffb454", name: "Amber" },
  { id: "#f6e05e", name: "Yellow" },
];

const STACK = '"Segoe UI", system-ui, -apple-system, sans-serif';
export const FONTS = [
  { id: "", name: "Theme default" },
  { id: "figtree", name: "Figtree", display: `"Figtree", ${STACK}`, body: `"Figtree", ${STACK}`, weight: 800, spacing: "-0.03em" },
  { id: "instrument", name: "Instrument Sans", display: `"Instrument Sans", ${STACK}`, body: `"Instrument Sans", ${STACK}`, weight: 700, spacing: "-0.02em" },
  { id: "unbounded", name: "Unbounded", display: `"Unbounded", ${STACK}`, body: `"Instrument Sans", ${STACK}`, weight: 700, spacing: "-0.035em" },
  { id: "manrope", name: "Manrope", display: `"Manrope", ${STACK}`, body: `"Manrope", ${STACK}`, weight: 800, spacing: "-0.035em" },
  { id: "jakarta", name: "Plus Jakarta Sans", display: `"Plus Jakarta Sans", ${STACK}`, body: `"Plus Jakarta Sans", ${STACK}`, weight: 800, spacing: "-0.035em" },
  { id: "outfit", name: "Outfit", display: `"Outfit", ${STACK}`, body: `"Outfit", ${STACK}`, weight: 700, spacing: "-0.025em" },
  { id: "space-grotesk", name: "Space Grotesk", display: `"Space Grotesk", ${STACK}`, body: `"Space Grotesk", ${STACK}`, weight: 700, spacing: "-0.035em" },
  { id: "fraunces", name: "Fraunces", display: `"Fraunces", ${STACK}`, body: `"Instrument Sans", ${STACK}`, weight: 650, spacing: "-0.025em" },
  { id: "jetbrains-mono", name: "JetBrains Mono", display: `"JetBrains Mono", ${STACK}`, body: `"JetBrains Mono", ${STACK}`, weight: 700, spacing: "-0.05em" },
  { id: "system", name: "Your computer's", display: STACK, body: STACK, weight: 700, spacing: "-0.01em" },
];
export const CORNERS = [
  { id: "", name: "Default", round: 1 },
  { id: "sharp", name: "Sharp", round: 0.3 },
  { id: "soft", name: "Soft", round: 1.8 },
];
export const ART = [
  { id: "", name: "Theme default" },
  { id: "square", name: "Square", radius: "4px" },
  { id: "rounded", name: "Rounded", radius: "18px" },
  { id: "round", name: "Round", radius: "50%" },
  { id: "vinyl", name: "Spinning record", radius: "50%" },
];
// The colors a theme can set, in the order the editor shows them.
export const COLOR_FIELDS = [
  ["night", "Background"], ["void", "Behind the panels"], ["deep", "Cards and boxes"],
  ["star", "Text"], ["haze", "Quieter text"], ["beam", "Accent"], ["heart", "Like button"],
];
// UI size uses CSS zoom, which phones handle differently: only offered with a mouse.
export const canResize = () => matchMedia("(pointer: fine)").matches;

// ?preview=<design>: Home drawn small in Settings to show a design (dress.js). It must not change anything.
const PREVIEW = new URLSearchParams(globalThis.location?.search ?? "").get("preview");
const read = (k, fallback) => { try { const v = localStorage.getItem(k); return v ? JSON.parse(v) : fallback; } catch { return fallback; } };
const write = (k, v) => { if (PREVIEW) return; try { v == null ? localStorage.removeItem(k) : localStorage.setItem(k, JSON.stringify(v)); } catch {} };

// ---- colors ---------------------------------------------------------------------
const rgb = (hex) => { const n = parseInt(hex.slice(1), 16); return [(n >> 16) & 255, (n >> 8) & 255, n & 255]; };
const toHex = (c) => "#" + c.map((v) => Math.round(Math.max(0, Math.min(255, v))).toString(16).padStart(2, "0")).join("");
export const luminance = (hex) => { const [r, g, b] = rgb(hex); return (0.299 * r + 0.587 * g + 0.114 * b) / 255; };
export const mix = (a, b, t) => { const x = rgb(a), y = rgb(b); return toHex(x.map((v, i) => v + (y[i] - v) * t)); };

/** A theme's few colors -> every color variable the page uses. */
export function palette(c) {
  const night = c.night, star = c.star, light = luminance(night) > 0.5;
  const beam = c.beam;
  return {
    light,
    vars: {
      "--night": night,
      "--void": c.void || mix(night, "#000000", light ? 0.08 : 0.55),
      "--deep": c.deep || mix(night, star, light ? 0.06 : 0.07),
      "--rise": mix(c.deep || night, star, 0.1),
      "--line": mix(night, star, 0.14),
      "--star": star,
      "--haze": c.haze || mix(star, night, 0.35),
      "--beam": beam,
      "--on-beam": luminance(beam) > 0.55 ? "#000000" : "#ffffff",
      "--heart": c.heart || beam,
      "--hero-tint": mix(night, star, 0.3),
    },
  };
}

// ---- the finish: motion, light and layout (styles in polish.css) -------------------------
// Every choice is { id, name }; "" is what the theme or design does by itself.
export const OPTIONS = {
  motion: [["", "Automatic"], ["full", "Full"], ["calm", "Calm"], ["none", "Off"]],
  backdrop: [["", "Theme default"], ["plain", "Plain"], ["cover", "Album cover"], ["aurora", "Aurora"], ["shore", "Seaside"], ["picture", "Your picture"]],
  shore: [["", "Follows the clock"], ["morning", "Morning"], ["day", "Day"], ["evening", "Evening"], ["night", "Night"]],
  hero: [["", "Color"], ["art", "Blurred cover"], ["plain", "Plain"]],
  covers: [["", "Theme default"], ["square", "Square"], ["rounded", "Rounded"], ["round", "Round"]],
  density: [["", "Normal"], ["compact", "Compact"], ["roomy", "Roomy"]],
  cards: [["small", "Small"], ["", "Normal"], ["large", "Large"]],
  bar: [["", "Attached"], ["float", "Floating"]],
  seek: [["", "Normal"], ["thin", "Thin"], ["thick", "Thick"], ["glow", "Glowing"]],
  lyrics: [["", "Normal"], ["focus", "Focus"], ["center", "Centered"]],
  heart: [["", "Sparks"], ["float", "Floating hearts"], ["beat", "Heartbeat"], ["flip", "Spin"], ["confetti", "Confetti"], ["none", "Nothing"]],
};
// Switches: on or off, and which way they start.
export const SWITCHES = [
  ["beat", "Covers move with the beat", "The cover and its glow in Now playing pulse with the music. Works when this device is the speaker.", false],
  ["bars", "Bouncing bars on the song that's playing", "In song lists. Off: its number stays, in color.", true],
  ["drift", "Moving covers", "The big cover drifts slowly, like a camera moving over it. Songs with a music video show that instead, unless you turned Video off.", false],
  ["contrast", "Stronger contrast", "Brighter small text, visible edges on buttons and panels, and a thick outline on what the keyboard is on.", false],
  ["flood", "The whole app in the cover's colors", "Panels, buttons and the player take on the colors of the song that's playing, and change over smoothly with the next one.", false],
  ["banner", "What's playing, big on Home", "The song at the top of Home, with its cover in a ring that moves with the sound.", false],
  ["tilt", "Covers tilt under your mouse", "They lean toward the pointer and catch the light.", true],
  ["percent", "How much you like each song, in %", "At the right of every song: your stars if you gave any, or else how often you let it play instead of skipping it.", false],
  ["worlds", "Album worlds", "Open an album and Pulsar takes on its colors, letters and texture until you leave.", true],
];
// Parts you can hide.
export const PARTS = [
  ["album", "Album column"], ["added", "Date added"], ["numbers", "Song numbers"], ["thumbs", "Covers in song lists"],
  ["source", "YouTube and SoundCloud marks"], ["tiles", "Shortcuts on Home"], ["greeting", "Greeting on Home"], ["halo", "Glow behind the cover"],
];
// Sliders: [lowest, highest, step, start, unit]
export const SLIDERS = {
  glow: [0, 100, 5, 50, "%"], glass: [0, 70, 5, 40, "%"], round: [0, 2.5, 0.1, 1, "x"],
  dim: [0, 100, 5, 60, "%"], size: [80, 130, 5, 100, "%"], words: [70, 150, 5, 100, "%"], speed: [50, 200, 10, 100, "%"],
};
const BACKDROPS = { pulsar: "aurora", midnight: "cover" };  // themes that come with one

// One click for a whole feel. Each starts from the default finish; your theme and design stay.
export const FINISHES = [
  { id: "faithful", name: "True to the app", hint: "What your design does by itself", look: {} },
  { id: "nebula", name: "Nebula", hint: "Everything in the cover's colors, alive with the music", look: { flood: true, banner: true, backdrop: "aurora", glass: 50, glow: 80, round: 1.6, art: "rounded", bar: "float", seek: "glow", lyrics: "focus", accent: "song", beat: true } },
  { id: "luxe", name: "Luxe", hint: "Glass, album light, floating player", look: { backdrop: "cover", glass: 45, glow: 85, round: 1.7, art: "rounded", bar: "float", hero: "art", lyrics: "focus", accent: "song" } },
  { id: "crisp", name: "Crisp", hint: "Tight, sharp and quick", look: { backdrop: "plain", glow: 15, round: 0.5, density: "compact", seek: "thin", speed: 150, font: "manrope", hero: "plain" } },
  { id: "neon", name: "Neon", hint: "Aurora, moves with the beat", look: { backdrop: "aurora", glass: 55, glow: 100, accent: "song", seek: "glow", beat: true, font: "space-grotesk", bar: "float" } },
  { id: "vinyl", name: "Vinyl", hint: "A spinning record and a bookish font", look: { art: "vinyl", backdrop: "cover", glass: 35, glow: 60, font: "fraunces", lyrics: "center" } },
  { id: "cozy", name: "Cozy", hint: "Round, soft and roomy", look: { round: 2.2, covers: "rounded", density: "roomy", cards: "large", backdrop: "cover", glass: 25, glow: 40, font: "jakarta", speed: 80 } },
  { id: "calm", name: "Quiet", hint: "Nothing you don't need", look: { backdrop: "plain", glow: 0, motion: "calm", hero: "plain", tilt: false, hide: ["album", "added", "source", "tiles"] } },
];

// ---- what you picked -----------------------------------------------------------------
export const FINISH = { motion: "", backdrop: "", hero: "", covers: "", density: "", cards: "", bar: "", seek: "", lyrics: "",
  beat: null, bars: null, drift: null, flood: null, banner: null, contrast: null, tilt: null, percent: null, worlds: null, hide: [], glow: null, glass: null, round: null, words: null, speed: null, art: "", font: "", corners: "" };
const PLAIN = { theme: "spotify", accent: "", size: "", dim: null, shore: "", ...FINISH };

export function look() {
  const l = read(LOOK_KEY, null);
  if (PREVIEW) return { ...PLAIN, ...l, theme: PREVIEW, accent: "" };
  if (l) return { ...PLAIN, ...l };
  // before Customize: just a theme and an accent
  let theme = "spotify", accent = "";
  try { theme = localStorage.getItem("pulsar.theme") || theme; accent = localStorage.getItem("pulsar.accent") || ""; } catch {}
  return { ...PLAIN, theme, accent };
}
export function setLook(patch) {
  if (patch.theme) held = autoTheme();  // you picked one yourself: it stays until the next change by itself
  write(LOOK_KEY, { ...look(), ...patch });
  applyTheme();
  globalThis.dispatchEvent?.(new Event("pulsar:theme"));
}
export const resetLook = () => setLook(PLAIN);
export const useFinish = (f) => setLook({ ...FINISH, accent: "", ...f.look });
/** Which finish the look matches right now, if any. */
export function currentFinish(l = look()) {
  const same = (a, b) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null);
  return FINISHES.find((f) => { const w = { ...FINISH, accent: "", ...f.look }; return Object.keys(w).every((k) => same(l[k], w[k])); });
}
export const lookNumber = (key, l = look()) => (key === "size" ? Number(l.size) || 100
  : key === "round" ? l.round ?? CORNERS.find((c) => c.id === l.corners)?.round ?? 1
  : typeof l[key] === "number" ? l[key] : SLIDERS[key][3]);
// The Pulsar theme's cover glows with the music until you turn that off.
export const lookSwitch = (key, l = look()) => l[key] ?? ((key === "beat" && (themeOf(l.theme).base || l.theme) === "pulsar") || SWITCHES.find((s) => s[0] === key)[3]);

/** How much things may move: "full", "calm" (fades only) or "none". */
const gaming = () => !!globalThis.document?.documentElement?.hasAttribute?.("data-gaming");  // watch.js: a game fills the screen on this PC
export function motion(l = look()) {
  if (gaming()) return "none";
  return l.motion || (globalThis.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches ? "calm" : "full");
}

export const savedThemes = () => read(THEMES_KEY, []);
export function rememberThemes(list) {
  write(THEMES_KEY, list);
  applyTheme();  // a theme you use may have been edited on another device
}
// ---- designs that change by themselves (dress.js has the settings) ----
const AUTO_KEY = "pulsar.auto";       // { times: [{ from: "20:00", theme }], playlists: { id: theme } }
export const autoRules = () => ({ times: [], playlists: {}, ...read(AUTO_KEY, {}) });
let from = null, held = null, wearing = null;  // the playlist that's on; a rule you overruled; the rule in use
/** The design the time or the playlist asks for, or null. */
export function autoTheme(now = new Date(), r = autoRules()) {
  if (PREVIEW) return null;
  if (from && r.playlists[from]) return r.playlists[from];
  if (!r.times.length) return null;
  const t = `${String(now.getHours()).padStart(2, "0")}:${String(now.getMinutes()).padStart(2, "0")}`, all = [...r.times].sort((a, b) => a.from.localeCompare(b.from));
  return (all.findLast((x) => x.from <= t) ?? all.at(-1)).theme;  // before the first one it's still last night's
}
const worn = () => { const a = autoTheme(); if (held !== null && a !== held) held = null; return a !== null && held === null ? a : null; };
export function setAuto(r) { write(AUTO_KEY, r); held = null; checkAuto(true); }
/** playlist: the one playing now, or null. */
export function playingFrom(playlist) { if (playlist !== from) { from = playlist; checkAuto(); } }
function checkAuto(force = false) {
  const a = worn();
  if (!force && a === wearing) return;
  applyTheme();
  globalThis.dispatchEvent?.(new Event("pulsar:theme"));
}

/** The theme picked on this device: a built-in one, or one of yours ("mine:<id>"). */
export function themeOf(id = look().theme) {
  if (id?.startsWith("mine:")) {
    const t = savedThemes().find((x) => `mine:${x.id}` === id);
    if (t) return { id, name: t.name, base: t.base || "spotify", colors: t.colors, mine: t };
  }
  return THEMES.find((t) => t.id === id) ?? THEMES[0];
}

/** A look -> data-theme (fonts and shapes), CSS variables, light or dark, and zoom. */
export function resolve(l = look(), preview = null) {
  const t = themeOf(l.theme);
  const base = t.base || t.id;
  const vars = {};
  let light = !!THEMES.find((x) => x.id === base)?.light;
  if (t.mine || preview) {  // built-in themes' colors come from styles.css as they are
    const p = palette({ ...t.colors, ...(preview || {}) });
    Object.assign(vars, p.vars);
    light = p.light;
  }
  const own = vars["--beam"] || t.colors.beam;
  if (l.accent === "song") {  // the color of the cover that's playing (motion.js), the theme's own until then
    vars["--beam"] = `var(--song-accent, ${own})`;
    vars["--on-beam"] = `var(--song-on, ${luminance(own) > 0.55 ? "#000000" : "#ffffff"})`;
  } else if (l.accent) {
    vars["--beam"] = l.accent;
    vars["--on-beam"] = luminance(l.accent) > 0.55 ? "#000000" : "#ffffff";
    if (t.mine && !t.colors.heart) vars["--heart"] = l.accent;
  }
  const f = FONTS.find((x) => x.id === l.font && x.id);
  if (f) Object.assign(vars, { "--display": f.display, "--body": f.body, "--display-weight": String(f.weight), "--display-spacing": f.spacing });
  const round = lookNumber("round", l);
  if (round !== 1) vars["--round"] = String(round);
  const a = ART.find((x) => x.id === l.art && x.id);
  if (a) vars["--art-radius"] = a.radius;
  const size = canResize() ? Math.max(80, Math.min(130, lookNumber("size", l))) : 100;
  vars["--glow"] = String(lookNumber("glow", l) / 100);
  vars["--speed"] = String(100 / lookNumber("speed", l));
  vars["--dim"] = String(lookNumber("dim", l) / 100);
  if (l.words) vars["--words"] = String(l.words / 100);
  // what polish.css looks for: <html data-motion data-backdrop ...>
  const attrs = { motion: motion(l) };
  for (const k of ["hero", "covers", "density", "cards", "bar", "seek", "lyrics"]) if (l[k]) attrs[k] = l[k];
  if (l.art) attrs.art = l.art;
  if (l.hide?.length) attrs.hide = l.hide.join(" ");
  if (l.beat && !gaming()) attrs.beat = "on";
  if (l.beat === false) attrs.beat = "off";
  if (!lookSwitch("bars", l)) attrs.bars = "off";
  if (lookSwitch("percent", l)) attrs.percent = "on";
  if (lookSwitch("drift", l) && !gaming()) attrs.drift = "on";
  if (l.contrast ?? !!globalThis.matchMedia?.("(prefers-contrast: more)")?.matches) attrs.contrast = "on";
  const backdrop = gaming() ? "plain" : l.backdrop || BACKDROPS[base] || "plain";
  if (backdrop !== "plain") {
    attrs.backdrop = backdrop;
    vars["--glass"] = `${lookNumber("glass", l)}%`;
  }
  return { base, vars, light, attrs, zoom: size / 100 };
}

globalThis.addEventListener?.("pulsar:gaming", () => applyTheme());
const ATTRS = ["motion", "hero", "covers", "density", "cards", "bar", "seek", "lyrics", "art", "hide", "beat", "bars", "drift", "percent", "contrast", "backdrop", "world"];
let shown = [];  // variables set last time, so a new look starts clean
export function applyTheme(preview = null) {
  const l = look();
  wearing = worn();
  const r = resolve(wearing ? { ...l, theme: wearing, accent: l.accent === "song" ? "song" : "" } : l, preview);
  if (!preview) write(LOOK_CSS, r);
  paint(preview ? r : over ? dressed(l) : song ? resolve({ ...l, accent: "" }, song) : r);
}
// The colors of the song that's playing, when the whole app wears them (aura.js). Never saved.
let song = null;
export function wearSong(colors) {
  if (JSON.stringify(colors) === JSON.stringify(song)) return;
  song = colors;
  document.documentElement.toggleAttribute("data-flood", !!colors);
  applyTheme();
}
// ---- something worn for a while and never saved: an album's world, or a look you're trying on ----
let over = null;
/** { colors, font, round, world } on top of your look, or { look, colors } in its place. null takes it off. */
export function wear(o) {
  if (!o && !over) return;
  over = o;
  applyTheme();
  globalThis.dispatchEvent?.(new Event("pulsar:theme"));
}
function dressed(l) {
  const r = over.look ? resolve({ ...over.look, size: l.size }, over.colors)
    : resolve({ ...l, accent: "", font: l.font || over.font, round: l.round ?? over.round ?? null }, over.colors);
  if (over.world) r.attrs.world = over.world;
  return r;
}

function paint(r) {
  const root = document.documentElement;
  for (const k of shown) if (!(k in r.vars)) root.style.removeProperty(k);
  for (const [k, v] of Object.entries(r.vars)) root.style.setProperty(k, v);
  shown = Object.keys(r.vars);
  for (const k of ATTRS) if (r.attrs[k]) root.dataset[k] = r.attrs[k]; else delete root.dataset[k];
  root.dataset.theme = r.base;
  r.light ? (root.dataset.light = "") : delete root.dataset.light;
  root.style.zoom = r.zoom === 1 ? "" : String(r.zoom);
  root.style.setProperty("--zoom", String(r.zoom));
  const bg = getComputedStyle(root).getPropertyValue("--night").trim();
  document.querySelector('meta[name="theme-color"]')?.setAttribute("content", bg || "#121212");
  globalThis.dispatchEvent?.(new Event("pulsar:look"));  // shell.js: a design may bring its own menus and player
}

// ---- sharing ---------------------------------------------------------------------------
const pack = (o) => btoa(String.fromCharCode(...new TextEncoder().encode(JSON.stringify(o)))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
export const shareCode = (t) => "pulsar-theme:" + pack({ name: t.name, base: t.base, colors: t.colors });

/** The whole look as text, to send to a friend or your phone. Your own theme's colors go along. */
export function lookCode(l = look()) {
  const t = themeOf(l.theme), out = { ...l };
  for (const k of Object.keys(out)) if (JSON.stringify(out[k]) === JSON.stringify(PLAIN[k])) delete out[k];
  out.theme = l.theme;
  if (t.mine) out.mine = { name: t.name, base: t.base, colors: t.colors };
  return LOOK_CODE + pack(out);
}
export const LOOK_CODE = "pulsar-look:";
/** Reads a look code. Only known choices are kept; null when it isn't one. */
export function readLook(code) {
  try {
    const b64 = code.trim().slice(LOOK_CODE.length).replace(/-/g, "+").replace(/_/g, "/");
    const raw = JSON.parse(new TextDecoder().decode(Uint8Array.from(atob(b64), (c) => c.charCodeAt(0))));
    return cleanLook(raw);
  } catch { return null; }
}
/** Only the choices Pulsar knows, from a look someone sent. */
export function cleanLook(raw) {
  const l = { ...PLAIN };
  for (const [k, list] of Object.entries({ ...OPTIONS, font: FONTS.map((f) => [f.id]), art: ART.map((a) => [a.id]), corners: CORNERS.map((c) => [c.id]) })) if (list.some(([id]) => id === raw[k])) l[k] = raw[k];
  for (const [k, [lo, hi]] of Object.entries(SLIDERS)) if (k !== "size" && typeof raw[k] === "number") l[k] = Math.max(lo, Math.min(hi, raw[k]));
  for (const [k] of SWITCHES) if (typeof raw[k] === "boolean") l[k] = raw[k];
  if (Array.isArray(raw.hide)) l.hide = PARTS.map(([id]) => id).filter((id) => raw.hide.includes(id));
  if (raw.accent === "song" || /^#[0-9a-f]{6}$/i.test(raw.accent)) l.accent = raw.accent;
  if (THEMES.some((t) => t.id === raw.theme)) l.theme = raw.theme;
  return { look: l, mine: raw.mine && typeof raw.mine === "object" ? raw.mine : null };
}

// The settings page from before Customize still calls these.
export const currentTheme = () => look().theme;
export const currentAccent = () => look().accent;
export const setTheme = (theme) => setLook({ theme });
export const setAccent = (accent) => setLook({ accent });

applyTheme();
if (globalThis.document && !PREVIEW) { const t = setInterval(() => checkAuto(), 30000); t?.unref?.(); }
globalThis.matchMedia?.("(prefers-reduced-motion: reduce)")?.addEventListener?.("change", () => applyTheme());
