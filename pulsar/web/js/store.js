// What the whole UI shares about your library: likes, downloads, playlists,
// plus the actions that change them. Pages subscribe to "changed" to redraw.

import { api, post } from "./api.js";
import { attempt, toast, undoToast, ask, plural } from "./ui.js";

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
  const r = await attempt(() => post(`/api/playlists/${pid}/tracks`, { tracks: tracks.map(clean) }));
  if (!r) return;
  toast(`Added to ${p?.name ?? "playlist"}`);
  refreshLibrary();
  emit({ playlist: pid });
}

export const changed = emit;
