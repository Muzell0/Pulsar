// Songs kept on this phone, so they play when the PC is off or out of reach. The songs live in the browser's
// own storage (Cache), with one small list of what's what. pocketpage.js plays them; phone.js has the buttons.

export const STORE = "pulsar-songs";  // sw.js leaves this one alone when Pulsar updates
const LIST = "/pocket/list";
const songAt = (id) => `/pocket/song/${encodeURIComponent(id)}`, coverAt = (id) => `/pocket/cover/${encodeURIComponent(id)}`;

/** A phone or tablet, on an address where the browser allows it. */
export const can = () => window.isSecureContext && "caches" in window && matchMedia("(pointer: coarse)").matches;

const token = () => { try { return localStorage.getItem("pulsar.token") || ""; } catch { return ""; } };
const ask = (path) => fetch(path, { headers: token() ? { "X-Pulsar-Token": token() } : {} });

// { songs: {id: {track, size}}, lists: {key: {name, ids, at}}, played: [{track, at}] }
export let book = { songs: {}, lists: {}, played: [] };
export const status = { left: 0, now: "", problem: "" };
const listeners = new Set();
export const onChange = (f) => { listeners.add(f); return () => listeners.delete(f); };
const tell = () => listeners.forEach((f) => f());

let opened = null;
export function open() {
  return (opened ??= (async () => {
    if (!("caches" in window)) return book;
    const r = await (await caches.open(STORE)).match(LIST).catch(() => null);
    const d = r ? await r.json().catch(() => null) : null;
    if (d?.songs) book = { played: [], ...d };
    return book;
  })());
}
let writing = Promise.resolve();
const save = () => (writing = writing.then(async () => (await caches.open(STORE)).put(LIST, new Response(JSON.stringify(book), { headers: { "Content-Type": "application/json" } }))).catch(() => {}));

export const has = (id) => !!book.songs[id];
export const isOn = (key) => !!book.lists[key];
export const size = () => Object.values(book.songs).reduce((n, s) => n + (s.size || 0), 0);
export const wanted = () => [...new Set(Object.values(book.lists).flatMap((l) => l.ids))];
export const tracksOf = (key) => (book.lists[key]?.ids ?? []).map((id) => book.songs[id]?.track).filter(Boolean);

const plain = (t) => { const { liked, downloaded, blocked, stars, tags, note, noted_at, sound, ...rest } = t; return rest; };
const waiting = new Map();  // id -> track, still to fetch

export async function keep(key, name, tracks) {
  await open();
  navigator.storage?.persist?.().catch(() => {});
  const list = tracks.filter((t) => !t.lookup && !t.blocked);
  book.lists[key] = { name, ids: list.map((t) => t.id), at: Date.now() };
  for (const t of list) has(t.id) ? (book.songs[t.id].track = plain(t)) : waiting.set(t.id, plain(t));
  await tidy();
  work();
}
export async function drop(key) {
  await open();
  delete book.lists[key];
  await tidy();
}
async function tidy() {  // what no list has anymore goes
  const keepers = new Set(wanted()), c = await caches.open(STORE);
  for (const id of waiting.keys()) if (!keepers.has(id)) waiting.delete(id);
  for (const id of Object.keys(book.songs)) {
    if (keepers.has(id)) continue;
    delete book.songs[id];
    await Promise.all([c.delete(songAt(id)), c.delete(coverAt(id))]);
  }
  status.left = waiting.size;
  await save();
  tell();
}

let busy = false;
async function work() {
  if (busy) return;
  busy = true;
  status.problem = "";
  let bad = 0;
  while (waiting.size) {
    const [id, t] = waiting.entries().next().value;
    status.left = waiting.size;
    status.now = t.title;
    tell();
    try {
      const r = await ask(`/api/stream/${encodeURIComponent(id)}?whole=1`);
      if (!r.ok) throw new Error("song");
      const blob = await r.blob();
      if (!blob.size) throw new Error("song");
      const c = await caches.open(STORE);
      await c.put(songAt(id), new Response(blob, { headers: { "Content-Type": blob.type || "audio/mp4" } }));
      if (t.cover) {
        const pic = await ask(`/api/pocket/cover?u=${encodeURIComponent(t.cover)}`).catch(() => null);
        if (pic?.ok) await c.put(coverAt(id), new Response(await pic.blob(), { headers: { "Content-Type": pic.headers.get("Content-Type") || "image/jpeg" } }));
      }
      if (waiting.has(id)) book.songs[id] = { track: t, size: blob.size };
      else await c.delete(songAt(id));  // taken off the list meanwhile
      bad = 0;
      await save();
    } catch (e) {
      if (e.name === "QuotaExceededError") { status.problem = "This phone has no more room for songs."; break; }
      if (e instanceof TypeError || ++bad > 4) { status.problem = "The PC stopped answering. The rest comes next time you open Pulsar."; break; }
    }
    waiting.delete(id);
  }
  status.left = status.problem ? waiting.size : 0;
  waiting.clear();
  status.now = "";
  busy = false;
  tell();
}

/** With the PC in reach: bring the lists up to date, fetch what's missing, and hand over what was played. */
export async function catchUp(fetchTracks, send) {
  await open();
  if (book.played.length) {
    const some = book.played.slice(0, 500);
    if (await send(some).then(() => true, () => false)) { book.played = book.played.slice(some.length); await save(); }
  }
  for (const [key, l] of Object.entries(book.lists)) {
    const tracks = await fetchTracks(key).catch(() => null);
    if (tracks?.length && book.lists[key]) await keep(key, l.name, tracks);
  }
}

export async function audio(id) {
  const r = await (await caches.open(STORE)).match(songAt(id));
  return r ? URL.createObjectURL(await r.blob()) : null;
}
export async function cover(id) {
  const r = await (await caches.open(STORE)).match(coverAt(id)).catch(() => null);
  return r ? URL.createObjectURL(await r.blob()) : null;
}
export async function played(track) {
  book.played = [...book.played, { track, at: Date.now() / 1000 }].slice(-2000);
  await save();
}
