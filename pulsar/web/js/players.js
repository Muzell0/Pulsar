// Player looks: little worlds around the cover, for the player page and full screen (stage.js). They're
// drawn on a canvas like the ones in scenes.js, but these know the song: its cover, the cover's own colors, how
// far along it is and the covers that come next. Nothing is imported, so it costs nothing until it's used.
//
// A look is a function that sets itself up and returns draw(g, w, h, b, dt, x). b: 32 bands from 0 to 1, low to
// high. x: { cover, colors: [{h,s,l}×3], next: [pictures], pos, dur, title, artist, t }.

import { hourNow, shore } from "./shore.js";
import { look } from "./theme.js";

const TAU = Math.PI * 2, rnd = (a, b) => a + Math.random() * (b - a), many = (n, f) => Array.from({ length: n }, (_, i) => f(i));
const low = (b) => (b[0] + b[1] + b[2] + b[3] + b[4]) / 5, mid = (b) => { let s = 0; for (let i = 8; i < 20; i++) s += b[i]; return s / 12; }, high = (b) => { let s = 0; for (let i = 20; i < 32; i++) s += b[i]; return s / 12; };
/** One of the cover's colors at the lightness you need. */
const ink = (c, l, a = 1, s = 1) => `hsl(${c.h} ${Math.round(Math.min(1, c.s * s) * 100)}% ${l}% / ${a})`;

function fit(g, img, x, y, w, h) {  // fills the box, never stretched
  if (!img) { g.fillStyle = "#1c1c26"; g.fillRect(x, y, w, h); return; }
  const k = Math.max(w / img.naturalWidth, h / img.naturalHeight), sw = w / k, sh = h / k;
  g.drawImage(img, (img.naturalWidth - sw) / 2, (img.naturalHeight - sh) / 2, sw, sh, x, y, w, h);
}
function round(g, img, cx, cy, r) { g.save(); g.beginPath(); g.arc(cx, cy, r, 0, TAU); g.clip(); fit(g, img, cx - r, cy - r, r * 2, r * 2); g.restore(); }
function square(g, img, x, y, s, r = s * 0.04, shade = 0.5) {
  g.save();
  g.shadowColor = `rgb(0 0 0 / ${shade})`; g.shadowBlur = s * 0.16; g.shadowOffsetY = s * 0.05;
  g.beginPath(); g.roundRect(x, y, s, s, r); g.fillStyle = "#15151c"; g.fill();
  g.shadowColor = "transparent"; g.clip(); fit(g, img, x, y, s, s); g.restore();
}
const glow = (g, x, y, r, color, clear) => { const f = g.createRadialGradient(x, y, 0, x, y, r); f.addColorStop(0, color); f.addColorStop(1, clear); g.fillStyle = f; g.fillRect(x - r, y - r, r * 2, r * 2); };
const down = (g, h, ...stops) => { const f = g.createLinearGradient(0, 0, 0, h); stops.forEach(([at, c]) => f.addColorStop(at, c)); return f; };
/** A sky that's drawn once and kept. */
const once = (paint) => { let c = null, key = ""; return (g, w, h, name = "") => { const k = `${w}x${h}${name}`; if (k !== key) { key = k; c = document.createElement("canvas"); c.width = w; c.height = h; paint(c.getContext("2d"), w, h); } g.drawImage(c, 0, 0); }; };
const twinkle = (g, all, w, h, t, top = 1) => { for (const s of all) { g.fillStyle = `rgb(255 255 255 / ${0.25 + 0.55 * Math.abs(Math.sin(t * s.v + s.p))})`; const r = s.r * (h / 900 + 0.4); g.fillRect(s.x * w, s.y * h * top, r, r); } };
const sky = (n) => many(n, () => ({ x: Math.random(), y: Math.random(), r: rnd(0.8, 2.6), v: rnd(0.2, 1.4), p: rnd(0, 6) }));

/** Curtains of light, in the cover's colors. Drawn small and stretched, so it's soft and costs little. */
export function curtains() {
  const c = document.createElement("canvas"), W = c.width = 180, H = c.height = 90, k = c.getContext("2d");
  let t = Math.random() * 100;
  return (g, x, y, w, h, b, dt, colors, strong = 1) => {
    t += dt * (0.55 + mid(b) * 0.9);
    k.clearRect(0, 0, W, H);
    k.globalCompositeOperation = "lighter";
    for (let n = 0; n < 3; n++) {
      const col = colors[n % colors.length];
      for (let i = 0; i < W; i += 2) {
        const u = i / W, top = H * (0.34 + n * 0.1 + 0.14 * Math.sin(u * 5.2 + t * 0.31 + n * 2.1) + 0.07 * Math.sin(u * 13 - t * 0.47 + n));
        const fold = 0.5 + 0.5 * Math.sin(u * 34 + Math.sin(u * 9 + t * 0.4) * 3 + t * (0.8 + n * 0.23));
        const a = strong * (0.1 + 0.34 * fold ** 2) * (0.55 + 0.75 * b[(u * 24) | 0]) * Math.sin(Math.PI * Math.min(1, Math.max(0, u * 1.1 - 0.05)));
        const long = H * (0.3 + 0.3 * fold + low(b) * 0.2), f = k.createLinearGradient(0, top - long, 0, top + H * 0.14);
        f.addColorStop(0, ink(col, 60, 0)); f.addColorStop(0.72, ink(col, 58, a, 1.3)); f.addColorStop(1, ink(col, 70, 0));
        k.fillStyle = f; k.fillRect(i, top - long, 2.4, long + H * 0.14);
      }
    }
    k.globalCompositeOperation = "source-over";
    g.save(); g.globalCompositeOperation = "lighter"; g.imageSmoothingQuality = "high"; g.drawImage(c, x, y, w, h); g.restore();
  };
}

/** The living ring: a soft line around a round cover that wobbles with the sound, with little marks around it
 *  that light up like a clock as the song goes on. */
export function ring() {
  let t = Math.random() * 50, swell = 0;
  return (g, cx, cy, r, b, dt, x, still = false) => {
    t += still ? 0 : dt;
    swell += (low(b) - swell) * 0.2;
    const [a, c, d] = x.colors, edge = (ang, k) => r * (1.13 + 0.035 * Math.sin(ang * 3 + t * 0.9 + k) + 0.03 * Math.sin(ang * 5 - t * 1.3 + k * 2) + swell * (0.05 + 0.07 * Math.sin(ang * 2 + t * 0.7 + k)) + 0.03 * b[(Math.abs(Math.sin(ang + k)) * 20) | 0]);
    const color = g.createConicGradient ? g.createConicGradient(t * 0.25, cx, cy) : null;
    if (color) [[0, a], [0.33, c], [0.66, d], [1, a]].forEach(([at, z]) => color.addColorStop(at, ink(z, 66, 1, 1.35)));
    glow(g, cx, cy, r * 2, ink(a, 50, 0.24 + swell * 0.25, 1.2), ink(a, 50, 0));
    for (let k = 0; k < 3; k++) {
      g.beginPath();
      for (let i = 0; i <= 90; i++) { const ang = (i / 90) * TAU, q = edge(ang, k * 0.8) + k * r * 0.02; g[i ? "lineTo" : "moveTo"](cx + Math.cos(ang) * q, cy + Math.sin(ang) * q); }
      g.closePath();
      g.strokeStyle = color ?? ink(a, 66);
      g.globalAlpha = [1, 0.45, 0.22][k];
      g.lineWidth = r * [0.045, 0.08, 0.15][k];
      g.stroke();
    }
    g.globalAlpha = 1;
    const done = x.dur ? x.pos / x.dur : 0;
    g.lineCap = "round";
    for (let i = 0; i < 72; i++) {
      const ang = (i / 72) * TAU - Math.PI / 2, v = b[i < 36 ? (i * 0.8) | 0 : ((72 - i) * 0.8) | 0] ?? 0, from = r * 1.38, to = from + r * (0.035 + v * 0.16);
      g.strokeStyle = i / 72 <= done ? ink([a, c, d][(i / 24) | 0], 72, 0.95, 1.3) : "rgb(255 255 255 / .2)";
      g.lineWidth = r * 0.014;
      g.beginPath(); g.moveTo(cx + Math.cos(ang) * from, cy + Math.sin(ang) * from); g.lineTo(cx + Math.cos(ang) * to, cy + Math.sin(ang) * to); g.stroke();
    }
    round(g, x.cover, cx, cy, r * (1 + swell * 0.02));
    g.strokeStyle = "rgb(255 255 255 / .16)"; g.lineWidth = r * 0.01; g.beginPath(); g.arc(cx, cy, r, 0, TAU); g.stroke();
  };
}

// ---------- the looks ----------
function living() {
  const one = ring(), lights = curtains();
  return (g, w, h, b, dt, x) => { g.fillStyle = ink(x.colors[0], 5, 1, 0.6); g.fillRect(0, 0, w, h); lights(g, -w * 0.05, -h * 0.1, w * 1.1, h * 1.1, b, dt, x.colors, 0.9); one(g, w / 2, h * 0.46, Math.min(w, h) * 0.24, b, dt, x); };
}

function ember() {  // a dark star that swallows the light, the cover where the hole should be
  const dust = many(900, () => ({ a: rnd(0, TAU), r: 1.14 + Math.random() ** 1.7 * 1.9, v: rnd(0.7, 1.3), s: rnd(0.5, 1.9), c: Math.random() })), far = sky(140);
  let t = 0;
  return (g, w, h, b, dt, x) => {
    t += dt * (0.5 + low(b) * 1.1);
    g.fillStyle = "#040306"; g.fillRect(0, 0, w, h);
    twinkle(g, far, w, h, t);
    const R = Math.min(w, h) * 0.21, cx = w / 2, cy = h * 0.46, [a, c] = x.colors, flat = 0.3;
    g.globalCompositeOperation = "lighter";
    glow(g, cx, cy, R * 3, ink(a, 45, 0.3 + low(b) * 0.3), ink(a, 45, 0));
    const half = (front) => {
      for (const p of dust) {
        const ang = p.a + (t * p.v) / p.r ** 1.6;
        if ((Math.sin(ang) > 0) !== front) continue;
        const r = R * p.r * (1 + b[(p.c * 24) | 0] * 0.07), px = cx + Math.cos(ang) * r, py = cy + Math.sin(ang) * r * flat;
        const tail = ang - 0.16 / p.r, heat = 82 - (p.r - 1.1) * 26;
        g.strokeStyle = ink(p.c > 0.6 ? c : a, Math.max(40, heat), 0.5 + b[(p.c * 30) | 0] * 0.4, 1.3);
        g.lineWidth = p.s * (h / 900 + 0.3);
        g.beginPath(); g.moveTo(cx + Math.cos(tail) * r, cy + Math.sin(tail) * r * flat); g.lineTo(px, py); g.stroke();
      }
    };
    g.save(); g.translate(cx, cy); g.rotate(-0.22); g.translate(-cx, -cy);
    half(false);
    g.restore();
    for (const [k, l, al] of [[1.1, 80, 0.95], [1.16, 62, 0.4], [1.25, 50, 0.18]]) { g.strokeStyle = ink(a, l, al, 1.3); g.lineWidth = R * (k - 1) * 0.32 * (1 + low(b)); g.beginPath(); g.arc(cx, cy, R * (k - 0.03), 0, TAU); g.stroke(); }
    g.globalCompositeOperation = "source-over";
    round(g, x.cover, cx, cy, R);
    const shade = g.createRadialGradient(cx - R * 0.35, cy - R * 0.4, R * 0.2, cx, cy, R); shade.addColorStop(0, "rgb(0 0 0 / 0)"); shade.addColorStop(1, "rgb(0 0 0 / .72)");
    g.fillStyle = shade; g.beginPath(); g.arc(cx, cy, R, 0, TAU); g.fill();
    g.globalCompositeOperation = "lighter";
    g.save(); g.translate(cx, cy); g.rotate(-0.22); g.translate(-cx, -cy); half(true); g.restore();
    g.globalCompositeOperation = "source-over";
  };
}

function night() {
  const stars = sky(420);
  let t = 0, falling = [];
  return (g, w, h, b, dt, x) => {
    t += dt;
    g.fillStyle = down(g, h, [0, "#05060f"], [0.7, ink(x.colors[0], 9, 1, 0.8)], [1, ink(x.colors[0], 16, 1, 0.8)]); g.fillRect(0, 0, w, h);
    g.save(); g.translate(w / 2, h * 1.1); g.rotate(t * 0.006); g.translate(-w / 2, -h * 1.1);
    twinkle(g, stars, w * 1.3, h, t); g.restore();
    if (Math.random() < dt * (0.12 + high(b) * 0.9) && falling.length < 3) falling.push({ x: rnd(0.1, 0.9) * w, y: rnd(0, 0.35) * h, life: 1, v: rnd(0.5, 0.9) * w });
    falling = falling.filter((f) => (f.life -= dt * 1.1) > 0);
    for (const f of falling) { f.x += f.v * dt; f.y += f.v * dt * 0.4; const l = g.createLinearGradient(f.x, f.y, f.x - w * 0.11, f.y - w * 0.044); l.addColorStop(0, `rgb(255 255 255 / ${f.life})`); l.addColorStop(1, "rgb(255 255 255 / 0)"); g.strokeStyle = l; g.lineWidth = h / 420; g.beginPath(); g.moveTo(f.x, f.y); g.lineTo(f.x - w * 0.11, f.y - w * 0.044); g.stroke(); }
    const s = Math.min(w, h) * 0.46, y = h * 0.45 - s / 2 + Math.sin(t * 0.7) * h * 0.008;
    glow(g, w / 2, y + s / 2, s * 1.2, ink(x.colors[1], 50, 0.26 + low(b) * 0.3), ink(x.colors[1], 50, 0));
    square(g, x.cover, w / 2 - s / 2, y, s);
  };
}

function picture() {  // the cover pressed into the record
  let turn = 0, speed = 0;
  return (g, w, h, b, dt, x) => {
    speed += ((dt ? 3.49 : 0) - speed) * 0.04; turn += speed * dt;
    const f = g.createRadialGradient(w * 0.5, h * 0.4, 0, w * 0.5, h * 0.5, w * 0.75); f.addColorStop(0, ink(x.colors[0], 30, 1, 0.8)); f.addColorStop(1, ink(x.colors[0], 7, 1, 0.8)); g.fillStyle = f; g.fillRect(0, 0, w, h);
    const R = Math.min(w, h) * 0.33, cx = w / 2, cy = h * 0.43;
    g.save(); g.shadowColor = "rgb(0 0 0 / .6)"; g.shadowBlur = R * 0.3; g.shadowOffsetY = R * 0.08; g.fillStyle = "#0b0b0e"; g.beginPath(); g.arc(cx, cy, R, 0, TAU); g.fill(); g.restore();
    g.save(); g.translate(cx, cy); g.rotate(turn); round(g, x.cover, 0, 0, R * 0.985); g.restore();
    g.lineWidth = R * 0.003;
    for (let i = 0; i < 46; i++) { g.strokeStyle = `rgb(0 0 0 / ${i % 9 ? 0.16 : 0.42})`; g.beginPath(); g.arc(cx, cy, R * (0.34 + i * 0.0139), 0, TAU); g.stroke(); }
    for (const at of [-0.9, 2.24]) { const s = g.createConicGradient(at, cx, cy); s.addColorStop(0, "rgb(255 255 255 / 0)"); s.addColorStop(0.06, `rgb(255 255 255 / ${0.2 + mid(b) * 0.2})`); s.addColorStop(0.12, "rgb(255 255 255 / 0)"); g.fillStyle = s; g.beginPath(); g.arc(cx, cy, R * 0.985, 0, TAU); g.fill(); }
    g.fillStyle = "#e9e5da"; g.beginPath(); g.arc(cx, cy, R * 0.045, 0, TAU); g.fill(); g.fillStyle = "#111"; g.beginPath(); g.arc(cx, cy, R * 0.014, 0, TAU); g.fill();
    // the arm walks in as the song goes on
    const done = x.dur ? x.pos / x.dur : 0, px = cx + R * 1.16, py = cy - R * 0.86, to = R * (0.93 - done * 0.55), ang = 0.18, ex = cx + Math.cos(ang) * to, ey = cy + Math.sin(ang) * to;
    g.lineCap = "round"; g.strokeStyle = "rgb(0 0 0 / .35)"; g.lineWidth = R * 0.03; g.beginPath(); g.moveTo(px + R * 0.03, py + R * 0.05); g.lineTo(ex + R * 0.03, ey + R * 0.05); g.stroke();
    g.strokeStyle = "#d9d9de"; g.lineWidth = R * 0.024; g.beginPath(); g.moveTo(px, py); g.quadraticCurveTo(px + R * 0.05, cy - R * 0.1, ex, ey); g.stroke();
    g.fillStyle = "#c4c4ca"; g.beginPath(); g.arc(px, py, R * 0.09, 0, TAU); g.fill(); g.fillStyle = "#77777f"; g.beginPath(); g.arc(px, py, R * 0.045, 0, TAU); g.fill();
    g.save(); g.translate(ex, ey); g.rotate(0.35); g.fillStyle = "#f1f1f4"; g.fillRect(-R * 0.03, -R * 0.05, R * 0.06, R * 0.11); g.restore();
  };
}

function desk() {  // late, the lamp on, rain on the window
  const drops = many(130, () => ({ x: Math.random(), y: Math.random(), v: rnd(0.5, 1.2) })), city = many(26, (i) => ({ x: i / 26 + rnd(-0.01, 0.01), w: rnd(0.03, 0.06), h: rnd(0.2, 0.75), lit: many(18, () => Math.random() > 0.55) }));
  let t = 0;
  return (g, w, h, b, dt, x) => {
    t += dt;
    const [a, c] = x.colors, top = h * 0.7, win = { x: w * 0.1, y: h * 0.07, w: w * 0.8, h: h * 0.52 };
    g.fillStyle = down(g, h, [0, "#1c1210"], [1, "#2c1a13"]); g.fillRect(0, 0, w, h);
    g.save(); g.beginPath(); g.rect(win.x, win.y, win.w, win.h); g.clip();
    g.fillStyle = down(g, h * 0.6, [0, "#0a1020"], [1, ink(a, 24, 1, 0.8)]); g.fillRect(win.x, win.y, win.w, win.h);
    for (const [i, z] of city.entries()) {
      const bx = win.x + z.x * win.w, bh = z.h * win.h * 0.8, by = win.y + win.h - bh, bw = z.w * win.w;
      g.fillStyle = i % 2 ? "#0b0e18" : "#10131f"; g.fillRect(bx, by, bw, bh);
      z.lit.forEach((on, k) => { if (on) { g.fillStyle = ink(k % 3 ? { h: 38, s: 0.9 } : c, 62, 0.35 + b[(i + k) % 30] * 0.6); g.fillRect(bx + bw * (0.18 + (k % 3) * 0.26), by + bh * 0.06 + ((k / 3) | 0) * win.h * 0.055, bw * 0.13, win.h * 0.022); } });
    }
    g.strokeStyle = "rgb(200 220 255 / .28)"; g.lineWidth = h / 700;
    for (const d of drops) { d.y += dt * d.v * 1.4; if (d.y > 1) { d.y = 0; d.x = Math.random(); } const dx = win.x + d.x * win.w, dy = win.y + d.y * win.h; g.beginPath(); g.moveTo(dx, dy); g.lineTo(dx - w * 0.003, dy + h * 0.03); g.stroke(); }
    g.restore();
    g.fillStyle = "#130b08"; g.fillRect(win.x + win.w / 2 - w * 0.004, win.y, w * 0.008, win.h);
    g.lineWidth = w * 0.012; g.strokeStyle = "#130b08"; g.strokeRect(win.x, win.y, win.w, win.h);
    g.fillStyle = down(g, h, [0.68, "#5b3521"], [0.75, "#3f2417"], [1, "#22120b"]); g.fillRect(0, top, w, h - top);
    // the lamp breathes a little with the music
    const lx = w * 0.84, ly = h * 0.4, warm = 0.5 + low(b) * 0.25;
    g.globalCompositeOperation = "lighter"; glow(g, lx, ly + h * 0.05, h * 0.75, `rgb(255 170 80 / ${warm * 0.6})`, "rgb(255 170 80 / 0)"); g.globalCompositeOperation = "source-over";
    g.strokeStyle = "#0e0806"; g.lineWidth = w * 0.006; g.lineCap = "round"; g.beginPath(); g.moveTo(w * 0.9, top + h * 0.05); g.lineTo(w * 0.915, h * 0.53); g.lineTo(lx + w * 0.01, ly); g.stroke();
    g.fillStyle = "#170d09"; g.beginPath(); g.ellipse(w * 0.9, top + h * 0.055, w * 0.04, h * 0.014, 0, 0, TAU); g.fill();
    g.fillStyle = ink(c, 34, 1, 0.8); g.beginPath(); g.moveTo(lx - w * 0.015, ly - h * 0.03); g.lineTo(lx + w * 0.022, ly - h * 0.02); g.lineTo(lx + w * 0.035, ly + h * 0.06); g.lineTo(lx - w * 0.05, ly + h * 0.045); g.fill();
    g.fillStyle = "#ffe3b0"; g.beginPath(); g.ellipse(lx - w * 0.008, ly + h * 0.053, w * 0.042, h * 0.012, 0.13, 0, TAU); g.fill();
    // a mug that steams
    const mx = w * 0.16, my = top - h * 0.055;
    g.strokeStyle = ink(a, 40, 1, 0.8); g.lineWidth = w * 0.007; g.beginPath(); g.arc(mx + w * 0.036, my + h * 0.05, w * 0.013, -1.5, 1.6); g.stroke();
    g.fillStyle = ink(a, 40, 1, 0.8); g.beginPath(); g.roundRect(mx - w * 0.03, my, w * 0.062, h * 0.115, [0, 0, w * 0.012, w * 0.012]); g.fill();
    g.fillStyle = "#1a0c06"; g.beginPath(); g.ellipse(mx + w * 0.001, my, w * 0.031, h * 0.01, 0, 0, TAU); g.fill();
    g.lineWidth = w * 0.004;
    for (let k = 0; k < 3; k++) { g.strokeStyle = `rgb(255 240 220 / ${0.12 + 0.06 * Math.sin(t + k)})`; g.beginPath(); for (let i = 0; i <= 12; i++) { const y = my - h * 0.015 - i * h * 0.011; g[i ? "lineTo" : "moveTo"](mx + (k - 1) * w * 0.012 + Math.sin(i * 0.55 + t * 1.6 + k * 2) * w * 0.004 * (i / 5), y); } g.stroke(); }
    // the cover leans against the window
    const s = Math.min(h * 0.46, w * 0.4), sx = w * 0.46 - s / 2, sy = top + h * 0.045 - s;
    square(g, x.cover, sx, sy, s, s * 0.015, 0.7);
    g.save(); g.globalAlpha = 0.13; g.translate(0, (sy + s) * 2 - 1); g.scale(1, -1); g.beginPath(); g.rect(sx, sy + s - h * 0.12, s, h * 0.12); g.clip(); fit(g, x.cover, sx, sy, s, s); g.restore();
    g.fillStyle = "rgb(0 0 0 / .18)"; g.fillRect(0, 0, w, h * 0.02);
  };
}

function orbit() {  // what's next circles around what's playing
  const stars = sky(200);
  let t = 0;
  return (g, w, h, b, dt, x) => {
    t += dt;
    g.fillStyle = "#06060d"; g.fillRect(0, 0, w, h); twinkle(g, stars, w, h, t);
    const cx = w / 2, cy = h * 0.46, R = Math.min(w, h) * 0.15, flat = 0.42, [a] = x.colors;
    const moons = (x.next.length ? x.next : [x.cover, x.cover, x.cover]).slice(0, 7).map((img, i) => { const d = R * (1.75 + i * 0.52), ang = t * (0.42 / (1 + i * 0.35)) + i * 2.2; return { img, d, x: cx + Math.cos(ang) * d * 1.25, y: cy + Math.sin(ang) * d * flat, z: Math.sin(ang), r: R * (0.24 + (i % 3) * 0.05) }; });
    for (const m of moons) { g.strokeStyle = "rgb(255 255 255 / .1)"; g.lineWidth = h / 900; g.beginPath(); g.ellipse(cx, cy, m.d * 1.25, m.d * flat, 0, 0, TAU); g.stroke(); }
    const moon = (m) => { const r = m.r * (1 + m.z * 0.28); round(g, m.img, m.x, m.y, r); const f = g.createRadialGradient(m.x + (cx - m.x) * 0.1, m.y + (cy - m.y) * 0.1, r * 0.2, m.x, m.y, r); f.addColorStop(0, "rgb(0 0 0 / 0)"); f.addColorStop(1, `rgb(0 0 0 / ${0.62 - m.z * 0.25})`); g.fillStyle = f; g.beginPath(); g.arc(m.x, m.y, r + 0.5, 0, TAU); g.fill(); };
    moons.filter((m) => m.z < 0).sort((p, q) => p.z - q.z).forEach(moon);
    g.globalCompositeOperation = "lighter"; glow(g, cx, cy, R * (2.7 + low(b)), ink(a, 60, 0.75, 1.3), ink(a, 50, 0)); g.globalCompositeOperation = "source-over";
    for (let i = 0; i < 64; i++) { const ang = (i / 64) * TAU + t * 0.08, v = b[i % 32]; g.strokeStyle = ink(a, 76, 0.25 + v * 0.6, 1.3); g.lineWidth = R * 0.02; g.beginPath(); g.moveTo(cx + Math.cos(ang) * R * 1.04, cy + Math.sin(ang) * R * 1.04); g.lineTo(cx + Math.cos(ang) * R * (1.08 + v * 0.4), cy + Math.sin(ang) * R * (1.08 + v * 0.4)); g.stroke(); }
    round(g, x.cover, cx, cy, R);
    moons.filter((m) => m.z >= 0).sort((p, q) => p.z - q.z).forEach(moon);
  };
}

function neon() {
  const wall = once((g, w, h) => {
    g.fillStyle = "#17121a"; g.fillRect(0, 0, w, h);
    const bh = h / 22, bw = bh * 2.6;
    for (let r = 0; r < 23; r++) for (let c = -1; c < w / bw + 1; c++) { g.fillStyle = `hsl(${rnd(320, 350)} ${rnd(8, 18)}% ${rnd(11, 17)}%)`; g.fillRect(c * bw + (r % 2 ? bw / 2 : 0) + bh * 0.06, r * bh + bh * 0.06, bw - bh * 0.12, bh * 0.88); }
  });
  let t = 0, off = 0;
  return (g, w, h, b, dt, x) => {
    t += dt; if (off > 0) off -= dt; else if (Math.random() < dt * 0.12) off = rnd(0.05, 0.16);
    wall(g, w, h);
    const s = Math.min(w, h) * 0.42, cx = w / 2, cy = h * 0.45, on = off > 0 ? 0.35 : 0.8 + low(b) * 0.35, [a, c] = x.colors;
    g.globalCompositeOperation = "lighter"; glow(g, cx, cy, s * 1.7, ink(a, 45, 0.5 * on, 1.4), ink(a, 45, 0)); glow(g, cx, cy + s * 0.7, s * 1.1, ink(c, 45, 0.3 * on, 1.4), ink(c, 45, 0)); g.globalCompositeOperation = "source-over";
    const v = g.createRadialGradient(cx, cy, s * 0.7, cx, cy, w * 0.7); v.addColorStop(0, "rgb(0 0 0 / 0)"); v.addColorStop(1, "rgb(0 0 0 / .78)"); g.fillStyle = v; g.fillRect(0, 0, w, h);
    square(g, x.cover, cx - s / 2, cy - s / 2, s, s * 0.05);
    const tube = (col, grow, path) => { for (const [wide, l, al] of [[0.05, 55, 0.22], [0.026, 62, 0.55], [0.011, 92, 1]]) { g.strokeStyle = ink(col, l, al * on, 1.4); g.lineWidth = s * wide * grow; g.lineCap = g.lineJoin = "round"; g.beginPath(); path(); g.stroke(); } };
    tube(a, 1, () => g.roundRect(cx - s * 0.57, cy - s * 0.57, s * 1.14, s * 1.14, s * 0.09));
    tube(c, 0.8, () => { g.moveTo(cx - s * 0.57, cy + s * 0.72); for (let i = 0; i <= 60; i++) g.lineTo(cx - s * 0.57 + (i / 60) * s * 1.14, cy + s * 0.72 + Math.sin(i * 0.62 + t * 5) * s * 0.05 * (0.25 + b[(i / 2) | 0] * 1.6)); });
  };
}

function tank() {  // the cover at the bottom of a fish tank
  const fish = many(9, (i) => ({ x: Math.random(), y: rnd(0.12, 0.75), v: rnd(0.03, 0.08) * (i % 2 ? 1 : -1), s: rnd(0.6, 1.3), c: i % 3, p: rnd(0, 6) })), bubbles = many(40, () => ({ x: Math.random(), y: Math.random(), r: rnd(0.002, 0.009), v: rnd(0.05, 0.16), p: rnd(0, 6) })), weed = many(16, (i) => ({ x: i < 8 ? rnd(0, 0.24) : rnd(0.76, 1), h: rnd(0.2, 0.5), p: rnd(0, 6) }));
  let t = 0;
  return (g, w, h, b, dt, x) => {
    t += dt;
    const [a, c, d] = x.colors, cols = [c, d, { h: 38, s: 0.95 }];
    g.fillStyle = down(g, h, [0, ink(a, 38, 1, 0.9)], [0.6, ink(a, 17, 1, 0.9)], [1, ink(a, 8, 1, 0.9)]); g.fillRect(0, 0, w, h);
    g.save(); g.globalCompositeOperation = "lighter";
    for (let i = 0; i < 7; i++) { const u = (i / 7) * w + Math.sin(t * 0.3 + i * 1.9) * w * 0.05, f = g.createLinearGradient(0, 0, 0, h * 0.95); f.addColorStop(0, `rgb(255 255 255 / ${0.09 + mid(b) * 0.12})`); f.addColorStop(1, "rgb(255 255 255 / 0)"); g.fillStyle = f; g.beginPath(); g.moveTo(u, 0); g.lineTo(u + w * 0.05, 0); g.lineTo(u - w * 0.06, h); g.lineTo(u - w * 0.2, h); g.fill(); }
    g.restore();
    for (const z of weed) { g.strokeStyle = `hsl(150 40% ${14 + z.h * 20}%)`; g.lineCap = "round"; g.lineWidth = w * 0.007; g.beginPath(); g.moveTo(z.x * w, h); for (let i = 1; i <= 12; i++) g.lineTo(z.x * w + Math.sin(t * 0.9 + z.p + i * 0.42) * i * w * 0.0016, h - (i / 12) * z.h * h); g.stroke(); }
    const swim = (f) => { f.x += f.v * dt * (0.7 + low(b)); if (f.x > 1.12) f.x = -0.12; if (f.x < -0.12) f.x = 1.12; const L = h * 0.04 * f.s, wag = Math.sin(t * 7 * Math.abs(f.v) * 14 + f.p) * 0.35; g.save(); g.translate(f.x * w, (f.y + Math.sin(t * 0.6 + f.p) * 0.015) * h); g.scale(f.v > 0 ? 1 : -1, 1); g.fillStyle = ink(cols[f.c], 60, 1, 1.2); g.beginPath(); g.moveTo(-L * 0.7, 0); g.lineTo(-L * 1.5, -L * (0.5 + wag)); g.lineTo(-L * 1.5, L * (0.5 - wag)); g.fill(); g.beginPath(); g.ellipse(0, 0, L, L * 0.48, 0, 0, TAU); g.fill(); g.fillStyle = "rgb(255 255 255 / .28)"; g.fillRect(-L * 0.1, -L * 0.44, L * 0.16, L * 0.88); g.fillStyle = "#fff"; g.beginPath(); g.arc(L * 0.55, -L * 0.1, L * 0.13, 0, TAU); g.fill(); g.fillStyle = "#111"; g.beginPath(); g.arc(L * 0.59, -L * 0.1, L * 0.07, 0, TAU); g.fill(); g.restore(); };
    fish.slice(0, 5).forEach(swim);
    g.fillStyle = "#d8bd8a"; g.beginPath(); g.moveTo(0, h); for (let i = 0; i <= 30; i++) g.lineTo((i / 30) * w, h * (0.93 + 0.012 * Math.sin(i * 0.9))); g.lineTo(w, h); g.fill(); g.fillStyle = ink(a, 12, 0.45); g.fillRect(0, h * 0.91, w, h * 0.09);
    const s = Math.min(w, h) * 0.42; g.save(); g.translate(w / 2, h * 0.47 + Math.sin(t * 0.8) * h * 0.01); g.rotate(Math.sin(t * 0.5) * 0.025); square(g, x.cover, -s / 2, -s / 2, s); g.fillStyle = ink(a, 40, 0.14); g.beginPath(); g.roundRect(-s / 2, -s / 2, s, s, s * 0.04); g.fill(); g.restore();
    fish.slice(5).forEach(swim);
    for (const o of bubbles) { o.y -= dt * o.v * (1 + low(b) * 2); if (o.y < -0.02) { o.y = 1.02; o.x = Math.random(); } const px = o.x * w + Math.sin(t * 2 + o.p) * w * 0.004, py = o.y * h; g.strokeStyle = "rgb(255 255 255 / .5)"; g.lineWidth = h / 800; g.beginPath(); g.arc(px, py, o.r * h, 0, TAU); g.stroke(); g.fillStyle = "rgb(255 255 255 / .55)"; g.fillRect(px - o.r * h * 0.4, py - o.r * h * 0.5, o.r * h * 0.3, o.r * h * 0.3); }
  };
}

function glass() {  // the cover through a wet window
  const drops = many(170, () => ({ x: Math.random(), y: Math.random(), r: 0.004 + Math.random() ** 3 * 0.024 }));
  let soft = null, of = null, t = 0;
  return (g, w, h, b, dt, x) => {
    t += dt;
    if (of !== x.cover || !soft) { of = x.cover; soft = document.createElement("canvas"); soft.width = 48; soft.height = 27; const k = soft.getContext("2d"); k.filter = "blur(2px) saturate(1.5)"; fit(k, x.cover, -4, -4, 56, 35); }
    g.imageSmoothingQuality = "high"; g.drawImage(soft, 0, 0, w, h);
    g.fillStyle = `rgb(6 8 16 / ${0.42 - low(b) * 0.16})`; g.fillRect(0, 0, w, h);
    const s = Math.min(w, h) * 0.44, sx = w / 2 - s / 2, sy = h * 0.45 - s / 2;
    square(g, x.cover, sx, sy, s);
    for (const d of drops) {
      if (d.r > 0.013) { d.y += dt * d.r * 3.2 * (0.3 + Math.abs(Math.sin(t * 0.8 + d.x * 40))); if (d.y > 1.05) { d.y = -0.05; d.x = Math.random(); } }
      const r = d.r * h, px = d.x * w, py = d.y * h;
      g.save(); g.beginPath(); g.ellipse(px, py, r * 0.86, r, 0, 0, TAU); g.clip();  // what's behind, upside down, like in a real drop
      g.translate(px, py); g.scale(1, -1); g.drawImage(soft, -r * 3, -r * 2, r * 6, r * 4); g.restore();
      if (px > sx - r && px < sx + s + r && py > sy - r && py < sy + s + r && x.cover) { g.save(); g.beginPath(); g.ellipse(px, py, r * 0.86, r, 0, 0, TAU); g.clip(); g.translate(px, py); g.scale(1, -1); g.globalAlpha = 0.8; g.drawImage(x.cover, -r * 1.4, -r * 1.4, r * 2.8, r * 2.8); g.restore(); }
      g.strokeStyle = "rgb(0 0 0 / .28)"; g.lineWidth = r * 0.12; g.beginPath(); g.ellipse(px, py, r * 0.82, r * 0.96, 0, 3.4, 6); g.stroke();
      g.fillStyle = "rgb(255 255 255 / .7)"; g.beginPath(); g.ellipse(px - r * 0.3, py - r * 0.4, r * 0.16, r * 0.1, -0.6, 0, TAU); g.fill();
    }
  };
}

function sunset() {
  const stars = sky(120);
  let t = 0;
  return (g, w, h, b, dt, x) => {
    t += dt * (0.6 + low(b) * 0.8);
    const [a, c] = x.colors, hor = h * 0.6, R = Math.min(w, h) * 0.27, cx = w / 2, cy = hor - R * 0.62;
    g.fillStyle = down(g, hor, [0, "#0b0720"], [0.55, ink(c, 22, 1, 1.1)], [1, ink(a, 46, 1, 1.2)]); g.fillRect(0, 0, w, hor);
    twinkle(g, stars, w, h, t, 0.4);
    glow(g, cx, cy, R * 2.2, ink(a, 62, 0.55 + low(b) * 0.3, 1.3), ink(a, 60, 0));
    g.save(); g.beginPath(); g.rect(0, 0, w, hor); for (let i = 0; i < 6; i++) { const y = cy + R * (0.12 + i * 0.16), th = R * (0.02 + i * 0.014); g.rect(0, y + th, w, -th); } g.clip("evenodd"); round(g, x.cover, cx, cy, R); const sun = g.createLinearGradient(0, cy - R, 0, cy + R); sun.addColorStop(0, "rgb(255 220 90 / .25)"); sun.addColorStop(1, ink(a, 55, 0.5, 1.4)); g.fillStyle = sun; g.beginPath(); g.arc(cx, cy, R, 0, TAU); g.fill(); g.restore();
    for (const side of [-1, 1]) for (let i = 0; i < 12; i++) { const v = b[i * 2], px = cx + side * (w * 0.1 + i * w * 0.037 + w * 0.05), ph = h * (0.03 + v * 0.17) * (0.5 + i / 11); g.fillStyle = ink(c, 7, 1); g.beginPath(); g.moveTo(px - w * 0.035, hor); g.lineTo(px, hor - ph); g.lineTo(px + w * 0.035, hor); g.fill(); g.strokeStyle = ink(a, 62, 0.7, 1.3); g.lineWidth = h / 700; g.beginPath(); g.moveTo(px - w * 0.035, hor); g.lineTo(px, hor - ph); g.lineTo(px + w * 0.035, hor); g.stroke(); }
    g.fillStyle = down(g, h, [0.6, ink(c, 10, 1, 1.1)], [1, "#07040f"]); g.fillRect(0, hor, w, h - hor);
    g.strokeStyle = ink(c, 66, 0.75, 1.4); g.lineWidth = h / 620;
    for (let i = -16; i <= 16; i++) { g.beginPath(); g.moveTo(cx + i * w * 0.028, hor); g.lineTo(cx + i * w * 0.24, h); g.stroke(); }
    for (let i = 0; i < 15; i++) { const z = ((i + (t * 1.6) % 1) / 15) ** 2.4; g.globalAlpha = 0.25 + z * 0.75; g.beginPath(); g.moveTo(0, hor + z * (h - hor)); g.lineTo(w, hor + z * (h - hor)); g.stroke(); }
    g.globalAlpha = 1; g.globalCompositeOperation = "lighter"; glow(g, cx, hor, w * 0.42, ink(a, 55, 0.24 + low(b) * 0.2, 1.3), ink(a, 50, 0)); g.globalCompositeOperation = "source-over";
  };
}

function lake() {  // northern lights over the mountains, and the same upside down in the water
  const stars = sky(220), lights = curtains(), hills = many(3, (k) => many(41, (i) => 0.5 + 0.5 * Math.sin(i * (0.5 + k * 0.23) + k * 5) * Math.sin(i * 0.17 + k) + rnd(-0.07, 0.07)));
  let t = 0;
  return (g, w, h, b, dt, x) => {
    t += dt;
    const hor = h * 0.66, [a] = x.colors;
    g.fillStyle = down(g, hor, [0, "#03050d"], [1, ink(a, 13, 1, 0.8)]); g.fillRect(0, 0, w, hor + 1);
    twinkle(g, stars, w, h, t, 0.6);
    lights(g, 0, -h * 0.04, w, hor * 1.02, b, dt, x.colors, 1.15);
    const s = Math.min(w, h) * 0.36, sy = h * 0.4 - s / 2;
    glow(g, w / 2, sy + s / 2, s * 1.1, ink(a, 60, 0.2 + low(b) * 0.25, 1.2), ink(a, 50, 0));
    square(g, x.cover, w / 2 - s / 2, sy, s);
    hills.forEach((p, k) => { g.fillStyle = ink(a, 11 - k * 3.5, 1, 0.5); g.beginPath(); g.moveTo(0, hor + 1); p.forEach((v, i) => g.lineTo((i / 40) * w, hor - h * (0.13 - k * 0.035) * (0.25 + v))); g.lineTo(w, hor + 1); g.fill(); });
    g.save(); g.beginPath(); g.rect(0, hor, w, h - hor); g.clip();
    const strips = 22, tall = (h - hor) / strips;
    for (let i = 0; i < strips; i++) { const off = Math.sin(i * 1.4 + t * 1.8) * w * 0.0022 * (1 + i * 0.35) * (1 + low(b)); g.drawImage(g.canvas, 0, hor - (i + 1) * tall * 1.6, w, tall * 1.6, off, hor + i * tall, w, tall + 1); }
    g.restore();
    g.fillStyle = down(g, h, [0.66, ink(a, 9, 0.35)], [1, "rgb(2 4 10 / .85)"]); g.fillRect(0, hor, w, h - hor);
  };
}

function photos() {  // hung up to dry on a string
  let t = 0;
  return (g, w, h, b, dt, x) => {
    t += dt;
    const [a, c] = x.colors, f = g.createRadialGradient(w / 2, h * 0.4, 0, w / 2, h * 0.5, w * 0.7); f.addColorStop(0, ink(a, 78, 1, 0.45)); f.addColorStop(1, ink(a, 52, 1, 0.45)); g.fillStyle = f; g.fillRect(0, 0, w, h);
    const line = (u) => h * (0.1 + 0.34 * (u - u * u) * 0.8);
    g.strokeStyle = "rgb(50 35 25 / .75)"; g.lineWidth = h / 300; g.beginPath(); for (let i = 0; i <= 40; i++) g[i ? "lineTo" : "moveTo"]((i / 40) * w, line(i / 40)); g.stroke();
    const photo = (img, u, s, name, k) => {
      g.save(); g.translate(u * w, line(u)); g.rotate(Math.sin(t * 0.9 + k * 1.7) * 0.035 + (k % 2 ? 0.03 : -0.025) + (k ? 0 : (low(b) - 0.3) * 0.03));
      g.shadowColor = "rgb(0 0 0 / .32)"; g.shadowBlur = s * 0.12; g.shadowOffsetY = s * 0.05; g.fillStyle = "#fbf8f1"; g.fillRect(-s * 0.57, s * 0.03, s * 1.14, s * 1.36); g.shadowColor = "transparent";
      fit(g, img, -s * 0.5, s * 0.1, s, s);
      if (name) { g.fillStyle = "#2c2622"; g.textAlign = "center"; g.font = `${s * 0.115}px Caveat, "Segoe Print", cursive`; g.fillText(name.length > 24 ? `${name.slice(0, 23)}…` : name, 0, s * 1.27, s * 1.04); }
      g.fillStyle = "#c98f56"; g.fillRect(-s * 0.03, -s * 0.05, s * 0.06, s * 0.16); g.fillStyle = "rgb(0 0 0 / .18)"; g.fillRect(-s * 0.003, -s * 0.05, s * 0.006, s * 0.16);
      g.restore();
    };
    const big = Math.min(h * 0.44, w * 0.3), side = big * 0.62, n = x.next;
    [[0.12, 0], [0.29, 1], [0.71, 2], [0.88, 3]].forEach(([u, i]) => (w > h * 1.1 || i === 1 || i === 2) && n[i] && photo(n[i], u, side, "", i + 1));
    photo(x.cover, 0.5, big, x.title, 0);
    g.globalAlpha = 0.5; for (let i = 0; i < 32; i++) { g.fillStyle = ink(i % 2 ? a : c, 38, 1, 0.7); g.fillRect((i / 32) * w + w * 0.006, h - b[i] * h * 0.1, w / 32 - w * 0.012, h); } g.globalAlpha = 1;
  };
}

function mirrors() {
  let t = 0;
  return (g, w, h, b, dt, x) => {
    t += dt * (0.12 + mid(b) * 0.5);
    g.fillStyle = "#08080c"; g.fillRect(0, 0, w, h);
    const n = 12, R = Math.hypot(w, h) * 0.56, cx = w / 2, cy = h * 0.46;
    for (let i = 0; i < n; i++) {
      g.save(); g.translate(cx, cy); g.rotate((i / n) * TAU + t * 0.2); if (i % 2) g.scale(1, -1);
      const half = Math.PI / n; g.beginPath(); g.moveTo(0, 0); g.lineTo(Math.cos(-half) * R, Math.sin(-half) * R); g.lineTo(Math.cos(half + 0.006) * R, Math.sin(half + 0.006) * R); g.clip();
      if (i % 2) g.rotate(0); g.rotate(t * 0.9); const s = R * (1.5 + low(b) * 0.16); g.translate(Math.sin(t * 1.3) * R * 0.2, Math.cos(t * 0.8) * R * 0.2); fit(g, x.cover, -s / 2, -s / 2, s, s); g.restore();
    }
    const v = g.createRadialGradient(cx, cy, R * 0.1, cx, cy, R); v.addColorStop(0, "rgb(0 0 0 / 0)"); v.addColorStop(1, "rgb(0 0 0 / .8)"); g.fillStyle = v; g.fillRect(0, 0, w, h);
    const r = Math.min(w, h) * 0.17; g.save(); g.shadowColor = "rgb(0 0 0 / .8)"; g.shadowBlur = r * 0.6; g.fillStyle = "#000"; g.beginPath(); g.arc(cx, cy, r, 0, TAU); g.fill(); g.restore(); round(g, x.cover, cx, cy, r); g.strokeStyle = "rgb(255 255 255 / .85)"; g.lineWidth = r * 0.02; g.beginPath(); g.arc(cx, cy, r, 0, TAU); g.stroke();
  };
}

function dots() {  // the cover printed in dots, and the dots dance
  const N = 58;
  let px = null, of = 0, t = 0;
  return (g, w, h, b, dt, x) => {
    t += dt;
    if (of !== x.cover) { of = x.cover; const c = document.createElement("canvas"); c.width = c.height = N; const k = c.getContext("2d", { willReadFrequently: true }); fit(k, x.cover, 0, 0, N, N); try { px = k.getImageData(0, 0, N, N).data; } catch { px = null; } }
    g.fillStyle = ink(x.colors[0], 6, 1, 0.7); g.fillRect(0, 0, w, h);
    const s = Math.min(w, h) * 0.68, step = s / N, ox = w / 2 - s / 2, oy = h * 0.42 - s / 2;
    for (let j = 0; j < N; j++) for (let i = 0; i < N; i++) {
      const k = (j * N + i) * 4, dx = i - N / 2, dy = j - N / 2, far = Math.hypot(dx, dy), v = b[Math.min(31, (far * 0.75) | 0)], wave = Math.sin(far * 0.45 - t * 4) * v;
      const [r, q, z] = px ? [px[k], px[k + 1], px[k + 2]] : [150, 150, 170], light = (r + q + z) / 765, size = step * (0.16 + light * 0.34) * (0.85 + v * 0.45), push = 1 + wave * 0.05;
      g.fillStyle = `rgb(${r} ${q} ${z})`; g.beginPath(); g.arc(ox + s / 2 + dx * step * push, oy + s / 2 + dy * step * push, size, 0, TAU); g.fill();
    }
  };
}

function firefly() {
  const flies = many(70, () => ({ x: Math.random(), y: rnd(0.25, 0.98), p: rnd(0, 6), q: rnd(0, 6), s: rnd(0.5, 1.4) })), wood = many(3, (k) => many(15 + k * 3, () => ({ x: Math.random() * 1.06 - 0.03, w: rnd(0.008, 0.02) * (1 + k * 0.8), l: rnd(-0.03, 0.03) })));
  let t = 0;
  return (g, w, h, b, dt, x) => {
    t += dt;
    const [a, c] = x.colors, cx = w / 2, s = Math.min(w, h) * 0.38, cy = h * 0.46;
    g.fillStyle = down(g, h, [0, ink(a, 7, 1, 0.8)], [0.62, ink(a, 21, 1, 0.8)], [1, "#050807"]); g.fillRect(0, 0, w, h);
    glow(g, cx, cy, h * 0.75, ink(c, 55, 0.24 + low(b) * 0.16), ink(c, 50, 0));
    wood.forEach((row, k) => { if (k === 2) { glow(g, cx, cy, s * 1.3, `rgb(255 196 100 / ${0.42 + low(b) * 0.3})`, "rgb(255 180 80 / 0)"); g.strokeStyle = "#0a0705"; g.lineWidth = w * 0.003; g.beginPath(); g.moveTo(cx, 0); g.lineTo(cx, cy - s * 0.58); g.stroke(); square(g, x.cover, cx - s / 2, cy - s / 2, s, s * 0.05); g.strokeStyle = "#2b1b10"; g.lineWidth = s * 0.045; g.beginPath(); g.roundRect(cx - s * 0.52, cy - s * 0.52, s * 1.04, s * 1.04, s * 0.06); g.stroke(); } g.fillStyle = ink(a, [13, 8, 3][k], 1, 0.6); for (const z of row) { if (k === 2 && Math.abs(z.x - 0.5) < (s * 0.75) / w) continue; g.beginPath(); g.moveTo((z.x - z.w / 2) * w, h); g.lineTo((z.x - z.w / 3 + z.l) * w, 0); g.lineTo((z.x + z.w / 3 + z.l) * w, 0); g.lineTo((z.x + z.w / 2) * w, h); g.fill(); } });
    g.fillStyle = "#030504"; g.beginPath(); g.moveTo(0, h); for (let i = 0; i <= 200; i++) g.lineTo((i / 200) * w, h * (0.95 - 0.035 * Math.abs(Math.sin(i * 1.7) * Math.sin(i * 0.31)))); g.lineTo(w, h); g.fill();
    g.globalCompositeOperation = "lighter";
    flies.forEach((f, i) => { const on = Math.max(0, Math.sin(t * 1.3 * f.s + f.p)) ** 2 * (0.4 + b[8 + (i % 20)] * 1.1), px = (f.x + Math.sin(t * 0.21 * f.s + f.p) * 0.05) * w, py = (f.y + Math.cos(t * 0.27 + f.q) * 0.05) * h, r = h * 0.017 * f.s; if (on > 0.03) { glow(g, px, py, r * 1.6, `rgb(222 255 120 / ${Math.min(1, on)})`, "rgb(200 255 90 / 0)"); g.fillStyle = `rgb(250 255 210 / ${Math.min(1, on * 1.3)})`; g.fillRect(px - r * 0.09, py - r * 0.09, r * 0.18, r * 0.18); } });
    g.globalCompositeOperation = "source-over";
  };
}

function hologram() {
  let t = 0, jump = 0;
  return (g, w, h, b, dt, x) => {
    t += dt; if (jump > 0) jump -= dt; else if (Math.random() < dt * 0.35) jump = rnd(0.04, 0.12);
    const [a] = x.colors, cool = { h: a.h, s: Math.max(0.6, a.s) }, s = Math.min(w, h) * 0.44, cx = w / 2, cy = h * 0.42 + Math.sin(t * 0.8) * h * 0.008, by = h * 0.8;
    g.fillStyle = "#05070c"; g.fillRect(0, 0, w, h);
    g.strokeStyle = ink(cool, 45, 0.14); g.lineWidth = h / 900; for (let i = 0; i < 9; i++) { g.beginPath(); g.ellipse(cx, by, w * (0.1 + i * 0.07), h * (0.02 + i * 0.022), 0, 0, TAU); g.stroke(); }
    g.globalCompositeOperation = "lighter";
    const beam = g.createLinearGradient(0, by, 0, cy - s * 0.5); beam.addColorStop(0, ink(cool, 62, 0.42 + low(b) * 0.25)); beam.addColorStop(1, ink(cool, 55, 0.03)); g.fillStyle = beam; g.beginPath(); g.moveTo(cx - s * 0.13, by); g.lineTo(cx - s * 0.6, cy - s * 0.55); g.lineTo(cx + s * 0.6, cy - s * 0.55); g.lineTo(cx + s * 0.13, by); g.fill();
    const turn = Math.cos(t * 0.45) * 0.28, slices = 46;
    for (const [dx, al] of [[-s * 0.012, 0.35], [s * 0.012, 0.35], [0, 0.8]]) for (let i = 0; i < slices; i++) {
      if (!x.cover) break;
      const v = b[(i * 0.6) | 0], slip = jump > 0 && i % 7 < 3 ? rnd(-1, 1) * s * 0.05 : Math.sin(i * 0.5 + t * 3) * s * 0.004 * (1 + v * 3), k = Math.cos(turn), nw = x.cover.naturalWidth, nh = x.cover.naturalHeight;
      g.globalAlpha = al * (0.62 + 0.3 * Math.sin(i * 2.2 - t * 9)); g.drawImage(x.cover, 0, (i / slices) * nh, nw, nh / slices, cx - (s * k) / 2 + dx + slip, cy - s / 2 + (i / slices) * s, s * k, (s / slices) * 0.78);
    }
    g.globalAlpha = 1; g.fillStyle = ink(cool, 50, 0.12); g.fillRect(cx - s * 0.52, cy - s * 0.52, s * 1.04, s * 1.04); const scan = cy - s / 2 + ((t * 0.35) % 1) * s; g.fillStyle = ink(cool, 80, 0.45); g.fillRect(cx - s * 0.52, scan, s * 1.04, h / 420);
    glow(g, cx, by, s * 0.6, ink(cool, 70, 0.6 + low(b) * 0.3), ink(cool, 60, 0));
    g.globalCompositeOperation = "source-over";
    g.fillStyle = "#11151d"; g.beginPath(); g.ellipse(cx, by + h * 0.016, s * 0.3, h * 0.03, 0, 0, TAU); g.fill(); g.fillStyle = ink(cool, 78); g.beginPath(); g.ellipse(cx, by + h * 0.006, s * 0.17, h * 0.014, 0, 0, TAU); g.fill();
  };
}

function skyline() {
  const stars = sky(160), n = 44, tall = many(n, () => rnd(0.12, 0.42)), lit = many(n, () => many(40, () => Math.random()));
  let t = 0; const up = new Float32Array(n);
  return (g, w, h, b, dt, x) => {
    t += dt;
    const [a, c] = x.colors, R = Math.min(w, h) * 0.23, mx = w * 0.5, my = h * 0.36;
    g.fillStyle = down(g, h, [0, "#060814"], [0.8, ink(a, 26, 1, 0.9)], [1, ink(a, 34, 1, 0.9)]); g.fillRect(0, 0, w, h); twinkle(g, stars, w, h, t, 0.7);
    glow(g, mx, my, R * 2.1, ink(c, 72, 0.42 + low(b) * 0.2, 0.8), ink(c, 60, 0)); round(g, x.cover, mx, my, R);
    for (const [back, k] of [[true, 0.72], [false, 1]]) for (let i = 0; i < n; i++) {
      const v = b[(Math.abs(i - n / 2) * 1.35) | 0] ?? 0; if (!back) up[i] += (v - up[i]) * 0.3;
      const bw = w / n, bh = h * (back ? tall[(i * 7) % n] * 0.9 + 0.12 : tall[i] * 0.45 + up[i] * 0.3 + 0.04), bx = i * bw + (back ? bw / 2 : 0);
      g.fillStyle = back ? ink(a, 13, 1, 0.8) : "#07080f"; g.fillRect(bx, h - bh, bw * 0.96, bh);
      if (back) continue;
      const ww = bw * 0.2, wh = h * 0.012; for (let q = 0; q < 24 && q * wh * 2 < bh - wh * 2; q++) for (let z = 0; z < 3; z++) { const r = lit[i][(q * 3 + z) % 40]; if (r > 0.46) { g.fillStyle = r > 0.9 ? ink(c, 66, 0.95, 1.3) : `rgb(255 214 140 / ${0.35 + r * 0.4})`; g.fillRect(bx + bw * (0.12 + z * 0.28), h - bh + wh * (1 + q * 2), ww, wh); } }
    }
  };
}

function bySea() {  // the beach from Settings > Background. Drawn small, 15 times a second, and stretched
  const c = document.createElement("canvas"), k = c.getContext("2d", { alpha: false });
  let t = 20, since = 1, of = "";
  return (g, w, h, b, dt, x) => {
    t += dt;
    since += dt || 0.02;
    const small = Math.min(1, 1100 / w), W = Math.round(w * small), H = Math.round(h * small);
    if (`${W}x${H}` !== of) { of = `${W}x${H}`; c.width = W; c.height = H; since = 1; }
    if (since > 1 / 15) { since = 0; shore(k, W, H, t, hourNow(look().shore), true, w < h ? 0.2 : 0.13); }
    g.drawImage(c, 0, 0, w, h);
    const s = Math.min(w * 0.62, h * 0.36);
    square(g, x.cover, w / 2 - s / 2, h * 0.28 - s / 2, s);
  };
}

export const LOOKS = {
  shore: ["By the sea", bySea],
  living: ["Living ring", living], ember: ["Dark star", ember], night: ["Night sky", night], picture: ["Picture disc", picture], desk: ["Late desk", desk], orbit: ["Orbit", orbit],
  neon: ["Neon", neon], tank: ["Fish tank", tank], glass: ["Rainy window", glass], sunset: ["Sunset drive", sunset], lake: ["Northern lights", lake], photos: ["Photo string", photos],
  mirrors: ["Mirrors", mirrors], dots: ["Dots", dots], firefly: ["Fireflies", firefly], hologram: ["Hologram", hologram], skyline: ["Skyline", skyline],
};
