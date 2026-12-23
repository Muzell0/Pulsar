// Around the house: TVs and speakers in "Connect to a device" (pulsar/speakers.py), Pulsar on a TV's own
// browser (tv.html), and lights that follow the music (pulsar/lights.py).

import { api, post } from "./api.js";
import { $, esc, toast, attempt, ask, copyText } from "./ui.js";

// ---------- TVs and speakers ----------
let found = null, looking = false, redraw = () => {};
const KIND = { cast: "Chromecast", sonos: "Sonos", upnp: "TV or speaker" };
async function look() {
  if (looking) return;
  looking = true;
  redraw();
  found = (await api("/api/speakers/look", { method: "POST" }).catch(() => null)) ?? found;
  looking = false;
  redraw();
}
/** The dialog opened: show the ones from last time at once, and look for new ones. */
export async function opened(draw) {
  redraw = draw;
  found ??= await api("/api/speakers").catch(() => null);
  redraw();
  if (found?.shared) look();
}
export function rows() {
  if (!found) return "";
  if (!found.shared) return `<h3>TVs and speakers</h3><p class="fine">To play on a Chromecast, Sonos or TV, turn on <a href="#/settings/devices" data-close>Use Pulsar on other devices</a> first. They fetch the music from this PC.</p>`;
  const list = found.speakers.filter((s) => s.id !== found.on);
  return `<h3>TVs and speakers</h3>${list.map((s) => `<button class="connect-row" data-cast="${esc(s.id)}"><svg aria-hidden="true"><use href="#${s.kind === "sonos" || /mini|audio|home|speaker|hub/i.test(s.model) ? "i-speaker" : "i-desktop"}"/></svg><span>${esc(s.name)}<small>${esc(s.model || KIND[s.kind])}</small></span></button>`).join("")}
    ${looking ? `<p class="fine" role="status">Looking around your network…</p>` : `<p class="fine">${list.length ? "" : "None found. Is it on, and on the same Wi-Fi? "}<button class="linkish" data-cast-look>Look again</button> or <button class="linkish" data-cast-add>type its address</button></p>`}`;
}
export async function click(b) {
  if (b.dataset.castLook !== undefined) return look();
  if (b.dataset.castAdd !== undefined) {
    const ip = await askAddress("Add a TV or speaker", "Its address on your network. You can find it in the app that came with it, or in your router.");
    const r = ip && await attempt(() => post("/api/speakers/add", { ip }));
    if (r) { found = r; toast("Added"); redraw(); }
    return;
  }
  const s = found.speakers.find((x) => x.id === b.dataset.cast);
  b.disabled = true;
  toast(`Connecting to ${s.name}…`);
  const r = await attempt(() => post("/api/speakers/play", { id: s.id }));
  if (r) found = r;
  redraw();
  return !!r;
}
export function onSpeaker(msg) { toast(msg.text); api("/api/speakers").then((r) => { found = r; redraw(); }).catch(() => {}); }

const askAddress = (title, text) => ask({ title, text, ok: "Add", placeholder: "192.168.1.40" });

// ---------- the settings ----------
export const settingsHTML = (st) => `<section class="block" id="tv-block"><h2>Pulsar on your TV</h2>
    ${st.share && st.addresses?.length ? `<p>Open the TV's web browser and go to <button type="button" class="ghost small" data-tv-link>${esc(st.addresses.at(-1))}:${st.port}/tv</button>. It asks for the 6 numbers above, once. After that the arrows and OK on the remote do everything, and the sound can come from the TV.</p>`
      : `<p>With "Use Pulsar on other devices" on, a TV with a web browser shows the cover and lyrics across the whole screen, works with its own remote, and can play the sound.</p>`}
    <p class="setting-sub">For a Chromecast, Sonos or other speaker, use the device button in the player.</p></section>
  <section class="block" id="lights-block"><h2>Lights that follow the music</h2><div id="lights-body"></div></section>`;

export async function wireSettings(main, st, alive) {
  $("[data-tv-link]", main)?.addEventListener("click", (e) => copyText(`http://${e.currentTarget.textContent}`, "Address copied"));
  const el = $("#lights-body", main);
  if (!el) return;
  let s = await api("/api/lights").catch(() => null), busy = "";
  if (!s || !alive()) return;
  const have = () => s.bridges.length + s.strips.length > 0;
  const draw = () => {
    if (!alive()) return;
    const waiting = s.found.filter((f) => !f.ready);
    el.innerHTML = `<p>Philips Hue lights and LED strips running WLED take the colors of the cover. It all stays on your own network.</p>
      ${have() ? `<label class="switch"><input type="checkbox" data-l="on" ${s.on ? "checked" : ""}>Follow the music</label>
        <div class="chips flat">${[["calm", "Slow and calm"], ["beat", "With the beat"]].map(([k, n]) => `<button class="chip" data-style="${k}" aria-pressed="${s.style === k}">${n}</button>`).join("")}</div>
        <label class="light-bright">Brightness <input type="range" min="0.05" max="1" step="0.05" value="${s.bright}" data-l="bright" style="--fill:${s.bright * 100}%"></label>
        ${s.rooms.length ? `<p class="setting-sub">Rooms</p><div class="chips flat">${s.rooms.map((r) => `<button class="chip" data-room="${esc(r.id)}" aria-pressed="${r.on}">${esc(r.name)}</button>`).join("")}</div>` : ""}
        ${[...s.bridges.map((ip) => [ip, "Hue bridge"]), ...s.strips.map((x) => [x.ip, x.name])].map(([ip, n]) => `<div class="light-row"><span>${esc(n)} <small>${esc(ip)}</small></span><button class="ghost small" data-forget="${esc(ip)}">Remove</button></div>`).join("")}` : ""}
      ${waiting.map((f) => `<div class="light-row"><span>${esc(f.name)} <small>${f.kind === "hue" ? "Press the round button on the bridge, then Connect" : "LED strip"}</small></span><button class="pill small" data-add="${esc(f.ip)}">Connect</button></div>`).join("")}
      <div class="settings-row"><button class="${have() ? "ghost" : "pill"}" data-look ${busy ? "disabled" : ""}>${busy || (have() ? "Look for more lights" : "Find my lights")}</button><button class="ghost" data-type>Type an address</button></div>
      ${s.looked && !s.found.length ? `<p class="setting-sub">Nothing answered. Other lights, like Govee or LIFX, don't work with this yet.</p>` : ""}`;
  };
  const save = async (changes) => { const r = await attempt(() => api("/api/lights", { method: "PUT", body: changes })); if (r) s = { ...r, looked: s.looked }; draw(); };
  const add = async (ip) => { const r = await attempt(() => post("/api/lights/add", { ip })); if (r) { s = r; toast("Connected"); if (!s.on) return save({ on: true }); } draw(); };
  el.addEventListener("click", async (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.style) save({ style: b.dataset.style });
    if (b.dataset.room) save({ rooms: s.rooms.filter((r) => (r.id === b.dataset.room ? !r.on : r.on)).map((r) => r.id) });
    if (b.dataset.add) add(b.dataset.add);
    if (b.dataset.forget) { const r = await attempt(() => post("/api/lights/forget", { ip: b.dataset.forget })); if (r) s = r; draw(); }
    if (b.dataset.look !== undefined) { busy = "Looking…"; draw(); const r = await attempt(() => post("/api/lights/look")); busy = ""; if (r) s = { ...r, looked: true }; draw(); }
    if (b.dataset.type !== undefined) { const ip = await askAddress("Add lights", "The address of your Hue bridge or WLED strip. For a Hue bridge, press its round button first."); if (ip) add(ip); }
  });
  el.addEventListener("change", (e) => { if (e.target.dataset.l === "on") save({ on: e.target.checked }); if (e.target.dataset.l === "bright") save({ bright: Number(e.target.value) }); });
  el.addEventListener("input", (e) => { if (e.target.dataset.l === "bright") e.target.style.setProperty("--fill", `${e.target.value * 100}%`); });
  draw();
}
