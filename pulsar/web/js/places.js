// Where you were (#/places): the songs of each place you've been. Off until you turn it on, and it stays on
// your PC. A device says where it is while it's the speaker, or you pick a place by hand.

import { api, post } from "./api.js";
import * as store from "./store.js";
import { $, $$, ask, artists, attempt, confirmBox, coverHTML, esc, openMenu, plural, toast } from "./ui.js";

let ctx;
const SEND = "pulsar.where", EVERY = 10 * 60 * 1000;
const sends = () => { try { return localStorage.getItem(SEND) === "1"; } catch { return false; } };
const canAsk = () => isSecureContext && "geolocation" in navigator;
const send = () => new Promise((done) => navigator.geolocation.getCurrentPosition(
  (p) => done(post("/api/places/here", { lat: p.coords.latitude, lon: p.coords.longitude }).catch(() => null)), () => done(null), { maximumAge: 300000, timeout: 20000 }));
export function init(k) {
  ctx = k;
  setInterval(() => { if (sends() && canAsk() && ctx.speaker()) send(); }, EVERY);
  setTimeout(() => { if (sends() && canAsk() && ctx.speaker()) send(); }, 5000);
}

/** Places as stars on a sky the shape of where you've been. No map service, so nobody learns where you go. */
export function sky(places) {
  const p = places.filter((x) => x.lat != null);
  if (!p.length) return [];
  const mid = p.reduce((s, x) => s + x.lat, 0) / p.length, k = Math.cos((mid * Math.PI) / 180);
  const xs = p.map((x) => x.lon * k), ys = p.map((x) => -x.lat), x0 = Math.min(...xs), y0 = Math.min(...ys);
  const span = Math.max(Math.max(...xs) - x0, Math.max(...ys) - y0) || 1, w = (Math.max(...xs) - x0) / span, h = (Math.max(...ys) - y0) / span;
  const most = Math.max(1, ...p.map((x) => x.plays));
  const out = p.map((x, i) => ({ id: x.id, plays: x.plays, x: 50 + ((xs[i] - x0) / span - w / 2) * 80, y: 50 + ((ys[i] - y0) / span - h / 2) * 72, size: 10 + Math.sqrt(x.plays / most) * 26 }));
  // Of places close together, only the most played one keeps its name showing. The others say it when touched.
  const shown = [];
  for (const s of [...out].sort((a, b) => b.plays - a.plays)) { s.label = !shown.some((o) => Math.abs(o.x - s.x) < 16 && Math.abs(o.y - s.y) < 12); if (s.label) shown.push(s); }
  return out;
}
const nameOf = (p) => p.name || "A place without a name";

export async function page(main, alive) {
  let open = null;
  const draw = async () => {
    const d = await api("/api/places");
    if (!alive()) return;
    const here = d.places.find((p) => p.here), dots = sky(d.places), by = Object.fromEntries(d.places.map((p) => [p.id, p]));
    open = d.places.find((p) => p.id === open)?.id ?? d.places.find((p) => p.plays)?.id ?? null;
    const o = by[open];
    if (o) store.absorb(o.tracks);
    main.innerHTML = `<div class="page places-page"><h1 class="page-title">Where you were</h1>
      <p class="lede">Every song remembers the place it played in, so you can hear a trip again. It stays on your PC.</p>
      <div class="place-switches"><label class="switch"><input type="checkbox" data-on ${d.on ? "checked" : ""}>Remember where songs play</label>${d.on && canAsk() ? `<label class="switch"><input type="checkbox" data-send ${sends() ? "checked" : ""}>Use this device's location while it plays</label>` : ""}</div>
      ${d.on ? `${canAsk() ? "" : `<p class="setting-sub">Your browser only shares a location over a secure address. Until this device has one, say where you are here.</p>`}
      <div class="settings-row"><b>${here ? `You're at ${esc(nameOf(here))}` : "Where are you now?"}</b><button class="ghost small" data-pick aria-haspopup="menu">${here ? "Somewhere else" : "Pick a place"}</button></div>` : ""}
      ${dots.length > 1 ? `<div class="sky">${dots.map((s) => `<button data-place="${s.id}" class="${s.id === open ? "on" : ""}${s.label ? "" : " shy"}" style="left:${s.x}%;top:${s.y}%;--d:${s.size}px" aria-label="${esc(nameOf(by[s.id]))}"><i></i><span>${esc(by[s.id].name)}</span></button>`).join("")}</div>` : ""}
      <div class="chips flat">${d.places.map((p) => `<button class="chip" data-place="${p.id}" aria-pressed="${p.id === open}">${esc(nameOf(p))} <small>${p.plays}</small></button>`).join("")}</div>
      ${o ? `<div class="settings-row place-head"><h2 class="shelf-title">${esc(nameOf(o))}</h2><button class="ghost small" data-more aria-haspopup="menu">Change</button></div><p class="page-sub">${plural(o.plays, "play")}${o.last ? `, last on ${new Date(o.last * 1000).toLocaleDateString(undefined, { month: "long", day: "numeric", year: "numeric" })}` : ""}</p>
        ${o.tracks.length ? `<div class="settings-row"><button class="pill" data-play-all>Play this place</button></div><ol class="look-rows">${o.tracks.map((t, i) => `<li><button data-i="${i}">${coverHTML(t.cover)}<span><b>${esc(t.title)}</b><small>${esc(artists(t))}</small></span><em>${plural(t.plays, "play")}</em></button></li>`).join("")}</ol>` : ""}`
        : d.on ? `<p class="empty" style="padding-left:0">Play something and this place shows up.</p>` : ""}</div>`;
    main.onchange = async (e) => {
      if (e.target.matches("[data-on]") && await attempt(() => api("/api/places", { method: "PUT", body: { on: e.target.checked } }))) draw();
      if (e.target.matches("[data-send]")) {
        const on = e.target.checked;
        if (on && !(await send())) { toast("This device didn't share where it is"); return draw(); }
        localStorage.setItem(SEND, on ? "1" : "0");
        draw();
      }
    };
    main.onclick = async (e) => {
      const p = e.target.closest("[data-place]"), i = e.target.closest("[data-i]");
      if (p) { open = p.dataset.place; draw(); }
      else if (i || e.target.closest("[data-play-all]")) ctx.play(o.tracks, i ? Number(i.dataset.i) : 0, { shuffle: false, source: { href: "#/places", title: nameOf(o), kind: "Place" } });
      else if (e.target.closest("[data-pick]")) {
        const at = async (name) => { if (name && await attempt(() => post("/api/places/pick", { name }))) { toast(`You're at ${name}`); draw(); } };
        openMenu(e.target.closest("[data-pick]"), [...d.places.filter((x) => x.name).slice(0, 12).map((x) => ({ text: x.name, checked: x.here, run: () => at(x.name) })), { sep: true },
          { text: "Another place", icon: "i-plus", run: async () => at((await ask({ title: "Where are you?", placeholder: "The gym, Grandma's, the lake", ok: "I'm here" }))?.trim()) },
          ...(here ? [{ text: "Nowhere special", icon: "i-x", run: async () => { await attempt(() => api("/api/places/pick", { method: "DELETE" })); draw(); } }] : [])]);
      } else if (e.target.closest("[data-more]")) openMenu(e.target.closest("[data-more]"), [
        { text: "Name it", icon: "i-tag", run: async () => { const n = (await ask({ title: "What's this place called?", value: o.name }))?.trim(); if (n && await attempt(() => api(`/api/places/${o.id}`, { method: "PUT", body: { name: n } }))) draw(); } },
        { text: "Forget this place", icon: "i-trash", run: async () => { if (await confirmBox("Forget this place?", "The songs stay in your history. Where they played is gone.", "Forget it") && await attempt(() => api(`/api/places/${o.id}`, { method: "DELETE" }))) draw(); } }]);
    };
  };
  await draw();
}
