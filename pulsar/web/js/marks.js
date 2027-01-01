// What you add to your music yourself: stars, tags and a note on a song, a playlist's cover, its
// older days, and the trash.

import { api, post } from "./api.js";
import * as store from "./store.js";
import { $, $$, esc, art, pic, ask, attempt, confirmBox, openDialog, plural, starsHTML, toast, undoToast } from "./ui.js";

const day = (d, o = { month: "long", day: "numeric", year: "numeric" }) => new Date(typeof d === "number" ? d * 1000 : `${d}T12:00`).toLocaleDateString(undefined, o);
const closers = (d) => $$("[data-close]", d).forEach((b) => b.addEventListener("click", () => d.close(b.dataset.close)));

// ---------- stars ----------
function starsInput(value, change) {
  const el = Object.assign(document.createElement("div"), { className: "stars-input" });
  let n = value ?? 0;
  const draw = () => {
    el.innerHTML = `<button type="button" class="stars-hit" aria-label="Stars: ${n || "none"}. Use the arrow keys">${starsHTML(n)}</button><span class="stars-word">${n ? `${n} of 5` : "No stars yet"}</span>${n ? `<button type="button" class="ghost small" data-none>Clear</button>` : ""}`;
  };
  const at = (e) => { const r = $(".stars", el).getBoundingClientRect(); return Math.max(0.5, Math.min(5, Math.ceil(((e.clientX - r.left) / r.width) * 10) / 2)); };
  const set = (v) => { n = v; draw(); $(".stars-hit", el).focus(); change(n || null); };
  el.addEventListener("click", (e) => {
    if (e.target.closest("[data-none]")) set(0);
    else if (e.target.closest(".stars-hit") && e.detail) set(at(e));
  });
  el.addEventListener("pointermove", (e) => { const s = $(".stars", el); if (e.pointerType === "mouse" && e.target.closest(".stars-hit")) s.style.setProperty("--n", at(e)); });
  el.addEventListener("pointerleave", () => $(".stars", el).style.setProperty("--n", n));
  el.addEventListener("keydown", (e) => {
    const by = { ArrowRight: 0.5, ArrowUp: 0.5, ArrowLeft: -0.5, ArrowDown: -0.5 }[e.key];
    if (by) { e.preventDefault(); set(Math.max(0, Math.min(5, n + by))); }
  });
  draw();
  return el;
}

// ---------- a song's stars, tags and note ----------
/** Tell every list on the page that a song's marks changed. */
function told(t, marks) {
  Object.assign(t, marks);
  store.changed({ marks: t.id, ...marks });
  store.refreshLibrary();
}

export async function edit(t) {
  const [mine, all] = await attempt(() => Promise.all([api(`/api/songs/${encodeURIComponent(t.id)}`), api("/api/marks")])) ?? [];
  if (!mine) return;
  let { stars } = mine;
  const tags = new Set(mine.tags), track = store.clean(t);
  const d = openDialog("marks-dialog", "marks-dialog");
  d.innerHTML = `<form method="dialog">
    <h2>${esc(t.title)}</h2><p>${esc((t.artists ?? []).join(", "))}</p>
    <h3>Stars</h3><div data-stars></div>
    <h3>Tags</h3><div class="tag-box"><span data-tags></span><input list="tag-list" maxlength="40" placeholder="Add a tag, like gym or aux" aria-label="Add a tag" autocomplete="off" enterkeyhint="done"></div>
    <datalist id="tag-list">${all.tags.map((x) => `<option value="${esc(x.tag)}">`).join("")}</datalist>
    <div class="chips flat tag-more" data-more></div>
    <h3>Note</h3><textarea rows="3" maxlength="4000" placeholder="Why it matters, or who showed you" aria-label="Note">${esc(mine.note ?? "")}</textarea>
    <p class="setting-sub">${mine.noted_at ? `Written ${day(mine.noted_at)}. ` : ""}Notes show on your timeline.</p>
    <div class="dialog-actions"><button type="button" class="ghost" data-close="">Cancel</button><button class="pill" value="ok">Save</button></div>
  </form>`;
  const box = $(".tag-box input", d);
  const draw = () => {
    $("[data-tags]", d).innerHTML = [...tags].map((x) => `<button type="button" class="chip small on" data-untag="${esc(x)}" aria-label="Take off ${esc(x)}">${esc(x)}<svg><use href="#i-x"/></svg></button>`).join("");
    $("[data-more]", d).innerHTML = all.tags.filter((x) => !tags.has(x.tag)).slice(0, 10).map((x) => `<button type="button" class="chip small" data-tag="${esc(x.tag)}">${esc(x.tag)}</button>`).join("");
  };
  const add = () => { box.value.split(",").map((x) => x.replace(/#/g, " ").trim().replace(/\s+/g, " ").toLowerCase()).filter(Boolean).forEach((x) => tags.add(x)); box.value = ""; draw(); };
  box.addEventListener("keydown", (e) => {
    if ((e.key === "Enter" || e.key === ",") && box.value.trim()) { e.preventDefault(); add(); }
    else if (e.key === "Backspace" && !box.value) { tags.delete([...tags].at(-1)); draw(); }
  });
  d.onclick = (e) => {
    const on = e.target.closest("[data-tag]"), off = e.target.closest("[data-untag]");
    if (on) { tags.add(on.dataset.tag); draw(); }
    if (off) { tags.delete(off.dataset.untag); draw(); }
  };
  $("[data-stars]", d).append(starsInput(stars, (n) => { stars = n; }));
  closers(d);
  draw();
  d.returnValue = "";
  d.showModal();
  d.addEventListener("close", async () => {
    if (d.returnValue !== "ok") return;
    add();
    const note = $("textarea", d).value.trim(), before = new Set(mine.tags);
    const plus = [...tags].filter((x) => !before.has(x)), minus = mine.tags.filter((x) => !tags.has(x));
    const ok = await attempt(async () => {
      if (stars !== mine.stars || note !== (mine.note ?? "")) await api("/api/songs", { method: "PUT", body: { track, stars, note } });
      if (plus.length || minus.length) await post("/api/tags", { tracks: [track], add: plus, remove: minus });
      return true;
    });
    if (ok) { told(t, { stars, tags: [...tags].sort() }); toast("Saved"); }
  }, { once: true });
}

/** Tag several songs at once. */
export async function tagMany(tracks) {
  const tag = await ask({ title: `Tag ${plural(tracks.length, "song")}`, text: "A word or two, like gym or aux.", ok: "Add tag" });
  if (!tag) return false;
  const r = await attempt(() => post("/api/tags", { tracks: tracks.map(store.clean), add: [tag] }));
  if (!r) return false;
  store.refreshLibrary();
  toast(`Tagged ${plural(tracks.length, "song")}`);
  return true;
}

// ---------- the Tags and stars page ----------
export async function page(main, arg, alive, { list, ctx }) {
  const m = await api("/api/marks");
  if (!alive()) return;
  const [kind, ...rest] = (arg || "").split("/");
  let tag = kind === "tag" ? rest.join("/") : "";
  const at = kind || (m.rated ? "rated" : m.tags.length ? "tag" : m.notes ? "notes" : "rated");
  if (at === "tag" && !tag) tag = m.tags[0]?.tag ?? "";
  const { tracks } = await api(`/api/marks/${at}?tag=${encodeURIComponent(tag)}`);
  if (!alive()) return;
  store.absorb(tracks);
  const chip = (href, text, on, n) => `<a class="chip" href="${href}" ${on ? 'aria-current="page"' : ""}>${esc(text)}<small>${n}</small></a>`;
  main.innerHTML = `<div class="page marks-page"><h1 class="page-title">Tags and stars</h1>
    <div class="chips flat">${chip("#/tags/rated", "Stars", at === "rated", m.rated)}${chip("#/tags/notes", "Notes", at === "notes", m.notes)}
      ${m.tags.map((x) => chip(`#/tags/tag/${encodeURIComponent(x.tag)}`, x.tag, at === "tag" && x.tag === tag, x.count)).join("")}</div>
    ${tracks.length ? `<div class="marks-act"><button class="pill" data-play>Play</button><button class="ghost" data-save>Save as a playlist</button>${tag ? `<button class="ghost" data-rename>Rename tag</button><button class="ghost" data-drop>Delete tag</button>` : ""}</div>` : ""}
  </div><div id="list"></div>`;
  const go = (href) => (location.hash === href ? ctx.go() : (location.hash = href));
  list($("#list"), tracks, { empty: at === "tag" ? "Tag songs from their ••• menu, then find them all here." : at === "rated" ? "Give a song stars from its ••• menu, and it shows up here, best first." : "Write a note on a song from its ••• menu. It shows up here and on your timeline.", notes: at === "notes" });
  main.onclick = async (e) => {
    if (e.target.closest("[data-play]")) ctx.play(tracks, 0);
    if (e.target.closest("[data-save]")) { const id = await store.createPlaylist(tracks); if (id) location.hash = `#/playlist/${id}`; }
    if (e.target.closest("[data-rename]")) {
      const name = await ask({ title: "Rename tag", value: tag });
      if (!name || name === tag) return;
      const r = await attempt(() => api(`/api/tags/${encodeURIComponent(tag)}`, { method: "PATCH", body: { name } }));
      if (r) { store.refreshLibrary(); go(`#/tags/tag/${encodeURIComponent(r.tag)}`); }
    }
    if (e.target.closest("[data-drop]") && await confirmBox(`Delete the tag ${tag}?`, "It comes off every song. The songs stay where they are.")) {
      if (await attempt(() => api(`/api/tags/${encodeURIComponent(tag)}`, { method: "PATCH", body: { name: null } }))) { store.refreshLibrary(); go("#/tags"); }
    }
  };
}

// ---------- a playlist's cover ----------
const SIZE = 640;
const canvas = () => Object.assign(document.createElement("canvas"), { width: SIZE, height: SIZE });
const LOOKS = [["#ff5f6d", "#ffc371"], ["#1ed760", "#0b6b6b"], ["#7f5af0", "#ff5d8f"], ["#2193b0", "#6dd5ed"], ["#141e30", "#4f8cff"], ["#f7971e", "#d6249f"], ["#0f0f12", "#5a5a68"], ["#c6ffdd", "#f7797d"]];

export function gradient([a, b], name, symbol = "") {
  const c = canvas(), g = c.getContext("2d");
  const fill = g.createLinearGradient(0, 0, SIZE, SIZE);
  fill.addColorStop(0, a); fill.addColorStop(1, b);
  g.fillStyle = fill; g.fillRect(0, 0, SIZE, SIZE);
  const glow = g.createRadialGradient(SIZE * 0.8, SIZE * 0.15, 0, SIZE * 0.8, SIZE * 0.15, SIZE * 0.8);
  glow.addColorStop(0, "rgba(255,255,255,.28)"); glow.addColorStop(1, "rgba(255,255,255,0)");
  g.fillStyle = glow; g.fillRect(0, 0, SIZE, SIZE);
  g.fillStyle = "#fff"; g.textBaseline = "alphabetic"; g.shadowColor = "rgba(0,0,0,.35)"; g.shadowBlur = 18;
  const family = getComputedStyle(document.documentElement).getPropertyValue("--display") || "sans-serif";
  let size = 104, lines = [];
  const wrap = () => { lines = []; for (const w of name.split(/\s+/)) { const next = lines.length ? `${lines.at(-1)} ${w}` : w; if (lines.length && g.measureText(next).width <= SIZE - 96) lines[lines.length - 1] = next; else lines.push(w); } };
  for (; size > 34; size -= 6) { g.font = `800 ${size}px ${family}`; wrap(); if (lines.length * size * 1.05 < SIZE * 0.62 && lines.every((l) => g.measureText(l).width <= SIZE - 96)) break; }
  if (symbol) { g.save(); g.font = "150px sans-serif"; g.textBaseline = "top"; g.fillText(symbol, 44, 52); g.restore(); }
  lines.forEach((l, i) => g.fillText(l, 48, SIZE - 52 - (lines.length - 1 - i) * size * 1.05));
  return c;
}

/** Any picture, cut to a square and small enough to load fast. */
async function squared(file) {
  const pic = await createImageBitmap(file);
  const s = Math.min(pic.width, pic.height), c = canvas();
  c.getContext("2d").drawImage(pic, (pic.width - s) / 2, (pic.height - s) / 2, s, s, 0, 0, SIZE, SIZE);
  return c;
}

export function pickCover(p, done) {
  const d = openDialog("cover-dialog", "cover-dialog");
  const songs = [...new Map(p.tracks.filter((t) => t.cover).map((t) => [t.cover, t])).values()].slice(0, 24);
  d.innerHTML = `<h2>Playlist cover</h2>
    <h3>With its name on it</h3><div class="cover-picks" data-looks></div>
    ${songs.length ? `<h3>From a song</h3><div class="cover-picks">${songs.map((t, i) => `<button data-song="${i}" aria-label="The cover of ${esc(t.title)}"><img ${pic(t.cover)} alt="" loading="lazy"></button>`).join("")}</div>` : ""}
    <input type="file" accept="image/jpeg,image/png,image/webp,image/gif" hidden>
    <div class="dialog-actions">${p.cover ? `<button class="ghost" data-own>Use its own covers</button>` : ""}<button class="ghost" data-close="">Cancel</button><button class="pill" data-file>Upload a picture</button></div>`;
  LOOKS.forEach((l, i) => { const b = Object.assign(document.createElement("button"), { ariaLabel: `Colors ${i + 1}` }); b.append(gradient(l, p.name)); b.dataset.look = i; $("[data-looks]", d).append(b); });
  const finish = (r) => { if (!r) return; d.close(); store.refreshLibrary(); done(); toast("Cover changed"); };
  const upload = async (c) => {
    const blob = await new Promise((r) => c.toBlob(r, "image/jpeg", 0.9)), form = new FormData();
    form.append("file", blob, "cover.jpg");
    finish(await attempt(() => api(`/api/playlists/${p.id}/cover`, { method: "POST", form })));
  };
  const put = (body) => attempt(() => api(`/api/playlists/${p.id}/cover`, { method: "PUT", body })).then(finish);
  d.onclick = (e) => {
    const look = e.target.closest("[data-look]"), song = e.target.closest("[data-song]");
    if (look) upload(gradient(LOOKS[look.dataset.look], p.name));
    if (song) put({ track: store.clean(songs[song.dataset.song]) });
    if (e.target.closest("[data-own]")) put({});
    if (e.target.closest("[data-file]")) $("[type=file]", d).click();
  };
  $("[type=file]", d).addEventListener("change", async (e) => {
    const c = await squared(e.target.files[0]).catch(() => null);
    c ? upload(c) : toast("That isn't a picture Pulsar can open. Try a JPG or PNG.");
  });
  closers(d);
  d.showModal();
}

// ---------- a playlist's older days ----------
const names = (list, total) => `${list.map(esc).join("<br>")}${total > list.length ? `<br>and ${total - list.length} more` : ""}`;
export async function showHistory(p, done) {
  const r = await attempt(() => api(`/api/playlists/${p.id}/history`));
  if (!r) return;
  const d = openDialog("days-dialog", "days-dialog");
  const what = (c) => (!c ? (r.days.length > 1 ? "The oldest day Pulsar kept" : "Nothing older yet") : [c.added && `${plural(c.added, "song")} added`, c.removed && `${plural(c.removed, "song")} removed`, c.moved && "Songs moved around"].filter(Boolean).join(", ") || "No songs changed");
  d.innerHTML = `<h2>${esc(p.name)} over time</h2>
    <p>${r.days.length > 1 ? "One entry for each day it changed." : "Pulsar just started keeping track of this one. From now on, every day it changes shows up here."}</p>
    <ol class="days">${r.days.map((x) => `<li><div><b>${x.now ? "Now" : day(x.day)}</b><small>${plural(x.count, "song")}. ${what(x.change)}</small>
      ${x.change && (x.change.added || x.change.removed) ? `<details><summary>What changed</summary>${x.change.added ? `<p class="plus">${names(x.change.added_names, x.change.added)}</p>` : ""}${x.change.removed ? `<p class="minus">${names(x.change.removed_names, x.change.removed)}</p>` : ""}</details>` : ""}</div>
      ${x.now ? "" : `<span>${r.editable ? `<button class="ghost small" data-back="${x.day}">Bring back</button>` : ""}<button class="ghost small" data-copy="${x.day}">Save as new</button></span>`}</li>`).join("")}</ol>
    <div class="dialog-actions"><button class="pill" data-close="">Done</button></div>`;
  d.onclick = async (e) => {
    const back = e.target.closest("[data-back]")?.dataset.back, copy = e.target.closest("[data-copy]")?.dataset.copy;
    if (back) {
      const x = await attempt(() => post(`/api/playlists/${p.id}/history/${back}`));
      if (!x) return;
      d.close(); store.refreshLibrary(); done();
      undoToast(`${p.name} is back to ${day(back)}`, x.undo, () => { store.refreshLibrary(); done(); });
    }
    if (copy) {
      const x = await attempt(async () => post("/api/playlists", { name: `${p.name}, ${day(copy)}`.slice(0, 120), tracks: (await api(`/api/playlists/${p.id}/history/${copy}`)).tracks.map(store.clean) }));
      if (!x) return;
      d.close(); await store.refreshLibrary(); location.hash = `#/playlist/${x.id}`; toast("Saved as a new playlist");
    }
  };
  closers(d);
  d.showModal();
}

// ---------- the trash ----------
export async function trash(main, alive, go) {
  const r = await api("/api/trash");
  if (!alive()) return;
  main.innerHTML = `<div class="page trash-page"><h1 class="page-title">Trash</h1>
    <p class="lede">Deleted playlists wait here for ${r.days} days.</p>
    ${r.playlists.length ? `<section class="block"><ul class="trash-list">${r.playlists.map((p) => `<li><div><b>${esc(p.name)}</b><small>${plural(p.count, "song")}. Gone for good in ${plural(p.days_left, "day")}</small></div>
      <button class="pill" data-back="${esc(p.id)}">Put back</button><button class="ghost" data-gone="${esc(p.id)}" data-name="${esc(p.name)}">Delete now</button></li>`).join("")}</ul></section>
      <button class="ghost" data-empty>Empty the trash</button>` : `<p class="empty">The trash is empty.</p>`}</div>`;
  main.onclick = async (e) => {
    const back = e.target.closest("[data-back]"), gone = e.target.closest("[data-gone]");
    if (back) {
      const x = await attempt(() => post(`/api/trash/${back.dataset.back}`));
      if (x) { store.refreshLibrary(); go(); toast(`${x.name} is back in Your Library`, { action: "Open it", run: () => (location.hash = `#/playlist/${back.dataset.back}`) }); }
    }
    if (gone && await confirmBox(`Delete ${gone.dataset.name} for good?`, "This can't be undone.") && await attempt(() => api(`/api/trash/${gone.dataset.gone}`, { method: "DELETE" }))) go();
    if (e.target.closest("[data-empty]") && await confirmBox("Empty the trash?", `${plural(r.playlists.length, "playlist")} will be gone for good.`, "Empty it") && await attempt(() => api("/api/trash", { method: "DELETE" }))) go();
  };
}

/** After deleting a playlist: say so, with a way back. */
export const deleted = (id, name, done) => toast(`${name} is in the trash for 30 days`, { action: "Undo", run: async () => {
  if (await attempt(() => post(`/api/trash/${id}`))) { await store.refreshLibrary(); done?.(); }
} });
