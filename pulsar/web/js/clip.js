// A short vertical video of a song, for a story: the cover, its wave moving, and one line of the lyrics. It has no sound,
// because the song isn't ours to post; story apps let you add the real one on top.

import { api } from "./api.js";
import { clean } from "./store.js";
import { readable } from "./tint.js";
import { $, art, artists, attempt, esc, openDialog, toast } from "./ui.js";

const W = 1080, H = 1920;
const picture = (src) => new Promise((done) => { if (!src) return done(null); const i = new Image(); i.onload = () => done(i); i.onerror = () => done(null); i.src = src; });
const LOOKS = [["blur", "Soft"], ["record", "Record"], ["plain", "Dark"]];
let artOf = null;

function rows(g, text, max, most) {
  const out = [""];
  for (const w of text.split(/\s+/)) { const s = `${out.at(-1)} ${w}`.trim(); if (g.measureText(s).width <= max || !out.at(-1)) out[out.length - 1] = s; else out.push(w); }
  return out.length > most ? [...out.slice(0, most - 1), `${out[most - 1]}…`] : out;
}
/** One frame, `at` seconds in. */
export function frame(g, { t, img, back, peaks, line, look, length, fonts, beam }, at) {
  const ease = (x) => 1 - (1 - Math.min(1, Math.max(0, x))) ** 3, rise = ease(at / 0.9), beat = 1 + 0.012 * Math.sin(at * Math.PI * 2);
  g.fillStyle = "#0b0b10"; g.fillRect(0, 0, W, H);
  if (back && look !== "plain") { const s = 2100 + at * 14; g.globalAlpha = 0.75; g.drawImage(back, (W - s) / 2, (H - s) / 2, s, s); g.globalAlpha = 1; }
  const shade = g.createLinearGradient(0, 0, 0, H); shade.addColorStop(0, "rgba(11,11,16,.35)"); shade.addColorStop(1, "rgba(11,11,16,.85)"); g.fillStyle = shade; g.fillRect(0, 0, W, H);
  const size = 780, y = 560 + size / 2 - 200 + (1 - rise) * 60;
  g.save(); g.globalAlpha = rise; g.translate(W / 2, y); g.scale(beat, beat);
  if (look === "record") {
    g.rotate(at * 0.9);
    g.fillStyle = "#101014"; g.beginPath(); g.arc(0, 0, size / 2 + 30, 0, 7); g.fill();
    g.strokeStyle = "rgba(255,255,255,.07)"; g.lineWidth = 2; for (let r = 240; r < size / 2 + 26; r += 13) { g.beginPath(); g.arc(0, 0, r, 0, 7); g.stroke(); }
    g.beginPath(); g.arc(0, 0, 225, 0, 7); g.clip();
    if (img) g.drawImage(img, -225, -225, 450, 450);
    g.fillStyle = "#0b0b10"; g.beginPath(); g.arc(0, 0, 14, 0, 7); g.fill();
  } else {
    g.shadowColor = "rgba(0,0,0,.55)"; g.shadowBlur = 70; g.shadowOffsetY = 30; g.fillStyle = "#222"; g.beginPath(); g.roundRect(-size / 2, -size / 2, size, size, 34); g.fill();
    g.shadowColor = "transparent"; g.clip(); if (img) g.drawImage(img, -size / 2, -size / 2, size, size);
  }
  g.restore();
  g.globalAlpha = rise; g.textAlign = "center"; g.fillStyle = "#fff";
  g.font = `700 62px ${fonts[0]}`; const name = rows(g, t.title, W - 180, 2); name.forEach((s, i) => g.fillText(s, W / 2, 1245 + i * 70));
  g.font = `500 42px ${fonts[1]}`; g.fillStyle = "rgba(255,255,255,.75)"; g.fillText(rows(g, artists(t), W - 200, 1)[0], W / 2, 1245 + name.length * 70);
  const n = 48, step = (W - 200) / n, wy = 1500;
  for (let i = 0; i < n; i++) {
    const p = peaks[Math.floor(i / n * peaks.length)] / 100, wave = 0.55 + 0.45 * Math.sin(at * 6.2 + i * 0.7) * Math.cos(at * 3.1 - i * 0.31), h = Math.max(10, 130 * p * wave);
    g.fillStyle = i / n < at / length ? beam : "rgba(255,255,255,.32)"; g.beginPath(); g.roundRect(100 + i * step, wy - h / 2, step - 7, h, 6); g.fill();
  }
  if (line) { g.globalAlpha = ease((at - 0.7) / 0.8); g.fillStyle = "#fff"; g.font = `600 54px ${fonts[0]}`; rows(g, line, W - 200, 3).forEach((s, i) => g.fillText(s, W / 2, 1655 + i * 66)); }
  g.globalAlpha = 1; g.textAlign = "left";
}

async function make(canvas, look, tell) {
  const type = ["video/mp4;codecs=avc1.640028", "video/mp4;codecs=avc1.42E01F", "video/webm;codecs=vp9", "video/webm"].find((x) => window.MediaRecorder?.isTypeSupported(x));
  if (!type) throw new Error("This device can't record video. Try it in the PC app.");
  const rec = new MediaRecorder(canvas.captureStream(30), { mimeType: type, videoBitsPerSecond: 9e6 }), parts = [], g = canvas.getContext("2d");
  rec.ondataavailable = (e) => parts.push(e.data);
  const over = new Promise((done) => { rec.onstop = done; });
  frame(g, look, 0);
  rec.start();
  const began = performance.now();
  await new Promise((done) => { const step = () => { const at = (performance.now() - began) / 1000; frame(g, look, Math.min(at, look.length)); tell(at / look.length); at < look.length && canvas.isConnected ? requestAnimationFrame(step) : done(); }; step(); });
  rec.stop();
  await over;
  const raw = new Blob(parts, { type: type.split(";")[0] });
  if (type.startsWith("video/mp4")) return raw;
  tell(null);
  const form = new FormData(); form.append("video", raw, "clip.webm");
  const r = await fetch(art("/api/clip"), { method: "POST", body: form });
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || "Couldn't finish the clip");
  return new Blob([await r.blob()], { type: "video/mp4" });
}

export async function open(t, at = 0) {
  const d = openDialog("clip-dialog", "clip-dialog"), css = getComputedStyle(document.documentElement), v = (k, or) => css.getPropertyValue(k).trim() || or;
  const [img, wave, words] = await Promise.all([picture(art(readable(t.cover))), api(`/api/waveform/${encodeURIComponent(t.id)}`).catch(() => ({})), api("/api/lyrics", { method: "POST", body: clean(t) }).catch(() => ({}))]);
  const lines = (words.lines ?? String(words.plain ?? "").split("\n").map((x) => ({ text: x }))).filter((l) => l.text?.trim()).map((l) => ({ at: l.time ?? l.start ?? l.t ?? 0, text: l.text.trim() }));
  const near = Math.max(0, lines.findLastIndex((l) => l.at <= at));
  let back = null;
  if (img) { back = Object.assign(document.createElement("canvas"), { width: 300, height: 300 }); const b = back.getContext("2d"); b.filter = "blur(26px) saturate(1.5)"; b.drawImage(img, -40, -40, 380, 380); }
  const square = img && Object.assign(document.createElement("canvas"), { width: 800, height: 800 });
  if (square) { const m = Math.min(img.width, img.height); square.getContext("2d").drawImage(img, (img.width - m) / 2, (img.height - m) / 2, m, m, 0, 0, 800, 800); }
  const look = { t, img: square, back, peaks: wave.peaks ?? Array.from({ length: 48 }, (_, i) => 45 + 40 * Math.abs(Math.sin(i * 1.7) * Math.cos(i * 0.6))), line: lines[near]?.text ?? "", look: "blur", length: 10, fonts: [v("--display", "sans-serif"), v("--body", "sans-serif")], beam: v("--beam", "#1ed760") };
  d.innerHTML = `<div class="clip-in"><canvas width="${W}" height="${H}" role="img" aria-label="Preview of the clip"></canvas><div><h2>Clip for a story</h2>
    <label class="field">Line${lines.length ? `<select name="line"><option value="">No words</option>${lines.map((l, i) => `<option value="${i}"${i === near ? " selected" : ""}>${esc(l.text)}</option>`).join("")}</select>` : `<input name="own" maxlength="120" placeholder="No lyrics found. Write your own.">`}</label>
    <div class="field">Look<div class="chips flat">${LOOKS.map(([k, w]) => `<button class="chip" data-look="${k}" aria-pressed="${k === "blur"}">${w}</button>`).join("")}</div></div><div class="field">Length<div class="chips flat">${[6, 10, 15].map((s) => `<button class="chip" data-length="${s}" aria-pressed="${s === 10}">${s} sec</button>`).join("")}</div></div>
    <p class="fine">The clip is silent, because the song has rights. Add it with the music sticker in your story app.</p><div class="dialog-actions"><button class="ghost" data-close>Close</button><button class="pill" data-make>Make it</button></div></div></div>`;
  const canvas = $("canvas", d), g = canvas.getContext("2d"), began = performance.now();
  let busy = false;
  const calm = document.documentElement.dataset.motion === "off" || matchMedia("(prefers-reduced-motion: reduce)").matches;
  const run = () => { if (!d.open || artOf !== canvas) return; if (!busy) frame(g, look, calm ? 3 : ((performance.now() - began) / 1000) % look.length); setTimeout(() => requestAnimationFrame(run), 30); };
  artOf = canvas;
  d.oninput = (e) => { if (e.target.name === "line") look.line = e.target.value === "" ? "" : lines[e.target.value].text; if (e.target.name === "own") look.line = e.target.value; };
  d.onclick = async (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.close !== undefined) return d.close();
    if (busy) return;
    for (const k of ["look", "length"]) if (b.dataset[k]) { look[k] = k === "length" ? Number(b.dataset[k]) : b.dataset[k]; b.parentElement.querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", String(x === b))); }
    if (b.dataset.make === undefined) return;
    busy = true; b.disabled = true;
    const blob = await attempt(() => make(canvas, look, (p) => { b.textContent = p === null ? "Finishing…" : `${Math.min(99, Math.round(p * 100))}%`; }));
    busy = false; b.disabled = false; b.textContent = "Make it again";
    if (!blob || !d.open) return;
    const file = new File([blob], `${t.title.replace(/[^\p{L}\p{N} ,-]+/gu, "").trim() || "Clip"}.mp4`, { type: "video/mp4" }), url = URL.createObjectURL(blob);
    d.querySelector(".clip-done")?.remove();
    const a = Object.assign(document.createElement("a"), { className: "pill clip-done", href: url, download: file.name, textContent: "Save the clip" });
    if (navigator.canShare?.({ files: [file] }) && matchMedia("(pointer: coarse)").matches) { a.textContent = "Share it"; a.onclick = (x) => { x.preventDefault(); navigator.share({ files: [file] }).catch(() => {}); }; }
    b.after(a); b.className = "ghost"; toast("Your clip is ready");
    d.addEventListener("close", () => URL.revokeObjectURL(url), { once: true });
  };
  d.showModal(); run();
}
