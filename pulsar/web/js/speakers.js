// Which speaker or headphones Pulsar uses on this PC (inside "Connect to a device"), so your music can be in
// your headphones while a game plays on the speakers. And quieter music during a call (pulsar/calls.py).

import { api, post } from "./api.js";
import { esc, toast } from "./ui.js";

const KEY = "pulsar.speaker";
let kit, found = null, asked = false;   // kit: { engine, state, mine }
export const can = () => "setSinkId" in (globalThis.AudioContext?.prototype ?? {}) && !!navigator.mediaDevices?.enumerateDevices;
const saved = () => { try { return JSON.parse(localStorage.getItem(KEY) || "null"); } catch { return null; } };

/** Speakers with a name. "default" and "communications" are doubles of a real one. */
export const named = (devices) => devices.filter((d) => d.kind === "audiooutput" && d.label && !["default", "communications", ""].includes(d.deviceId)).map((d) => ({ id: d.deviceId, name: d.label.replace(/\s*\([0-9a-f]{4}:[0-9a-f]{4}\)$/i, "") }));

/** Hears about headphones going in and out. The browser opens a helper program for this (the one for cameras),
 *  so only once you've picked a speaker or looked at the list. */
let following = false;
function follow() {
  if (following) return;
  following = true;
  navigator.mediaDevices.addEventListener?.("devicechange", async () => { await use(); await look(); kit.redraw(); });
}
async function look() {
  follow();
  found = named(await navigator.mediaDevices.enumerateDevices().catch(() => []));
  return found;
}
/** Uses the speaker you picked if it's plugged in, the PC's own choice if not. */
async function use() {
  const s = saved();
  if (!can() || !s) return;
  const all = await look(), there = all.find((d) => d.id === s.id) ?? all.find((d) => d.name === s.name);
  await kit.engine.useSpeaker(there?.id ?? "");
}

export function init(k) {
  kit = k;
  if (can()) {
    use();
  }
  if (["127.0.0.1", "localhost"].includes(location.hostname)) api("/api/pc/call").then(onCall).catch(() => {});
}

export function rows() {
  if (!can()) return "";
  if (!found) look().then(() => kit.redraw());
  const s = saved();
  if (!found?.length) return `<h3>Speaker on this device</h3>${asked ? `<p class="fine">Your browser didn't share its speakers. Allow the microphone for Pulsar and try again.</p>` : ""}
    <button class="connect-row" data-speakers><svg aria-hidden="true"><use href="#i-volume"/></svg><span>Pick a speaker or headphones</span></button>
    <p class="fine">It asks for your microphone first. That's the only way a browser shows speaker names. Pulsar turns it off again right away and never listens.</p>`;
  const row = (id, name, on) => `<button class="connect-row${on ? " on" : ""}" data-speaker="${esc(id)}" aria-pressed="${on}"><svg aria-hidden="true"><use href="#${on ? "i-check" : "i-volume"}"/></svg><span>${esc(name)}</span></button>`;
  const here = found.find((d) => d.id === s?.id) ?? found.find((d) => d.name === s?.name);
  return `<h3>Speaker on this device</h3>${row("", "The one your PC uses", !here)}${found.map((d) => row(d.id, d.name, d === here)).join("")}${s && !here ? `<p class="fine">${esc(s.name)} isn't plugged in. Pulsar goes back to it when it is.</p>` : ""}`;
}

export async function click(b) {
  if (b.dataset.speakers !== undefined) {
    asked = true;
    try { (await navigator.mediaDevices.getUserMedia({ audio: true })).getTracks().forEach((t) => t.stop()); } catch {}
    await look();
  } else {
    const d = found.find((x) => x.id === b.dataset.speaker);
    try {
      d ? localStorage.setItem(KEY, JSON.stringify(d)) : localStorage.removeItem(KEY);
      await kit.engine.useSpeaker(d?.id ?? "");
      toast(d ? `Pulsar plays on ${d.name}. Everything else stays where it was.` : "Pulsar follows your PC's speaker");
    } catch { toast("That speaker didn't answer"); }
  }
  kit.redraw();
}

// ---------- calls ----------
let paused = null;   // the song a call paused
export function onCall(m) {
  const s = kit.state(), mine = kit.mine() && ["127.0.0.1", "localhost"].includes(location.hostname);
  kit.engine.setQuiet(m.app && m.how === "lower" && mine ? 0.2 : 1);
  if (m.app && mine && s?.playing) {
    toast(m.how === "pause" ? `Paused for ${m.app}` : `Quieter for ${m.app}`);
    if (m.how === "pause") { paused = s.current?.id; post("/api/player/pause").catch(() => {}); }
  } else if (!m.app && paused) {
    if (s && !s.playing && s.current?.id === paused) post("/api/player/resume").catch(() => {});  // still where the call left it
    paused = null;
  }
}
