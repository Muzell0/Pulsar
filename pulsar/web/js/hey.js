// "Hey Pulsar". The microphone is listened to right here; only when someone talks do those few seconds go to
// Pulsar on this same PC, where Whisper writes them down (pulsar/hey.py). Nothing is kept or sent out.

import { api } from "./api.js";
import { attempt, esc, toast } from "./ui.js";

const KEY = "pulsar.hey", RATE = 16000;
let ctx, on = false, mic = null, status = "", redraw = () => {};
const here = () => ["127.0.0.1", "localhost"].includes(location.hostname);
export const init = (k) => { ctx = k; try { if (here() && localStorage.getItem(KEY) === "1") start(true); } catch {} };

/** Finds talking in a stream of sound: feed(samples) gives a finished piece of speech, or null. */
export function finder(rate = RATE) {
  let floor = 0.004, talk = [], before = [], loud = 0, quiet = 0;
  const secs = (list) => list.reduce((n, b) => n + b.length, 0) / rate;
  return (block) => {
    let e = 0;
    for (const v of block) e += v * v;
    e = Math.sqrt(e / block.length);
    const dt = block.length / rate, speech = e > Math.max(0.008, floor * 3);
    if (!talk.length) {
      floor += (e - floor) * (e < floor ? 0.2 : 0.01);  // the room's own noise, music included
      before.push(block);
      while (secs(before) > 0.45) before.shift();
      loud = speech ? loud + dt : 0;
      if (loud > 0.09) { talk = before; before = []; quiet = 0; }
      return null;
    }
    talk.push(block);
    quiet = speech ? 0 : quiet + dt;
    const long = secs(talk);
    if (quiet < 0.65 && long < 7) return null;
    const got = new Float32Array(talk.reduce((n, b) => n + b.length, 0));
    let at = 0;
    for (const b of talk) { got.set(b, at); at += b.length; }
    if (long >= 7) floor = Math.max(floor, e * 0.5);  // it never stopped: that's noise, not a person
    talk = []; loud = 0;
    return long - quiet > 0.75 ? got : null;  // the bit from before it started is in there too
  };
}
export function wav(samples, rate = RATE) {
  const v = new DataView(new ArrayBuffer(44 + samples.length * 2)), text = (at, s) => [...s].forEach((c, i) => v.setUint8(at + i, c.charCodeAt(0)));
  text(0, "RIFF"); v.setUint32(4, 36 + samples.length * 2, true); text(8, "WAVEfmt "); v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
  v.setUint32(24, rate, true); v.setUint32(28, rate * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true); text(36, "data"); v.setUint32(40, samples.length * 2, true);
  samples.forEach((s, i) => v.setInt16(44 + i * 2, Math.max(-1, Math.min(1, s)) * 32767, true));
  return v.buffer;
}

function say(text) { status = text; redraw(); }
async function start(quietly = false) {
  if (mic) return true;
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 } });
    const ac = new AudioContext({ sampleRate: RATE }), src = ac.createMediaStreamSource(stream);
    const code = `registerProcessor("ear", class extends AudioWorkletProcessor { constructor() { super(); this.b = new Float32Array(1024); this.n = 0; }
      process([[x]]) { if (x) for (const v of x) { this.b[this.n++] = v; if (this.n === 1024) { this.port.postMessage(this.b); this.b = new Float32Array(1024); this.n = 0; } } return true; } })`;
    const url = URL.createObjectURL(new Blob([code], { type: "text/javascript" }));
    await ac.audioWorklet.addModule(url);
    URL.revokeObjectURL(url);
    const ear = new AudioWorkletNode(ac, "ear", { numberOfOutputs: 0 }), find = finder();
    src.connect(ear);
    let busy = false;
    ear.port.onmessage = async (e) => {
      const got = find(e.data);
      if (!got || busy) return;
      busy = true;
      try { await ask(got); } finally { busy = false; }
    };
    stream.getTracks()[0].onended = () => stop("The microphone was unplugged");
    mic = { stream, ac };
    on = true;
    say("Listening");
    return true;
  } catch (e) {
    on = false;
    say(e.name === "NotAllowedError" ? "Pulsar isn't allowed to use the microphone. Windows asks about that under Privacy, Microphone." : "No microphone was found");
    if (!quietly) toast(status);
    return false;
  }
}
function stop(why = "") {
  mic?.stream.getTracks().forEach((t) => { t.onended = null; t.stop(); });
  mic?.ac.close();
  mic = null; on = false;
  say(why);
}
let again;
async function ask(samples) {
  const r = await api("/api/hey/heard", { method: "POST", form: new Blob([wav(samples)], { type: "audio/wav" }) }).catch(() => null);
  if (!r?.heard) return;
  clearTimeout(again);
  ctx.duck(!!r.waiting);
  if (r.waiting) again = setTimeout(() => ctx.duck(false), 8000);
  chime(r.waiting ? [660, 880] : r.ok ? [880, 1175] : [440, 330]);
  toast(r.waiting ? "I'm listening" : r.ok ? r.text : `"${r.asked}": ${r.text}`);
}
function chime(notes) {
  const ac = mic?.ac;
  if (!ac) return;
  notes.forEach((f, i) => {
    const o = ac.createOscillator(), g = ac.createGain(), at = ac.currentTime + i * 0.11;
    o.frequency.value = f; o.connect(g).connect(ac.destination);
    g.gain.setValueAtTime(0, at); g.gain.linearRampToValueAtTime(0.12, at + 0.015); g.gain.exponentialRampToValueAtTime(0.0001, at + 0.22);
    o.start(at); o.stop(at + 0.24);
  });
}

export async function wireSettings(el, alive) {
  if (!el) return;
  if (!here()) { el.innerHTML = `<p>Turn this on at the PC that runs Pulsar.</p>`; return; }
  const s = await api("/api/hey").catch(() => null);
  if (!alive() || !s) return;
  let loading = false;
  redraw = () => {
    if (!el.isConnected) { redraw = () => {}; return; }
    el.innerHTML = `<p>Say "Hey Pulsar, skip this" or "Hey Pulsar, play my gym playlist" from across the room. The listening happens on this PC. Nothing you say is saved or sent anywhere.</p>
      ${s.installed ? `<label class="switch"><input type="checkbox"${on || loading ? " checked" : ""}${loading ? " disabled" : ""}>Listen for "Hey Pulsar"</label>
      <p class="setting-sub">${loading ? "Getting the listener ready. The first time it downloads about 145 MB." : status ? esc(status) : s.here ? "Works while Pulsar is open, and any time you talk it uses a little of your processor." : "The first time it downloads a listener, about 145 MB."}</p>` : `<p><b>This needs Whisper, which isn't installed.</b> Update Pulsar (or run install.bat again) to add it.</p>`}`;
  };
  el.onchange = async (e) => {
    if (!e.target.checked) { stop(); try { localStorage.removeItem(KEY); } catch {} return; }
    loading = true; redraw();
    const ok = await attempt(() => api("/api/hey/ready", { method: "POST" })) && await start();
    loading = false; redraw();
    if (ok) { try { localStorage.setItem(KEY, "1"); } catch {} }
  };
  redraw();
}
export const listening = () => on;
