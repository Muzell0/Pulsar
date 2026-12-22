// What the whole UI shares about your library: likes, downloads, playlists,
// plus the actions that change them. Pages subscribe to "changed" to redraw.

import { api, post } from "./api.js";
import { attempt, toast, undoToast, ask, confirmBox, plural } from "./ui.js";

export const liked = new Set();
export const saved = new Set();
export let summary = { playlists: [], folders: [], meta: {}, liked: 0, downloads: 0, local: 0 };

const listeners = new Set();
export const onChange = (fn) => listeners.add(fn);
const emit = (what) => listeners.forEach((fn) => fn(what));

// Every API list of tracks carries liked/downloaded flags; fold them in.
export function absorb(tracks) {
  for (const t of tracks ?? []) {
    if (t.liked !== undefined) (t.liked ? liked.add(t.id) : liked.delete(t.id));
    if (t.downloaded !== undefined) (t.downloaded ? saved.add(t.id) : saved.delete(t.id));
  }
  return tracks;
}

export const clean = (t) => {
  const { liked: _l, downloaded: _d, ...rest } = t;
  return rest;
};

export async function refreshLibrary() {
  const s = await api("/api/library/summary").catch(() => null);
  if (s) { summary = s; emit("library"); }
}

export async function toggleLike(t) {
  if (!t) return;
  const was = liked.has(t.id);
  was ? liked.delete(t.id) : liked.add(t.id);
  emit("likes");
  const ok = await attempt(() => (was
    ? api(`/api/likes/${encodeURIComponent(t.id)}`, { method: "DELETE", body: clean(t) })  // also other copies of the song
    : api("/api/likes", { method: "PUT", body: clean(t) })));
  if (!ok) { was ? liked.add(t.id) : liked.delete(t.id); emit("likes"); return; }
  if (was) {
    undoToast("Removed from Liked Songs", ok.undo, () => {
      liked.add(t.id);
      emit("likes");
      refreshLibrary();
    });
  } else toast("Added to Liked Songs");
  refreshLibrary();
}

export async function download(tracks) {
  const list = tracks.filter((t) => t.source !== "local" && !saved.has(t.id)).map(clean);
  if (!list.length) return toast(tracks.length > 1 ? "Already downloaded" : "That song is already on this computer");
  const r = await attempt(() => post("/api/downloads", { tracks: list }));
  if (!r) return;
  toast(`Downloading ${plural(r.queued, "song")}. They'll play offline when done.`);
  watchDownloads(list.map((t) => t.id));
}

let watching = null;
function watchDownloads(ids) {
  const pending = new Set(ids);
  clearInterval(watching);
  watching = setInterval(async () => {
    const d = await api("/api/downloads").catch(() => null);
    if (!d) return;
    absorb(d.tracks);
    for (const t of d.tracks) pending.delete(t.id);
    emit("downloads");
    if (!Object.keys(d.active).length) {
      clearInterval(watching);
      refreshLibrary();
      if (pending.size) toast(`${plural(pending.size, "song")} couldn't be downloaded.`);
    }
  }, 1500);
}

export async function removeDownload(t) {
  await attempt(() => api(`/api/downloads/${encodeURIComponent(t.id)}`, { method: "DELETE" }));
  saved.delete(t.id);
  emit("downloads");
  refreshLibrary();
}

export async function createPlaylist(tracks = []) {
  const name = await ask({ title: "New playlist", value: `My Playlist #${summary.playlists.length + 1}`, ok: "Create" });
  if (!name) return null;
  const r = await attempt(() => post("/api/playlists", { name, tracks: tracks.map(clean) }));
  if (!r) return null;
  await refreshLibrary();
  toast(tracks.length ? `Created ${name} with ${plural(tracks.length, "song")}` : `Created ${name}`);
  return r.id;
}

export async function addToPlaylist(pid, tracks) {
  const p = summary.playlists.find((x) => x.id === pid);
  const name = p?.name ?? "that playlist";
  const send = (duplicates) => attempt(() => post(`/api/playlists/${pid}/tracks`, { tracks: tracks.map(clean), duplicates }));
  let r = await send("ask");
  if (r?.duplicates) {  // some are in there already
    const one = tracks.length === 1, all = r.duplicates === tracks.length;
    const again = await confirmBox("Already added", one ? `${tracks[0].title} is already in ${name}.`
      : all ? `All of these are already in ${name}.` : `${plural(r.duplicates, "song")} of these ${r.duplicates === 1 ? "is" : "are"} already in ${name}.`, all ? "Add anyway" : "Add them all");
    if (!again && all) return false;
    r = await send(again ? "add" : "skip");
  }
  if (!r) return false;
  toast(tracks.length > 1 ? `Added ${plural(r.added, "song")} to ${name}` : `Added to ${name}`);
  refreshLibrary();
  emit({ playlist: pid });
  return true;
}

/** Menu rows for "Add to playlist": a new one, or any of yours that can be changed. */
export function playlistMenu(tracks, done) {
  const mine = summary.playlists.filter((p) => p.origin !== "spotify-sync");
  return [
    { text: "New playlist", icon: "i-plus", run: async () => { const id = await createPlaylist(tracks); if (id) { done?.(); location.hash = `#/playlist/${id}`; } } },
    ...(mine.length ? [{ sep: true }] : []),
    ...mine.map((p) => ({ text: p.name, run: async () => { if (await addToPlaylist(p.id, tracks)) done?.(); } })),
  ];
}

/** Like every one of these that isn't yet. Returns how many that was. */
export async function likeAll(tracks) {
  const fresh = tracks.filter((t) => !liked.has(t.id));
  let n = 0;
  for (const t of fresh.reverse()) {  // the first one ends up on top of Liked Songs
    if (!(await attempt(() => api("/api/likes", { method: "PUT", body: clean(t) })))) break;
    liked.add(t.id);
    n += 1;
  }
  emit("likes");
  refreshLibrary();
  return n;
}

export const changed = emit;
