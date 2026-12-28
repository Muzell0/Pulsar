// More from lyrics: sing-along spelling, a picture of your favorite lines, finding a song by its words,
// and words across a whole screen (wall.html).

import { api, post } from "./api.js";
import { save as keepLines } from "./lines.js";
import { $, $$, esc, art, artists, attempt, confirmBox, copyText, openDialog, toast } from "./ui.js";
import * as store from "./store.js";
import { readable } from "./tint.js";

// ---------- sing-along spelling ----------
const KEY = "pulsar.spelling";
export const spellingOn = () => { try { return localStorage.getItem(KEY) === "1"; } catch { return false; } };
const LETTERS = /[\uac00-\ud7a3\u3041-\u3096\u30a1-\u30fa]/;  // Korean or Japanese
export const canSpell = (lines) => lines.some((l) => LETTERS.test(l));
const known = new Map();  // song id -> spelled lines

/** Adds a small line under each lyric. rows: the <p>s, lines: their text. */
export async function spell(id, rows, lines) {
  translate(id, rows, lines);
  if (!spellingOn() || !canSpell(lines)) return;
  let r = known.get(id);
  if (!r) {
    r = await post("/api/lyrics/spelling", { lines }).catch(() => null);
    if (!r || r.needs) return;
    known.set(id, r);
    if (known.size > 40) known.delete(known.keys().next().value);
  }
  rows.forEach((p, i) => { if (r.lines[i] && p.isConnected && !$(".spelled", p)) p.insertAdjacentHTML("beforeend", `<small class="spelled">${esc(r.lines[i])}</small>`); });
}
/** Turn it on or off, and get the Japanese dictionary the first time it's needed. */
export async function toggleSpelling(lines) {
  if (!spellingOn()) {
    const r = await attempt(() => post("/api/lyrics/spelling", { lines }));
    if (!r) return false;
    if (r.needs) {
      if (!await confirmBox("Get the Japanese dictionary?", `Kanji can be read more than one way, so Pulsar looks them up in a free dictionary (${r.needs}). It's downloaded once to your PC.`, "Get it")) return false;
      toast("Getting the dictionary…");
      if (!await attempt(() => post("/api/lyrics/spelling/dictionary"))) return false;
      toast("Got it");
    }
  }
  try { localStorage.setItem(KEY, spellingOn() ? "0" : "1"); } catch {}
  return true;
}

// ---------- in your language ----------
const TO = "pulsar.translate";
export const LANGUAGES = Object.entries({ en: "English", es: "Spanish", fr: "French", de: "German", it: "Italian", pt: "Portuguese", nl: "Dutch", pl: "Polish", sv: "Swedish", tr: "Turkish", ru: "Russian", uk: "Ukrainian", ar: "Arabic", hi: "Hindi", id: "Indonesian", tl: "Filipino", vi: "Vietnamese", th: "Thai", ja: "Japanese", ko: "Korean", "zh-CN": "Chinese" });
export const language = () => { try { return localStorage.getItem(TO) || ""; } catch { return ""; } };
const told = new Map();  // song id + language -> its lines
async function translate(id, rows, lines) {
  const to = language();
  if (!to) return;
  const key = `${id} ${to} ${lines.length}`;
  let r = told.get(key);
  if (!r) {
    r = await post("/api/lyrics/translate", { lines, to }).catch((e) => void toast(e.message));
    if (!r) return;
    told.set(key, r);
    if (told.size > 40) told.delete(told.keys().next().value);
  }
  rows.forEach((p, i) => { if (r.lines[i] && p.isConnected && !$(".meaning", p)) p.insertAdjacentHTML("beforeend", `<small class="meaning" lang="${to}">${esc(r.lines[i])}</small>`); });
}
/** The menu row: pick a language, or stop translating. `done` draws the lyrics again. */
export const translateRow = (done) => {
  const now = language(), mine = navigator.language?.split("-")[0], pick = (k) => () => { try { localStorage.setItem(TO, k); } catch {} done(); };
  const sorted = [...LANGUAGES].sort((a, b) => (b[0].startsWith(mine) ? 1 : 0) - (a[0].startsWith(mine) ? 1 : 0));
  return { text: now ? "Translation" : "Translate them", icon: "i-chat", sub: () => [{ label: "By Google. Only the lyrics are sent." }, { text: "Don't translate", checked: !now, run: pick("") }, ...sorted.map(([k, n]) => ({ text: n, checked: now === k, run: pick(k) }))] };
};

// ---------- a picture of a few lines ----------
export function pickLines(t, lines, now = 0, times = null) {
  times = times?.filter((_, i) => lines[i].trim());
  lines = lines.filter((l) => l.trim());
  const on = new Set([Math.max(0, Math.min(now, lines.length - 1))]);
  const d = openDialog("lines-dialog", "lines-dialog");
  d.innerHTML = `<h2>Pick up to 6 lines</h2><div class="pick-lines">${lines.map((l, i) => `<button type="button" data-i="${i}" aria-pressed="${on.has(i)}">${esc(l)}</button>`).join("")}</div>
    <div class="dialog-actions"><button class="ghost" data-close>Cancel</button><button class="ghost" data-keep>Keep them</button><button class="pill" data-make>Make a picture</button></div>`;
  d.onclick = async (e) => {
    const b = e.target.closest("[data-i]");
    if (b) {
      const i = Number(b.dataset.i);
      if (!on.delete(i)) {
        const span = [...on, i], lo = Math.min(...span), hi = Math.max(...span);
        if (on.size && hi - lo < 6) for (let k = lo; k <= hi; k++) on.add(k);  // lines in between come along
        else { on.clear(); on.add(i); }
      }
      $$("[data-i]", d).forEach((x) => x.setAttribute("aria-pressed", String(on.has(Number(x.dataset.i)))));
    }
    if (e.target.closest("[data-close]")) d.close();
    if (e.target.closest("[data-keep]") && on.size) { d.close(); const at = [...on].sort((a, b) => a - b); keepLines(t, at.map((i) => lines[i]), times?.[at[0]] ?? null); }
    if (e.target.closest("[data-make]") && on.size) { d.close(); card(t, [...on].sort((a, b) => a - b).map((i) => lines[i])); }
  };
  d.showModal();
  $('[aria-pressed="true"]', d)?.scrollIntoView({ block: "center" });
}

const load = (src) => new Promise((done) => { if (!src) return done(null); const i = new Image(); i.crossOrigin = "anonymous"; i.onload = () => done(i); i.onerror = () => done(null); i.src = src; });
async function card(t, lines) {
  const W = 1080, H = 1350, M = 84, c = Object.assign(document.createElement("canvas"), { width: W, height: H }), g = c.getContext("2d");
  const css = getComputedStyle(document.documentElement), v = (k, or) => css.getPropertyValue(k).trim() || or;
  const body = v("--body", "sans-serif"), head = v("--display", body);
  const img = await load(art(readable(t.cover)));
  g.fillStyle = "#101014"; g.fillRect(0, 0, W, H);
  if (img) { g.filter = "blur(80px) saturate(1.6) brightness(.62)"; g.drawImage(img, -250, -250, W + 500, H + 500); g.filter = "none"; }
  g.fillStyle = "rgba(0,0,0,.22)"; g.fillRect(0, 0, W, H);
  const wrap = (text, font, max) => {
    g.font = font;
    const out = [];
    let line = "";
    const parts = /\s/.test(text) ? text.split(/(?<=\s)/) : [...text];  // no spaces: Japanese breaks anywhere
    for (const w of parts) { if (line && g.measureText(line + w).width > max) { out.push(line.trimEnd()); line = w; } else line += w; }
    return [...out, line];
  };
  let size = 84, rows;
  const room = H - 400;
  for (; size > 34; size -= 4) { rows = lines.map((l) => wrap(l, `800 ${size}px ${head}`, W - M * 2)); if (rows.flat().length * size * 1.18 + (rows.length - 1) * size * 0.3 <= room) break; }
  const tall = rows.flat().length * size * 1.18 + (rows.length - 1) * size * 0.3;
  let y = 110 + Math.max(0, (room - tall) / 2) + size;
  g.fillStyle = "#fff"; g.font = `800 ${size}px ${head}`;
  for (const l of rows) { for (const r of l) { g.fillText(r, M, y); y += size * 1.18; } y += size * 0.3; }
  const by = H - 214, cut = (s, max) => { while (s.length > 1 && g.measureText(s).width > max) s = `${s.replace(/…$/, "").slice(0, -1).trimEnd()}…`; return s; };
  if (img) { const m = Math.min(img.width, img.height); g.save(); g.beginPath(); g.roundRect(M, by, 130, 130, 14); g.clip(); g.drawImage(img, (img.width - m) / 2, (img.height - m) / 2, m, m, M, by, 130, 130); g.restore(); }
  const x = img ? M + 158 : M;
  g.font = `700 40px ${body}`; g.fillText(cut(t.title, W - x - M - 150), x, by + 58);
  g.font = `400 34px ${body}`; g.fillStyle = "rgba(255,255,255,.75)"; g.fillText(cut(artists(t), W - x - M - 150), x, by + 106);
  g.textAlign = "right"; g.font = `700 30px ${head}`; g.fillText("Pulsar", W - M, by + 106);
  const { showPicture } = await import("./past.js");
  showPicture(c, `${t.title} lyrics`, `${lines.join(" / ")}. ${t.title} by ${artists(t)}`);
}
export const copyLines = (lines) => copyText(lines.join("\n"), "Lyrics copied");

// ---------- the search page: a line you remember ----------
/** Fills `sec` with songs whose words have it. TrackList: views.js's. */
export async function searchLines(sec, q, { TrackList, still }) {
  if (q.trim().split(/\s+/).length < 3) { sec.hidden = true; return; }  // two words are a title or a name
  const r = await api(`/api/lyrics/search?q=${encodeURIComponent(q)}`).catch(() => null);
  if (!r || !still()) return;
  const left = r.songs - r.have;
  sec.hidden = !r.tracks.length && left < 20;
  if (sec.hidden) return;
  const get = left > 0 ? `<p class="fine">${r.getting ? `Getting the lyrics of your songs: ${r.have.toLocaleString()} of ${r.songs.toLocaleString()} so far.`
    : `Looked through the lyrics of ${r.have.toLocaleString()} of your ${r.songs.toLocaleString()} songs. <button class="linky" data-get-words>Get the rest</button> (about ${Math.max(1, Math.round(left / 40))} minutes, in the background).`}${r.stopped ? ` It stopped: ${esc(r.stopped)}` : ""}</p>` : "";
  sec.innerHTML = `<div class="search-head"><h2 class="shelf-title">With those words in the lyrics</h2></div><div class="word-hits">${store.absorb(r.tracks).slice(0, 8).map((t, i) => `<p class="word-line" data-n="${i}">“${esc(t.line)}”</p>`).join("")}</div>${get}`;
  const box = $(".word-hits", sec);
  if (r.tracks.length) {
    const quotes = $$(".word-line", box).map((x) => x.textContent);
    box.innerHTML = "<div></div>";
    new TrackList(box.firstElementChild, r.tracks.slice(0, 8).map((t, i) => ({ ...t, note: quotes[i] })), { notes: true });
  }
  $("[data-get-words]", sec)?.addEventListener("click", async (e) => {
    if (await attempt(() => post("/api/lyrics/get-all"))) { e.target.closest("p").textContent = "Getting them now. Keep Pulsar open; searching works on what's there already."; }
  });
}

// ---------- words across a whole screen ----------
export async function wall() {
  if (await post("/api/pc/wall").then(() => true, () => false)) return;  // the app opens its own window
  if (matchMedia("(pointer: coarse)").matches) return void (location.href = "wall.html");
  const w = window.open("wall.html", "pulsar-wall", `popup,width=${Math.min(1280, screen.availWidth)},height=${Math.min(720, screen.availHeight)}`);
  if (!w) toast("Your browser blocked the lyrics window. Allow popups for Pulsar.");
}
