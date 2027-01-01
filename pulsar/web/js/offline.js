// Playlists kept downloaded: the download button on a playlist, its progress, and
// Settings > Downloads. The work happens on the PC running Pulsar (offline.py).

import { api } from "./api.js";
import { $, $$, attempt, confirmBox, plural, toast } from "./ui.js";
import * as store from "./store.js";

export const LIMITS = [0, 2, 5, 10, 25, 50, 100];
const WHY = {
  limit: "Downloads reached your limit. Raise it in Settings > Downloads.",
  disk: "The drive is almost full, so downloads are waiting.",
  failing: "Songs aren't coming through right now. Trying again in a few minutes.",
};

export function sizeWords(bytes) {
  if (bytes < 1e6) return bytes ? "under 1 MB" : "0 MB";
  return bytes < 1e9 ? `${Math.round(bytes / 1e6).toLocaleString()} MB` : `${(bytes / 1e9).toFixed(bytes < 1e10 ? 1 : 0)} GB`;
}

const status = () => store.summary.offline ?? { lists: {}, left: 0, stopped: null };
export const isOn = (key) => key in status().lists;

// ---------- following along ----------
let timer = null, warned = null;
/** Checks how it's going every few seconds while songs are left and the page is showing. */
export function watch() {
  if (timer) return;
  timer = setTimeout(async () => {
    timer = null;
    if (document.hidden) return;  // picks up again when you look
    const before = status();
    const s = await api(`/api/offline?since=${before.count ?? 0}`).catch(() => null);
    if (!s) { if (before.left) watch(); return; }
    for (const id of s.saved) store.saved.add(id);
    store.setOffline(s);
    if (s.stopped && s.stopped !== warned) toast(WHY[s.stopped]);
    warned = s.stopped;
    if (s.left) watch();
    else if (before.left) { store.refreshLibrary(); toast("Downloads finished"); }
  }, 2500);
}
document.addEventListener("visibilitychange", () => { if (!document.hidden && status().left) watch(); });
let showSettings = null;  // the downloads part of Settings, while it's open
store.onChange((what) => {
  if (what === "library" || what === "offline") { showSettings?.(); paint(); if (status().left) watch(); }
});

// ---------- the button ----------
export function buttonHTML(key) {
  return `<button class="icon-btn dl-btn" data-act="offline" data-offline="${key}"><svg class="dl-ring" viewBox="0 0 36 36" aria-hidden="true"><circle cx="18" cy="18" r="16"/><circle cx="18" cy="18" r="16" pathLength="100"/></svg><svg class="dl-icon"><use href="#i-down"/></svg></button>`;
}

export function paint(root = document) {
  $$("[data-offline]", root).forEach((b) => {
    const l = status().lists[b.dataset.offline];
    const state = !l ? "off" : l.done >= l.total ? "done" : "busy";
    b.dataset.state = state;
    b.setAttribute("aria-pressed", String(!!l));
    const label = state === "off" ? "Download" : state === "done" ? "Downloaded. Click to remove" : `Downloading, ${l.done} of ${l.total}. Click to stop`;
    b.setAttribute("aria-label", label);
    b.title = label;
    b.style.setProperty("--done", l?.total ? (l.done / l.total) * 100 : 0);
    $(".dl-icon use", b).setAttribute("href", state === "done" ? "#i-down-done" : "#i-down");
  });
}

export async function toggle(key, name) {
  if (isOn(key)) return turnOff(key, name);
  const r = await attempt(() => api(`/api/offline/${encodeURIComponent(key)}`, { method: "PUT" }));
  if (!r) return;
  store.setOffline(r);
  if (!r.songs) toast(`${name} is downloaded. New songs will download too.`);
  else if (r.bytes > r.room) toast(`Downloading what fits: ${name} needs about ${sizeWords(r.bytes)} and there's room for ${sizeWords(r.room)}.`);
  else toast(`Downloading ${plural(r.songs, "song")}, about ${sizeWords(r.bytes)}. New songs will download too.`);
  store.refreshLibrary();
}

async function turnOff(key, name) {
  if (!await confirmBox(`Remove the download of ${name}?`, "Its songs are deleted from this PC, except ones another downloaded playlist has or you downloaded yourself. The playlist stays.", "Remove")) return;
  const r = await attempt(() => api(`/api/offline/${encodeURIComponent(key)}`, { method: "DELETE" }));
  if (!r) return;
  store.setOffline(r);
  await forget();
  toast(r.removed ? `Removed ${plural(r.removed, "song")} and freed ${sizeWords(r.freed)}` : r.kept ? "Turned off. Its songs are still downloaded on their own or for another playlist." : "Download turned off");
}

// Songs were deleted: get the current list so their download marks go away.
async function forget() {
  const d = await api("/api/downloads").catch(() => null);
  if (d) { store.saved.clear(); d.tracks.forEach((t) => store.saved.add(t.id)); }
  store.changed("downloads");
  store.refreshLibrary();
}

// ---------- Settings > Downloads ----------
export function settingsHTML() {
  const s = status();
  const chip = (attr, v, on, text) => `<button class="chip" ${attr}="${v}" aria-pressed="${on}">${text}</button>`;
  return `<section class="block" id="downloads-block">
      <h2>Downloads</h2>
      <p>Press the download button on a playlist or Liked Songs and Pulsar keeps it on this PC: new songs download by themselves, and songs you take out are deleted. A song in several playlists is only saved once.</p>
      <p class="dl-used"></p>
      <h3>Space to use</h3>
      <div class="chips" style="padding:0">${LIMITS.map((g) => chip("data-dl-limit", g, s.limit_gb === g, g ? `${g} GB` : "No limit")).join("")}</div>
      <p class="setting-sub">Pulsar always leaves at least 2 GB of the drive free. A lower limit stops new downloads; it doesn't delete any.</p>
      <h3>File size</h3>
      <div class="chips" style="padding:0">${chip("data-dl-small", "", !s.small, "Normal")}${chip("data-dl-small", "1", !!s.small, "Smaller")}</div>
      <p class="setting-sub">Smaller files take about half the space and sound a little less detailed. Older iPhones may not play them. This is for songs you download from now on.</p>
      <div class="settings-row"><a class="ghost small" href="#/downloads">See downloads</a><button class="ghost small" id="dl-clear">Remove all downloads</button></div>
    </section>`;
}

export function wireSettings(main) {
  const box = $("#downloads-block", main);
  if (!box) return;
  const show = () => {
    const s = status();
    $(".dl-used", box).textContent = `${plural(store.summary.downloads ?? 0, "song")} downloaded, using ${sizeWords(s.used ?? 0)}. Room for about ${sizeWords(s.free ?? 0)} more.${s.stopped ? ` ${WHY[s.stopped]}` : s.left ? ` ${plural(s.left, "song")} to go.` : ""}`;
    $$("[data-dl-limit]", box).forEach((b) => b.setAttribute("aria-pressed", String(Number(b.dataset.dlLimit) === s.limit_gb)));
    $$("[data-dl-small]", box).forEach((b) => b.setAttribute("aria-pressed", String(!!b.dataset.dlSmall === !!s.small)));
    $("#dl-clear", box).disabled = !store.summary.downloads && !Object.keys(s.lists).length;
  };
  const set = async (body) => {
    const r = await attempt(() => api("/api/offline", { method: "PATCH", body }));
    if (r) store.setOffline(r);
  };
  box.addEventListener("click", async (e) => {
    const b = e.target.closest("button");
    if (b?.dataset.dlLimit !== undefined) return set({ limit_gb: Number(b.dataset.dlLimit) });
    if (b?.dataset.dlSmall !== undefined) return set({ small: !!b.dataset.dlSmall });
    if (b?.id !== "dl-clear") return;
    if (!await confirmBox("Remove all downloads?", "Every downloaded song is deleted from this PC and playlists stop downloading. Your playlists and likes stay.", "Remove all")) return;
    const r = await attempt(() => api("/api/offline", { method: "DELETE" }));
    if (!r) return;
    store.setOffline(r);
    await forget();
    toast(`Removed ${plural(r.removed, "song")} and freed ${sizeWords(r.freed)}`);
  });
  show();
  showSettings = () => { if (box.isConnected) show(); else showSettings = null; };
}
