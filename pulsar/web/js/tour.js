// The first few minutes: pick a design, bring your music in, pair your phone. Opens by itself only in an
// empty Pulsar, and from Settings > Updates and help whenever you like.

import { $, $$, esc, openDialog } from "./ui.js";
import { THEMES, look, setLook } from "./theme.js";

const SEEN = "pulsar.tour";
const STEPS = [
  { title: "Pick a look", text: "Pulsar can look like the app you're used to. You can change it any time with the brush at the top.",
    body: () => `<div class="tour-looks">${THEMES.filter((t) => t.app || t.id === "pulsar").map((t) => `<button type="button" data-look="${t.id}" aria-pressed="${look().theme === t.id}"
      style="--a:${t.colors.night};--b:${t.colors.beam};--c:${t.colors.star}"><i></i><span>${esc(t.name)}</span></button>`).join("")}</div>` },
  { title: "Bring your music", text: "Your playlists and likes come over from Spotify, YouTube Music, SoundCloud, Apple Music and more. Nothing changes in those apps.",
    body: () => `<div class="tour-links"><a class="pill" href="#/import">Import music</a><a class="ghost" href="#/settings/devices">Connect Spotify</a><a class="ghost" href="#/settings/offline">Add a music folder</a></div>` },
  { title: "Your phone", text: "Scan a code and Pulsar is on your phone too. Play on either one, and control one from the other.",
    body: () => `<div class="tour-links"><a class="pill" href="#/settings/devices">Pair my phone</a></div>` },
  { title: "You're set", text: "Three things worth knowing:",
    body: () => `<ul class="how-list"><li><b>Ctrl + K</b> opens a box where you type what you want, like "shuffle gym" or "sleep 30".</li><li><b>Right-click</b> (or hold) a song for everything you can do with it.</li><li><b>Surprise me</b> on Home plays something you used to love.</li></ul>` },
];
const remember = () => { try { localStorage.setItem(SEEN, "1"); } catch {} };

export function open(from = 0) {
  const d = openDialog("tour", "tour");
  let at = from;
  const draw = () => {
    const s = STEPS[at], last = at === STEPS.length - 1;
    d.innerHTML = `<div class="tour-dots" aria-label="Step ${at + 1} of ${STEPS.length}">${STEPS.map((_, i) => `<i class="${i === at ? "on" : ""}"></i>`).join("")}</div>
      <h2>${s.title}</h2><p>${s.text}</p>${s.body()}
      <div class="dialog-actions">${at ? `<button class="ghost" data-go="-1">Back</button>` : `<button class="ghost" data-go="x">Skip</button>`}<button class="pill" data-go="${last ? "x" : 1}">${last ? "Start listening" : "Next"}</button></div>`;
  };
  d.onclick = (e) => {
    const pick = e.target.closest("[data-look]"), go = e.target.closest("[data-go]")?.dataset.go;
    if (pick) { setLook({ theme: pick.dataset.look, accent: "" }); $$("[data-look]", d).forEach((b) => b.setAttribute("aria-pressed", String(b === pick))); }
    else if (e.target.closest("a") || go === "x") d.close();
    else if (go) { at += Number(go); draw(); $(".pill", d)?.focus(); }
  };
  d.onclose = remember;
  draw();
  d.showModal();
}
/** `empty`: nothing liked, imported, added or played yet. */
export function maybe(empty) {
  let seen = true;
  try { seen = !!localStorage.getItem(SEEN); } catch {}
  if (empty && !seen && !document.querySelector("dialog[open]")) open();
}
