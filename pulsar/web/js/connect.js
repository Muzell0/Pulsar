// "Playing on ...": where the music is, and controlling it from here. Every open Pulsar controls the
// same player, so the buttons, the volume and the queue act on whichever device is making the sound.

import * as around from "./around.js";
import * as speakers from "./speakers.js";
import { $, esc, artists, art, toast } from "./ui.js";

let kit;  // { state, clientId, playOn, setVolume, canSetVolume, control } from main.js
const box = document.createElement("dialog");
box.className = "account connect";
box.setAttribute("aria-label", "Connect to a device");
document.body.append(box);

const icon = (name) => (/iphone|ipad|android|phone/i.test(name) ? "i-phone" : "i-desktop");
/** The device making the sound when it isn't this one: { name, app } or null. */
export function elsewhere(s, clientId) {
  if (s?.external) return { name: s.external_label || "Spotify", app: true };
  return s?.output && s.output.id !== clientId ? { name: s.output.name, app: false } : null;
}

function draw() {
  const s = kit.state();
  if (!s) return;
  const away = elsewhere(s, kit.clientId), t = s.current, out = s.output;
  const others = (s.clients ?? []).filter((c) => away?.app || c.id !== out?.id);
  const next = (s.queue ?? []).slice(s.index + 1, s.index + 4);
  const volume = $("input[type=range]", box);
  if (volume && document.activeElement === volume && volume.matches(":active")) return;  // not while it's being dragged
  box.innerHTML = `<header class="connect-now"><span class="connect-dev"><svg aria-hidden="true"><use href="#${icon(away?.name ?? out?.name ?? "")}"/></svg></span>
      <span><small>${!out && !away ? "Nothing is making sound" : s.playing ? "Playing on" : "Paused on"}</small><b>${away ? esc(away.name) : out ? "This device" : "Pick a device"}</b></span>
      <button class="icon-btn" data-close aria-label="Close"><svg><use href="#i-x"/></svg></button></header>
    ${t ? `<div class="connect-song">${t.cover ? `<img src="${esc(art(t.cover))}" alt="" referrerpolicy="no-referrer">` : ""}<span><b>${esc(t.title)}</b><small>${esc(artists(t))}</small></span>
      <button class="icon-btn" data-do="prev" aria-label="Previous"><svg><use href="#i-prev"/></svg></button>
      <button class="play-btn" data-do="play" aria-label="${s.playing ? "Pause" : "Play"}"><svg><use href="#${s.playing ? "i-pause" : "i-play"}"/></svg></button>
      <button class="icon-btn" data-do="next" aria-label="Next"><svg><use href="#i-next"/></svg></button></div>` : ""}
    ${out && (away || kit.canSetVolume) ? `<label class="connect-vol"><svg aria-hidden="true"><use href="#i-volume"/></svg><input type="range" min="0" max="1" step="0.01" value="${s.volume}" style="--fill:${s.volume * 100}%" aria-label="Volume on ${away ? esc(away.name) : "this device"}"></label>` : ""}
    ${others.length ? `<h3>${out || away ? "Move it to" : "Play on"}</h3>${others.map((c) => `<button class="connect-row" data-device="${esc(c.id)}"><svg aria-hidden="true"><use href="#${icon(c.name)}"/></svg><span>${c.id === kit.clientId ? "This device" : esc(c.name)}</span></button>`).join("")}`
      : `<p class="fine">Open Pulsar on your phone or another PC and it shows up here.</p>`}
    ${around.rows()}
    ${out && !away ? speakers.rows() : ""}
    ${next.length ? `<h3>Next up <a href="#/now" data-close>Open the queue</a></h3>${next.map((q) => `<div class="connect-next"><b>${esc(q.title)}</b><small>${esc(artists(q))}</small></div>`).join("")}` : ""}`;
}

export const redraw = () => { if (box.open) draw(); };
export function open() {
  box.dataset.style = matchMedia("(min-width: 721px)").matches ? "corner" : "sheet";
  draw();
  if (!box.open) { box.showModal(); around.opened(redraw); }
}

export function init(k) {
  kit = k;
  box.addEventListener("click", async (e) => {
    const b = e.target.closest("button");
    if (b?.matches("[data-cast],[data-cast-look],[data-cast-add]")) { if (await around.click(b) === true) box.close(); return; }
    if (b?.dataset.speakers !== undefined || b?.dataset.speaker !== undefined) return void speakers.click(b);
    if (b?.dataset.do) return void kit.control(b.dataset.do);
    if (b?.dataset.device) { kit.playOn(b.dataset.device); return box.close(); }
    if (e.target === box || e.target.closest("[data-close]")) box.close();
  });
  box.addEventListener("input", (e) => { e.target.style.setProperty("--fill", `${e.target.value * 100}%`); kit.setVolume(Number(e.target.value)); });
}

let greeted = false;
/** Every time the player changes. The first time, say so if music is already playing somewhere else. */
export function update(s) {
  const away = elsewhere(s, kit.clientId), strip = $("#device-strip");
  strip.hidden = !away;
  const words = away ? `${away.app ? "Playing in" : "Playing on"} ${away.name}` : "";
  if (strip.dataset.words !== words) {
    strip.dataset.words = words;
    strip.innerHTML = away ? `<svg aria-hidden="true"><use href="#${icon(away.name)}"/></svg><span>${esc(words)}</span>` : "";
  }
  document.documentElement.toggleAttribute("data-elsewhere", !!away && !!s.current);
  if (box.open) draw();
  if (greeted) return;
  greeted = true;
  if (away && !away.app && s.playing && s.current) toast(`${s.current.title} is playing on ${away.name}`, { action: "Play here", run: () => kit.playOn(kit.clientId) });
}
