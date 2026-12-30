// Colors out of a picture. Two uses: an album's own world (the whole app dressed like the cover while its page
// is open) and a design made from any photo (Settings > Customize > Colors).

import { post } from "./api.js";
import { $, $$, art, attempt, openDialog, toast } from "./ui.js";
import { look, lookSwitch, palette, rememberThemes, savedThemes, setLook, themeOf, wear, luminance } from "./theme.js";
import { readable } from "./tint.js";

// ---- colors ----
const hsl = (r, g, b) => {
  r /= 255; g /= 255; b /= 255;
  const max = Math.max(r, g, b), min = Math.min(r, g, b), d = max - min, l = (max + min) / 2;
  const h = !d ? 0 : (max === r ? ((g - b) / d) % 6 : max === g ? (b - r) / d + 2 : (r - g) / d + 4) * 60;
  return [(h + 360) % 360, d ? d / (1 - Math.abs(2 * l - 1)) : 0, l];
};
export const hex = (h, s, l) => {
  const a = s * Math.min(l, 1 - l), f = (n) => { const k = (n + h / 30) % 12; return Math.round(255 * (l - a * Math.max(-1, Math.min(k - 3, 9 - k, 1)))).toString(16).padStart(2, "0"); };
  return `#${f(0)}${f(8)}${f(4)}`;
};
const linear = (v) => ((v /= 255) <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
const light = (c) => { const n = parseInt(c.slice(1), 16); return 0.2126 * linear((n >> 16) & 255) + 0.7152 * linear((n >> 8) & 255) + 0.0722 * linear(n & 255); };
/** How well one color reads on another: 1 to 21. Small text needs 4.5. */
export const contrast = (a, b) => { const x = light(a), y = light(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };

/** The main colors in some pixels, most common first: [{ h, s, l, share }]. */
export function colorsIn(px) {
  const bins = new Map();
  let all = 0;
  for (let i = 0; i < px.length; i += 4) {
    if (px[i + 3] < 128) continue;
    const k = ((px[i] >> 5) << 6) | ((px[i + 1] >> 5) << 3) | (px[i + 2] >> 5), b = bins.get(k) ?? [0, 0, 0, 0];
    b[0] += px[i]; b[1] += px[i + 1]; b[2] += px[i + 2]; b[3]++; all++;
    bins.set(k, b);
  }
  const out = [];
  for (const [r, g, b, n] of [...bins.values()].sort((a, b) => b[3] - a[3])) {
    const [h, s, l] = hsl(r / n, g / n, b / n);
    const near = out.find((o) => Math.min(Math.abs(o.h - h), 360 - Math.abs(o.h - h)) < 22 && Math.abs(o.l - l) < 0.2 && Math.abs(o.s - s) < 0.35);
    if (near) near.share += n / all; else out.push({ h, s, l, share: n / all });
  }
  return out.sort((a, b) => b.share - a.share).slice(0, 8);
}

/** A color moved lighter or darker until it reads on the background. */
function reads(h, s, l, on, need, up) {
  let c = hex(h, s, l);
  for (let i = 0; i < 40 && contrast(c, on) < need; i++) c = hex(h, s, l = Math.max(0, Math.min(1, l + (up ? 0.02 : -0.02))));
  return c;
}
/** Colors for the whole app from the colors in a picture. how: "dark", "light" or "bold". */
export function colorsFor(found, how = "dark") {
  const main = found[0] ?? { h: 0, s: 0, l: 0.2, share: 1 };
  const vivid = [...found].sort((a, b) => b.s * (0.35 + Math.sqrt(b.share)) * (1 - Math.abs(b.l - 0.55)) - a.s * (0.35 + Math.sqrt(a.share)) * (1 - Math.abs(a.l - 0.55)));
  const first = vivid[0] ?? main, far = (a, b) => Math.min(Math.abs(a.h - b.h), 360 - Math.abs(a.h - b.h));
  const second = vivid.find((c) => c.s > 0.25 && far(c, first) > 30) ?? first;
  const up = how !== "light", base = main.s < 0.08 && first.s > 0.3 ? { ...first, s: 0.18 } : main;
  const sat = Math.min(base.s, how === "bold" ? 0.7 : how === "light" ? 0.45 : 0.5);
  const star = up ? hex(base.h, Math.min(0.3, base.s), 0.97) : hex(base.h, Math.min(0.35, base.s), 0.1);
  const ground = (l, need) => reads(base.h, sat, l, star, need, !up);  // yellows and greens are brighter than they look on paper
  const night = ground({ dark: 0.09, light: 0.95, bold: 0.19 }[how], 9), deep = ground({ dark: 0.15, light: 0.89, bold: 0.26 }[how], 7.5);
  const gray = first.s < 0.12;
  return {
    night, void: hex(base.h, sat, { dark: 0.05, light: 0.9, bold: 0.13 }[how]), deep,
    star,
    haze: reads(base.h, Math.min(0.22, base.s), up ? 0.7 : 0.36, deep, 4.6, up),
    beam: gray ? (up ? "#f2f2f2" : "#1c1c1c") : reads(first.h, Math.max(0.55, first.s), up ? Math.max(0.55, first.l) : Math.min(0.42, first.l), night, 4.5, up),
    heart: gray ? (up ? "#ffffff" : "#000000") : reads(second.h, Math.max(0.55, second.s), up ? Math.max(0.6, second.l) : Math.min(0.45, second.l), night, 4.5, up),
  };
}

/** Letters and corners that suit the colors. year: older records get older letters. */
export function lettersFor(found, year = 0) {
  const s = found.reduce((n, c) => n + c.s * c.share, 0), warm = found.reduce((n, c) => n + (c.h < 70 || c.h > 330 ? c.share : 0), 0), dark = found.reduce((n, c) => n + (1 - c.l) * c.share, 0);
  if (year && year < 1982) return { font: "fraunces", round: 0.7, world: "paper" };
  if (s < 0.14) return dark > 0.6 ? { font: "instrument", round: 0.4, world: "grain" } : { font: "jetbrains-mono", round: 0.4, world: "grid" };
  if (s > 0.6) return dark > 0.55 ? { font: "space-grotesk", round: 1.3, world: "scan" } : { font: "unbounded", round: 1.8, world: "dots" };
  if (warm > 0.55) return { font: "fraunces", round: 1.2, world: "grain" };
  return dark > 0.6 ? { font: "manrope", round: 1, world: "scan" } : { font: "outfit", round: 1.6, world: "weave" };
}

function pixels(src, size = 56) {
  return new Promise((ok, no) => {
    const img = new Image();
    img.onerror = no;
    img.onload = () => {
      const c = document.createElement("canvas"), g = c.getContext("2d", { willReadFrequently: true });
      c.width = c.height = size;
      g.drawImage(img, 0, 0, size, size);
      try { ok({ img, px: g.getImageData(0, 0, size, size).data }); } catch (e) { no(e); }
    };
    img.src = src;
  });
}

// ---- an album's world ----
let inside = null;
export async function enter(a, alive) {
  if (!lookSwitch("worlds") || !a.cover || matchMedia("(prefers-contrast: more)").matches || look().contrast) return wear(null);
  let got;
  try { got = await pixels(readable(art(a.cover))); } catch { return alive() && wear(null); }
  if (!alive()) return;
  const found = colorsIn(got.px), t = themeOf();
  const isLight = t.mine ? luminance(t.colors.night) > 0.5 : !!t.light;
  inside = a.name;
  wear({ colors: colorsFor(found, isLight ? "light" : "dark"), ...lettersFor(found, Number(a.year) || 0) });
  let told = true;
  try { told = localStorage.getItem("pulsar.worlds.told"); localStorage.setItem("pulsar.worlds.told", "1"); } catch {}
  if (!told) toast(`This is ${a.name}'s own world. It ends when you leave.`, { action: "Turn these off", run: () => { setLook({ worlds: false }); wear(null); } });
}
/** Every page but another album takes it off (the next album changes it over without a flash). */
export function leave(to) { if (inside && to !== "album") { inside = null; wear(null); } }

// ---- a small drawing of Pulsar in some colors ----
export function miniHTML(colors, { font = "", round = 1 } = {}) {
  const v = palette(colors).vars;
  const css = ["--night", "--void", "--deep", "--rise", "--star", "--haze", "--beam", "--heart", "--on-beam"].map((k) => `${k}:${v[k]}`).join(";");
  return `<span class="look-mini" style="${css};--round:${round}${font ? `;--display:${font.replaceAll('"', "'")}` : ""}" aria-hidden="true"><i class="lm-side">${"<u></u>".repeat(5)}</i>
    <i class="lm-main"><b>Aa</b><em></em>${"<s></s>".repeat(3)}</i><i class="lm-bar"><u></u><em></em></i></span>`;
}

// ---- a design from a picture ----
export function fromPicture(done) {
  const input = Object.assign(document.createElement("input"), { type: "file", accept: "image/*" });
  input.onchange = () => input.files[0] && build(input.files[0], done);
  input.click();
}
const WAYS = [["dark", "Dark"], ["bold", "Bold"], ["light", "Light"]];
export async function build(file, done) {
  const url = URL.createObjectURL(file);
  let got;
  try { got = await pixels(url, 72); } catch { URL.revokeObjectURL(url); return toast("That picture can't be opened. Try a JPG or PNG."); }
  const found = colorsIn(got.px), letters = lettersFor(found), before = look();
  const { FONTS } = await import("./theme.js"), display = FONTS.find((f) => f.id === letters.font)?.display;
  const name = file.name.replace(/\.[^.]+$/, "").replace(/[_-]+/g, " ").trim().slice(0, 40);
  let how = found.reduce((n, c) => n + c.l * c.share, 0) > 0.72 ? "light" : "dark";
  const d = openDialog("picture-dialog", "picture-dialog");
  d.innerHTML = `<h2>A design from your picture</h2><div class="pic-top"><img alt="" src="${url}"><div class="pic-found">${found.slice(0, 6).map((c) => `<i style="background:${hex(c.h, c.s, c.l)}"></i>`).join("")}</div></div>
    <div class="pic-ways">${WAYS.map(([id, n]) => `<button type="button" data-how="${id}" aria-pressed="${id === how}">${miniHTML(colorsFor(found, id), { font: display, round: letters.round })}<b>${n}</b></button>`).join("")}</div>
    <label class="field">Name<input data-name maxlength="60" autocomplete="off"></label>
    <label class="switch"><input type="checkbox" data-wall checked>Put the picture behind everything</label>
    <div class="dialog-actions"><button class="ghost" data-close>Cancel</button><button class="pill" data-keep>Use it</button></div>`;
  $("[data-name]", d).value = /^(img|dsc|image|photo|screenshot)?[ \d]*$/i.test(name) ? "From a picture" : name[0].toUpperCase() + name.slice(1);
  const wall = shrink(got.img);
  const show = () => wear({ look: { ...before, theme: themeOf().base ?? before.theme, accent: "", font: letters.font, round: letters.round, corners: "" }, colors: colorsFor(found, how) });
  let kept = false;
  d.onclose = () => { URL.revokeObjectURL(url); if (!kept) wear(null); };
  d.onclick = async (e) => {
    if (e.target === d || e.target.closest("[data-close]")) return d.close();
    const h = e.target.closest("[data-how]");
    if (h) { how = h.dataset.how; $$("[data-how]", d).forEach((x) => x.setAttribute("aria-pressed", String(x === h))); show(); }
    if (!e.target.closest("[data-keep]")) return;
    const saved = await attempt(() => post("/api/themes", { name: $("[data-name]", d).value.trim() || "From a picture", base: themeOf().base ?? themeOf().id, colors: colorsFor(found, how), source: "picture" }));
    if (!saved) return;
    kept = true;
    rememberThemes([...savedThemes(), saved]);
    let hung = $("[data-wall]", d).checked;
    if (hung) try { localStorage.setItem("pulsar.wall", wall); } catch { hung = false; toast("There's no room to keep the picture on this device, so only its colors are used"); }
    wear(null);
    setLook({ theme: `mine:${saved.id}`, accent: "", font: letters.font, round: letters.round, corners: "", backdrop: hung ? "picture" : before.backdrop === "picture" ? "" : before.backdrop });
    d.close();
    done?.();
    toast(`Using ${saved.name}`, { action: "Undo", run: () => setLook(before) });
  };
  show();
  d.showModal();
}
/** Small enough to keep in the page's own storage; it's only ever shown soft and behind things. */
function shrink(img) {
  const k = Math.min(1, 1280 / Math.max(img.naturalWidth, img.naturalHeight)), c = document.createElement("canvas");
  c.width = Math.max(1, img.naturalWidth * k); c.height = Math.max(1, img.naturalHeight * k);
  c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
  return c.toDataURL("image/jpeg", 0.72);
}
