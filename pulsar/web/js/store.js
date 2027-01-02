// What the whole UI shares about your library: likes, downloads, playlists,
// plus the actions that change them. Pages subscribe to "changed" to redraw.

import { api, post } from "./api.js";
import { attempt, toast, undoToast, ask, confirmBox, plural } from "./ui.js";

export const liked = new Set();
export const saved = new Set();
export let summary = { playlists: [], folders: [], meta: {}, liked: 0, downloads: 0, local: 0 };

const listeners = new Set();
/** Hear about changes. Returns a function that stops it. */
export const onChange = (fn) => { listeners.add(fn); return () => listeners.delete(fn); };
const emit = (what) => listeners.forEach((fn) => fn(what));
export const changed = emit;
export function setOffline(s) { summary.offline = s; emit("offline"); emit("downloads"); }

/** How much you like each song, song id -> 0 to 100. Only fetched while its column is on (Settings > Customize). */
export let percents = {};
export async function loadPercents() {
  if (!document.documentElement.dataset.percent) return;
  const got = await api("/api/percents").catch(() => null);
  if (got) { percents = got; emit("percents"); }
}

// Every API list of tracks carries liked/downloaded flags; fold them in.
export function absorb(tracks) {
  for (const t of tracks ?? []) {
    if (t.liked !== undefined) (t.liked ? liked.add(t.id) : liked.delete(t.id));
    if (t.downloaded !== undefined) (t.downloaded ? saved.add(t.id) : saved.delete(t.id));
  }
  return tracks;
}

export const clean = (t) => {
  const { liked: _l, downloaded: _d, blocked: _b, stars: _s, tags: _t, note: _n, noted_at: _a, sound: _w, ...rest } = t;
  return rest;
};

/** A song from another app's history is only a name until it's looked up on YouTube Music. */
export async function real(t) {
  if (!t?.lookup) return t;
  const r = await attempt(() => post("/api/past/find", { title: t.title, artist: (t.artists ?? [])[0] ?? "" }));
  if (!r) return null;
  delete t.lookup;
  Object.assign(t, r.track);  // the same row, so playing it again doesn't look again
  absorb([t]);
  return t;
}

/** A list with such names in it: a song to start with right away, and the names the server looks up while it plays. */
export async function withNames(tracks, start, shuffled) {
  let first = null;
  if (start !== null || !shuffled || tracks.every((t) => t.lookup)) {
    const some = start === null ? tracks.slice(0, 3) : [tracks[start]];  // from the top: the next one is fine too
    for (const t of some) if ((first = await real(t))) break;
    if (!first) return null;
  }
  const known = tracks.filter((t) => !t.lookup);
  return { tracks: known, start: first ? known.indexOf(first) : null,
    later: tracks.flatMap((t, at) => (t.lookup ? [{ title: t.title, artist: (t.artists ?? [])[0] ?? "", at }] : [])).slice(0, 1000) };
}

export async function refreshLibrary() {
  const s = await api("/api/library/summary").catch(() => null);
  if (s) { summary = s; emit("library"); }
}

/** All of a playlist, with the ones inside it. */
export const songsOf = (p) => [...(p?.tracks ?? []), ...(p?.inside ?? []).flatMap((x) => x.songs)];
export const hooks = { liked: null };  // shape.js: which playlist it would fit in
export async function toggleLike(t) {
  t = await real(t);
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
  } else { toast("Added to Liked Songs"); hooks.liked?.(t); }
  refreshLibrary();
}

export async function download(tracks) {
  const list = tracks.filter((t) => t.source !== "local" && !saved.has(t.id)).map(clean);
  if (!list.length) return toast(tracks.length > 1 ? "Already downloaded" : "That song is already on this computer");
  const r = await attempt(() => post("/api/downloads", { tracks: list }));
  if (!r) return;
  toast(`Downloading ${plural(r.queued, "song")}. They'll play offline when done.`);
  refreshLibrary();  // offline.js follows along from here
}

export async function removeDownload(t) {
  const r = await attempt(() => api(`/api/downloads/${encodeURIComponent(t.id)}`, { method: "DELETE" }));
  if (!r) return;
  if (r.kept_by.length) return toast(`Still downloaded as part of ${r.kept_by[0]}${r.kept_by.length > 1 ? ` and ${r.kept_by.length - 1} more` : ""}`);
  saved.delete(t.id);
  emit("downloads");
  refreshLibrary();
}

export async function createPlaylist(tracks = []) {
  tracks = tracks.filter((t) => !t.lookup);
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

