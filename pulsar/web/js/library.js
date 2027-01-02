// "Your Library", Spotify style: pins, folders, sorting, filters, a Saved playlists
// group, right-click / long-press menus and drag-into-folder. Used twice: the
// sidebar on wide screens and the Library tab on phones.

import { api, post } from "./api.js";
import { $, $$, esc, plural, toast, attempt, ask, confirmBox, coverHTML, openDialog, openMenu, copyText, undoToast } from "./ui.js";
import * as store from "./store.js";
import { use } from "./later.js";
import * as sift from "./sift.js";
import * as offline from "./offline.js";
import * as platforms from "./platforms.js";
import * as marks from "./marks.js";
import { saveRow } from "./phone.js";

// ---------- shared view settings (remembered per device) ----------
const SORTS = [
  ["recents", "Recents"], ["added", "Recently added"], ["made", "Date made"], ["alpha", "Alphabetical"],
  ["creator", "Creator"], ["custom", "Custom order"],
];
// Filters work like Spotify mobile: pick one and an X appears to clear it, plus that
// filter's own narrower options (Playlists: By you, Saved, Downloaded).
const FILTERS = [
  ["playlists", "Playlists", [["mine", "By you"], ["saved", "Saved"], ["downloaded", "Downloaded"]]],
  ["folders", "Folders", []],
  ["downloaded", "Downloaded", []],
  ["artists", "Artists", []],
];
const prefs = (() => {
  try { return { sort: "recents", view: "list", ...JSON.parse(localStorage.getItem("pulsar.lib") || "{}") }; }
  catch { return { sort: "recents", view: "list" }; }
})();
prefs.sorts ??= {};  // each filter keeps its own sort, like Spotify
const savePrefs = () => { try { localStorage.setItem("pulsar.lib", JSON.stringify({ sort: prefs.sort, view: prefs.view, sorts: prefs.sorts })); } catch {} };
platforms.listViews(() => prefs.view, (v) => { prefs.view = v; savePrefs(); redrawAll(); });
const sortFor = (key) => prefs.sorts[key] ?? prefs.sort ?? "recents";

// ---------- subfolders inside a folder: open or closed ----------
// Settings > Appearance picks: "open" (every time you go in), "remember" (what you last chose),
// or "closed" (until you open one).
const SUB_KEY = "pulsar.subfolders", OPEN_KEY = "pulsar.subfoldersOpen";
export const subMode = () => { try { return localStorage.getItem(SUB_KEY) || "open"; } catch { return "open"; } };
export function setSubMode(mode) {
  try { localStorage.setItem(SUB_KEY, mode); } catch {}
  session = {};
  redrawAll();
}
let session = {};  // this visit's taps, for the "open" and "closed" modes
const remembered = (() => { try { return JSON.parse(localStorage.getItem(OPEN_KEY) || "{}"); } catch { return {}; } })();
export function isOpen(fid) {
  if (subMode() === "remember") return remembered[fid] ?? true;
  return fid in session ? session[fid] : subMode() === "open";
}
export function toggleOpen(fid) {
  const v = !isOpen(fid);
  if (subMode() === "remember") {
    remembered[fid] = v;
    try { localStorage.setItem(OPEN_KEY, JSON.stringify(remembered)); } catch {}
  } else session[fid] = v;
  redrawAll();
}
export function enteredFolder() { session = {}; }

const views = new Set();
export const redrawAll = () => views.forEach((v) => v.render());

// ---------- the data model ----------
export const coverFor = (p) => coverHTML(p.image ? [p.image] : p.covers);
const folderCover = (cls = "") => `<div class="cover folder ${cls}"><svg><use href="#i-folder"/></svg></div>`;
const savedCover = (cls = "") => `<div class="cover group ${cls}"><svg><use href="#i-library"/></svg></div>`;

/** Every thing that can appear in Your Library, with what sorting and menus need. */
export function allItems() {
  const s = store.summary;
  const meta = s.meta ?? {};
  const m = (key) => meta[key] ?? {};
  const folders = s.folders ?? [];
  const inFolder = (fid) => (s.playlists ?? []).filter((p) => p.folder_id === fid).length
    + folders.filter((f) => f.parent_id === fid).length;
  const saved = (s.playlists ?? []).filter((p) => p.saved);
  const items = [
    { key: "liked", kind: "special", href: "#/liked", name: "Liked Songs", cover: coverHTML(null, { kind: "liked" }), sub: plural(s.liked ?? 0, "song"), order: -3 },
    { key: "downloads", kind: "special", href: "#/downloads", name: "Downloads", cover: coverHTML(null, { kind: "saved" }), sub: plural(s.downloads ?? 0, "song"), order: -2 },
    ...(s.local ? [{ key: "local", kind: "special", href: "#/local", name: "Local files", cover: coverHTML(null, { kind: "local" }), sub: plural(s.local, "song"), order: -1 }] : []),
    ...["podcasts", "books"].filter((k) => s[k]).map((k) => ({ key: k, kind: "special", href: `#/${k}`, name: k === "books" ? "Audiobooks" : "Podcasts", cover: coverHTML(null, { kind: k }), sub: plural(s[k], k === "books" ? "book" : "show"), order: -1 })),
    ...(s.marked ? [{ key: "marks", kind: "special", href: "#/tags", name: "Tags and stars", cover: coverHTML(null, { kind: "marks" }), sub: plural(s.marked, "song"), order: -1 }] : []),
    ...(s.smart ?? []).map((x) => ({ key: `smart:${x.id}`, kind: "smart", id: x.id, href: `#/smart/${x.id}`, name: x.name, cover: coverHTML(null, { kind: "smart" }), sub: "Smart playlist", created: x.made_at })),
    ...(saved.length ? [{ key: "saved", kind: "saved", href: "#/saved", name: "Saved playlists", cover: savedCover(), sub: `${plural(saved.length, "playlist")} from other people`, order: 0 }] : []),
    ...folders.map((f) => ({
      key: `folder:${f.id}`, kind: "folder", id: f.id, href: `#/folder/${f.id}`, name: f.name, cover: folderCover(),
      sub: plural(inFolder(f.id), "playlist"), parent: f.parent_id, spotify: f.origin === "spotify",
      created: f.created_at, order: f.lib_pos,
    })),
    ...(s.playlists ?? []).map((p) => ({
      key: `playlist:${p.id}`, kind: "playlist", id: p.id, href: `#/playlist/${p.id}`, name: p.name, cover: coverFor(p),
      sub: `${p.owner ? `By ${p.owner}, ` : ""}${plural(p.count ?? 0, "song")}`,  // no "Playlist" label: obvious
      parent: p.folder_id, saved: p.saved, owner: p.owner,  // saved ones you put in a folder show there too
      synced: p.origin === "spotify-sync", editable: p.origin !== "spotify-sync", url: p.origin_url,
      downloaded: p.downloaded ?? 0, fullyDownloaded: p.count > 0 && (p.downloaded ?? 0) >= p.count,
      created: p.created_at, updated: p.updated_at, order: p.lib_pos, count: p.count, platforms: p.platforms, since: p.since, sinceWords: platforms.madeWords(p),
    })),
    // Artists you follow, like Spotify's Your Library
    ...(s.artists ?? []).map((a) => ({
      key: `artist:${a.artist_id}`, kind: "artist", id: a.artist_id, href: `#/artist/${a.artist_id}`, name: a.name,
      cover: coverHTML(a.cover, { round: true }), sub: "Artist", owner: a.name, created: a.followed_at,
    })),
  ];
  for (const it of items) {
    it.pinned = m(it.key).pinned_at ?? null;
    it.touched = m(it.key).touched_at ?? it.updated ?? it.created ?? 0;
  }
  return items;
}

function sortItems(items, sort = prefs.sort) {
  const by = {
    recents: (a, b) => b.touched - a.touched,
    added: (a, b) => (b.created ?? 0) - (a.created ?? 0),
    made: (a, b) => (b.since ?? 0) - (a.since ?? 0) || (b.created ?? 0) - (a.created ?? 0),
    alpha: (a, b) => a.name.localeCompare(b.name, undefined, { sensitivity: "base" }),
    creator: (a, b) => (a.owner ?? "").localeCompare(b.owner ?? "") || a.name.localeCompare(b.name),
    custom: (a, b) => (a.order ?? 1e9) - (b.order ?? 1e9) || (a.created ?? 0) - (b.created ?? 0),
  }[sort] ?? (() => 0);
  return items.sort((a, b) => (b.pinned ?? 0) - (a.pinned ?? 0) || by(a, b));
}

export function folderPath(fid) {
  const folders = store.summary.folders ?? [];
  const names = [];
  for (let f = folders.find((x) => x.id === fid), n = 0; f && n < 20; f = folders.find((x) => x.id === f.parent_id), n++) names.unshift(f.name);
  return names.join(" / ");
}

function descendants(fid) {
  const folders = store.summary.folders ?? [];
  const out = new Set();
  const walk = (id) => folders.filter((f) => f.parent_id === id).forEach((f) => { out.add(f.id); walk(f.id); });
  walk(fid);
  return out;
}

// ---------- actions ----------
export async function touch(key) {
  await api("/api/library/touch", { method: "PUT", body: { item: key } }).catch(() => null);
}

export async function setPinned(key, pinned) {
  const r = await attempt(() => api("/api/library/pin", { method: "PUT", body: { item: key, pinned } }));
  if (!r) return;
  toast(pinned ? "Pinned to Your Library" : "Unpinned");
  store.refreshLibrary();
}

export const pinnedKeys = () => allItems().filter((x) => x.pinned).sort((a, b) => b.pinned - a.pinned).map((x) => x.key);

export async function setPinOrder(keys) {
  const r = await attempt(() => api("/api/library/pins", { method: "PUT", body: { items: keys } }));
  if (r) store.refreshLibrary();
}

/** `keys` with `key` put right before or after `target`. */
export function placePin(keys, key, target, after = false) {
  if (key === target || !keys.includes(key) || !keys.includes(target)) return keys;
  const out = keys.filter((k) => k !== key);
  out.splice(out.indexOf(target) + (after ? 1 : 0), 0, key);
  return out;
}

/** All your pins under each other, to drag in the order you want: with a mouse, a finger, or the arrow keys. */
function orderPins(focus) {
  const d = openDialog("pins-dialog", "sift-dialog");
  const pins = allItems().filter((x) => x.pinned).sort((a, b) => b.pinned - a.pinned);
  d.innerHTML = `<h2>Reorder pins</h2><p class="page-sub">Drag them where you want them.</p>
    <ul class="pin-order">${pins.map((x) => `<li data-key="${esc(x.key)}">${x.cover}<span>${esc(x.name)}</span><button type="button" class="pin-grip" aria-label="Move ${esc(x.name)}. Use the up and down arrows." title="Drag, or use the arrow keys"><svg aria-hidden="true"><use href="#i-menu"/></svg></button></li>`).join("")}</ul>
    <div class="dialog-actions"><button type="button" class="pill" data-close>Done</button></div>`;
  const list = $(".pin-order", d), order = () => $$("li", list).map((li) => li.dataset.key);
  let held = null, was = "";
  const save = () => { const now = order(); if (now.join() !== was) { was = now.join(); setPinOrder(now); } };
  was = order().join();
  list.addEventListener("pointerdown", (e) => {
    const li = e.target.closest("li");
    if (!li || (e.pointerType === "touch" && !e.target.closest(".pin-grip")) || e.button) return;
    held = li;
    list.setPointerCapture(e.pointerId);
    li.classList.add("held");
  });
  list.addEventListener("pointermove", (e) => {
    if (!held) return;
    const over = $$("li", list).find((li) => { const r = li.getBoundingClientRect(); return li !== held && e.clientY > r.top && e.clientY < r.bottom; });
    if (!over) return;
    const r = over.getBoundingClientRect(), down = e.clientY > r.top + r.height / 2;
    if (down ? over.nextElementSibling !== held : over.previousElementSibling !== held) over[down ? "after" : "before"](held);
  });
  const drop = () => { held?.classList.remove("held"); if (held) save(); held = null; };
  list.addEventListener("pointerup", drop);
  list.addEventListener("pointercancel", drop);
  list.addEventListener("keydown", (e) => {
    const li = e.target.closest("li"), up = e.key === "ArrowUp", to = up ? li?.previousElementSibling : e.key === "ArrowDown" ? li?.nextElementSibling : null;
    if (!to) return;
    e.preventDefault();
    to[up ? "before" : "after"](li);
    $(".pin-grip", li).focus();
    save();
  });
  $("[data-close]", d).onclick = () => d.close();
  d.showModal();
  $$("li", list).find((li) => li.dataset.key === focus)?.querySelector(".pin-grip").focus();
}

function pinItems(it) {
  if (!it.pinned) return [{ text: "Pin to Your Library", icon: "i-pin", run: () => setPinned(it.key, true) }];
  return [
    { text: "Unpin", icon: "i-pin", run: () => setPinned(it.key, false) },
    ...(pinnedKeys().length > 1 ? [{ text: "Reorder pins", icon: "i-list", run: () => orderPins(it.key) }] : []),
  ];
}

export async function newFolder(parent = null) {
  const name = await ask({ title: "New folder", value: "New folder", ok: "Create" });
  if (!name) return null;
  const r = await attempt(() => post("/api/folders", { name, parent_id: parent }));
  if (!r) return null;
  await store.refreshLibrary();
  toast(`Created ${name}`);
  return r.id;
}

async function moveTo(it, folderId) {
  const r = it.kind === "folder"
    ? await attempt(() => api(`/api/folders/${it.id}`, { method: "PATCH", body: { parent_id: folderId, move: true } }))
    : await attempt(() => api(`/api/playlists/${it.id}/folder`, { method: "PUT", body: { folder_id: folderId } }));
  if (!r) return;
  await store.refreshLibrary();
  toast(folderId ? `Moved to ${folderPath(folderId)}` : "Moved out of the folder");
}

function moveMenu(it) {
  const banned = it.kind === "folder" ? new Set([it.id, ...descendants(it.id)]) : new Set();
  const folders = (store.summary.folders ?? []).filter((f) => !banned.has(f.id))
    .map((f) => ({ id: f.id, path: folderPath(f.id) })).sort((a, b) => a.path.localeCompare(b.path));
  return [
    { text: "New folder", icon: "i-plus", run: async () => { const id = await newFolder(); if (id) moveTo(it, id); } },
    ...(it.parent ? [{ text: "Remove from folder", run: () => moveTo(it, null) }] : []),
    ...(folders.length ? [{ sep: true }] : []),
    ...folders.map((f) => ({ text: f.path, icon: "i-folder", checked: it.parent === f.id, run: () => it.parent !== f.id && moveTo(it, f.id) })),
  ];
}

async function playItem(it, queue = false) {
  let tracks = [];
  if (it.kind === "playlist") {
    const p = await attempt(() => api(`/api/playlists/${it.id}`));
    if (p?.origin === "spotify-sync" && p.spotify_loaded === false) {
      location.hash = it.href; // first open loads its songs
      return;
    }
    tracks = store.songsOf(p);
  } else if (it.kind === "smart") tracks = (await attempt(() => api(`/api/smart/${it.id}`)))?.tracks ?? [];
  else if (it.key === "liked") tracks = (await attempt(() => api("/api/likes")))?.tracks ?? [];
  else if (it.key === "downloads") tracks = (await attempt(() => api("/api/downloads")))?.tracks ?? [];
  if (!tracks.length) return toast("Nothing to play in there yet");
  store.absorb(tracks);
  if (queue) {
    const r = await attempt(() => post("/api/player/add", { tracks: tracks.map(store.clean) }));
    if (r) toast("Added to queue");
  } else {
    // Where it's from, so its own equalizer and "Mix it like a DJ" count. start null: from the top, or any song with shuffle on.
    const source = { href: it.href, title: it.name, kind: it.kind === "smart" ? "Smart playlist" : it.key === "downloads" ? "Saved on this computer" : "Playlist" };
    const r = await attempt(() => post("/api/player/play", { tracks: tracks.map(store.clean), start: null, source }));
    if (r) touch(it.key);
    if (r?.undo) undoToast(`Playing ${it.name}. Undo brings back your old queue.`, r.undo);
  }
}

const keepItem = (it) => ({
  text: offline.isOn(it.key) ? "Remove download" : "Download", icon: offline.isOn(it.key) ? "i-down-done" : "i-down",
  run: () => offline.toggle(it.key, it.name),
});

/** The right-click / long-press / "..." menu for anything in Your Library. */
export function itemMenu(it) {
  const pin = pinItems(it);
  if (it.kind === "special" || it.kind === "saved") {
    return [...(it.kind === "special" && !["local", "marks", "podcasts", "books"].includes(it.key) ? [{ text: "Play", icon: "i-play", run: () => playItem(it) }] : []), ...(it.key === "liked" ? [keepItem(it)] : []), ...saveRow(it.key, it.name), ...pin];
  }
  if (it.kind === "smart") {
    return [{ text: "Play", icon: "i-play", run: () => playItem(it) }, { text: "Add to queue", run: () => playItem(it, true) }, ...saveRow(it.key, it.name), ...pin,
      { sep: true }, { text: "Delete smart playlist", icon: "i-x", run: () => use("tidy", (m) => m.deleteSmart(it.id, it.name)) }];
  }
  if (it.kind === "artist") {
    return [
      { text: "Go to artist", icon: "i-person", run: () => { location.hash = it.href; } },
      ...pin,
      { sep: true },
      { text: "Unfollow", icon: "i-x", run: () => unfollowArtist(it.id, it.name) },
    ];
  }
  if (it.kind === "folder") {
    const inside = [
      { text: "Open folder", icon: "i-folder", run: () => { location.hash = it.href; } },
      { text: "New folder inside", icon: "i-folder", run: () => newFolder(it.id) },
      { text: "New playlist inside", icon: "i-plus", run: async () => {
        const id = await store.createPlaylist();
        if (id) { await api(`/api/playlists/${id}/folder`, { method: "PUT", body: { folder_id: it.id } }); store.refreshLibrary(); location.hash = `#/playlist/${id}`; }
      } },
    ];
    if (it.spotify) return [...pin, ...inside, { sep: true }, { label: "From your Spotify app: rename, move or delete it there. Folders you add inside it are yours." }];
    return [
      ...pin,
      ...inside,
      { text: "Move to folder", icon: "i-folder", sub: () => moveMenu(it) },
      { text: "Rename", run: async () => {
        const name = await ask({ title: "Rename folder", value: it.name });
        if (name && name !== it.name && await attempt(() => api(`/api/folders/${it.id}`, { method: "PATCH", body: { name } }))) store.refreshLibrary();
      } },
      { sep: true },
      { text: "Delete folder", icon: "i-x", run: async () => {
        if (!await confirmBox(`Delete ${it.name}?`, "The folder goes away. Playlists inside it move up a level, nothing gets deleted.")) return;
        if (await attempt(() => api(`/api/folders/${it.id}`, { method: "DELETE" }))) { store.refreshLibrary(); if (location.hash === it.href) location.hash = "#/library"; }
      } },
    ];
  }
  return [
    { text: "Play", icon: "i-play", run: () => playItem(it) },
    { text: "Add to queue", run: () => playItem(it, true) },
    keepItem(it),
    ...saveRow(it.key, it.name),
    ...pin,
    { text: "Move to folder", icon: "i-folder", sub: () => moveMenu(it) },
    ...(it.editable ? [
      { text: "Rename", run: async () => {
        const name = await ask({ title: "Rename playlist", value: it.name });
        if (name && name !== it.name && await attempt(() => api(`/api/playlists/${it.id}`, { method: "PATCH", body: { name } }))) store.refreshLibrary();
      } },
    ] : []),
    ...(/^https:/.test(it.url ?? "") ? [{ text: "Copy link", icon: "i-link", run: () => copyText(it.url, "Link copied") }] : []),
    ...(it.editable ? [
      { sep: true },
      { text: "Delete playlist", icon: "i-x", run: async () => {
        if (!await confirmBox(`Delete ${it.name}?`, offline.isOn(it.key) ? "It waits in the trash for 30 days. The songs it kept downloaded on this PC go." : "It waits in the trash for 30 days. Downloaded songs stay downloaded.")) return;
        if (await attempt(() => api(`/api/playlists/${it.id}`, { method: "DELETE" }))) {
          store.refreshLibrary();
          if (location.hash === it.href) location.hash = "#/library";
          marks.deleted(it.id, it.name);
        }
      } },
    ] : []),
  ];
}

export const findItem = (key) => allItems().find((x) => x.key === key);

// ---------- following artists ----------
export const isFollowing = (id) => (store.summary.artists ?? []).some((a) => a.artist_id === id);

export async function followArtist(id, name, cover) {
  const r = await attempt(() => api(`/api/artists/${encodeURIComponent(id)}/follow`, { method: "PUT", body: { name, cover: cover || null } }));
  if (!r) return false;
  toast(`Following ${name}. New releases show up under the bell.`);
  await store.refreshLibrary();
  return true;
}

export async function unfollowArtist(id, name) {
  const r = await attempt(() => api(`/api/artists/${encodeURIComponent(id)}/follow`, { method: "DELETE" }));
  if (!r) return false;
  toast(`Unfollowed ${name}`);
  await store.refreshLibrary();
  return true;
}

export function createMenu(anchor, parent = null) {
  openMenu(anchor, [
    { text: "Playlist", icon: "i-plus", run: async () => {
      const id = await store.createPlaylist();
      if (!id) return;
      if (parent) { await api(`/api/playlists/${id}/folder`, { method: "PUT", body: { folder_id: parent } }); store.refreshLibrary(); }
      location.hash = `#/playlist/${id}`;
    } },
    { text: "Smart playlist", icon: "i-tune", run: () => use("tidy", (m) => m.editRules()) },
    { text: "Folder", icon: "i-folder", run: () => newFolder(parent) },
    { text: "From a list of songs", icon: "i-list", run: () => sift.paste() },
    { text: "Merge playlists", icon: "i-plus", run: () => sift.merge() },
    { sep: true },
    { text: "Tags and stars", icon: "i-tag", run: () => (location.hash = "#/tags") },
    { text: "Tidy up", icon: "i-library", run: () => (location.hash = "#/tidy") },
    { text: "Trash", icon: "i-trash", run: () => (location.hash = "#/trash") },
  ]);
}

// ---------- one library list (sidebar or Library page) ----------
export class LibraryView {
  /** root holds: [data-chips], [data-filter], [data-sort], [data-crumb], [data-list] */
  constructor(root, { compactOk = true } = {}) {
    this.root = root;
    this.folder = null;   // which folder we're looking inside
    this.chip = "";       // top filter: playlists | folders | downloaded
    this.subChip = "";    // narrower option inside it
    this.compactOk = compactOk;
    views.add(this);
    this.wire();
    this.onPanels = () => { if (this.folder && !this.canDrill()) { this.folder = null; } this.render(); };
    window.addEventListener("pulsar:panels", this.onPanels);
    this.render();
  }

  destroy() { views.delete(this); window.removeEventListener("pulsar:panels", this.onPanels); }

  get list() { return $("[data-list]", this.root); }

  get sortKey() { return this.subChip || this.chip || "all"; }

  // The sidebar shrinks to icons on narrower windows; there's no room to show a folder's insides then.
  canDrill() {
    if (!this.root.classList.contains("lib")) return true;
    return !matchMedia("(max-width: 1060px)").matches && !document.querySelector(".app")?.classList.contains("lib-mini");
  }

  wire() {
    const r = this.root;
    $("[data-filter]", r)?.addEventListener("input", () => this.render());
    $("[data-sort]", r)?.addEventListener("click", (e) => {
      const b = e.currentTarget;
      openMenu(b, [
        { label: "Sort by" },
        ...SORTS.map(([k, label]) => ({ text: label, checked: sortFor(this.sortKey) === k, run: () => { prefs.sorts[this.sortKey] = k; savePrefs(); redrawAll(); } })),
        ...(this.compactOk ? [{ sep: true }, { label: "View as" },
          { text: "List", checked: prefs.view === "list", run: () => { prefs.view = "list"; savePrefs(); redrawAll(); } },
          { text: "Compact", checked: prefs.view === "compact", run: () => { prefs.view = "compact"; savePrefs(); redrawAll(); } },
          { text: "Grid", checked: prefs.view === "grid", run: () => { prefs.view = "grid"; savePrefs(); redrawAll(); } }] : []),
        { sep: true }, { text: "Show playlists from", icon: "i-library", run: () => platforms.fromMenu(b) },
      ]);
    });
    r.addEventListener("click", (e) => {
      const chip = e.target.closest("[data-chip]"), app = e.target.closest("[data-from]");
      if (app) return platforms.fromMenu(app);
      if (e.target.closest("[data-chip-clear]")) { this.chip = this.subChip = ""; return this.render(); }
      if (chip) {
        const k = chip.dataset.chip;
        if (chip.dataset.level === "sub") this.subChip = this.subChip === k ? "" : k;
        else { this.chip = this.chip === k ? "" : k; this.subChip = ""; }
        return this.render();
      }
      if (e.target.closest("[data-up]")) {
        this.folder = (store.summary.folders ?? []).find((f) => f.id === this.folder)?.parent_id ?? null;
        return this.render();
      }
      const a = e.target.closest(".lib-item");
      if (!a) return;
      if (this.suppressClick) { e.preventDefault(); this.suppressClick = false; return; }
      const it = findItem(a.dataset.key);
      if (it?.kind === "folder" && a.dataset.sub) {
        // Inside a folder, its subfolders open and close in place.
        e.preventDefault();
        return toggleOpen(it.id);
      }
      if (it?.kind === "folder" && this.canDrill()) {
        // Like Spotify: a folder opens right here in the list.
        e.preventDefault();
        if (this.folder !== it.id) enteredFolder();
        this.folder = it.id;
        this.render();
        location.hash = it.href;
      }
    });
    // menus: right-click, or press and hold on touch screens
    r.addEventListener("contextmenu", (e) => {
      const a = e.target.closest(".lib-item");
      if (!a) return;
      const it = findItem(a.dataset.key);
      if (!it) return;
      e.preventDefault();
      openMenu(a, itemMenu(it), { x: e.clientX, y: e.clientY });
    });
    let hold;
    r.addEventListener("pointerdown", (e) => {
      if (e.pointerType !== "touch") return;
      const a = e.target.closest(".lib-item");
      if (!a) return;
      hold = setTimeout(() => {
        const it = findItem(a.dataset.key);
        if (!it) return;
        this.suppressClick = true;
        navigator.vibrate?.(10);
        const b = a.getBoundingClientRect();
        openMenu(a, itemMenu(it), { x: b.left + 24, y: b.top + 20 });
      }, 480);
    });
    const cancel = () => clearTimeout(hold);
    ["pointerup", "pointercancel", "pointermove"].forEach((ev) => r.addEventListener(ev, (e) => {
      if (ev !== "pointermove" || Math.abs(e.movementX) + Math.abs(e.movementY) > 6) cancel();
    }));
    // drag a playlist or folder onto a folder (or onto the "back" row to move it up)
    r.addEventListener("dragstart", (e) => {
      const a = e.target.closest(".lib-item[draggable]");
      if (!a) return;
      e.dataTransfer.setData("text/x-pulsar-lib", a.dataset.key);
      e.dataTransfer.effectAllowed = "move";
    });
    let draggingPin = false;
    r.addEventListener("dragstart", (e) => { draggingPin = !!e.target.closest?.(".lib-item[data-pinned]") && !this.folder; });
    const pinTarget = (e) => (draggingPin ? e.target.closest(".lib-item[data-pinned]") : null);
    const clear = () => $$(".drop-into, .drop-before, .drop-after", r).forEach((x) => x.classList.remove("drop-into", "drop-before", "drop-after"));
    // on the far half of a pin it goes behind it, so the last place can be reached too
    const behind = (e, p) => { const b = p.getBoundingClientRect(); return prefs.view === "grid" && this.compactOk ? e.clientX > b.left + b.width / 2 : e.clientY > b.top + b.height / 2; };
    r.addEventListener("dragover", (e) => {
      if (!e.dataTransfer.types.includes("text/x-pulsar-lib")) return;
      const p = pinTarget(e);
      const t = p ? null : e.target.closest("[data-drop]");
      clear();
      if (!p && !t) return;
      e.preventDefault();
      (p ?? t).classList.add(!p ? "drop-into" : behind(e, p) ? "drop-after" : "drop-before");
    });
    r.addEventListener("dragleave", (e) => e.target.closest?.("[data-drop], .lib-item")?.classList.remove("drop-into", "drop-before", "drop-after"));
    r.addEventListener("drop", (e) => {
      const p = pinTarget(e);
      const t = p ? null : e.target.closest("[data-drop]");
      clear();
      if (p) {  // reorder pins
        e.preventDefault();
        return setPinOrder(placePin(pinnedKeys(), e.dataTransfer.getData("text/x-pulsar-lib"), p.dataset.key, behind(e, p)));
      }
      if (!t) return;
      e.preventDefault();
      const it = findItem(e.dataTransfer.getData("text/x-pulsar-lib"));
      const target = t.dataset.drop || null;
      if (!it || (it.kind !== "playlist" && it.kind !== "folder") || it.id === target || it.parent === target) return;
      if (it.kind === "folder" && target && descendants(it.id).has(target)) return toast("A folder can't go inside itself");
      moveTo(it, target);
    });
  }

  visible() {
    const q = ($("[data-filter]", this.root)?.value ?? "").trim().toLowerCase();
    let items = platforms.only(allItems());
    if (sortFor(this.sortKey) === "made") items = items.map((x) => (x.sinceWords ? { ...x, sub: x.sinceWords } : x));
    if (this.folder && !items.some((x) => x.key === `folder:${this.folder}`)) this.folder = null;
    // Inside a folder, filters and search look through everything under it.
    const under = this.folder ? new Set([this.folder, ...descendants(this.folder)]) : null;
    const scope = under ? items.filter((x) => under.has(x.parent) || x.key === `folder:${this.folder}`).filter((x) => x.key !== `folder:${this.folder}`) : items;
    const isPlaylist = (x) => x.kind === "playlist" || x.key === "liked";
    const sort = sortFor(this.sortKey);
    const flat = (keep) => sortItems(scope.filter((x) => keep(x) && (!q || x.name.toLowerCase().includes(q))), sort);
    const pick = {
      mine: (x) => x.kind === "playlist" && !x.owner,
      saved: (x) => x.kind === "playlist" && x.saved,
      downloaded: (x) => (x.kind === "playlist" && x.downloaded > 0) || x.key === "downloads",
    };
    if (this.subChip) return flat(pick[this.subChip]);
    if (this.chip === "folders") return flat((x) => x.kind === "folder");
    if (this.chip === "downloaded") return flat(pick.downloaded);
    if (this.chip === "artists") return flat((x) => x.kind === "artist");
    if (q) return flat((x) => (this.chip === "playlists" ? isPlaylist(x) || x.kind === "folder" : x.kind !== "saved"));
    // No filter, or Playlists: the normal view, folders and all (Playlists just hides Downloads and Local files)
    const shown = this.chip === "playlists" ? (x) => isPlaylist(x) || x.kind === "folder" || x.kind === "saved" : () => true;
    if (this.folder) {
      // Inside a folder: its subfolders first, each open or closed, with what's in them indented.
      const tree = (fid, depth) => {
        const kids = sortItems(items.filter((x) => x.parent === fid && shown(x)), sort);
        const ordered = [...kids.filter((x) => x.kind === "folder"), ...kids.filter((x) => x.kind !== "folder")];
        return ordered.flatMap((x) => (x.kind === "folder"
          ? [{ ...x, depth, inTree: true, open: isOpen(x.id) }, ...(isOpen(x.id) ? tree(x.id, depth + 1) : [])]
          : [{ ...x, depth }]));
      };
      return tree(this.folder, 0);
    }
    // Top level: pinned things (wherever they live), then everything not in a folder.
    // Saved playlists stay inside their group unless you pin one.
    return sortItems(items.filter((x) => shown(x) && (x.pinned || (!x.parent && !(x.kind === "playlist" && x.saved)))), sort);
  }

  render() {
    const r = this.root;
    const chips = $("[data-chips]", r);
    if (chips) {
      const top = FILTERS.find(([k]) => k === this.chip);
      chips.innerHTML = top
        ? `<button class="chip chip-x" data-chip-clear aria-label="Clear filter"><svg><use href="#i-x"/></svg></button>`
          + `<button class="chip" data-chip="${top[0]}" aria-pressed="true">${top[1]}</button>`
          + top[2].map(([k, label]) => `<button class="chip" data-level="sub" data-chip="${k}" aria-pressed="${this.subChip === k}">${label}</button>`).join("")
        : platforms.fromChip() + FILTERS.map(([k, label]) => `<button class="chip" data-chip="${k}" aria-pressed="false">${label}</button>`).join("");
    }
    const sortBtn = $("[data-sort]", r);
    if (sortBtn) $("span", sortBtn).textContent = SORTS.find(([k]) => k === sortFor(this.sortKey))?.[1] ?? "Recents";
    const crumb = $("[data-crumb]", r);
    const f = (store.summary.folders ?? []).find((x) => x.id === this.folder);
    if (crumb) {
      crumb.hidden = !f;
      crumb.innerHTML = f ? `<button class="lib-up" data-up data-drop="${esc(f.parent_id ?? "")}" title="Back"><svg><use href="#i-chev-left"/></svg><span>${esc(f.name)}</span></button>` : "";
    }
    const items = this.visible();
    const here = location.hash || "#/home";
    const compact = this.compactOk && prefs.view === "compact";
    this.list.classList.toggle("compact", compact);
    this.list.classList.toggle("grid", prefs.view === "grid");
    this.list.innerHTML = items.map((it) => {
      const drag = it.kind === "playlist" || (it.kind === "folder" && !it.spotify) || (it.pinned && !this.folder);
      const drop = it.kind === "folder" ? ` data-drop="${esc(it.id)}"` : "";
      const pin = (it.pinned ? `<svg class="pin" aria-label="Pinned"><use href="#i-pin"/></svg>` : "")
        + (it.fullyDownloaded ? `<svg class="pin" aria-label="Downloaded"><use href="#i-down-done"/></svg>` : "");
      const sub = it.sub;  // a folder just says how many playlists, like Spotify
      const indent = it.depth ? ` style="--depth:${it.depth}"` : "";
      const chev = it.inTree ? `<svg class="li-chev${it.open ? " open" : ""}" aria-hidden="true"><use href="#i-chev-right"/></svg>` : "";
      const subAttr = it.inTree ? ` data-sub="1" aria-expanded="${it.open}"` : "";
      return `<li${indent}><a class="lib-item${it.kind === "folder" ? " is-folder" : ""}${it.depth ? " nested" : ""}" href="${esc(it.href)}" data-key="${esc(it.key)}"${drop}${subAttr}${it.pinned && !this.folder ? " data-pinned" : ""}${drag ? ' draggable="true"' : ""}${it.href === here ? ' aria-current="page"' : ""} title="${esc(it.name)}">
        ${it.cover}<div class="li-text"><div class="li-name">${chev}<span class="li-label">${esc(it.name)}</span></div><div class="li-sub">${pin}<span>${esc(sub)}</span></div></div></a></li>`;
    }).join("") || `<li class="empty" style="padding:8px">${this.folder ? "This folder is empty. Drag playlists here, or right-click one and pick Move to folder." : "No matches"}</li>`;
  }

  /** Follow the page: opening a folder page shows that folder in the list too. */
  follow(hash) {
    const m = /^#\/folder\/([\w-]+)/.exec(hash);
    if (m && this.folder !== m[1] && this.canDrill()) { enteredFolder(); this.folder = m[1]; this.render(); }
  }
}
