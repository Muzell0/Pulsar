// Finding something to play: the surprise button, why a song was suggested, and record labels.

import { api, post } from "./api.js";
import * as store from "./store.js";
import { $, $$, esc, artists, attempt, coverHTML, openDialog, openMenu, plural, toast } from "./ui.js";

let ctx;
export const init = (k) => { ctx = k.ctx; };

export async function surprise() {
  const r = await attempt(() => api("/api/surprise"));
  if (!r) return;
  if (!r.tracks.length) return toast("Nothing you have has been waiting that long yet. Songs count once you haven't heard them for a year.");
  const [t] = store.absorb(r.tracks);
  const when = r.last ? `Last played ${new Date(r.last * 1000).toLocaleDateString(undefined, { month: "long", year: "numeric" })}` : "You have it, and there's no play on record";
  ctx.play(r.tracks, 0, { shuffle: false, source: null }, `${t.title} by ${artists(t)}. ${when}.`);
}

/** Tap a song to see what of yours it came from. */
export async function why(t) {
  const r = await attempt(() => post("/api/why", store.clean(t)));
  if (!r) return;
  const says = [];
  if (r.seed) says.push(`It came up next to <b>${esc(r.seed.title)}</b> by ${esc(r.seed.artists.join(", "))}, which you play.`);
  if (r.have) says.push("You have this one: it's in your Liked Songs or a playlist.");
  if (r.artist_followed) says.push(`You follow <b>${esc(r.artist)}</b>.`);
  if (r.songs_count) says.push(`You have ${plural(r.songs_count, "other song")} by <b>${esc(r.artist)}</b>.`);
  if (r.artist_plays > 1) says.push(`You've played ${esc(r.artist)} ${plural(r.artist_plays, "time")}${r.plays ? `, this song ${plural(r.plays, "time")}` : ""}.`);
  if (!says.length) says.push(`Nothing of yours points to it. You haven't played ${esc(r.artist || "this artist")} before, so you found it on a page, a list or in a search.`);
  const d = openDialog("why-dialog");
  d.innerHTML = `<h2>Why this song?</h2><p class="page-sub">${esc(t.title)} by ${esc(artists(t))}</p>${says.map((x) => `<p>${x}</p>`).join("")}
    ${r.songs.length ? `<ol class="look-rows">${r.songs.map((s, i) => `<li><button data-i="${i}">${coverHTML(s.cover)}<span><b>${esc(s.title)}</b><small>${esc(artists(s))}</small></span></button></li>`).join("")}</ol>` : ""}
    <div class="dialog-actions"><button class="pill" data-close>Done</button></div>`;
  d.onclick = (e) => {
    const b = e.target.closest("[data-i]");
    if (b) ctx.play(store.absorb(r.songs), Number(b.dataset.i), { source: null });
    if (b || e.target.closest("[data-close]")) d.close();
  };
  d.showModal();
}

// ---------- record labels ----------
const follow = async (l) => {
  const r = await attempt(() => api("/api/labels", { method: "PUT", body: { id: l.id, name: l.name } }));
  if (r) toast(`Following ${l.name}. ${r.count ? `${plural(r.count, "release")} in the last few months` : "Nothing new from them lately"}`, { action: "See them", run: () => (location.hash = "#/labels") });
  return r;
};
const unfollow = async (l) => { const r = await attempt(() => api(`/api/labels/${l.id}`, { method: "DELETE" })); if (r) toast(`Stopped following ${l.name}`); return r; };

/** The Record label button on an album. */
export async function albumLabel(b, a) {
  b.disabled = true;
  const r = await attempt(() => post("/api/labels/of", { title: a.name, artist: a.artists[0] ?? "" }));
  b.disabled = false;
  if (!r) return;
  if (!r.labels.length) return toast("MusicBrainz doesn't list a label for this one");
  openMenu(b, r.labels.map((l) => ({ text: l.following ? `Stop following ${l.name}` : `Follow ${l.name}`, icon: l.following ? "i-x" : "i-plus", run: () => (l.following ? unfollow(l) : follow(l)) })));
}

export async function labels(main, _, alive) {
  const draw = async (check = false) => {
    const d = await api(`/api/labels${check ? "?check=true" : ""}`);
    if (!alive()) return;
    main.innerHTML = `<div class="page labels-page"><h1 class="page-title">Record labels</h1>
      <p class="lede">Follow a label to see what it puts out, from any artist. You can also press <b>Record label</b> on an album.</p>
      <form class="inline-form"><input name="q" required placeholder="Find a label" aria-label="Find a label" autocomplete="off" spellcheck="false"><button class="pill">Search</button></form>
      <div data-found></div>
      ${d.labels.length ? `<div class="chips flat">${d.labels.map((l, i) => `<button class="chip" data-label="${i}" aria-haspopup="menu">${esc(l.name)}</button>`).join("")}<button class="chip" data-check>Check now</button></div>
        <h2 class="shelf-title">New from your labels</h2>
        ${d.releases.length ? `<div class="grid-cards">${d.releases.map((r, i) => `<div class="card"><button class="label-card" data-open="${i}">${coverHTML(r.cover)}<b>${esc(r.title)}</b><small>${esc(r.artist)}</small><small>${esc(r.label)}, ${new Date(`${r.date.length > 7 ? r.date : `${r.date}-01`}T12:00`).toLocaleDateString(undefined, { month: "short", day: r.date.length > 7 ? "numeric" : undefined })}</small></button></div>`).join("")}</div>` : `<p class="empty" style="padding-left:0">Nothing from them in the last four months.</p>`}` : ""}
      <p class="setting-sub">From MusicBrainz, which people fill in by hand, so small labels can be a little behind.</p></div>`;
    $$(".label-card img", main).forEach((i) => i.addEventListener("error", () => i.remove()));
    $("form", main).addEventListener("submit", async (e) => {
      e.preventDefault();
      const r = await attempt(() => api(`/api/labels/search?q=${encodeURIComponent(e.target.q.value)}`));
      if (!r) return;
      $("[data-found]", main).innerHTML = r.labels.length ? `<ul class="app-rows">${r.labels.map((l, i) => `<li><div><b>${esc(l.name)}</b><small>${esc(l.about)}</small></div><button class="ghost small" data-follow="${i}">Follow</button></li>`).join("")}</ul>` : `<p>No label by that name.</p>`;
      $$("[data-follow]", main).forEach((b) => b.addEventListener("click", async () => { b.disabled = true; if (await follow(r.labels[b.dataset.follow])) draw(); else b.disabled = false; }));
    });
    $$("[data-label]", main).forEach((b) => b.addEventListener("click", () => { const l = d.labels[b.dataset.label]; openMenu(b, [{ text: `Stop following ${l.name}`, icon: "i-x", run: async () => { if (await unfollow(l)) draw(); } }]); }));
    $("[data-check]", main)?.addEventListener("click", (e) => { e.target.textContent = "Checking…"; e.target.disabled = true; attempt(() => draw(true)); });
    $$("[data-open]", main).forEach((b) => b.addEventListener("click", async () => {
      const r = d.releases[b.dataset.open], got = await attempt(() => post("/api/albums/find", { title: r.title, artist: r.artist }));
      if (got) location.hash = `#/album/${got.id}`;
    }));
  };
  await draw();
}
