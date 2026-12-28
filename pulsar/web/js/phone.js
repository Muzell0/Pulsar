// For the phone: songs saved on it (pocket.js), notifications (pulsar/push.py), the secure address that makes
// them possible (pulsar/securelink.py), and "What song is this?" (fingerprint.js, pulsar/hear.py).

import { api, post, deviceName } from "./api.js";
import { $, $$, esc, artists, coverHTML, toast, attempt, confirmBox, openDialog, plural } from "./ui.js";
import * as store from "./store.js";
import * as pocket from "./pocket.js";
import { fingerprint, resample } from "./fingerprint.js";

let kit;
export const phoneLike = () => matchMedia("(pointer: coarse)").matches;
const mb = (n) => (n > 1e9 ? `${(n / 1e9).toFixed(1)} GB` : `${Math.max(n ? 1 : 0, Math.round(n / 1e6))} MB`);

// ---------- songs saved on this phone ----------
async function tracksOf(key) {
  const [kind, id] = [key.split(":")[0], key.slice(key.indexOf(":") + 1)];
  if (key === "auto") return store.songsOf(await api(`/api/pocket/picks?mb=${autoSize()}`));
  const path = { liked: "/api/likes", downloads: "/api/downloads", playlist: `/api/playlists/${id}`, smart: `/api/smart/${id}` }[kind];
  return path ? store.songsOf(await api(path)) : [];
}
// "Picked for you": Pulsar chooses what you'll likely want, within a size, and swaps it as you listen.
const AUTO = "pulsar.pocket.auto";
const autoSize = () => { try { return Number(localStorage.getItem(AUTO)) || 500; } catch { return 500; } };
async function setAuto(mb) {
  if (!mb) { await pocket.drop("auto"); return toast("Removed from this phone"); }
  try { localStorage.setItem(AUTO, mb); } catch {}
  const tracks = await attempt(() => tracksOf("auto"));
  if (!tracks) return;
  if (!tracks.length) return toast("Play a few songs first, so Pulsar knows what you like");
  toast(`Saving ${plural(tracks.length, "song")} on this phone. Keep Pulsar open until it's done.`);
  pocket.keep("auto", "Picked for you", tracks);
}
/** The row in a playlist's menu. */
export function saveRow(key, name) {
  if (!phoneLike() || !/^(liked$|downloads$|playlist:|smart:)/.test(key)) return [];
  if (!pocket.can()) return [{ text: "Save on this phone", icon: "i-phone", run: () => { toast("The phone only allows this on the secure link. Settings shows how."); location.hash = "#/settings/devices"; } }];
  if (pocket.isOn(key)) return [{ text: "Remove from this phone", icon: "i-phone", run: async () => {
    if (await confirmBox(`Remove ${name} from this phone?`, "Only the copy on this phone goes. The playlist and its downloads on your PC stay.", "Remove")) { await pocket.drop(key); toast("Removed from this phone"); }
  } }];
  return [{ text: "Save on this phone", icon: "i-phone", run: async () => {
    const tracks = await attempt(() => tracksOf(key));
    if (!tracks) return;
    if (!tracks.length) return toast("Nothing to save in there yet");
    toast(`Saving ${plural(tracks.length, "song")} on this phone. Keep Pulsar open until it's done.`);
    pocket.keep(key, name, tracks);
  } }];
}
let told = 0;
pocket.onChange(() => {
  const s = pocket.status;
  if (told && !s.left) toast(s.problem || "Saved on this phone");
  told = s.left;
  drawSaved();
});

// ---------- what song is this? ----------
const HEAR = [4, 8, 12];  // seconds: a quick try first, then with more to go on
export async function whatSong() {
  const d = openDialog("hear-dialog", "hear");
  if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
    d.innerHTML = `<h2>What song is this?</h2><p>The phone only lets Pulsar use the microphone on the secure link.</p><div class="settings-row"><a class="pill" href="#/settings/devices">Set it up</a><button class="ghost" data-close>Close</button></div>`;
    d.onclick = (e) => { if (e.target === d || e.target.closest("a, [data-close]")) d.close(); };
    return d.showModal();
  }
  let stop = () => {}, turn = 0;
  const face = (title, text, more = "", on = false) => { d.innerHTML = `<button class="icon-btn hear-x" data-close aria-label="Close"><svg><use href="#i-x"/></svg></button><div class="hear-orb${on ? " on" : ""}" aria-hidden="true"><i></i><i></i><svg><use href="#i-mic"/></svg></div><h2 role="status">${title}</h2><p>${text}</p>${more}`; };
  const againBtn = `<div class="settings-row"><button class="pill" data-again>Listen again</button></div>`;
  async function listen() {
    const my = ++turn, gone = () => my !== turn || !d.open;
    face("Listening…", "Hold the phone near the music.", "", true);
    let mic, ctx;
    try {
      mic = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false } });
    } catch { return face("No microphone", "Pulsar isn't allowed to use the microphone here. Allow it in this device's settings, then try again.", againBtn); }
    const parts = [];
    ctx = new AudioContext();
    stop = () => { stop = () => {}; mic.getTracks().forEach((t) => t.stop()); ctx.close().catch(() => {}); };
    if (gone()) return stop();
    const from = ctx.createMediaStreamSource(mic), box = ctx.createScriptProcessor(4096, 1, 1), orb = $(".hear-orb", d);
    box.onaudioprocess = (e) => {
      const x = e.inputBuffer.getChannelData(0);
      parts.push(new Float32Array(x));
      let top = 0;
      for (let i = 0; i < x.length; i += 8) top = Math.max(top, Math.abs(x[i]));
      orb.style.setProperty("--loud", Math.min(1, top * 2).toFixed(2));
    };
    from.connect(box).connect(ctx.destination);
    await ctx.resume();
    const heard = () => parts.reduce((n, p) => n + p.length, 0) / ctx.sampleRate;
    let r = null, problem = "";
    for (const s of HEAR) {
      const end = Date.now() + 20000;
      while (heard() < s && !gone() && Date.now() < end) await new Promise((ok) => setTimeout(ok, 150));
      if (gone()) return stop();
      const print = fingerprint(resample(parts, ctx.sampleRate));
      if (print.peaks < 10) continue;  // silence
      try { r = await post("/api/hear", { uri: print.uri, ms: print.ms }); problem = ""; } catch (e) { problem = e.message; }
      if (gone()) return stop();
      if (r?.found || problem) break;
    }
    stop();
    if (!r?.found) return face(problem ? "That didn't work" : "No match", esc(problem || "Try again closer to the speaker, or at a part with less talking."), againBtn);
    const t = r.track && store.absorb([r.track])[0], f = r.found;
    d.innerHTML = `<button class="icon-btn hear-x" data-close aria-label="Close"><svg><use href="#i-x"/></svg></button><div class="hear-cover">${coverHTML([f.cover ?? t?.cover])}</div><h2 role="status">${esc(f.title)}</h2><p>${esc(f.artist)}${f.album ? ` • ${esc(f.album)}` : ""}</p>
      ${t ? `<div class="settings-row"><button class="pill" data-play>Play</button><button class="ghost" data-like>${store.liked.has(t.id) ? "In Liked Songs" : "Save to Liked Songs"}</button></div>` : `<p class="fine">It isn't on YouTube Music.</p>`}<div class="settings-row"><button class="linkish" data-again>Listen again</button></div>`;
    d.track = t;
  }
  d.onclose = () => { turn++; stop(); };
  d.onclick = async (e) => {
    if (e.target === d || e.target.closest("[data-close]")) return d.close();
    if (e.target.closest("[data-again]")) return listen();
    if (e.target.closest("[data-play]")) { d.close(); return kit.play([d.track]); }
    const like = e.target.closest("[data-like]");
    if (like) { await store.toggleLike(d.track); like.textContent = store.liked.has(d.track.id) ? "In Liked Songs" : "Save to Liked Songs"; }
  };
  d.showModal();
  listen();
}

// ---------- notifications ----------
const KINDS = [["messages", "Messages from friends"], ["releases", "New music from artists you follow"], ["concerts", "Concerts near you"], ["podcasts", "New podcast episodes"]];
const bytes = (t) => Uint8Array.from(atob(t.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));
const text = (b) => btoa(String.fromCharCode(...new Uint8Array(b))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const subscription = async () => (await (await navigator.serviceWorker.getRegistration())?.pushManager?.getSubscription()) ?? null;

async function notify(what) {
  const old = await subscription();
  if (!what.length) {
    if (old) { await post("/api/push/off", { endpoint: old.endpoint }); await old.unsubscribe(); }
    return true;
  }
  if ((await Notification.requestPermission()) !== "granted") { toast("Notifications are blocked for Pulsar. Allow them in this device's settings."); return false; }
  const { key } = await api("/api/push"), reg = await navigator.serviceWorker.ready;
  let s = old;
  if (s && text(s.options.applicationServerKey ?? new ArrayBuffer(0)) !== key) { await s.unsubscribe(); s = null; }  // another Pulsar's
  s ??= await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: bytes(key) });
  const j = s.toJSON();
  await api("/api/push", { method: "PUT", body: { endpoint: s.endpoint, p256dh: j.keys.p256dh, auth: j.keys.auth, name: deviceName, what } });
  return true;
}

// ---------- the settings ----------
export const settingsHTML = () => `<section class="block" id="secure-block"><h2>Secure link</h2><div id="secure-body"></div></section>
  <section class="block" id="phone-block"><h2>${phoneLike() ? "This phone" : "Notifications"}</h2><div id="saved-body"></div><div id="push-body"></div></section>`;

function drawSaved() {
  const el = $("#saved-body");
  if (!el) return;
  const lists = Object.entries(pocket.book.lists), s = pocket.status;
  el.innerHTML = !phoneLike() ? "" : !pocket.can() ? `<p>Save playlists on the phone for when your PC is off, and get notifications. Both need the secure link above.</p>`
    : `<p>${lists.length ? `${plural(Object.keys(pocket.book.songs).length, "song")} saved here, ${mb(pocket.size())}. They play even when your PC is off.` : "Open a playlist's menu and pick Save on this phone. Those songs play even when your PC is off."}</p>
      ${s.left ? `<p class="fine" role="status">Saving ${esc(s.now)}… ${plural(s.left, "song")} left. Keep Pulsar open.</p>` : s.problem ? `<p class="fine" role="status">${esc(s.problem)}</p>` : ""}
      <h3 class="setting-sub">Let Pulsar pick</h3><p>The songs you'll likely want next, swapped as you listen.</p><div class="chips flat">${[[0, "Off"], [250, "250 MB"], [500, "500 MB"], [1000, "1 GB"], [3000, "3 GB"], [8000, "8 GB"]].map(([v, n]) => `<button class="chip" data-auto="${v}" aria-pressed="${v ? pocket.isOn("auto") && autoSize() === v : !pocket.isOn("auto")}">${n}</button>`).join("")}</div>
      ${lists.map(([k, l]) => `<div class="light-row"><span>${esc(l.name)} <small>${pocket.tracksOf(k).length} of ${plural(l.ids.length, "song")}</small></span><button class="ghost small" data-drop="${esc(k)}">Remove</button></div>`).join("")}
      ${lists.length ? `<div class="settings-row"><a class="pill" href="pocket.html">Open the saved songs</a></div>` : ""}`;
  $$("[data-auto]", el).forEach((b) => b.addEventListener("click", () => setAuto(Number(b.dataset.auto))));
  $$("[data-drop]", el).forEach((b) => b.addEventListener("click", () => { b.disabled = true; pocket.drop(b.dataset.drop); }));
}

async function drawPush(alive) {
  const el = $("#push-body");
  if (!el) return;
  const iphone = /iPhone|iPad/.test(navigator.userAgent), home = matchMedia("(display-mode: standalone)").matches || navigator.standalone;
  if (window.pywebview || !window.isSecureContext) { if (!phoneLike()) $("#phone-block").hidden = true; return; }
  if (!("PushManager" in window) || !("Notification" in window)) {
    if (!phoneLike()) $("#phone-block").hidden = true;
    else el.innerHTML = `<p>${iphone && !home ? "For notifications, tap Share, then Add to Home Screen, and open Pulsar from there." : "This browser can't show notifications."}</p>`;
    return;
  }
  const s = await subscription().catch(() => null);
  const r = s && Notification.permission === "granted" ? await api(`/api/push?endpoint=${encodeURIComponent(s.endpoint)}`).catch(() => null) : null;
  if (!alive()) return;
  const on = new Set(r?.what ?? []);
  el.innerHTML = `<h3 class="setting-sub">Notifications on this device</h3>${KINDS.map(([k, n]) => `<label class="switch"><input type="checkbox" data-push="${k}" ${on.has(k) ? "checked" : ""}>${n}</label>`).join("")}
    ${on.size ? `<div class="settings-row"><button class="ghost small" data-test>Send a test</button></div>` : ""}`;
  $$("[data-push]", el).forEach((i) => i.addEventListener("change", async () => {
    $$("input", el).forEach((x) => (x.disabled = true));
    await attempt(() => notify($$("[data-push]:checked", el).map((x) => x.dataset.push)));
    drawPush(alive);
  }));
  $("[data-test]", el)?.addEventListener("click", async () => { if (await attempt(async () => post("/api/push/test", { endpoint: (await subscription()).endpoint }))) toast("Sent. It shows up in a moment."); });
}

async function drawSecure(alive, given) {
  const el = $("#secure-body");
  const s = given ?? await api("/api/secure").catch(() => null);
  if (!el || !s || !alive()) return;
  const why = "Phones only allow saving songs, notifications and the microphone on a secure link.";
  if (!s.here) {
    el.innerHTML = window.isSecureContext ? `<p>You're on the secure link. Everything the phone allows works here.</p>`
      : s.url ? `<p>${why} Yours is ready:</p><div class="settings-row"><a class="pill" href="${esc(s.url)}/${esc(kit.tokenQuery())}#/settings/devices">Open the secure link</a></div><p class="setting-sub">Tailscale has to be on, on this phone. Then add that page to your Home Screen and remove the old icon.</p>`
      : `<p>${why} Turn it on in Pulsar on your PC, under Settings.</p>`;
    return;
  }
  el.innerHTML = `<p>${why} Tailscale makes one for this PC. Only devices signed in to your own Tailscale can open it.</p>
    ${!s.shared ? `<p class="setting-sub">Turn on "Use Pulsar on other devices" first.</p>` : s.tailscale ? `<label class="switch"><input type="checkbox" id="set-secure" ${s.url ? "checked" : ""}>Secure link</label>`
      : `<div class="settings-row"><a class="pill" href="https://tailscale.com/download" target="_blank" rel="noopener">Get Tailscale</a><button class="ghost" data-look>I have it now</button></div><p class="setting-sub">Install it on this PC and on your phone, and sign in with the same account. It's free for yourself.</p>`}
    ${s.error ? `<p role="alert">${esc(s.error)}</p>${s.fix ? `<div class="settings-row"><a class="ghost small" href="${esc(s.fix)}" target="_blank" rel="noopener">Open that page</a></div>` : ""}` : ""}
    ${s.url ? `<p class="setting-sub">The QR code above now opens <code>${esc(s.url)}</code>. Scan it again on your phone, add the page to your Home Screen, and remove the old icon.</p>` : ""}`;
  $("[data-look]", el)?.addEventListener("click", () => drawSecure(alive));
  $("#set-secure", el)?.addEventListener("change", async (e) => {
    e.target.disabled = true;
    const r = await attempt(() => api("/api/secure", { method: "PUT", body: { on: e.target.checked } }));
    if (!alive()) return;
    drawSecure(alive, r);
    const qr = $("#share-block .pair img");
    if (r && qr) qr.src = `/api/settings/pair.svg?${Date.now()}`;
  });
}
export function wireSettings(alive) {
  drawSecure(alive);
  drawSaved();
  drawPush(alive);
}

export function init(k) {
  kit = k;
  if (pocket.can()) setTimeout(() => pocket.catchUp(tracksOf, (list) => post("/api/pocket/played", list)), 5000);
  navigator.serviceWorker?.addEventListener("message", (e) => { if (e.data?.go) location.hash = e.data.go; });
}

/** Pulsar didn't answer when it opened: on to the saved songs, if there are any. */
export async function away() {
  if (!pocket.can() && !phoneLike()) return false;
  await pocket.open().catch(() => {});
  if (!Object.keys(pocket.book.songs).length) return false;
  location.replace("pocket.html");
  return true;
}
