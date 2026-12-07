// Themes are per device (this PC and your phone can look different).
// index.html applies the saved theme before anything draws, so there's no flash.

const THEME_KEY = "pulsar.theme";
const ACCENT_KEY = "pulsar.accent";

export const THEMES = [
  { id: "spotify", name: "Spotify", colors: ["#000000", "#121212", "#1ed760", "#ffffff"] },
  { id: "pulsar", name: "Pulsar", colors: ["#0e0b20", "#2a2552", "#7df3ff", "#ff6fb5"] },
  { id: "midnight", name: "Midnight", colors: ["#04060c", "#1f2b46", "#ffb454", "#e9eefb"] },
];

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

const read = (k) => { try { return localStorage.getItem(k) || ""; } catch { return ""; } };
const write = (k, v) => { try { v ? localStorage.setItem(k, v) : localStorage.removeItem(k); } catch {} };

export const currentTheme = () => read(THEME_KEY) || "spotify";
export const currentAccent = () => read(ACCENT_KEY);

export function applyTheme(theme = currentTheme(), accent = currentAccent()) {
  const root = document.documentElement;
  root.dataset.theme = theme;
  if (accent) {
    root.style.setProperty("--beam", accent);
    root.style.setProperty("--on-beam", isLight(accent) ? "#000000" : "#ffffff");
  } else {
    root.style.removeProperty("--beam");
    root.style.removeProperty("--on-beam");
  }
  const bg = getComputedStyle(root).getPropertyValue("--night").trim();
  document.querySelector('meta[name="theme-color"]')?.setAttribute("content", bg || "#121212");
}

export function setTheme(theme) { write(THEME_KEY, theme); applyTheme(); }
export function setAccent(accent) { write(ACCENT_KEY, accent); applyTheme(); }

function isLight(hex) {
  const n = parseInt(hex.slice(1), 16);
  const [r, g, b] = [(n >> 16) & 255, (n >> 8) & 255, n & 255];
  return 0.299 * r + 0.587 * g + 0.114 * b > 140;
}

applyTheme();
