// Old players, as the full-screen player (stage.js): a record player, a jukebox (press B7), a boombox, a Walkman, a reel-to-reel, a cassette, an iPod with a wheel you can
// turn, Winamp, a car stereo and a Zune. Every button on them works. Styles are in gadgets.css.

import { frames } from "./pace.js";
import { $, $$, art, artists, clock, esc } from "./ui.js";
import { bands } from "./scenes.js";

let ctx;  // { volume(), setVolume(v), seek(s), lists(): playlists, playList(id), jump(i), close() }
export const init = (k) => { ctx = k; };

const icon = { prev: "i-prev", next: "i-next", play: "i-play", shuffle: "i-shuffle", repeat: "i-repeat" };
const key = (what, label, cls = "") => `<button class="${cls}" data-ctl="${what}" aria-label="${label}"${what === "repeat" ? ' data-mode="off"' : ""}><svg><use href="#${icon[what]}"/></svg></button>`;
const keys = (cls) => key("prev", "Previous", cls) + key("play", "Play", cls) + key("next", "Next", cls);
const set = (el, sel, text) => { const e = $(sel, el); if (e && e.textContent !== text) e.textContent = text; };
const pic = (el, t) => $$("[data-art]", el).forEach((i) => { i.hidden = !t?.cover; if (t?.cover && i.dataset.src !== t.cover) { i.dataset.src = t.cover; i.src = art(t.cover); } });
/** Drag or click along it: 0 to 1. */
function slide(el, fn) {
  el.addEventListener("pointerdown", (e) => {
    el.setPointerCapture(e.pointerId);
    const go = (m) => { const r = el.getBoundingClientRect(); fn(Math.max(0, Math.min(1, (m.clientX - r.left) / r.width)), m.type === "pointerup"); };
    go(e);
    el.addEventListener("pointermove", go);
    el.addEventListener("pointerup", (u) => { el.removeEventListener("pointermove", go); go(u); }, { once: true });
  });
}
/** Turn it with a finger or the mouse: fn(how much, -1 to 1). The scroll wheel works too. */
function turn(el, fn) {
  const at = (e) => { const r = el.getBoundingClientRect(); return Math.atan2(e.clientY - r.top - r.height / 2, e.clientX - r.left - r.width / 2); };
  el.addEventListener("pointerdown", (e) => {
    let was = at(e), moved = 0;
    const go = (m) => {
      const now = at(m), d = ((now - was + Math.PI * 3) % (Math.PI * 2)) - Math.PI;
      was = now; moved += Math.abs(d);
      if (moved > 0.15) { el.classList.add("turning"); fn(d / (Math.PI * 2)); }
    };
    const end = () => { removeEventListener("pointermove", go); setTimeout(() => el.classList.remove("turning"), 30); };
    addEventListener("pointermove", go);
    addEventListener("pointerup", end, { once: true });
  });
  el.addEventListener("click", (e) => { if (el.classList.contains("turning")) { e.preventDefault(); e.stopPropagation(); } }, true);
  el.addEventListener("wheel", (e) => { e.preventDefault(); fn(e.deltaY > 0 ? 0.04 : -0.04); }, { passive: false });
}
const louder = (d) => ctx.setVolume(Math.max(0, Math.min(1, ctx.volume() + d)));

const turntable = {
  name: "Record player",
  html: `<div class="g-deck"><div class="g-platter"><div class="g-record"><img data-art alt=""><i></i></div></div><div class="g-arm"><b></b></div>
    <div class="g-plate"><b data-title></b><span data-artist></span></div><div class="g-deck-keys">${keys()}</div><button class="g-knob" data-vol aria-label="Volume: turn it"></button></div>`,
  wire: (el) => turn($("[data-vol]", el), louder),
  tick: (el, pos, dur) => $(".g-arm", el).style.setProperty("--at", dur ? pos / dur : 0),
};

const cassette = {
  name: "Cassette",
  html: `<div class="g-tape"><i class="s a"></i><i class="s b"></i><i class="s c"></i><i class="s d"></i>
    <div class="g-label"><span class="g-side">A</span><b data-title></b><span data-artist></span><div class="g-window"><div class="g-reel l"><i></i></div><div class="g-reel r"><i></i></div></div><small data-time></small></div><div class="g-foot"><i></i><i></i></div></div>
    <div class="g-tape-keys">${keys()}</div>`,
  tick(el, pos, dur) {
    const p = dur ? pos / dur : 0, tape = $(".g-window", el);
    tape.style.setProperty("--l", 0.42 + Math.sqrt(1 - p) * 0.58);  // tape winds from the left reel onto the right one
    tape.style.setProperty("--r", 0.42 + Math.sqrt(p) * 0.58);
    set(el, "[data-time]", `${clock(pos)} / ${clock(dur)}`);
  },
};

const ipod = {
  name: "iPod",
  html: `<div class="g-pod"><div class="g-screen"><header><i class="g-is-on"></i><span>Now Playing</span><em></em></header>
      <div class="g-pod-now"><img data-art alt=""><div><b data-title></b><span data-artist></span><span data-album></span><small data-count></small></div></div>
      <div class="g-pod-bar"><span data-a></span><div><i></i></div><span data-b></span></div><ol class="g-pod-list" hidden></ol></div>
    <div class="g-wheel"><button class="m" data-pod="menu">MENU</button><button class="p" data-ctl="prev" aria-label="Previous"><svg><use href="#i-prev"/></svg></button><button class="n" data-ctl="next" aria-label="Next"><svg><use href="#i-next"/></svg></button><button class="y" data-ctl="play" aria-label="Play"><svg><use href="#i-play"/></svg></button><button class="c" data-pod="pick" aria-label="Select"></button></div></div>`,
  wire(el) {
    const list = $(".g-pod-list", el), now = [$(".g-pod-now", el), $(".g-pod-bar", el)];
    let rows = [], at = 0, spun = 0, shown;
    const draw = () => {
      list.innerHTML = rows.map((r, i) => `<li class="${i === at ? "on" : ""}">${esc(r.text)}</li>`).join("");
      list.children[at]?.scrollIntoView({ block: "nearest" });
    };
    const open = (on) => { list.hidden = !on; now.forEach((x) => (x.hidden = on)); $("header span", el).textContent = on ? "Pulsar" : "Now Playing"; };
    const menu = () => {
      rows = [{ text: "Now Playing", run: () => open(false) }, { text: "Shuffle Songs", run: () => { ctx.playList("liked"); open(false); } }, ...ctx.lists().map((p) => ({ text: p.name, run: () => { ctx.playList(p.id); open(false); } })), { text: "Close the iPod", run: () => ctx.close() }];
      at = 0; open(true); draw();
    };
    el.addEventListener("click", (e) => {
      const b = e.target.closest("[data-pod]")?.dataset.pod, li = e.target.closest(".g-pod-list li");
      if (b === "menu") list.hidden ? menu() : open(false);
      else if (b === "pick") list.hidden ? menu() : rows[at].run();
      else if (li) rows[[...list.children].indexOf(li)].run();
    });
    turn($(".g-wheel", el), (d) => {
      if (list.hidden) {
        louder(d * 0.8);
        $("header span", el).textContent = `Volume ${Math.round(ctx.volume() * 100)}%`;
        clearTimeout(shown);
        shown = setTimeout(() => { if (list.hidden) $("header span", el).textContent = "Now Playing"; }, 1200);
        return;
      }
      spun += d * 16;
      while (Math.abs(spun) >= 1) { at = Math.max(0, Math.min(rows.length - 1, at + Math.sign(spun))); spun -= Math.sign(spun); draw(); }
    });
    slide($(".g-pod-bar div", el), (x, done) => done && ctx.seek(x));
  },
  draw: (el, t, s) => { set(el, "[data-album]", t?.album ?? ""); set(el, "[data-count]", s?.queue?.length ? `${s.index + 1} of ${s.queue.length}` : ""); },
  tick(el, pos, dur) { set(el, "[data-a]", clock(pos)); set(el, "[data-b]", `-${clock(Math.max(0, dur - pos))}`); $(".g-pod-bar i", el).style.width = `${dur ? (pos / dur) * 100 : 0}%`; },
};

const winamp = {
  name: "Winamp",
  html: `<div class="g-amp"><div class="g-amp-top"><i></i><b>PULSAR</b><i></i></div>
      <div class="g-amp-main"><div class="g-led"><div><em data-state>▶</em><strong data-time>0:00</strong></div><canvas width="152" height="32"></canvas></div>
        <div class="g-amp-side"><div class="g-marquee"><span data-line></span></div><p><b>192</b> kbps <b>44</b> kHz <u>stereo</u></p><div class="g-slide v" data-vol role="slider" aria-label="Volume"><i></i></div></div></div>
      <div class="g-slide s" data-seek role="slider" aria-label="Seek"><i></i></div>
      <div class="g-amp-keys">${keys()}<span></span><button data-ctl="shuffle">SHUFFLE</button><button data-ctl="repeat" data-mode="off">REP</button></div></div>
    <div class="g-amp list"><div class="g-amp-top"><i></i><b>PLAYLIST</b><i></i></div><ol></ol></div>`,
  wire(el) {
    slide($("[data-vol]", el), (x) => ctx.setVolume(x));
    slide($("[data-seek]", el), (x, done) => done && ctx.seek(x));
    el.addEventListener("dblclick", (e) => { const li = e.target.closest("ol li"); if (li) ctx.jump(Number(li.dataset.i)); });
  },
  draw(el, t, s) {
    set(el, "[data-line]", t ? `${s.index + 1}. ${artists(t)} - ${t.title} (${clock(t.duration)})  ***  ` : "Pulsar, it really beams  ***  ");
    set(el, "[data-state]", s?.playing ? "▶" : "❚❚");
    const from = Math.max(0, (s?.index ?? 0) - 3);
    $("ol", el).innerHTML = (s?.queue ?? []).slice(from, from + 40).map((x, i) => `<li data-i="${from + i}" class="${from + i === s.index ? "on" : ""}"><span>${from + i + 1}. ${esc(artists(x))} - ${esc(x.title)}</span><em>${clock(x.duration)}</em></li>`).join("");
  },
  tick(el, pos, dur) {
    set(el, "[data-time]", clock(pos));
    $("[data-seek] i", el).style.left = `${dur ? (pos / dur) * 100 : 0}%`;
    $("[data-vol] i", el).style.left = `${ctx.volume() * 100}%`;
  },
  level: new Float32Array(32), tops: new Float32Array(19),
  frame(el, a) {
    const g = $("canvas", el).getContext("2d"), b = bands(a.bins, a, this.level);
    g.fillStyle = "#000"; g.fillRect(0, 0, 152, 32);
    for (let i = 0; i < 19; i++) {
      const v = Math.round(Math.min(1, b[Math.round((i / 18) * 31)] * 1.15) * 15);
      for (let k = 0; k < v; k++) { g.fillStyle = k > 12 ? "#ef3110" : k > 8 ? "#d6b521" : "#29ce10"; g.fillRect(i * 8, 30 - k * 2, 6, 1); }
      this.tops[i] = Math.max(v, this.tops[i] - 0.18);
      if (this.tops[i] > 0.5) { g.fillStyle = "#b8bcc4"; g.fillRect(i * 8, 30 - Math.round(this.tops[i]) * 2, 6, 1); }
    }
  },
};

const car = {
  name: "Car stereo",
  html: `<div class="g-car"><button class="g-dial" data-vol aria-label="Volume: turn it"><i></i><span>VOL</span></button>
    <div class="g-vfd"><div class="g-vfd-top"><span>PLR</span><span class="g-loud">LOUD</span><span data-count></span><strong data-time></strong></div><div class="g-vfd-line"><span data-line></span></div><canvas width="320" height="38"></canvas></div>
    <div class="g-car-keys">${keys()}</div><div class="g-presets"></div><div class="g-slot"></div></div>`,
  wire(el) {
    turn($(".g-dial", el), louder);
    $(".g-presets", el).innerHTML = ctx.lists().slice(0, 6).map((p, i) => `<button data-list="${esc(p.id)}" title="${esc(p.name)}"><b>${i + 1}</b>${esc(p.name)}</button>`).join("");
    el.addEventListener("click", (e) => { const b = e.target.closest("[data-list]"); if (b) ctx.playList(b.dataset.list); });
  },
  draw(el, t, s) { set(el, "[data-line]", t ? `${t.title}  -  ${artists(t)}     ` : "NO DISC     "); set(el, "[data-count]", s?.queue?.length ? `TR ${String(s.index + 1).padStart(2, "0")}` : ""); },
  tick(el, pos) { set(el, "[data-time]", clock(pos)); $(".g-dial", el).style.setProperty("--turn", ctx.volume()); },
  level: new Float32Array(32),
  frame(el, a) {
    const c = $("canvas", el), g = c.getContext("2d"), b = bands(a.bins, a, this.level);
    g.clearRect(0, 0, 320, 38);
    for (let i = 0; i < 32; i++) for (let k = 0; k < 9; k++) { g.fillStyle = k < Math.round(b[i] * 10) ? (k > 6 ? "#ff9a5c" : "#7ff3e4") : "rgb(127 243 228 / .09)"; g.fillRect(i * 10, 34 - k * 4, 8, 2.6); }
  },
};

const zune = {
  name: "Zune",
  html: `<div class="g-zune"><div class="g-zune-screen"><img data-art alt=""><div class="g-zune-words"><strong data-artist></strong><b data-title></b><span data-album></span></div>
      <div class="g-zune-foot"><div><i></i></div><span data-time></span><p data-next></p></div></div>
    <div class="g-zune-pad"><button data-zune="back" aria-label="Close">⟵</button><button class="pad" data-ctl="play" aria-label="Play"><svg><use href="#i-play"/></svg></button><button data-ctl="next" aria-label="Next"><svg><use href="#i-next"/></svg></button></div></div>`,
  wire(el) { $("[data-zune]", el).addEventListener("click", () => ctx.close()); turn($(".pad", el), louder); slide($(".g-zune-foot div", el), (x, done) => done && ctx.seek(x)); },
  draw(el, t, s) { set(el, "[data-album]", t?.album ?? ""); const n = s?.queue?.[s.index + 1]; set(el, "[data-next]", n ? `next  ${n.title}` : ""); },
  tick(el, pos, dur) { set(el, "[data-time]", `${clock(pos)} / ${clock(dur)}`); $(".g-zune-foot i", el).style.width = `${dur ? (pos / dur) * 100 : 0}%`; },
};

const LETTERS = "ABCDEFGH";
const jukebox = {
  name: "Jukebox",
  html: `<div class="g-juke"><div class="g-arch"><i></i><i></i><i></i></div><div class="g-juke-top"><img data-art alt=""><div class="g-juke-spin"><img data-art alt=""></div><div class="g-juke-now"><b data-title></b><span data-artist></span></div></div>
    <div class="g-strips"></div><div class="g-juke-pick"><div class="g-juke-read" aria-live="polite">-- </div><div class="g-juke-keys">${[...LETTERS].map((x) => `<button data-juke="${x}">${x}</button>`).join("")}${[1, 2, 3, 4, 5, 6, 7, 8].map((x) => `<button data-juke="${x}">${x}</button>`).join("")}</div></div>
    <div class="g-juke-foot">${keys()}</div></div>`,
  wire(el) {
    let letter = "";
    const say = (text) => ($(".g-juke-read", el).textContent = text);
    const press = (k) => {
      if (LETTERS.includes(k)) { letter = k; el.dataset.page = LETTERS.indexOf(k) >> 1; this.strips(el); return say(`${k}-`); }
      if (!letter) return;
      const i = LETTERS.indexOf(letter) * 8 + Number(k) - 1, t = (this.songs ?? [])[i];
      say(`${letter}${k}`);
      letter = "";
      if (t) ctx.jump(i); else setTimeout(() => say("--"), 700);
    };
    el.addEventListener("click", (e) => {
      const b = e.target.closest("[data-juke]")?.dataset.juke, at = e.target.closest("[data-at]")?.dataset.at;
      if (b) press(b);
      if (at) { say(`${LETTERS[at >> 3]}${(at % 8) + 1}`); ctx.jump(Number(at)); }
    });
    this.keys && removeEventListener("keydown", this.keys, true);
    this.keys = (e) => {
      if (!el.isConnected) return removeEventListener("keydown", this.keys, true);
      const k = e.key.toUpperCase();
      if (e.ctrlKey || e.metaKey || e.altKey || !(LETTERS.includes(k) && k.length === 1 && k !== "F" || (letter && /^[1-8]$/.test(k)))) return;
      e.preventDefault(); e.stopPropagation(); press(k);
    };
    addEventListener("keydown", this.keys, true);
  },
  strips(el) {
    const page = Number(el.dataset.page ?? 0), from = page * 16;
    $(".g-strips", el).innerHTML = Array.from({ length: 16 }, (_, i) => from + i).map((i) => { const t = this.songs[i]; return `<button data-at="${i}" class="${i === this.at ? "on" : ""}"${t ? "" : " disabled"}><em>${LETTERS[i >> 3]}${(i % 8) + 1}</em><span><b>${esc(t?.title ?? "")}</b><small>${esc(t ? artists(t) : "")}</small></span></button>`; }).join("");
  },
  draw(el, t, s) {
    const at = s?.index ?? 0, new_ = this.at !== at || !el.dataset.page;
    this.songs = (s?.queue ?? []).slice(0, 64); this.at = at;
    if (new_ && at < 64) { el.dataset.page = at >> 4; $(".g-juke-read", el).textContent = t ? `${LETTERS[at >> 3]}${(at % 8) + 1}` : "--"; }
    this.strips(el);
  },
};

const boombox = {
  name: "Boombox",
  html: `<div class="g-boom"><i class="g-handle"></i><div class="g-boom-top"><button class="g-boom-dial" data-vol aria-label="Volume: turn it"></button><div class="g-vus"><canvas width="300" height="40"></canvas></div><div class="g-tuner" data-seek role="slider" aria-label="Seek"><i></i><span>88</span><span>92</span><span>96</span><span>100</span><span>104</span><span>108</span></div></div>
    <div class="g-cone l"><i></i></div><div class="g-cone r"><i></i></div>
    <div class="g-boom-deck"><div class="g-boom-tape"><img data-art alt=""><b data-title></b><span data-artist></span><div><i class="g-cog"></i><i class="g-cog"></i></div></div><div class="g-boom-keys">${keys()}<button data-ctl="shuffle" aria-label="Shuffle"><svg><use href="#i-shuffle"/></svg></button></div></div></div>`,
  wire(el) { turn($("[data-vol]", el), louder); slide($("[data-seek]", el), (x, done) => done && ctx.seek(x)); },
  tick(el, pos, dur) { $(".g-tuner i", el).style.left = `${4 + (dur ? pos / dur : 0) * 92}%`; $(".g-boom-dial", el).style.setProperty("--turn", ctx.volume()); },
  level: new Float32Array(32),
  frame(el, a) {
    const b = bands(a.bins, a, this.level), low = (b[0] + b[1] + b[2]) / 3, c = $("canvas", el), g = c.getContext("2d");
    el.style.setProperty("--thump", motionless() ? 0 : low.toFixed(3));
    g.clearRect(0, 0, 300, 40);
    for (const [row, v] of [[0, b[4]], [1, b[14]]]) for (let i = 0; i < 25; i++) { g.fillStyle = i < Math.round(v * 28) ? (i > 19 ? "#ff4a35" : i > 14 ? "#ffc83d" : "#48e06a") : "rgb(255 255 255 / .08)"; g.fillRect(i * 12, row * 21 + 3, 9, 14); }
  },
};

const walkman = {
  name: "Walkman",
  html: `<div class="g-walk"><div class="g-walk-side">${keys()}</div><b class="g-walk-name">PULSAR</b><small class="g-walk-sub">STEREO CASSETTE PLAYER</small>
    <div class="g-walk-door"><div class="g-walk-tape"><p><b data-title></b><span data-artist></span></p><div class="g-window"><div class="g-reel l"><i></i></div><div class="g-reel r"><i></i></div></div></div></div>
    <div class="g-walk-foot"><span data-time></span><div class="g-walk-vol" data-vol role="slider" aria-label="Volume"><i></i></div><em class="g-walk-led">BATT</em></div></div>`,
  wire: (el) => slide($("[data-vol]", el), (x) => ctx.setVolume(x)),
  tick(el, pos, dur) { cassette.tick(el, pos, dur); $(".g-walk-vol i", el).style.left = `${ctx.volume() * 100}%`; },
};

const reel = {
  name: "Reel-to-reel",
  html: `<div class="g-r2r"><div class="g-spool l"><i></i></div><div class="g-spool r"><i></i></div><svg class="g-ribbon" viewBox="0 0 620 330"><path/></svg><div class="g-heads"><i></i><i></i><i></i></div>
    <div class="g-r2r-foot"><div class="g-vu"><i></i><span>VU</span></div><div class="g-r2r-mid"><b data-title></b><span data-artist></span><div class="g-r2r-count" data-count>0000</div><div class="g-r2r-keys">${keys()}</div></div><div class="g-vu"><i></i><span>VU</span></div></div></div>`,
  wire: (el) => turn($(".g-spool.r", el), (d) => ctx.seekBy?.(d * 30)),
  tick(el, pos, dur) {
    const p = dur ? pos / dur : 0, l = 0.44 + Math.sqrt(1 - p) * 0.5, r = 0.44 + Math.sqrt(p) * 0.5, el2 = $(".g-r2r", el);
    el2.style.setProperty("--l", l); el2.style.setProperty("--r", r);
    set(el, "[data-count]", String(Math.floor(pos * 1.9)).padStart(4, "0"));
    // the tape leaves each reel where a straight line to the heads just touches it
    const touch = (cx, px, R, side) => { const dx = cx - px, dy = 150 - 306, d = Math.hypot(dx, dy), a = Math.atan2(dy, dx) + side * Math.asin(R / d), n = Math.sqrt(d * d - R * R); return `${px + Math.cos(a) * n} ${306 + Math.sin(a) * n}`; };
    $(".g-ribbon path", el).setAttribute("d", `M${touch(160, 244, 124 * l, -1)} L244 306 L376 306 L${touch(460, 376, 124 * r, 1)}`);
  },
  level: new Float32Array(32), needles: [0, 0],
  frame(el, a) {
    const b = bands(a.bins, a, this.level);
    $$(".g-vu i", el).forEach((n, i) => { const v = Math.min(1, (i ? b[10] + b[12] : b[3] + b[6]) * 0.6); this.needles[i] += (v - this.needles[i]) * (v > this.needles[i] ? 0.25 : 0.08); n.style.rotate = `${-46 + this.needles[i] * 92}deg`; });
  },
};
const motionless = () => document.documentElement.dataset.motion === "none";

export const GADGETS = { turntable, jukebox, boombox, walkman, reel, cassette, ipod, winamp, car, zune };

/** Puts one in `box`. ask(): the same as scenes.js. Returns { draw(state), tick(pos, dur), stop() }. */
export function open(box, id, ask) {
  const it = GADGETS[id];
  box.className = `stage-gadget is-${id}`;
  const el = document.createElement("div");
  el.className = "gadget";
  el.innerHTML = it.html;
  box.replaceChildren(el);
  it.wire?.(el);
  let on = true, wide = 0, tall = 0;
  const fit = () => {  // they're drawn at one size and grow or shrink to the screen
    if (box.clientWidth === wide && box.clientHeight === tall) return;
    wide = box.clientWidth; tall = box.clientHeight;
    el.style.zoom = Math.min((wide - 28) / Number(getComputedStyle(el).getPropertyValue("--w")), (tall - 28) / Number(getComputedStyle(el).getPropertyValue("--h")), 2.2);
  };
  const step = () => { if (!on) return; fit(); if (!document.hidden) it.frame?.(el, ask()); };
  step();
  const end = frames(step, 60, { away: 24 });
  return {
    draw(s) {
      const t = s?.current;
      el.classList.toggle("on", !!s?.playing);
      set(el, "[data-title]", t?.title ?? "Nothing playing");
      set(el, "[data-artist]", t ? artists(t) : "");
      pic(el, t);
      it.draw?.(el, t, s);
    },
    tick: (pos, dur) => it.tick?.(el, pos, dur),
    stop() { on = false; end(); box.replaceChildren(); box.className = "stage-gadget"; },
  };
}
