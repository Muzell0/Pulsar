// Sounds under the music (or on their own, to fall asleep to): rain, a fire, a café, waves and more, made on
// this device, so nothing is downloaded. They have their own volume and don't touch what's playing.

import { $, $$, esc, openDialog, toast } from "./ui.js";

const KEY = "pulsar.ambient", RATE = 32000, SECONDS = 24, JOIN = 2;
export const SOUNDS = [
  ["rain", "Rain"], ["storm", "Thunderstorm"], ["fire", "Fireplace"], ["cafe", "Café"], ["waves", "Waves"],
  ["night", "Summer night"], ["wind", "Wind"], ["brown", "Brown noise"], ["fan", "Fan"], ["train", "Night train"],
];
const kept = () => { try { return { level: 0.4, follow: false, ...JSON.parse(localStorage.getItem(KEY) || "{}") }; } catch { return { level: 0.4, follow: false }; } };
const keep = (x) => { try { localStorage.setItem(KEY, JSON.stringify({ ...kept(), ...x })); } catch { /* private window */ } };

// ---------- making them ----------
const rnd = (a, b) => a + Math.random() * (b - a);
/** One-pole filters: `low` keeps what's under hz, `high` what's over it. */
const low = (hz, rate) => { const k = 1 - Math.exp((-2 * Math.PI * hz) / rate); let y = 0; return (x) => (y += (x - y) * k); };
const high = (hz, rate) => { const l = low(hz, rate); return (x) => x - l(x); };
/** A slow, never-repeating rise and fall between 0 and 1. */
const drift = (slow, rate) => { let from = Math.random(), to = Math.random(), at = 0; const n = slow * rate; return () => { if (at >= n) { from = to; to = Math.random(); at = 0; } const t = at++ / n; return from + (to - from) * t * t * (3 - 2 * t); }; };
/** Short things that happen now and then: drops, crackles, cups. add(data, at) puts one in. */
const sprinkle = (d, rate, each, add) => { for (let at = rnd(0, 2 / each); at < d.length / rate - 1; at += -Math.log(1 - Math.random()) / each) add(d, Math.floor(at * rate)); };
const ping = (hz, long, loud, rate) => (d, at) => { for (let i = 0, n = Math.min(long * 5 * rate, d.length - at); i < n; i++) d[at + i] += Math.sin((i / rate) * hz * 6.283) * Math.exp(-i / (long * rate)) * loud; };

const MAKE = {
  brown(d) { let b = 0; for (let i = 0; i < d.length; i++) { b = (b + (Math.random() * 2 - 1) * 0.02) / 1.002; d[i] = b * 3; } },
  fan(d, r, c) { const a = low(420, r), b = low(900, r); for (let i = 0; i < d.length; i++) { const t = i / r; d[i] = a(b(Math.random() * 2 - 1)) * 2.6 * (1 + 0.07 * Math.sin(t * 6.283 * 7.5)) + Math.sin(t * 6.283 * 118 + c) * 0.012; } },
  rain(d, r) {
    const a = high(900, r), b = low(7000, r), body = low(500, r), g = drift(5, r);
    for (let i = 0; i < d.length; i++) { const w = Math.random() * 2 - 1; d[i] = (b(a(w)) * 0.16 + body(w) * 0.35) * (0.8 + 0.4 * g()); }
    sprinkle(d, r, 26, (x, at) => ping(rnd(1400, 4200), rnd(0.002, 0.007), rnd(0.02, 0.09), r)(x, at));
  },
  storm(d, r) {
    MAKE.rain(d, r);
    for (const at of [rnd(3, 7), rnd(13, 18)]) { const a = low(120, r), b = low(70, r); let g = 0; const n = Math.min(6.5 * r, d.length - at * r); for (let i = 0; i < n; i++) { const t = i / r; g += ((t < 0.25 ? 1 : Math.exp(-(t - 0.25) / 1.6) * (0.7 + 0.3 * Math.sin(t * 9))) - g) * 0.0008; d[Math.floor(at * r) + i] += (a(Math.random() * 2 - 1) * 2.4 + b(Math.random() * 2 - 1) * 4) * g; } }
  },
  fire(d, r) {
    const a = low(160, r), g = drift(1.2, r), h = high(1800, r);
    for (let i = 0; i < d.length; i++) { const w = Math.random() * 2 - 1; d[i] = a(w) * (1 + g()) * 1.1 + h(w) * 0.012; }
    sprinkle(d, r, 9, (x, at) => { const loud = rnd(0.05, 0.3) ** 1.2, long = rnd(0.001, 0.006) * r; for (let i = 0; i < long * 6 && at + i < x.length; i++) x[at + i] += (Math.random() * 2 - 1) * Math.exp(-i / long) * loud; });
    sprinkle(d, r, 0.5, (x, at) => { const long = 0.02 * r; for (let i = 0; i < long * 5 && at + i < x.length; i++) x[at + i] += (Math.random() * 2 - 1) * Math.exp(-i / long) * 0.3; });
  },
  waves(d, r) {
    const body = low(500, r), foam = high(1500, r), soft = low(5000, r);
    for (let i = 0; i < d.length; i++) { const t = (i / r / (SECONDS - JOIN)) * 3 % 1, up = t < 0.35 ? (t / 0.35) ** 2 : Math.exp(-(t - 0.35) * 4.2), w = Math.random() * 2 - 1; d[i] = body(w) * (0.35 + up * 1.1) + soft(foam(w)) * up ** 1.6 * 0.22; }
  },
  wind(d, r) { const g = drift(3.5, r); let a = 0, b = 0; for (let i = 0; i < d.length; i++) { const k = g(), f = 2 * Math.sin((Math.PI * (220 + 620 * k)) / r); b += f * (Math.random() * 2 - 1 - b * 0.35 - a); a += f * b; d[i] = a * (0.1 + 0.34 * k) * 0.8; } },
  night(d, r, c) {
    const a = low(300, r);
    for (let i = 0; i < d.length; i++) d[i] = a(Math.random() * 2 - 1) * 0.25;
    for (const [hz, every, loud, off] of [[4300, 0.62, 0.05, 0.1], [3900, 0.9, 0.035, 0.4], [4800, 1.3, 0.02, 0.7]]) {
      const side = c ? 1 - off * 0.7 : 0.4 + off * 0.6;
      for (let i = 0; i < d.length; i++) { const t = (i / r + off) % every; if (t < 0.24) { const p = (t / 0.06) % 1; d[i] += Math.sin((i / r) * hz * 6.283) * Math.sin(Math.PI * p) ** 2 * loud * side; } }
    }
  },
  train(d, r) {
    const a = low(240, r), b = low(90, r);
    for (let i = 0; i < d.length; i++) { const w = Math.random() * 2 - 1; d[i] = a(w) * 0.9 + b(w) * 1.8; }
    const every = (SECONDS - JOIN) / 13;
    for (let k = 0; k * every < SECONDS - 1; k++) for (const [off, loud] of [[0.05, 0.4], [0.2, 0.3], [0.62, 0.36], [0.77, 0.26]]) { const at = Math.floor((k * every + off) * r), f = low(420, r); for (let i = 0; i < 0.12 * r && at + i < d.length; i++) d[at + i] += f(Math.random() * 2 - 1) * Math.exp(-i / (0.025 * r)) * loud * 3; }
  },
  cafe(d, r) {
    const room = low(260, r);
    for (let i = 0; i < d.length; i++) d[i] = room(Math.random() * 2 - 1) * 0.35;
    for (let v = 0; v < 13; v++) {  // people: a buzz at a voice's pitch, opened and closed like syllables, too many to follow
      const pitch = rnd(95, 220), loud = rnd(0.02, 0.055), far = low(rnd(700, 1700), r), warm = high(180, r), talks = drift(rnd(1.5, 4), r);
      let phase = 0, open = 0, want = 0, left = 0, bend = 1, form = 0, f2 = 0;
      for (let i = 0; i < d.length; i++) {
        if (left-- <= 0) { left = rnd(0.07, 0.24) * r; want = Math.random() < 0.22 ? 0 : rnd(0.4, 1); bend = rnd(0.85, 1.2); }
        open += (want - open) * 0.0011;
        phase = (phase + (pitch * bend) / r) % 1;
        const buzz = (phase * 2 - 1) * 0.6 + (Math.random() * 2 - 1) * 0.25, k = 0.05 + 0.1 * open;
        f2 += k * (buzz - form - f2 * 0.3); form += k * f2;
        d[i] += warm(far(form)) * open * loud * (talks() > 0.4 ? 1 : 0.15) * 2.2;
      }
    }
    sprinkle(d, r, 0.55, (x, at) => { const hz = rnd(2100, 4600), loud = rnd(0.01, 0.04); ping(hz, 0.05, loud, r)(x, at); ping(hz * 1.52, 0.03, loud * 0.7, r)(x, at); });
  },
};
/** The two sides of a sound that loops: its end fades into its beginning, so there's no seam. */
export function make(id, rate = RATE, seconds = SECONDS) {
  return [0, 1].map((c) => {
    const d = new Float32Array(rate * seconds), n = rate * JOIN;
    MAKE[id](d, rate, c);
    const out = d.slice(0, d.length - n);
    for (let i = 0; i < n; i++) { const t = (i / n) * Math.PI / 2; out[i] = d[i] * Math.sin(t) + d[out.length + i] * Math.cos(t); }
    let top = 0;
    for (const x of out) top = Math.max(top, Math.abs(x));
    const g = Math.min(1.6, 0.9 / (top || 1));
    for (let i = 0; i < out.length; i++) out[i] *= g;
    return out;
  });
}
/** For iPhones: a sound file, because Safari stops Web Audio when the screen locks. The volume has to be baked in. */
function wav([l, r], level) {
  const b = new DataView(new ArrayBuffer(44 + l.length * 4)), s = (at, x) => [...x].forEach((c, i) => b.setUint8(at + i, c.charCodeAt(0)));
  s(0, "RIFF"); b.setUint32(4, 36 + l.length * 4, true); s(8, "WAVEfmt "); b.setUint32(16, 16, true); b.setUint16(20, 1, true); b.setUint16(22, 2, true);
  b.setUint32(24, RATE, true); b.setUint32(28, RATE * 4, true); b.setUint16(32, 4, true); b.setUint16(34, 16, true); s(36, "data"); b.setUint32(40, l.length * 4, true);
  for (let i = 0; i < l.length; i++) { b.setInt16(44 + i * 4, Math.max(-1, Math.min(1, l[i] * level)) * 32767, true); b.setInt16(46 + i * 4, Math.max(-1, Math.min(1, r[i] * level)) * 32767, true); }
  return URL.createObjectURL(new Blob([b.buffer], { type: "audio/wav" }));
}

// ---------- playing them ----------
const ios = /iP(hone|ad|od)/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
let ctx = null, on = null, sides = null, ends = 0, long = 0, timer = 0, musicOn = true;
export const playing = () => on?.id ?? null;
const wanted = () => (kept().follow && !musicOn ? 0 : kept().level ** 1.5) * fade();
/** The last third of the timer goes slowly to nothing. */
const fade = () => { if (!ends) return 1; const left = (ends - Date.now()) / 1000; return Math.max(0, Math.min(1, left / Math.max(20, long / 3))); };

export async function start(id, { minutes = 0 } = {}) {
  stop();
  sides = make(id);
  on = { id };
  if (ios) {
    on.el = Object.assign(new Audio(wav(sides, wanted())), { loop: true });
    on.el.play().catch(() => {});
  } else {
    ctx ??= new AudioContext();
    if (ctx.state === "suspended") ctx.resume();
    const b = ctx.createBuffer(2, sides[0].length, RATE);
    sides.forEach((s, c) => b.copyToChannel(s, c));
    on.src = Object.assign(ctx.createBufferSource(), { buffer: b, loop: true });
    on.gain = ctx.createGain();
    on.gain.gain.value = 0;
    on.src.connect(on.gain).connect(ctx.destination);
    on.src.start();
  }
  keep({ id });
  long = minutes * 60;
  ends = minutes ? Date.now() + minutes * 60000 : 0;
  timer = setInterval(tick, 1000);
  level();
}
function level(slow = 0.4) { if (on?.gain) on.gain.gain.setTargetAtTime(wanted(), ctx.currentTime, slow); else if (on?.el) kept().follow && !musicOn ? on.el.pause() : on.el.play().catch(() => {}); }
function tick() { if (ends && Date.now() >= ends) return stop(); if (ends) level(1); }
export function stop() {
  clearInterval(timer);
  ends = 0;
  if (!on) return;
  const was = on;
  on = null;
  if (was.gain) { was.gain.gain.setTargetAtTime(0, ctx.currentTime, 0.25); setTimeout(() => was.src.stop(), 1500); }
  if (was.el) { was.el.pause(); URL.revokeObjectURL(was.el.src); }
}
/** main.js: the music started or stopped. */
export function follow(isPlaying) { if (isPlaying === musicOn) return; musicOn = isPlaying; if (kept().follow) level(); }

// ---------- the dialog ----------
export function open({ sleep = false } = {}) {
  const d = openDialog("ambient-dialog", "sift-dialog"), k = kept();
  let mins = sleep ? 45 : 0;
  const draw = () => {
    d.innerHTML = `<form method="dialog"><h2>${sleep ? "Sleep sounds" : "Background sounds"}</h2><p class="page-sub">${sleep ? "On their own or under your music. They fade away slowly at the end." : "They play under your music with their own volume, on this device."}</p>
      <div class="ambient-grid">${SOUNDS.map(([id, name]) => `<button type="button" data-sound-id="${id}" aria-pressed="${playing() === id}"><i data-kind="${id}" aria-hidden="true"></i>${name}</button>`).join("")}</div>
      <label class="field ambient-level">Volume <input type="range" min="0.05" max="1" step="0.01" value="${k.level}" style="--fill:${k.level * 100}%"></label>
      <div class="field">Stop after<div class="chips flat">${[[0, "Never"], [15, "15 min"], [30, "30 min"], [45, "45 min"], [60, "1 hour"], [120, "2 hours"]].map(([m, t]) => `<button type="button" class="chip" data-mins="${m}" aria-pressed="${m === mins}">${t}</button>`).join("")}</div></div>
      <label class="switch"><input type="checkbox" data-follow${kept().follow ? " checked" : ""}>Only while music plays</label>
      <div class="dialog-actions">${playing() ? `<button type="button" class="ghost" data-stop>Stop</button>` : ""}<button class="pill">Done</button></div></form>`;
  };
  draw();
  d.oninput = (e) => { if (e.target.type !== "range") return; keep({ level: Number(e.target.value) }); e.target.style.setProperty("--fill", `${e.target.value * 100}%`); level(0.05); };
  d.onchange = (e) => {
    if (e.target.dataset.follow !== undefined) { keep({ follow: e.target.checked }); level(); }
    if (e.target.type === "range" && ios && on) { const id = on.id; start(id, { minutes: mins }); }
  };
  d.onclick = (e) => {
    const b = e.target.closest("button");
    if (b?.dataset.soundId) { playing() === b.dataset.soundId ? stop() : start(b.dataset.soundId, { minutes: mins }); draw(); }
    if (b?.dataset.mins) { mins = Number(b.dataset.mins); if (on) { long = mins * 60; ends = mins ? Date.now() + mins * 60000 : 0; level(); } draw(); }
    if (b?.dataset.stop !== undefined) { stop(); draw(); }
  };
  d.showModal();
}
export const row = () => { const id = playing(); return { text: id ? `Background sounds: ${esc(SOUNDS.find((s) => s[0] === id)[1].toLowerCase())}` : "Background sounds", icon: "i-volume", run: () => open() }; };
export const quit = () => { if (on) { stop(); toast("Background sounds off"); } };
