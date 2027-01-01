// Fitting in with this PC: lighter while a game is on, pausing when you walk away, song links you copy, and the
// wallpaper. Also data saver, which every device has for itself. The PC's half is pulsar/watch.py.

import { api, post, saver, setSaver, away, findHome } from "./api.js";
import { $, $$, attempt, esc, toast } from "./ui.js";

let ctx;
const here = () => ["127.0.0.1", "localhost"].includes(location.hostname);
export const init = (k) => { ctx = k; if (here()) api("/api/pc/watch").then((r) => gaming(r.gaming)).catch(() => {}); };

function gaming(on) {
  document.documentElement.toggleAttribute("data-gaming", !!on);
  dispatchEvent(new CustomEvent("pulsar:gaming", { detail: !!on }));
}
export function onEvent(msg) {
  if (!here()) return;  // these are about the PC, not a phone that's also open
  if (msg.type === "gaming") gaming(msg.on);
  if (msg.type === "back") toast("Welcome back", { action: `Keep playing ${msg.title}`, run: () => post("/api/player/play").catch(() => {}) });
  if (msg.type === "copied") offer(msg.url);
}
const APPS = [["spotify", "Spotify"], ["youtu", "YouTube"], ["soundcloud", "SoundCloud"], ["apple", "Apple Music"], ["tidal", "TIDAL"], ["bandcamp", "Bandcamp"]];
function offer(url) {
  const app = APPS.find(([k]) => url.includes(k))?.[1] ?? "music", list = /\/(playlist|sets|album)[/?]/.test(url);
  toast(`You copied a ${app} link`, { action: list ? "Open it in Pulsar" : "Play it", run: () => ctx.openLink(url, list) });
}

// ---------- Settings ----------
const PARTS = [
  ["games", "Lighter while I game", "Pulsar drops its glow, blur and moving backgrounds while another app fills the screen, so it never costs you frames. The music doesn't change."],
  ["away", "Pause when I walk away", "Locking this PC or unplugging your headphones pauses the music. When you're back, Pulsar offers to keep going."],
  ["copied", "Notice song links I copy", "Copy a Spotify, YouTube, Apple Music, SoundCloud, TIDAL or Bandcamp link and Pulsar offers to play it. It only looks for those links and forgets everything else you copy."],
  ["paper", "Wallpaper that follows the music", "Your desktop takes the colors of the cover, softly blurred. Your own wallpaper comes back a minute after the music stops, and when Pulsar closes."],
];
export const settingsHTML = () => `<section class="block" id="saver-block"><h2>Data saver</h2>
    <p>Smaller audio from YouTube on this device, about a third of the data. Songs you've downloaded come as they are.</p>
    <div class="chips flat">${[["", "Off"], ["away", "Away from home"], ["always", "Always"]].map(([k, t]) => `<button class="chip" data-saver="${k}" aria-pressed="${saver() === k}">${t}</button>`).join("")}</div>
    <p class="setting-sub">Away from home means you're on mobile data, or you came in through Pulsar's secure address from another network. <span data-where></span></p></section>
  <section class="block" id="watch-block" hidden><h2>Fitting in with this PC</h2><div id="watch-body"></div></section>`;
export async function wireSettings(main) {
  const where = () => { const x = $("[data-where]", main); if (x) x.textContent = `Right now this device counts as ${away() ? "away" : "home"}.`; };
  where();
  findHome().then(where);
  $$("[data-saver]", main).forEach((b) => b.addEventListener("click", () => {
    setSaver(b.dataset.saver);
    $$("[data-saver]", main).forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    toast(b.dataset.saver ? "Data saver starts with the next song" : "Data saver off");
  }));
  const r = await api("/api/pc/watch").catch(() => null), body = $("#watch-body", main);
  if (!r?.editable || !body) return;
  $("#watch-block", main).hidden = false;
  body.innerHTML = PARTS.map(([k, name, says]) => `<label class="switch"><input type="checkbox" data-watch="${k}"${r[k] ? " checked" : ""}>${esc(name)}</label><p class="setting-sub">${esc(says)}</p>`).join("") + (r.works ? "" : `<p class="setting-sub">These work on Windows.</p>`);
  $$("[data-watch]", body).forEach((x) => x.addEventListener("change", async () => {
    if (!await attempt(() => api("/api/pc/watch", { method: "PUT", body: { [x.dataset.watch]: x.checked } }))) x.checked = !x.checked;
  }));
}
