// The seaside behind Pulsar (Settings > Customize > Background) and in the full screen player: low waves, and a beach
// that lives by the clock. A few people in the morning, games and dancing by day, fires under the moon at night.
// All of it is drawn here from a few shapes, small and a dozen times a second, so it costs next to nothing.

const TAU = Math.PI * 2;
const hex = (c) => [1, 3, 5].map((i) => parseInt(c.slice(i, i + 2), 16));
// The hour, then: top of the sky, sky at the sea, sea far off, sea up close, sand.
const HOURS = [
  [0, "#050a22", "#1c3a78", "#123063", "#071a3e", "#2f3150"], [5, "#0a1436", "#33508f", "#1a3a70", "#0a2350", "#3b3a58"],
  [6.5, "#5f93d6", "#ffd3b4", "#86bcd8", "#2f88ba", "#d8b592"], [9, "#45b0f0", "#d9f5ff", "#55cbe8", "#1289cc", "#f1dcb0"],
  [13, "#1c93ee", "#c0f0ff", "#38ccee", "#0a80d2", "#fbe7b8"], [17, "#3c9ce8", "#ffeac4", "#4cc1e1", "#1879c0", "#f4d29c"],
  [19, "#41408f", "#ff9c6e", "#cd7c90", "#3e5096", "#b88675"], [21, "#0b133c", "#2b4586", "#153468", "#081c44", "#37354f"], [24, "#050a22", "#1c3a78", "#123063", "#071a3e", "#2f3150"],
].map(([h, ...c]) => [h, c.map(hex)]);

/** The colors at an hour (0 to 24, halves too), each as [r, g, b]. */
export function colorsAt(hour) {
  const i = Math.max(1, HOURS.findIndex(([h]) => h > hour)), [a, from] = HOURS[i - 1], [b, to] = HOURS[i], k = (hour - a) / (b - a);
  return from.map((c, j) => c.map((v, n) => Math.round(v + (to[j][n] - v) * k)));
}
/** Which beach it is at an hour. */
export const partAt = (hour) => (hour < 5.5 || hour >= 20 ? "night" : hour < 10 ? "morning" : hour < 17.5 ? "day" : "evening");
export const PARTS = { morning: 8, day: 13, evening: 18.9, night: 23 };  // the hour that's drawn when you pick one
export const hourNow = (pick = "", d = new Date()) => PARTS[pick] ?? d.getHours() + d.getMinutes() / 60;

const rgb = ([r, g, b], a = 1) => `rgba(${r}, ${g}, ${b}, ${a})`;
const mix = (a, b, k) => a.map((v, i) => Math.round(v + (b[i] - v) * k));
const SHIRTS = ["#ff7a59", "#ffd23f", "#3ddc97", "#4d9de0", "#e15bb0", "#ffffff", "#8f6bff", "#ff5b6e"];
const SKIN = ["#f6c9a0", "#c98d5e", "#8a5a3b", "#ffe0bd", "#a8703f"];

// Who is there: [across 0 to 1, down the beach 0 to 1, what they do]
const PEOPLE = {
  morning: [[0.2, 0.3, "walk"], [0.64, 0.45, "sit"], [0.69, 0.5, "sit"]],
  day: [[0.1, 0.35, "dance"], [0.16, 0.6, "dance"], [0.23, 0.3, "dance"], [0.41, 0.5, "throw"], [0.56, 0.5, "catch"], [0.72, 0.35, "walk"], [0.83, 0.6, "sit"], [0.9, 0.42, "dance"]],
  evening: [[0.3, 0.35, "walk"], [0.34, 0.37, "walk"], [0.72, 0.5, "sit"], [0.78, 0.5, "sit"]],
  night: [[0.15, 0.52, "sit"], [0.29, 0.52, "sit", -1], [0.18, 0.28, "dance"], [0.7, 0.58, "sit"], [0.84, 0.58, "sit", -1], [0.79, 0.34, "stand"]],
};
const FIRES = { night: [[0.22, 0.6], [0.77, 0.68]], evening: [[0.75, 0.62]] };

/** One small person, feet at x, y. u: a hundredth of the height. */
function person(g, x, y, u, i, what, t, side, shade) {
  const shirt = mix(hex(SHIRTS[i % SHIRTS.length]), shade.to, shade.by), skin = mix(hex(SKIN[i % SKIN.length]), shade.to, shade.by);
  const beat = t * 1.7 * TAU / 2 + i * 1.3, hop = what === "dance" ? Math.abs(Math.sin(beat)) * 1.1 * u : what === "walk" ? Math.abs(Math.sin(t * 3 + i)) * 0.25 * u : 0;
  const lean = what === "dance" ? Math.sin(beat) * 0.16 : 0, sit = what === "sit";
  g.fillStyle = "rgba(0, 0, 0, .16)";
  g.beginPath(); g.ellipse(x, y, 2.5 * u, 0.55 * u, 0, 0, TAU); g.fill();
  g.save();
  g.translate(x, y - hop);
  g.rotate(lean);
  g.scale(side, 1);
  g.lineCap = "round";
  g.strokeStyle = rgb(skin);
  g.lineWidth = 0.95 * u;
  const step = what === "walk" ? Math.sin(t * 3 + i) * 0.9 * u : 0.7 * u, hip = sit ? -0.9 * u : -2.6 * u;
  g.beginPath();
  if (sit) { g.moveTo(0, hip); g.lineTo(1.9 * u, -1.7 * u); g.lineTo(2.9 * u, -0.3 * u); } else { g.moveTo(-0.5 * u, hip); g.lineTo(-step, 0); g.moveTo(0.5 * u, hip); g.lineTo(step, 0); }
  g.stroke();
  // arms: up when dancing, out for the ball
  const up = what === "dance" ? 2.2 + Math.sin(beat * 2) * 0.9 : what === "throw" || what === "catch" ? 1.5 + Math.sin(t * 1.5 + (what === "catch" ? Math.PI : 0)) : -1.3;
  g.beginPath(); g.moveTo(-1 * u, hip - 2.5 * u); g.lineTo(-2.2 * u, hip - (2.5 + (what === "dance" ? up : -1.3)) * u); g.moveTo(1 * u, hip - 2.5 * u); g.lineTo(2.3 * u, hip - (2.5 + up) * u); g.stroke();
  g.fillStyle = rgb(shirt);
  g.beginPath(); g.ellipse(0, hip - 1.7 * u, 1.35 * u, 2 * u, 0, 0, TAU); g.fill();
  g.fillStyle = rgb(skin);
  g.beginPath(); g.arc(0, hip - 4.9 * u, 1.65 * u, 0, TAU); g.fill();
  g.fillStyle = rgb(mix([[58, 36, 24], [30, 24, 30], [150, 96, 40]][i % 3], shade.to, shade.by));
  g.beginPath(); g.arc(0, hip - 5.3 * u, 1.68 * u, Math.PI, TAU); g.fill();
  g.fillStyle = "rgba(20, 14, 20, .85)";
  g.beginPath(); g.arc(-0.35 * u, hip - 4.7 * u, 0.2 * u, 0, TAU); g.arc(0.75 * u, hip - 4.7 * u, 0.2 * u, 0, TAU); g.fill();
  g.restore();
}

function fire(g, x, y, u, t, i) {
  const flick = 1 + Math.sin(t * 7 + i * 3) * 0.07 + Math.sin(t * 11.3 + i) * 0.05, glow = g.createRadialGradient(x, y - 2 * u, 0, x, y - 2 * u, 24 * u * flick);
  glow.addColorStop(0, "rgba(255, 170, 80, .5)"); glow.addColorStop(0.35, "rgba(255, 120, 50, .18)"); glow.addColorStop(1, "rgba(255, 110, 40, 0)");
  g.fillStyle = glow;
  g.fillRect(x - 26 * u, y - 28 * u, 52 * u, 52 * u);
  for (const [w, h, c] of [[2, 6, "#ff7a2e"], [1.35, 4.3, "#ffb13d"], [0.7, 2.6, "#fff0a8"]]) {
    const tip = Math.sin(t * 5 + i * 2 + h) * 0.6 * u;
    g.fillStyle = c;
    g.beginPath(); g.moveTo(x - w * u, y); g.quadraticCurveTo(x - w * 1.1 * u, y - h * 0.5 * u, x + tip, y - h * flick * u); g.quadraticCurveTo(x + w * 1.1 * u, y - h * 0.5 * u, x + w * u, y); g.fill();
  }
  g.fillStyle = "#3b2418";
  g.fillRect(x - 2.6 * u, y - 0.4 * u, 5.2 * u, 0.9 * u);
}

const STARS = Array.from({ length: 70 }, (_, i) => [(i * 0.61803) % 1, ((i * 0.7548) % 1) * 0.46, 0.3 + ((i * 0.37) % 1) * 0.7]);

/** Draws the beach. t: seconds that went by. hour: 0 to 24. lively: music is playing, so they dance.
 *  up: how much of the height to leave free at the bottom, for buttons. */
export function shore(g, w, h, t, hour, lively = true, up = 0) {
  const [top, low, far, near, sand] = colorsAt(hour), part = partAt(hour), u = h / 100, sea = h * (0.5 - up), beach = h * (0.79 - up), narrow = w < h * 0.8;
  const dark = part === "night" ? 1 : part === "evening" ? 0.45 : 0;
  let f = g.createLinearGradient(0, 0, 0, sea);
  f.addColorStop(0, rgb(top)); f.addColorStop(1, rgb(low));
  g.fillStyle = f;
  g.fillRect(0, 0, w, sea + 1);
  if (part === "night") {
    g.fillStyle = "#fff";
    for (const [x, y, s] of STARS) { g.globalAlpha = s * (0.55 + 0.35 * Math.sin(t * 0.8 + x * 40)); g.fillRect(x * w, y * h, s * 0.45 * u, s * 0.45 * u); }
    g.globalAlpha = 1;
  }
  // the sun goes over from left to right, the moon stays high
  const day = (hour - 5.5) / 14.5, moon = part === "night", lx = moon ? w * 0.68 : w * (0.08 + 0.84 * day), ly = moon ? h * 0.17 : sea - Math.sin(Math.max(0, Math.min(1, day)) * Math.PI) * h * 0.38 - h * 0.02;
  const r = (moon ? 5 : 6) * u, light = moon ? [226, 236, 255] : part === "day" ? [255, 250, 220] : [255, 214, 150];
  f = g.createRadialGradient(lx, ly, r * 0.6, lx, ly, r * 6);
  f.addColorStop(0, rgb(light, 0.55)); f.addColorStop(1, rgb(light, 0));
  g.fillStyle = f;
  g.fillRect(0, 0, w, sea);
  g.fillStyle = rgb(light);
  g.beginPath(); g.arc(lx, ly, r, 0, TAU); g.fill();
  // soft clouds
  g.fillStyle = rgb(mix([255, 255, 255], low, 0.25 + dark * 0.6), 0.5 - dark * 0.28);
  for (let i = 0; i < 4; i++) {
    const s = (5 + (i % 3) * 2) * u, x = ((i * 0.29 + t * 0.0016 * (1 + (i % 2) * 0.5)) % 1.3 - 0.15) * w, y = h * (0.09 + ((i * 0.37) % 1) * 0.2);
    g.beginPath();
    for (const [a, b, k] of [[-1.5, 0.15, 0.7], [-0.5, -0.3, 1], [0.7, -0.1, 0.85], [1.7, 0.2, 0.6]]) { g.moveTo(x + (a + k) * s, y + b * s); g.arc(x + a * s, y + b * s, k * s, 0, TAU); }
    g.fill();
  }
  // an island far off
  g.fillStyle = rgb(mix([60, 150, 110], low, 0.5 + dark * 0.25));
  g.beginPath(); g.moveTo(w * 0.05, sea); g.quadraticCurveTo(w * 0.13, sea - 11 * u, w * 0.2, sea - 6 * u); g.quadraticCurveTo(w * 0.27, sea - 13 * u, w * 0.37, sea); g.fill();
  // the sea
  f = g.createLinearGradient(0, sea, 0, beach + 6 * u);
  f.addColorStop(0, rgb(far)); f.addColorStop(1, rgb(near));
  g.fillStyle = f;
  g.fillRect(0, sea, w, h - sea);
  // low waves, each nearer one bigger and slower to fade
  for (let i = 0; i < 5; i++) {
    const k = (i + 1) / 5, y = sea + (beach - sea) * (0.12 + k * 0.72) + Math.sin(t * 0.45 + i * 1.7) * 0.9 * u, tall = (0.5 + k * 1.5) * u, long = (16 + k * 26) * u;
    const line = () => { g.beginPath(); for (let x = -8; x <= w + 12; x += 12) { const v = y + Math.sin(x / long * TAU + t * (0.5 + k * 0.25) + i * 2) * tall + Math.sin(x / long * 2.3 + t * 0.3 + i) * tall * 0.6; x < 0 ? g.moveTo(x, v) : g.lineTo(x, v); } };
    line();
    g.lineTo(w + 12, h); g.lineTo(-8, h);
    g.fillStyle = rgb(mix(far, near, k), 0.5);
    g.fill();
    line();
    g.strokeStyle = rgb(mix([255, 255, 255], low, 0.2 + dark * 0.45), 0.1 + k * 0.16);
    g.lineWidth = (0.2 + k * 0.25) * u;
    g.stroke();
  }
  // the light lying on it
  g.fillStyle = rgb(light, 0.5);
  for (let i = 0; i < 16; i++) { const k = i / 16, y = sea + (k * k * 0.9 + 0.01) * (beach - sea), long = (3 + k * 13) * u * (0.65 + 0.35 * Math.sin(t * 0.9 + i * 2.1)); g.globalAlpha = 0.75 - k * 0.6; g.fillRect(lx - long / 2 + Math.sin(t * 0.5 + i) * 2 * u, y, long, (0.25 + k * 0.6) * u); }
  g.globalAlpha = 1;
  // the beach: the water comes up, leaves wet sand and goes back
  const edge = (x, by) => beach + Math.sin(x / w * 3.4 + 0.6) * 3 * u + Math.sin(x / w * 11) * 0.7 * u - by;
  const sandTo = (by, c) => { g.beginPath(); g.moveTo(-4, h + 2); for (let x = -4; x <= w + 12; x += 12) g.lineTo(x, edge(x, by)); g.lineTo(w + 12, h + 2); g.fillStyle = c; g.fill(); };
  const swell = (Math.sin(t * 0.55) * 0.5 + 0.5) * 3 * u;
  sandTo(3 * u, rgb(mix(sand, near, 0.42)));
  sandTo(3 * u - swell, rgb(mix([255, 255, 255], sand, 0.25 + dark * 0.5), 0.8));
  sandTo(2.1 * u - swell, rgb(mix(sand, near, 0.2)));
  sandTo(-1.6 * u, rgb(sand));
  const at = (x, d) => [x * w, edge(x * w, 0) + 4 * u + d * (h * (1 - up) - beach - 8 * u)];
  const shade = { to: part === "night" ? [24, 30, 66] : [70, 40, 80], by: part === "night" ? 0.42 : part === "evening" ? 0.3 : 0 };
  if (part === "day") for (const [x, d, c] of [[0.8, 0.5, 7], [0.31, 0.15, 3]]) {  // parasols
    const [px, py] = at(x, d);
    g.strokeStyle = "#fff"; g.lineWidth = 0.5 * u;
    g.beginPath(); g.moveTo(px, py); g.lineTo(px - u, py - 11 * u); g.stroke();
    for (let i = 0; i < 6; i++) { const a = px + (i * 2.6 - 8.8) * u; g.fillStyle = i % 2 ? "#fff" : SHIRTS[c]; g.beginPath(); g.moveTo(px - u, py - 16 * u); g.quadraticCurveTo(a + (px - a) * 0.25, py - 14.5 * u, a, py - 9 * u); g.quadraticCurveTo(a + 1.3 * u, py - 9.9 * u, a + 2.6 * u, py - 9 * u); g.quadraticCurveTo(a + 2.6 * u + (px - a - 2.6 * u) * 0.25, py - 14.5 * u, px - u, py - 16 * u); g.fill(); }
  }
  (FIRES[part] ?? []).forEach(([x, d], i) => fire(g, ...at(x, d), u, t, i));
  PEOPLE[part].map((p, i) => [...at(p[0], p[1]), p, i]).filter(([, , p, i]) => !narrow || part !== "day" || (i % 2 && p[2] !== "throw" && p[2] !== "catch") || i === 6).sort((a, b) => a[1] - b[1]).forEach(([x, y, [, , does, side = 1], i]) => {
    const go = does === "walk" ? ((t * 0.006 + x / w) % 1.2 - 0.1) * w : x;
    person(g, go, does === "walk" ? edge(go, 0) + 5 * u : y, 1.15 * u, i + (part === "night" ? 2 : 0), !lively && does === "dance" ? "stand" : does, t, side, shade);
  });
  if (part === "day" && !narrow) {  // the ball goes from one to the other
    const k = (Math.sin(t * 1.5) + 1) / 2, [ax, ay] = at(0.43, 0.5), [bx, by] = at(0.54, 0.5);
    g.fillStyle = "#fff"; g.beginPath(); g.arc(ax + (bx - ax) * k, ay + (by - ay) * k - 7 * u - Math.sin(k * Math.PI) * 9 * u, 1.3 * u, 0, TAU); g.fill();
    g.fillStyle = "#ff5b6e"; g.beginPath(); g.arc(ax + (bx - ax) * k, ay + (by - ay) * k - 7 * u - Math.sin(k * Math.PI) * 9 * u, 1.3 * u, t * 3, t * 3 + 2); g.fill();
  }
  // glassy bubbles drifting up, the shine of that time
  for (let i = 0; i < 9; i++) {
    const s = (1.2 + ((i * 0.43) % 1) * 3.2) * u, x = ((i * 0.618) % 1) * w + Math.sin(t * 0.25 + i) * 3 * u, y = h * 0.95 - ((t * 0.008 * (1 + (i % 3) * 0.4) + i * 0.13) % 1) * h * 1.05;
    g.globalAlpha = 0.5 - dark * 0.25;
    f = g.createRadialGradient(x - s * 0.35, y - s * 0.45, 0, x, y, s);
    f.addColorStop(0, "rgba(255, 255, 255, .85)"); f.addColorStop(0.3, "rgba(255, 255, 255, .12)"); f.addColorStop(0.85, "rgba(200, 245, 255, .14)"); f.addColorStop(1, "rgba(255, 255, 255, .6)");
    g.fillStyle = f;
    g.beginPath(); g.arc(x, y, s, 0, TAU); g.fill();
  }
  g.globalAlpha = 1;
}
