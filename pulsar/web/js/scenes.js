// What fills the screen in full screen (stage.js): four pictures drawn from the music. They follow the real
// sound when this device plays it. When another one does (or on an iPhone, where Safari keeps the sound to
// itself) they follow the song's waveform, which the PC knows, and its tempo.

import { frames } from "./pace.js";

const TAU = Math.PI * 2, rnd = (a, b) => a + Math.random() * (b - a);

/** 32 bands from 0 to 1, low to high. bins: from the sound, or null. */
export function bands(bins, { loud = 0.5, pos = 0, bpm = 120, playing = true } = {}, out = new Float32Array(32)) {
  for (let i = 0; i < 32; i++) {
    let v = 0;
    if (bins) {  // the higher, the wider: that's how ears count
      const a = 1.13 ** i - 1, lo = Math.floor(a), hi = 1.13 ** (i + 1) - 1;
      let n = 1;
      v = (bins[lo] ?? 0) + ((bins[lo + 1] ?? 0) - (bins[lo] ?? 0)) * (a - lo);  // low ones share a few steps
      for (let k = lo + 1; k < hi && k < bins.length; k++) { v += bins[k]; n++; }
      v = Math.max(0, (v / n / 255 - 0.18) / 0.82);
    } else if (playing) {
      const beat = (pos * bpm / 60) % 1, kick = Math.exp(-beat * 5), off = Math.exp(-((beat + 0.5) % 1) * 7);
      const mine = 0.5 + 0.5 * Math.sin(pos * (1.1 + i * 0.37) + i * 2.4);
      v = loud * (i < 8 ? 0.35 + 0.65 * kick : i > 20 ? 0.15 + 0.5 * off * mine : 0.2 + 0.6 * mine) * (1 - i * 0.012);
    }
    out[i] += (v - out[i]) * (v > out[i] ? 0.55 : 0.14);  // up at once, down slowly
  }
  return out;
}
const low = (b) => (b[0] + b[1] + b[2] + b[3] + b[4]) / 5, mid = (b) => { let s = 0; for (let i = 8; i < 20; i++) s += b[i]; return s / 12; };

const hsl = (h, s, l, a = 1) => `hsl(${h} ${s}% ${l}% / ${a})`;

function stars() {
  const all = Array.from({ length: 700 }, () => ({ x: rnd(-1, 1), y: rnd(-1, 1), z: rnd(0.05, 1), c: Math.random() }));
  let speed = 0.1, turn = 0;
  return (g, w, h, b, dt, hue) => {
    speed += ((0.05 + low(b) ** 2 * 1.5) - speed) * 0.12;
    turn += dt * (0.02 + mid(b) * 0.12);
    g.fillStyle = `rgb(4 4 10 / ${0.28 + (1 - low(b)) * 0.3})`;
    g.fillRect(0, 0, w, h);
    const R = Math.hypot(w, h) * 0.55, cos = Math.cos(turn), sin = Math.sin(turn);
    g.lineCap = "round";
    for (const s of all) {
      const was = s.z;
      s.z -= dt * speed * (0.5 + s.c);
      if (s.z < 0.03) { s.z = 1; s.x = rnd(-1, 1); s.y = rnd(-1, 1); continue; }
      const x = s.x * cos - s.y * sin, y = s.x * sin + s.y * cos;
      const k = R * 0.22 / s.z, k0 = R * 0.22 / Math.min(1.05, was + speed * 0.03);
      g.strokeStyle = s.c > 0.72 ? hsl(hue, 85, 74, Math.min(1, 1.15 - s.z)) : `rgb(235 240 255 / ${Math.min(1, 1.1 - s.z)})`;
      g.lineWidth = Math.min(4, (0.6 + b[(s.c * 31) | 0] * 1.6) / s.z * 0.55) * (w / 1400 + 0.5);
      g.beginPath(); g.moveTo(w / 2 + x * k0, h / 2 + y * k0); g.lineTo(w / 2 + x * k, h / 2 + y * k); g.stroke();
    }
  };
}

function tunnel() {
  const rings = [];
  let since = 0, t = 0;
  return (g, w, h, b, dt, hue) => {
    t += dt;
    since += dt * (1 + low(b));
    if (since > 0.075) { since = 0; rings.push({ z: 1, b: Float32Array.from(b), hue: hue + Math.sin(t * 0.3) * 40 }); }
    g.fillStyle = "#050509";
    g.fillRect(0, 0, w, h);
    const R = Math.hypot(w, h) * 0.075, go = 0.42 + low(b) * 0.5;
    g.lineJoin = "round";
    for (let i = 0; i < rings.length; i++) {
      const r = rings[i];
      r.z -= dt * go * (0.25 + r.z);
      if (r.z < 0.045) { rings.splice(i--, 1); continue; }
      const cx = w / 2 + Math.sin(t * 0.5 + r.z * 3.2) * w * 0.08 * r.z, cy = h / 2 + Math.cos(t * 0.4 + r.z * 2.6) * h * 0.09 * r.z, base = R / r.z;
      g.beginPath();
      for (let k = 0; k <= 96; k++) {
        const a = (k / 96) * TAU + t * 0.08, f = Math.abs(((k / 96) * 2) % 2 - 1) * 31, lo = Math.floor(f), v = r.b[lo] + (r.b[Math.min(31, lo + 1)] - r.b[lo]) * (f - lo);
        const q = base * (1 - v * 0.42);
        k ? g.lineTo(cx + Math.cos(a) * q, cy + Math.sin(a) * q) : g.moveTo(cx + Math.cos(a) * q, cy + Math.sin(a) * q);
      }
      g.strokeStyle = hsl(r.hue + (1 - r.z) * 50, 85, 40 + (1 - r.z) * 30, Math.min(0.9, (1 - r.z) * 1.3));
      g.lineWidth = Math.max(0.8, (1.1 / r.z) * (w / 1400 + 0.3));
      g.stroke();
    }
  };
}

function liquid() {
  const small = document.createElement("canvas"), s = small.getContext("2d");
  const blobs = Array.from({ length: 11 }, (_, i) => ({ a: rnd(0, TAU), b: rnd(0, TAU), va: rnd(0.12, 0.34) * (i % 2 ? 1 : -1), vb: rnd(0.1, 0.3), r: rnd(0.16, 0.34), band: 1 + i * 2, hue: i * 17 - 70 }));
  let heat = 0;
  return (g, w, h, b, dt, hue) => {
    const W = 240, H = Math.max(60, Math.round((240 * h) / w));
    if (small.width !== W || small.height !== H) { small.width = W; small.height = H; }
    heat += (low(b) - heat) * 0.2;
    s.globalCompositeOperation = "source-over";
    s.fillStyle = hsl(hue - 30, 60, 10);
    s.fillRect(0, 0, W, H);
    s.globalCompositeOperation = "lighter";
    for (const p of blobs) {
      const v = b[p.band];
      p.a += dt * p.va * (1 + v * 5);
      p.b += dt * p.vb * (1 + v * 5);
      const x = W / 2 + Math.cos(p.a) * W * 0.42 * Math.sin(p.b * 0.6 + 1), y = H / 2 + Math.sin(p.b) * H * 0.42, r = p.r * W * (0.55 + v * 0.75);
      const f = s.createRadialGradient(x, y, 0, x, y, r);
      f.addColorStop(0, hsl(hue + p.hue, 72, 34 + v * 16, 0.7));
      f.addColorStop(0.55, hsl(hue + p.hue, 72, 25, 0.36));
      f.addColorStop(1, hsl(hue + p.hue, 72, 15, 0));
      s.fillStyle = f;
      s.beginPath(); s.arc(x, y, r, 0, TAU); s.fill();
    }
    g.imageSmoothingEnabled = true;
    g.imageSmoothingQuality = "high";
    g.filter = `contrast(${1.08 + heat * 0.15})`;
    g.drawImage(small, -4, -4, w + 8, h + 8);
    g.filter = "none";
  };
}

/** The thing the app is named after: a spinning star with two beams, and rings that leave on every beat. */
function pulsar() {
  let turn = 0, last = 0, wait = 0;
  const waves = [], dust = Array.from({ length: 160 }, () => [Math.random(), Math.random(), Math.random()]);
  return (g, w, h, b, dt, hue) => {
    const k = low(b), R = Math.min(w, h) * 0.085, cx = w / 2, cy = h * 0.46;
    turn += dt * (0.5 + mid(b) * 1.6);
    wait -= dt;
    if (k > 0.42 && k > last + 0.03 && wait <= 0) { waves.push({ r: R, a: 0.9, hue }); wait = 0.22; }
    last = last * 0.9 + k * 0.1;
    g.fillStyle = "#05050c";
    g.fillRect(0, 0, w, h);
    for (const [x, y, z] of dust) { g.fillStyle = `rgb(255 255 255 / ${0.12 + z * 0.4 * (0.5 + b[(z * 31) | 0])})`; g.fillRect(x * w, y * h, 1 + z * 1.6, 1 + z * 1.6); }
    g.save();
    g.translate(cx, cy);
    g.globalCompositeOperation = "lighter";
    for (const s of [0, Math.PI]) {
      g.save();
      g.rotate(turn + s);
      const long = Math.hypot(w, h) * 0.75, wide = R * (1.1 + k * 2.6), f = g.createLinearGradient(0, 0, long, 0);
      f.addColorStop(0, hsl(hue, 95, 82, 0.55 + k * 0.4)); f.addColorStop(0.3, hsl(hue, 95, 62, 0.22)); f.addColorStop(1, hsl(hue + 30, 95, 50, 0));
      g.fillStyle = f;
      g.beginPath(); g.moveTo(0, -R * 0.12); g.lineTo(long, -wide); g.lineTo(long, wide); g.lineTo(0, R * 0.12); g.fill();
      g.restore();
    }
    for (let i = 0; i < waves.length; i++) {
      const q = waves[i];
      q.r += dt * Math.min(w, h) * 0.55; q.a -= dt * 0.62;
      if (q.a <= 0) { waves.splice(i--, 1); continue; }
      g.strokeStyle = hsl(q.hue, 90, 70, q.a * 0.6); g.lineWidth = 2 + q.a * 5;
      g.beginPath(); g.ellipse(0, 0, q.r, q.r * 0.34, -0.35, 0, TAU); g.stroke();
    }
    g.lineCap = "round";
    for (let i = 0; i < 96; i++) {
      const a = (i / 96) * TAU - turn * 0.3, v = b[Math.round(Math.abs(((i / 96) * 2) % 2 - 1) * 31)];
      g.strokeStyle = hsl(hue + v * 60, 90, 66, 0.35 + v * 0.65); g.lineWidth = Math.max(1.5, R * 0.05);
      g.beginPath(); g.moveTo(Math.cos(a) * R * 1.5, Math.sin(a) * R * 1.5); g.lineTo(Math.cos(a) * R * (1.55 + v * 1.7), Math.sin(a) * R * (1.55 + v * 1.7)); g.stroke();
    }
    const f = g.createRadialGradient(0, 0, 0, 0, 0, R * (1.6 + k * 1.6));
    f.addColorStop(0, "#fff"); f.addColorStop(0.35, hsl(hue, 100, 86, 0.95)); f.addColorStop(1, hsl(hue, 100, 60, 0));
    g.fillStyle = f; g.beginPath(); g.arc(0, 0, R * (1.6 + k * 1.6), 0, TAU); g.fill();
    g.restore();
  };
}

export const SCENES = { stars: ["Star field", stars], tunnel: ["Waveform tunnel", tunnel], liquid: ["Liquid", liquid], pulsar: ["Pulsar", pulsar] };

/** Runs a scene in a canvas. ask(): { bins, loud, pos, bpm, playing, hue }. Returns stop(). */
export function play(canvas, id, ask, make = SCENES[id][1]) {  // make: one from players.js
  const draw = make(), g = canvas.getContext("2d", { alpha: false }), level = new Float32Array(32);
  let on = true, set = 0, of = "", left = 0, last = performance.now() - 500, hue = null, slow = 0, sharp = Math.min(1.5, devicePixelRatio || 1);
  const step = (now) => {
    if (!on) return;
    if (document.hidden) { last = now; return; }
    const still = (document.documentElement.dataset.motion ?? "full") !== "full";  // less movement: a picture, looked at again twice a second for a new song
    if (still && now - last < 500) return;
    const dt = Math.min(0.05, (now - last) / 1000), w = canvas.clientWidth, h = canvas.clientHeight;
    slow = slow * 0.95 + (!still && now - last > 30 ? 0.05 : 0);  // a slow computer gets a softer picture, not a jerky one
    if (slow > 0.6 && sharp > 0.6) { sharp *= 0.8; slow = 0; }
    last = now;
    if (!w || !h) return;
    const W = Math.round(w * sharp), H = Math.round(h * sharp);
    if (canvas.width !== W || canvas.height !== H) { canvas.width = W; canvas.height = H; }
    const a = ask();
    hue = hue == null ? a.hue : hue + ((((a.hue - hue) % 360) + 540) % 360 - 180) * 0.03;
    bands(a.bins, a, level);
    if (still) {
      const key = `${W}:${H}:${Math.round(a.hue)}:${a.dur}`;
      if (key !== of) { of = key; left = 4; hue = a.hue; }  // a few times, for a cover that's still loading
      if (!left) return;
      left--;
      level.fill(0.3);
      for (; set < 40; set++) draw(g, W, H, level, 0.05, hue);
      return draw(g, W, H, level, 0, hue);
    }
    of = "";
    draw(g, W, H, level, a.playing ? dt : dt * 0.15, hue);
  };
  const end = frames(step, 60, { away: 24 });
  return () => { on = false; end(); };
}
