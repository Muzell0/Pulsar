// How your library is put together: headings in a playlist, playlists inside playlists, correcting a song's details,
// your genres, and which playlist a song belongs in.

import { api, post } from "./api.js";
import * as store from "./store.js";
import { $, $$, artists, ask, attempt, coverHTML, esc, openDialog, openMenu, plural, toast, undoToast } from "./ui.js";

let ctx;
export const init = (k) => { ctx = { ...ctx, ...k }; };
const icon = (id) => `<svg aria-hidden="true"><use href="#${id}"/></svg>`;

// ---------- headings in a playlist ----------
/** Everything the playlist page needs: its own songs, then the ones in playlists inside it. */
export function whole(p) {
  const own = p.tracks.length, all = [...p.tracks];
  const heads = (p.sections ?? []).filter((r) => r.id).map((r) => ({ ...r, kind: "section" }));
  for (const x of p.inside ?? []) { heads.push({ ...x, kind: "list", start: all.length, count: x.songs.length }); all.push(...x.songs); }
  return { own, all, heads };
}
const FOLDED = "pulsar.folded";
const foldedLists = () => { try { return JSON.parse(localStorage.getItem(FOLDED) || "{}"); } catch { return {}; } };

/** Puts the headings between the rows. Only while the list is in its own order. */
export function draw(list, p, { heads }, reload, editable) {
  const el = list.el;
  $$(".list-head", el).forEach((h) => h.remove());
  if (!heads.length || list.plain === false) return;
  const rows = $$(".row[data-i]", el), kept = foldedLists();
  for (const h of heads) {
    const folded = h.kind === "list" ? !!kept[`${p.id}:${h.id}`] : h.folded, head = document.createElement("div");
    head.className = "list-head";
    head.innerHTML = `<button class="icon-btn list-fold" aria-expanded="${!folded}" aria-label="${folded ? "Show" : "Fold"} ${esc(h.name)}">${icon("i-chev-down")}</button>
      <b>${h.kind === "list" ? `<a href="#/playlist/${esc(h.id)}">${esc(h.name)}</a>` : esc(h.name)}</b><small>${h.kind === "list" ? "Playlist, " : ""}${plural(h.count, "song")}</small>
      <button class="icon-btn" data-shuf aria-label="Shuffle ${esc(h.name)}" title="Shuffle this part">${icon("i-shuffle")}</button><button class="icon-btn" data-more aria-haspopup="menu" aria-label="More for ${esc(h.name)}">${icon("i-more")}</button>`;
    const mine = rows.slice(h.start, h.start + h.count), songs = list.all.slice(h.start, h.start + h.count);
    const fold = (on) => { mine.forEach((r) => { r.hidden = on; }); head.classList.toggle("folded", on); $(".list-fold", head).setAttribute("aria-expanded", String(!on)); };
    fold(folded);
    const at = rows[h.start];
    at ? at.before(head) : el.append(head);
    const play = (shuffle) => songs.length && ctx.play(songs, shuffle ? null : 0, { shuffle, source: { href: `#/playlist/${p.id}`, title: `${p.name}: ${h.name}`, kind: "Playlist" } });
    head.onclick = async (e) => {
      const b = e.target.closest("button");
      if (e.target.closest("a")) return;
      if (b?.dataset.shuf !== undefined) return play(true);
      if (b?.dataset.more !== undefined) return openMenu(b, [
        { text: "Play this part", icon: "i-play", run: () => play(false) }, { text: "Shuffle this part", icon: "i-shuffle", run: () => play(true) }, { sep: true },
        ...(h.kind === "list" ? [{ text: "Open it", icon: "i-link", run: () => (location.hash = `#/playlist/${h.id}`) }, { text: "Take it out of this playlist", icon: "i-x", run: () => putInside(p, p.inside.map((x) => x.id).filter((i) => i !== h.id), reload) }]
          : [{ text: "Rename", icon: "i-paint", run: async () => { const name = await ask({ title: "Rename this section", value: h.name }); if (name && await attempt(() => api(`/api/playlists/${p.id}/sections/${h.id}`, { method: "PATCH", body: { name } }))) reload(); } },
            ...(editable ? [[-1, "Move it up", "i-chev-left"], [1, "Move it down", "i-chev-right"]].map(([by, text]) => ({ text, icon: "i-list", run: async () => { const r = await attempt(() => post(`/api/playlists/${p.id}/sections/${h.id}/move`, { by })); if (r?.moved) reload(); else if (r) toast("It can't go further"); } })) : []),
            { text: "Remove the heading", icon: "i-x", run: async () => { const r = await attempt(() => api(`/api/playlists/${p.id}/sections/${h.id}`, { method: "DELETE" })); if (r) { reload(); undoToast("The heading is gone. The songs stay.", r.undo, reload); } } }]),
      ]);
      const on = !head.classList.contains("folded");
      fold(on);
      if (h.kind === "list") { const k = foldedLists(); on ? (k[`${p.id}:${h.id}`] = 1) : delete k[`${p.id}:${h.id}`]; try { localStorage.setItem(FOLDED, JSON.stringify(k)); } catch { /* private window */ } }
      else { h.folded = on; api(`/api/playlists/${p.id}/sections/${h.id}`, { method: "PATCH", body: { folded: on } }).catch(() => {}); }
    };
  }
}
export const sectionRow = (p, i, reload) => ({ text: "Start a section here", icon: "i-list", run: async () => {
  const name = await ask({ title: "Start a section here", text: "This song and the ones after it go under a heading.", placeholder: "Warm up", ok: "Add it" });
  if (name && await attempt(() => post(`/api/playlists/${p.id}/sections`, { index: i, name }))) reload();
} });

// ---------- playlists inside playlists ----------
async function putInside(p, ids, reload) {
  const r = await attempt(() => api(`/api/playlists/${p.id}/inside`, { method: "PUT", body: { ids } }));
  if (r) { reload(); undoToast(ids.length ? `${plural(ids.length, "playlist")} inside ${p.name}` : `Nothing inside ${p.name} anymore`, r.undo, reload); }
  return !!r;
}
export function insideDialog(p, reload) {
  const d = openDialog("inside-dialog", "sift-dialog"), on = p.inside.map((x) => x.id);
  d.innerHTML = `<form method="dialog"><h2>Playlists inside ${esc(p.name)}</h2><p class="page-sub">Their songs play as part of this one. Change one of them and this one follows.</p>
    <ul class="pick-list">${store.summary.playlists.filter((x) => x.id !== p.id).map((x) => `<li><label><input type="checkbox" value="${esc(x.id)}"${on.includes(x.id) ? " checked" : ""}><span>${esc(x.name)}</span><small>${plural(x.count, "song")}</small></label></li>`).join("")}</ul>
    <div class="dialog-actions"><button type="button" class="ghost" data-close>Cancel</button><button class="pill">Save</button></div></form>`;
  $("[data-close]", d).onclick = () => d.close();
  $("form", d).onsubmit = async (e) => {
    e.preventDefault();
    const picked = $$("input:checked", d).map((i) => i.value);
    if (await putInside(p, [...on.filter((i) => picked.includes(i)), ...picked.filter((i) => !on.includes(i))], reload)) d.close();
  };
  d.showModal();
}

// ---------- a song's details ----------
export async function fix(t) {
  const now = await attempt(() => api(`/api/fix/${encodeURIComponent(t.id)}`));
  if (!now) return;
  let cover = t.cover;
  const d = openDialog("fix-dialog", "sift-dialog"), field = (name, label, value, extra = "") => `<label class="field">${label}<input name="${name}" value="${esc(value ?? "")}" autocomplete="off" ${extra}></label>`;
  d.innerHTML = `<form method="dialog"><h2>Fix its details</h2><div class="fix-top"><button type="button" class="fix-cover" data-cover aria-label="Change the cover">${coverHTML(cover)}<span>Change</span></button><div>${field("title", "Title", t.title, 'required maxlength="300"')}${field("artists", "Artists, with commas", (t.artists ?? []).join(", "))}</div></div>
    ${field("album", "Album", t.album, 'maxlength="300"')}<div class="fix-two">${field("year", "Year", now.year, 'type="number" inputmode="numeric" min="1000" max="2200"')}${field("genre", "Genre", now.fix?.genre, 'list="fix-genres"')}</div>
    <datalist id="fix-genres">${now.genres.map((g) => `<option value="${esc(g)}">`).join("")}</datalist><input type="file" accept="image/*" hidden>
    ${t.source === "local" ? `<label class="switch"><input type="checkbox" name="file">Write it into the file too</label>` : ""}
    <p class="page-sub">It stays fixed everywhere in Pulsar, also after a sync.</p>
    <div class="dialog-actions">${now.fix ? `<button type="button" class="ghost" data-back>How it came</button>` : ""}<button type="button" class="ghost" data-close>Cancel</button><button class="pill">Save</button></div></form>`;
  const f = $("form", d), file = $("input[type=file]", d), again = () => { store.refreshLibrary(); ctx.go(); };
  file.onchange = async () => {
    const form = new FormData();
    form.append("file", file.files[0]);
    const r = await attempt(() => api("/api/fix-cover", { method: "POST", form }));
    if (r) { cover = r.cover; $(".fix-cover .cover", d).outerHTML = coverHTML(cover); }
  };
  d.onclick = async (e) => {
    const b = e.target.closest("button")?.dataset;
    if (b?.close !== undefined) d.close();
    if (b?.cover !== undefined) file.click();
    if (b?.back !== undefined && await attempt(() => post(`/api/fix/${encodeURIComponent(t.id)}/back`, store.clean(t)))) { d.close(); toast("Back to how it came"); again(); }
  };
  f.onsubmit = async (e) => {
    e.preventDefault();
    const r = await attempt(() => api("/api/fix", { method: "PUT", body: { track: store.clean(t), title: f.title.value, artists: f.artists.value.split(","), album: f.album.value, year: Number(f.year.value) || null, genre: f.genre.value, cover, file: !!f.file?.checked } }));
    if (!r) return;
    d.close();
    r.undo ? undoToast("Fixed", r.undo, again) : toast(r.wrote.length ? `Fixed. In the file too: ${r.wrote.map((w) => w === "artist" ? "artists" : w).join(", ")}.${r.cover_left_out ? " Its cover only changes in Pulsar: that kind of file or picture can't take it." : ""}` : "Fixed in Pulsar. There was nothing to write into the file.");
    again();
  };
  d.showModal();
}

// ---------- your genres ----------
export async function genres(main, name, alive) {
  if (name) {
    const g = await api(`/api/genres-mine/${encodeURIComponent(name)}`);
    if (!alive()) return;
    store.absorb(g.tracks);
    const source = { href: `#/mygenres/${encodeURIComponent(name)}`, title: g.name, kind: "Genre" };
    main.innerHTML = `<div class="page"><a class="look-back" href="#/mygenres">Your genres</a><h1 class="page-title">${esc(g.name)}</h1><p class="genre-acts"><button class="pill" data-shuf>Shuffle</button><button class="ghost" data-save>Save as playlist</button><span class="page-sub">${plural(g.tracks.length, "song")} of yours, most played first</span></p><div id="list"></div></div>`;
    $("[data-shuf]", main).onclick = () => ctx.play(g.tracks, null, { source, shuffle: true });
    $("[data-save]", main).onclick = async () => { const p = await attempt(() => post("/api/playlists", { name: g.name, tracks: g.tracks.map(store.clean) })); if (p) { await store.refreshLibrary(); location.hash = `#/playlist/${p.id}`; } };
    new ctx.TrackList($("#list", main), g.tracks, {});
    return;
  }
  const show = async () => {
    const r = await api("/api/genres-mine");
    if (!alive()) return;
    main.innerHTML = `<div class="page"><h1 class="page-title">Your genres</h1><p class="lede">${r.genres.length ? "Everything you have, by what it sounds like." : "Nothing here yet. It fills in as Pulsar looks your artists up."} ${r.looking ? `Still looking up ${plural(r.looking, "artist")}, a few seconds each. You can leave this page.` : ""}</p>
      <div class="genre-grid">${r.genres.map((g) => `<a href="#/mygenres/${encodeURIComponent(g.name)}"><span class="genre-covers">${g.covers.map((c) => coverHTML(c)).join("")}</span><b>${esc(g.name)}</b><small>${plural(g.songs, "song")}</small></a>`).join("")}</div></div>`;
    if (r.looking) setTimeout(() => alive() && show().catch(() => {}), 15000);
  };
  await show();
}

// ---------- where does this go? ----------
const QUIET = "pulsar.nofits";
const quiet = () => { try { return !!localStorage.getItem(QUIET); } catch { return false; } };
const file = async (t, x) => {
  const r = await attempt(() => post(`/api/playlists/${x.id}/tracks`, { tracks: [store.clean(t)], duplicates: "skip" }));
  if (r) { toast(`${t.title} is in ${x.name}`, { action: "Open it", run: () => (location.hash = `#/playlist/${x.id}`) }); store.refreshLibrary(); }
};
store.hooks.liked = async (t) => {
  if (quiet() || t.spoken) return;
  const { fits } = await api("/api/fits", { method: "POST", body: store.clean(t) }).catch(() => ({ fits: [] }));
  if (fits.length) toast("Liked. It would fit in", { actions: fits.map((x) => [x.name, () => file(t, x)]) });
};
export async function where(t) {
  const r = await attempt(() => post("/api/fits", store.clean(t)));
  if (!r) return;
  const d = openDialog("fits-dialog", "sift-dialog");
  d.innerHTML = `<form method="dialog"><h2>Where does this go?</h2><p class="page-sub">${esc(t.title)} by ${esc(artists(t))}</p>
    ${r.fits.length ? `<ul class="scene-list">${r.fits.map((x, i) => { const p = store.summary.playlists.find((y) => y.id === x.id); return `<li><button type="button" data-i="${i}">${coverHTML(p?.image ?? p?.covers?.[0])}<span><b>${esc(x.name)}</b><small>${esc(x.why)}</small></span></button></li>`; }).join("")}</ul>` : `<p>None of your playlists really fits. It may be time for a new one.</p>`}
    <label class="switch"><input type="checkbox"${quiet() ? "" : " checked"}>Suggest playlists when I like a song</label><div class="dialog-actions"><button class="ghost">Close</button></div></form>`;
  $$("[data-i]", d).forEach((b) => { b.onclick = () => { d.close(); file(t, r.fits[b.dataset.i]); }; });
  $("input", d).onchange = (e) => { try { e.target.checked ? localStorage.removeItem(QUIET) : localStorage.setItem(QUIET, "1"); } catch { /* private window */ } };
  d.showModal();
}
