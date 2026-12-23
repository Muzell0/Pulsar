// Pulsar with a screen reader: says which page opened and which song started, gives every page a title,
// and reads sliders as times instead of bare numbers.

import { $, clock } from "./ui.js";

const say = $("#say"), main = $("#main");
let last = "";
/** Read out politely, after whatever is being said now. */
export function tell(text) {
  if (!say || !text || text === last) return;
  last = text;
  say.textContent = text;
}

const TITLES = { home: "Home", settings: "Settings", library: "Your Library", search: "Search", lyrics: "Lyrics", liked: "Liked Songs", history: "Recents" };
/** main.js calls this with the promise of a page being drawn. */
export async function pageChanged(drawing) {
  await drawing;
  const h = $("h1", main), seen = h && h.offsetParent !== null, name = (h?.textContent || TITLES[location.hash.replace(/^#\/?/, "").split("/")[0]] || "Pulsar").trim();
  if (!seen && main && !$(".sr-only.page-name", main)) main.insertAdjacentHTML("afterbegin", `<h1 class="sr-only page-name"></h1>`), ($(".page-name", main).textContent = name);
  tell(name);
}

let song = null;
export function songChanged(t, playing) {
  if (!t || !playing || t.id === song) return;
  const first = song === null;
  song = t.id;
  if (!first) tell(`Playing ${t.title} by ${(t.artists ?? []).join(", ")}`);
}

// Seek and volume, in words.
const words = (e) => {
  const r = e.target;
  if (!r.matches?.('input[type="range"]')) return;
  const v = Number(r.value), max = Number(r.max);
  if (/seek$/.test(r.id)) r.setAttribute("aria-valuetext", `${clock(v)} of ${clock(max)}`);
  else if (max === 1) r.setAttribute("aria-valuetext", `${Math.round(v * 100)}%`);
};
for (const ev of ["focusin", "input"]) document.addEventListener(ev, words);
$(".skip")?.addEventListener("click", (e) => { e.preventDefault(); main.focus(); });
