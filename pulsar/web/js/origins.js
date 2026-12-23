// Where a song comes from and where it went: samples, covers, and what was played at a real concert
// (pulsar/credits.py, pulsar/setlists.py).

import { api, post } from "./api.js";
import * as store from "./store.js";
import { $, $$, artists, attempt, esc, openDialog, plural, toast } from "./ui.js";

let ctx;
export const init = (k) => { ctx = k; };

/** A song we only know the name of: found on YouTube Music, then played. */
async function playNamed(b, title, artist) {
  b.disabled = true;
  const r = await attempt(() => post("/api/song-by-name", { title, artist }));
  b.disabled = false;
  if (r) ctx.play(store.absorb([r.track]), 0, { source: null });
}

export async function kin(t) {
  const d = openDialog("kin-dialog", "credits-dialog");
  const foot = `<p class="fine">From MusicBrainz, which anyone can fill in, so famous songs have the most.</p><div class="dialog-actions"><button class="pill" data-close>Done</button></div>`;
  const head = `<h2>Samples and covers</h2><p class="page-sub">${esc(t.title)} by ${esc(artists(t))}</p>`;
  d.innerHTML = `${head}<p>Asking MusicBrainz…</p>${foot}`;
  d.onclick = (e) => {
    const b = e.target.closest("[data-song]");
    if (b) playNamed(b, b.dataset.song, b.dataset.by);
    if (e.target.closest("[data-close]")) d.close();
  };
  d.showModal();
  const r = await attempt(() => post("/api/kin", store.clean(t)));
  if (!r) return d.close();
  const rows = (title, list) => (list.length ? `<h3>${title}</h3><ul class="credit-rows">${list.map((x) => `<li><button data-song="${esc(x.title)}" data-by="${esc(x.artist)}"><b>${esc(x.title)}</b><small>${esc([x.artist, x.year].filter(Boolean).join(" • "))}</small><svg aria-hidden="true"><use href="#i-play"/></svg></button></li>`).join("")}</ul>` : "");
  const all = rows("The original", r.original ? [r.original] : []) + rows("It samples", r.samples) + rows("Sampled in", r.sampled_by) + rows("Who else recorded it", r.covers);
  d.innerHTML = `${head}${all || "<p>Nobody has written down any samples or covers for this one.</p>"}${foot}`;
}

// ---------- setlists ----------
const nice = (day) => new Date(`${day}T12:00`).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
export async function setlists(artist, day = "") {
  const d = openDialog("setlist-dialog", "credits-dialog setlist-dialog");
  let shows = [];
  const foot = `<p class="fine">From <a href="https://www.setlist.fm" target="_blank" rel="noopener">setlist.fm</a>, where fans write down what was played.</p><div class="dialog-actions"><button class="pill" data-close>Done</button></div>`;
  const setup = () => {
    d.innerHTML = `<h2>Setlists</h2><p>See what ${esc(artist)} really played, show by show, and get it as a playlist. setlist.fm gives every person their own free key.</p>
      <ol class="how-list"><li>Make a free account at <a href="https://www.setlist.fm/signup" target="_blank" rel="noopener"><b>setlist.fm</b></a>.</li><li>Open <a href="https://www.setlist.fm/settings/api" target="_blank" rel="noopener"><b>its API page</b></a> and ask for a key. It's for yourself, not for a business.</li><li>Paste the key here.</li></ol>
      <form class="inline-form"><input name="key" required placeholder="Your setlist.fm key" aria-label="Your setlist.fm key" autocomplete="off" spellcheck="false"><button class="pill">Save</button></form><div class="dialog-actions"><button class="ghost" data-close>Not now</button></div>`;
    $("form", d).onsubmit = async (e) => {
      e.preventDefault();
      if (await attempt(() => api("/api/setlists/key", { method: "PUT", body: { key: e.target.key.value.trim() } }))) load();
    };
  };
  const list = () => {
    d.innerHTML = `<h2>${esc(artist)} live</h2><p class="page-sub">${shows.length ? (day ? "The show you were at" : `The last ${plural(shows.length, "show")} somebody wrote down`) : day ? `Nobody has written down the show on ${nice(day)}` : "Nobody has written down a show"}</p>
      <ul class="credit-rows">${shows.map((s, i) => `<li><button data-show="${i}"><b>${esc(nice(s.day))}, ${esc(s.city || s.venue)}</b><small>${esc([s.venue, plural(s.songs.length, "song")].filter(Boolean).join(" • "))}</small><svg aria-hidden="true"><use href="#i-chev-right"/></svg></button></li>`).join("")}</ul>
      ${day ? `<button class="ghost small" data-every>All their shows</button>` : ""}${foot}`;
  };
  const show = (s) => {
    const first = s.songs.findIndex((x) => x.encore);
    d.innerHTML = `<h2 class="with-back"><button class="icon-btn" data-back-to aria-label="Back"><svg><use href="#i-chev-left"/></svg></button>${esc(s.city || s.venue)}</h2><p class="page-sub">${esc([nice(s.day), s.venue, s.tour].filter(Boolean).join(" • "))}</p>
      <div class="settings-row make-row"><button class="pill" data-make>Make it a playlist</button></div>
      <ol class="credit-rows numbered">${s.songs.map((x, i) => `${i === first && first > 0 ? '<h3 class="encore">Encore</h3>' : ""}<li><button data-song="${esc(x.title)}" data-by="${esc(x.by || artist)}"><b>${esc(x.title)}</b>${x.by ? `<small>${esc(x.by)} cover</small>` : ""}<svg aria-hidden="true"><use href="#i-play"/></svg></button></li>`).join("")}</ol>${foot}`;
    d.scrollTop = 0;
    $("[data-make]", d).onclick = async () => {
      const name = `${artist}, ${s.city || s.venue} ${s.day.slice(0, 4)}`;
      if (await attempt(() => post("/api/setlists/save", { artist, name, songs: s.songs }))) { d.close(); toast(`Looking up ${plural(s.songs.length, "song")}. "${name}" shows up in Your Library when it's done.`); store.refreshLibrary(); }
    };
  };
  const load = async () => {
    d.innerHTML = `<h2>${esc(artist)} live</h2><p>Asking setlist.fm…</p>${foot}`;
    const r = await attempt(() => api(`/api/setlists?${new URLSearchParams({ artist, ...(day ? { day } : {}) })}`));
    if (!r) return d.close();
    if (!r.has_key) return setup();
    shows = r.shows;
    day && shows.length === 1 ? show(shows[0]) : list();
  };
  d.onclick = (e) => {
    const s = e.target.closest("[data-show]"), song = e.target.closest("[data-song]");
    if (s) show(shows[Number(s.dataset.show)]);
    else if (song) playNamed(song, song.dataset.song, song.dataset.by);
    else if (e.target.closest("[data-every]")) { day = ""; load(); }
    else if (e.target.closest("[data-back-to]")) list();
    else if (e.target.closest("[data-close]")) d.close();
  };
  d.showModal();
  load();
}
