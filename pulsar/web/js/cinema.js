// Lyric styles for the player page and full screen (stage.js): the words, one by one, dressed fourteen ways.
// When every word starts comes from karaoke.js. Songs without timed lyrics show their name instead.

import { frames } from "./pace.js";
import { $, art, artists, clock, esc } from "./ui.js";
import { wordTimes } from "./karaoke.js";
import { lineAt } from "./nowlyrics.js";

const el = (cls, html = "", tag = "div") => { const e = document.createElement(tag); e.className = cls; e.innerHTML = html; return e; };
/** The same song always looks the same: a number from 0 to 1 out of some text. */
const dice = (text) => { let h = 2166136261; for (const c of String(text)) h = Math.imul(h ^ c.codePointAt(0), 16777619); return ((h >>> 0) % 1000) / 1000; };
const REST = `<span class="rest"><i></i><i></i><i></i></span>`;

/** What a style works with. */
class Words {
  constructor(box) { this.box = box; this.live = []; }
  /** Line `i` as words that fill in while they're sung. */
  say(i, cls = "line") {
    const line = this.lines[i], p = el(cls, "", "p");
    if (!line?.text) { p.innerHTML = REST; return p; }
    this.live = wordTimes(line, this.lines[i + 1]).map(([a, b, w]) => {
      const s = document.createElement("span");
      s.className = "w";
      s.textContent = w.trimEnd();
      s.dataset.w = s.textContent;
      p.append(s, /\s$/.test(w) ? " " : "");
      return { a, b, el: s, p: -1 };
    });
    return p;
  }
  text(i, cls = "line") { const p = el(cls, "", "p"); p.textContent = this.lines[i]?.text ?? ""; return p; }
  /** The old line leaves while the new one comes in. */
  swap(into, ...nodes) {
    for (const old of [...into.children]) if (!old.classList.contains("out")) { old.classList.add("out"); setTimeout(() => old.remove(), 600); }
    into.append(...nodes);
  }
  fill(pos) {
    for (const w of this.live) {
      const p = Math.max(0, Math.min(1, (pos - w.a) / (w.b - w.a)));
      if (p === w.p) continue;
      w.p = p;
      w.el.style.setProperty("--p", p.toFixed(3));
      w.el.classList.toggle("on", p > 0);
      w.el.classList.toggle("done", p === 1);
    }
  }
}
const cover = (c, cls) => { const i = el(cls, "", "img"); i.alt = ""; if (c.song?.cover) i.src = art(c.song.cover); else i.hidden = true; return i; };
const upTo = (c, n, make) => { const out = []; for (let k = Math.max(0, c.i - n + 1); k <= c.i; k++) if (c.lines[k]?.text || k === c.i) out.push(make(k)); return out; };

const beside = {
  name: "Words beside the cover",
  start(c) {
    c.list = el("cb-list");
    c.lines.forEach((l, i) => { const p = c.text(i, `cb-line${l.text ? "" : " gap"}`); p.dataset.t = l.t; if (!l.text) p.innerHTML = REST; c.list.append(p); });
    c.box.append(c.list);
    const hold = () => { c.held = performance.now() + 3500; };
    c.list.addEventListener("wheel", hold, { passive: true }); c.list.addEventListener("touchmove", hold, { passive: true });
    c.list.onclick = (e) => { const p = e.target.closest("[data-t]"); if (p) { c.held = 0; c.seek(Number(p.dataset.t)); } };
  },
  line(c, was) {
    const rows = c.list.children;
    if (rows[was]) { rows[was].textContent = c.lines[was].text; if (!c.lines[was].text) rows[was].innerHTML = REST; }
    [...rows].forEach((r, k) => { r.classList.toggle("now", k === c.i); r.classList.toggle("past", k < c.i); r.style.setProperty("--far", Math.min(5, Math.abs(k - c.i))); });
    const row = rows[c.i];
    if (!row) return;
    if (c.lines[c.i].text) row.replaceChildren(...c.say(c.i).childNodes);
    if (performance.now() > (c.held ?? 0)) c.list.scrollTo({ top: row.offsetTop - c.list.clientHeight * 0.38 + row.offsetHeight / 2, behavior: c.calm || was < 0 ? "auto" : "smooth" });
  },
};

const glow = {
  name: "Glow", sample: "sing",
  start(c) { c.words = el("cg-words"); c.box.append(cover(c, "cg-art"), c.words); },
  line(c) { const g = el("cg-one"); g.append(c.say(c.i), c.text(c.i + 1, "then")); c.swap(c.words, g); },
};
const poster = {
  name: "Poster", sample: "Loud",
  start(c) { c.words = el("cp-words"); c.box.append(cover(c, "cp-strip"), c.words, el("cp-foot", `<span>${esc(c.song?.title ?? "")}</span><span>${esc(c.song ? artists(c.song) : "")}</span>`)); },
  line(c) { const p = c.say(c.i); p.style.setProperty("--long", Math.max(8, Math.min(60, (c.lines[c.i]?.text ?? "").length))); c.swap(c.words, p); },
};
const wall = {
  name: "Cover wall", sample: "ALL",
  start(c) {
    const all = [c.song?.cover, ...c.covers].filter(Boolean), grid = el("cw-grid");
    if (all.length) grid.innerHTML = Array.from({ length: 40 }, (_, i) => `<img alt="" src="${esc(art(c.small(all[(i * 7) % all.length])))}" style="--n:${i % 8}">`).join("");
    c.words = el("cw-words");
    c.box.append(grid, c.words);
  },
  line(c) { c.swap(c.words, c.say(c.i)); },
};
const chat = {
  name: "Messages", sample: "hey",
  start(c) { c.list = el("cc-list"); c.box.append(el("cc-top", `<span></span><b>${esc(c.song ? artists(c.song) : "Pulsar")}</b><small>${esc(c.song?.title ?? "")}</small>`), c.list); $(".cc-top span", c.box).append(cover(c, "cc-face")); },
  side: (i) => ((i >> 1) % 2 ? "me" : "you"),
  line(c, was) {
    $(".typing", c.list)?.remove();
    if (c.i !== was + 1) c.list.replaceChildren();
    for (const k of c.i === was + 1 ? [c.i] : Array.from({ length: 6 }, (_, n) => c.i - 5 + n)) {
      if (!c.lines[k]?.text) continue;
      const b = el(`bubble ${chat.side(k)}`);
      b.append(k === c.i ? c.say(k) : c.text(k));
      c.list.append(b);
    }
    while (c.list.children.length > 9) c.list.firstElementChild.remove();
  },
  frame(c, pos) {
    const next = c.lines[c.i + 1];
    if (next?.text && next.t - pos < 1.5 && !$(".typing", c.list)) c.list.append(el(`bubble typing ${chat.side(c.i + 1)}`, "<i></i><i></i><i></i>"));
  },
};
const big = {
  name: "One word", sample: "NOW",
  start(c) { c.words = el("co-words"); c.box.append(c.words); },
  line(c) { c.say(c.i); c.at = -1; if (!c.lines[c.i]?.text) { c.live = []; c.swap(c.words, el("co-word", REST, "p")); } },
  frame(c, pos) {
    const k = c.live.findLastIndex((w) => pos >= w.a);
    if (k === c.at || k < 0) return;
    c.at = k;
    const p = el("co-word", "", "p");
    p.textContent = c.live[k].el.dataset.w.replace(/[,.;:]+$/, "");
    p.style.setProperty("--tilt", `${(dice(p.textContent + k) - 0.5) * 5}deg`);
    p.dataset.tone = k % 3;
    c.words.replaceChildren(p);
    p.style.fontSize = "100px";
    const w = c.box.clientWidth, h = c.box.clientHeight;
    p.style.fontSize = `${Math.min((w * 0.84) / p.offsetWidth * 100, h * 0.52)}px`;
  },
};
const type = {
  name: "Typewriter", sample: "Dear",
  start(c) { c.page = el("ct-page"); c.box.append(c.page); },
  line(c) { c.page.replaceChildren(el("ct-head", `${esc(c.song?.title ?? "")}<br>${esc(c.song ? artists(c.song) : "")}`), ...upTo(c, 7, (k) => (k === c.i ? c.say(k, "line now") : c.text(k)))); },
};
const neon = {
  name: "Neon sign", sample: "Open",
  start(c) { c.words = el("cn-words"); c.box.append(c.words); },
  line(c) { const p = c.say(c.i); p.dataset.tone = Math.abs(c.i) % 3; c.swap(c.words, p); },
};
const crawl = {
  name: "Into the distance", sample: "Far",
  start(c) { c.roll = el("cr-roll"); c.lines.forEach((l, i) => c.roll.append(c.text(i))); const v = el("cr-view", `<div class="cr-tilt"></div>`); v.firstChild.append(c.roll); c.box.append(v); c.y = null; },
  line(c) { [...c.roll.children].forEach((r, k) => { r.classList.toggle("now", k === c.i); r.classList.toggle("past", k < c.i); }); },
  frame(c, pos, dt) {
    const rows = c.roll.children, a = rows[Math.max(0, c.i)], b = rows[c.i + 1] ?? a;
    if (!a) return;
    const t = c.lines[c.i]?.t ?? 0, n = c.lines[c.i + 1]?.t ?? t + 5, k = Math.max(0, Math.min(1, (pos - t) / Math.max(0.5, n - t)));
    const want = a.offsetTop + (b.offsetTop - a.offsetTop) * k;
    c.y = c.y == null || Math.abs(c.y - want) > 900 ? want : c.y + (want - c.y) * Math.min(1, dt * 4);
    c.roll.style.transform = `translateY(${-c.y}px)`;
  },
};
const movie = {
  name: "Subtitles", sample: "[ ♪ ]",
  start(c) { c.words = el("cm-words"); c.box.append(cover(c, "cm-back"), el("cm-bar top"), el("cm-bar"), c.words); },
  line(c) { c.swap(c.words, c.say(c.i)); },
};
const note = {
  name: "Notebook", sample: "you",
  start(c) { c.page = el("ck-page"); c.box.append(c.page); },
  line(c) { c.page.replaceChildren(el("ck-head", esc(c.song?.title ?? "")), ...upTo(c, 6, (k) => (k === c.i ? c.say(k, "line now") : c.text(k)))); },
};
const stack = {
  name: "Stacked type", sample: "BIG",
  start(c) { c.words = el("cs-words"); c.box.append(c.words); },
  line(c) {
    const p = c.say(c.i), n = c.live.length;
    c.live.forEach((w, k) => { const t = w.el.dataset.w; w.el.dataset.size = t.length < 4 && n > 3 ? 0 : dice(t + c.i) > 0.55 || n < 3 ? 2 : 1; w.el.dataset.tone = k % 4 === 1 ? 1 : k % 5 === 3 ? 2 : 0; });
    const long = c.live.reduce((s, w) => s + w.el.textContent.length * [0.45, 0.7, 1][w.el.dataset.size], 1);  // fills the space it has
    p.style.fontSize = `${Math.max(30, Math.min(c.words.clientWidth * 0.17, Math.sqrt((c.words.clientWidth * c.words.clientHeight * 0.62) / long / 0.78)))}px`;
    c.swap(c.words, p);
  },
};
const orbit = {
  name: "Around the cover", sample: "◯",
  start(c) { c.words = el("cv-words"); c.box.append(cover(c, "cv-art"), c.words); },
  line(c) {
    const text = c.lines[c.i]?.text;
    if (!text) { c.live = []; c.swap(c.words); return; }
    const size = Math.max(13, Math.min(34, 1080 / (text.length + 3))), s = el("cv-ring");  // a circle 190 across, so about 1194 around
    s.innerHTML = `<svg viewBox="0 0 500 500" aria-hidden="true"><path id="cv-path" d="M250 440a190 190 0 1 1 .1 0" fill="none"/><text style="font-size:${size}px"><textPath href="#cv-path" startOffset="50%" text-anchor="middle"></textPath></text></svg>`;
    const path = $("textPath", s);
    c.live = wordTimes(c.lines[c.i], c.lines[c.i + 1]).map(([a, b, w]) => { const t = document.createElementNS("http://www.w3.org/2000/svg", "tspan"); t.setAttribute("class", "w"); t.textContent = `${w.trimEnd()} `; path.append(t); return { a, b, el: t, p: -1 }; });
    c.swap(c.words, s);
  },
};
const term = {
  name: "Terminal", sample: ">_",
  start(c) { c.page = el("cx-page"); c.meter = el("cx-meter"); c.box.append(c.page, c.meter); },
  line(c) { c.page.replaceChildren(el("line dim", `pulsar play "${esc(c.song?.title ?? "")}" --by "${esc(c.song ? artists(c.song) : "")}"`, "p"), ...upTo(c, 10, (k) => (k === c.i ? c.say(k, "line now") : c.text(k)))); },
  frame(c, pos) { const n = 32, k = Math.round((c.dur ? pos / c.dur : 0) * n), s = `[${"#".repeat(k)}${"-".repeat(Math.max(0, n - k))}] ${clock(pos)} / ${clock(c.dur)}`; if (c.meter.textContent !== s) c.meter.textContent = s; },
};
const stars = {
  name: "Constellation", sample: "✦",
  start(c) { c.sky = el("cz-sky"); c.words = el("cz-words"); c.box.append(c.sky, c.words); },
  line(c) {
    const p = c.say(c.i), g = el("cz-one"), n = c.live.length, per = Math.min(n, c.box.clientWidth < 700 ? 3 : 5), rows = Math.ceil(n / per) || 1;
    const at = c.live.map((w, k) => { const r = (k / per) | 0, inRow = Math.min(per, n - r * per), u = (k % per + 0.5) / inRow, x = 50 + (u - 0.5) * (inRow === 1 ? 0 : 78), y = 50 + (r - (rows - 1) / 2) * (56 / Math.max(2, rows)) + (dice(w.el.dataset.w + k) - 0.5) * 15; w.el.style.left = `${x}%`; w.el.style.top = `${y}%`; return [x, y]; });
    p.classList.remove("line");
    if (n) g.innerHTML = `<svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true"><polyline points="${at.map((a) => a.join(",")).join(" ")}"/></svg>`;
    g.append(p);
    c.swap(c.words, g);
  },
};

export const STYLES = { beside, glow, poster, wall, chat, big, type, neon, crawl, movie, note, stack, orbit, term, stars };

/** Puts a style in a box. hear() says where the song is; seek(t) jumps there. */
export function show(box, id, hear, { seek, calm = false, small = (u) => u } = {}) {
  const c = new Words(box), style = STYLES[id];
  Object.assign(c, { seek, calm, small, lines: [], covers: [], i: -2, song: null });
  box.className = `cine cine-${id}${calm ? " calm" : ""}`;
  let on = true, last = performance.now();
  const step = (at) => {
    if (!on) return;
    const dt = Math.min(0.1, (at - last) / 1000);
    last = at;
    if (document.hidden || !c.lines.length || !box.clientWidth) return;
    const { pos, dur } = hear(), p = pos + 0.08, i = lineAt(c.lines, p);
    c.dur = dur;
    if (i !== c.i) { const was = c.i; c.i = i; c.live = []; style.line(c, was); box.classList.toggle("resting", !c.lines[i]?.text); }
    c.fill(p);
    style.frame?.(c, p, dt);
  };
  const end = frames(step, 60, { away: 30, game: 10 });
  return {
    /** lines: timed ones, or nothing for a song without them. */
    song(t, lines, covers = []) {
      const none = !lines?.length;
      Object.assign(c, { song: t, covers, i: -2, live: [], timed: !none });
      c.lines = none ? (t ? [{ t: 0, text: t.title }, { t: 6, text: artists(t) }] : [{ t: 0, text: "Play a song and its words show up here" }]) : lines[0].t > 2.5 ? [{ t: 0, text: "" }, ...lines] : lines;
      box.replaceChildren();
      box.classList.toggle("untimed", none);
      style.start(c);
    },
    stop() { on = false; end(); box.replaceChildren(); box.className = "cine"; },
  };
}
