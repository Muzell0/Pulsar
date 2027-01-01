// Talking to the Pulsar server: JSON calls, the live event stream, auth.

import { tidyIn, tidyOut } from "./titles.js";

const TOKEN_KEY = "pulsar.token";
const CLIENT_KEY = "pulsar.client";
const NAME_KEY = "pulsar.deviceName";

// A token in the URL (?token=...) is saved once, then removed from the address bar.
(() => {
  const url = new URL(location.href);
  const t = url.searchParams.get("token");
  if (t) localStorage.setItem(TOKEN_KEY, t);
  if (t || url.searchParams.has("v")) {  // ?v: sw.js reopened the window after an update
    url.searchParams.delete("token");
    url.searchParams.delete("v");
    history.replaceState(null, "", url);
  }
})();

export const getToken = () => localStorage.getItem(TOKEN_KEY) || "";

// iPhone home-screen apps don't share Safari's storage, so the icon has to open
// Pulsar with the token in its address. Point the manifest at a copy that does.
(() => {
  const t = getToken();
  const link = document.querySelector('link[rel="manifest"]');
  if (t && link) link.href = `manifest.webmanifest?token=${encodeURIComponent(t)}`;
})();
export const setToken = (t) => localStorage.setItem(TOKEN_KEY, t);

/** ?preview: Home drawn small to show a design. It watches and never plays (dress.js). */
export const preview = new URLSearchParams(location.search).get("preview");

// One id per tab (sessionStorage survives reloads but not duplicating the tab state across tabs).
export const clientId = (() => {
  if (preview) return `preview-${Math.random().toString(36).slice(2)}`;  // not this tab's: that one may be the speaker
  let id = sessionStorage.getItem(CLIENT_KEY);
  if (!id) {
    id = crypto.randomUUID ? crypto.randomUUID() : String(Math.random()).slice(2);
    sessionStorage.setItem(CLIENT_KEY, id);
  }
  return id;
})();

export const deviceName = (() => {
  // The desktop app opens Pulsar with ?device=<name>; remember it.
  const url = new URL(location.href);
  const given = url.searchParams.get("device");
  if (given) {
    localStorage.setItem(NAME_KEY, given);
    url.searchParams.delete("device");
    history.replaceState(null, "", url);
  }
  const saved = localStorage.getItem(NAME_KEY);
  if (saved) return saved;
  const ua = navigator.userAgent;
  if (/iPhone/.test(ua)) return "iPhone";
  if (/iPad/.test(ua)) return "iPad";
  if (/Android/.test(ua)) return "Android phone";
  if (/Windows/.test(ua)) return "Windows PC";
  if (/Mac OS X/.test(ua)) return "Mac";
  if (/Linux/.test(ua)) return "Linux PC";
  return "Browser";
})();

export class ApiError extends Error {}

let answered = null;
/** trace.js hears how every request went: (method, path, status or 0, ms, words). */
export const onAnswer = (fn) => { answered = fn; };

/** An answer index.html already asked for, once, and only while the page is opening. */
function early(path) {
  const e = globalThis.early, got = e?.[path];
  if (!got) return null;
  delete e[path];
  return Date.now() - e.at < 8000 ? got : null;
}

export async function api(path, { method = "GET", body, form } = {}) {
  const headers = { "X-Pulsar-Client": clientId };
  const token = getToken();
  if (token) headers["X-Pulsar-Token"] = token;
  if (!form && method !== "GET") headers["Content-Type"] = "application/json";
  const payload = form ?? (body === undefined ? undefined : JSON.stringify(body, tidyOut));
  const began = performance.now(), said = (status, words = "") => answered?.(method, path, status, Math.round(performance.now() - began), words);
  let res;
  try { res = await ((method === "GET" && early(path)) || fetch(path, { method, headers, body: payload })); } catch (e) { said(0); throw e; }
  if (res.status === 401) {
    window.dispatchEvent(new Event("pulsar:locked"));
    throw new ApiError("Pulsar is locked. Enter the token to continue.");
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const detail = typeof data.detail === "string" ? data.detail : `Request failed (${res.status})`;
    said(res.status, detail);
    throw new ApiError(detail);
  }
  said(res.status);
  return tidyIn(data);
}

export const post = (path, body) => api(path, { method: "POST", body });

// Data saver: smaller audio from YouTube, always or only away from home. Each device decides for itself.
const SAVER = "pulsar.saver";
export const saver = () => { try { return localStorage.getItem(SAVER) || ""; } catch { return ""; } };
export const setSaver = (v) => { try { localStorage.setItem(SAVER, v); } catch { /* private window */ } };
const FAR = /\.ts\.net$|^100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7])\./;  // an address that also works from anywhere, so it says nothing about where you are
let near = false, asked = -1e9;
/** The PC can tell whether this phone comes in over your own network. Asked again now and then: you may have left. */
export async function findHome() {
  if (!FAR.test(location.hostname) || Date.now() - asked < 60000) return;
  asked = Date.now();
  near = (await api("/api/secure/near").catch(() => null))?.home === true;
}
/** Mobile data, or Pulsar's secure address from outside: not at home. */
export function away() {
  const on = navigator.connection?.type;  // Android says; iPhones don't
  return on === "cellular" || (!["wifi", "ethernet"].includes(on) && FAR.test(location.hostname) && !near);
}
const SMALL = /iP(hone|ad|od)|Macintosh(?!.*Chrome)/.test(globalThis.navigator?.userAgent ?? "") ? "aac" : "opus";  // Safari can't play the other one

export function streamUrl(trackId, { whole = false } = {}) {
  // whole: the complete file (seekable), even if it means waiting for the download to finish
  if (saver() === "away") findHome();  // for the next song
  const t = getToken();
  const q = [t ? `token=${encodeURIComponent(t)}` : "", whole ? "whole=1" : "", saver() === "always" || (saver() && away()) ? `small=${SMALL}` : ""].filter(Boolean).join("&");
  return `/api/stream/${encodeURIComponent(trackId)}` + (q ? `?${q}` : "");
}

// Live updates. EventSource reconnects on its own after drops.
export function connectEvents(onMessage, onStatus) {
  const params = new URLSearchParams({ client: clientId, name: deviceName });
  const t = getToken();
  if (t) params.set("token", t);
  if (preview) params.set("watch", "1");
  const es = new EventSource(`/api/events?${params}`);
  es.onmessage = (e) => onMessage(tidyIn(JSON.parse(e.data)));
  es.onopen = () => onStatus?.(true);
  es.onerror = () => onStatus?.(false);
  return es;
}
