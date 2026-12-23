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
  { id: "soundcloud", name: "SoundCloud", app: true, hint: "Waveforms, a feed, menus along the top", light: true, colors: { night: "#ffffff", void: "#f2f2f2", deep: "#f2f2f2", star: "#333333", haze: "#757575", beam: "#ff5500" } },
  { id: "pandora", name: "Pandora", app: true, hint: "Big cover, thumbs up and down", colors: { night: "#0d1b3e", void: "#081330", deep: "#172a5a", star: "#ffffff", haze: "#a9b8dc", beam: "#00a0ee", heart: "#00a0ee" } },
  { id: "applemusic", name: "Apple Music", app: true, hint: "Light, player along the top", light: true, colors: { night: "#ffffff", void: "#f5f5f7", deep: "#f2f2f4", star: "#1d1d1f", haze: "#6e6e73", beam: "#fa2d48" } },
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
];
export const SIZES = [
  { id: "", name: "100%", zoom: 1 },
  { id: "85", name: "85%", zoom: 0.85 },
  { id: "90", name: "90%", zoom: 0.9 },
  { id: "110", name: "110%", zoom: 1.1 },
  { id: "125", name: "125%", zoom: 1.25 },
];
// The colors a theme can set, in the order the editor shows them.
export const COLOR_FIELDS = [
  ["night", "Background"], ["void", "Behind the panels"], ["deep", "Cards and boxes"],
  ["star", "Text"], ["haze", "Quieter text"], ["beam", "Accent"], ["heart", "Like button"],
];
// UI size uses CSS zoom, which phones handle differently: only offered with a mouse.
export const canResize = () => matchMedia("(pointer: fine)").matches;

const read = (k, fallback) => { try { const v = localStorage.getItem(k); return v ? JSON.parse(v) : fallback; } catch { return fallback; } };
const write = (k, v) => { try { v == null ? localStorage.removeItem(k) : localStorage.setItem(k, JSON.stringify(v)); } catch {} };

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

// ---- what you picked -----------------------------------------------------------------
export function look() {
  const l = read(LOOK_KEY, null);
  if (l) return { theme: "spotify", accent: "", font: "", corners: "", art: "", size: "", ...l };
  // before Customize: just a theme and an accent
  let theme = "spotify", accent = "";
  try { theme = localStorage.getItem("pulsar.theme") || theme; accent = localStorage.getItem("pulsar.accent") || ""; } catch {}
  return { theme, accent, font: "", corners: "", art: "", size: "" };
}
export function setLook(patch) {
  write(LOOK_KEY, { ...look(), ...patch });
  applyTheme();
}

export const savedThemes = () => read(THEMES_KEY, []);
export function rememberThemes(list) {
  write(THEMES_KEY, list);
  applyTheme();  // a theme you use may have been edited on another device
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
  if (l.accent) {
    vars["--beam"] = l.accent;
    vars["--on-beam"] = luminance(l.accent) > 0.55 ? "#000000" : "#ffffff";
    if (t.mine && !t.colors.heart) vars["--heart"] = l.accent;
  }
  const f = FONTS.find((x) => x.id === l.font && x.id);
  if (f) Object.assign(vars, { "--display": f.display, "--body": f.body, "--display-weight": String(f.weight), "--display-spacing": f.spacing });
  const c = CORNERS.find((x) => x.id === l.corners && x.id);
  if (c) vars["--round"] = String(c.round);
  const a = ART.find((x) => x.id === l.art && x.id);
  if (a) vars["--art-radius"] = a.radius;
  const s = canResize() ? SIZES.find((x) => x.id === l.size && x.id) : null;
  return { base, vars, light, zoom: s ? s.zoom : 1 };
}

let shown = [];  // variables set last time, so a new look starts clean
export function applyTheme(preview = null) {
  const r = resolve(look(), preview);
  paint(r);
  if (!preview) write(LOOK_CSS, r);
}

function paint(r) {
  const root = document.documentElement;
  for (const k of shown) if (!(k in r.vars)) root.style.removeProperty(k);
  for (const [k, v] of Object.entries(r.vars)) root.style.setProperty(k, v);
  shown = Object.keys(r.vars);
  root.dataset.theme = r.base;
  r.light ? (root.dataset.light = "") : delete root.dataset.light;
  root.style.zoom = r.zoom === 1 ? "" : String(r.zoom);
  root.style.setProperty("--zoom", String(r.zoom));
  const bg = getComputedStyle(root).getPropertyValue("--night").trim();
  document.querySelector('meta[name="theme-color"]')?.setAttribute("content", bg || "#121212");
  globalThis.dispatchEvent?.(new Event("pulsar:look"));  // shell.js: a design may bring its own menus and player
}

// ---- sharing ---------------------------------------------------------------------------
export function shareCode(t) {
  const json = JSON.stringify({ name: t.name, base: t.base, colors: t.colors });
  const b64 = btoa(String.fromCharCode(...new TextEncoder().encode(json)));
  return "pulsar-theme:" + b64.replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

// The settings page from before Customize still calls these.
export const currentTheme = () => look().theme;
export const currentAccent = () => look().accent;
export const setTheme = (theme) => setLook({ theme });
export const setAccent = (accent) => setLook({ accent });

applyTheme();
