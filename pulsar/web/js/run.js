// Moving to music: running mode (#/run), where every beat lands on a step, and interval workouts (#/intervals),
// loud for the hard part and quiet for the rest. The songs come from pulsar/running.py.

import { api, post } from "./api.js";
import { $, $$, attempt, esc, plural, toast, undoToast } from "./ui.js";
import * as store from "./store.js";

let ctx;
export const init = (k) => { ctx = k; };
const keep = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch {} };
const kept = (k, d) => { try { return { ...d, ...JSON.parse(localStorage.getItem(k) || "{}") }; } catch { return d; } };
const sources = (now) => `<option value="all">Everything you have</option><option value="liked"${now === "liked" ? " selected" : ""}>Liked Songs</option>${store.summary.playlists.filter((p) => p.count > 10).map((p) => `<option value="playlist:${esc(p.id)}"${now === `playlist:${p.id}` ? " selected" : ""}>${esc(p.name)}</option>`).join("")}`;
const done = (r, said) => (r.undo ? undoToast(said, r.undo) : toast(said));

// ---------- running ----------
const PACES = [["Brisk walk", 120], ["Easy jog", 155], ["Steady run", 165], ["Fast run", 175], ["Sprint", 185]];
export function page(main, alive, onLeave) {
  const s = kept("pulsar.run", { steps: 165, minutes: 30, source: "all", warm: true });
  let stop = null;
  onLeave(() => stop?.());
  const counts = window.isSecureContext && "DeviceMotionEvent" in window && matchMedia("(pointer: coarse)").matches;
  main.innerHTML = `<div class="page move-page"><h1 class="page-title">Running mode</h1><p class="lede">Songs with as many beats as your steps. Each one is sped up or slowed down a hair, so every beat lands on a step.</p>
    <div class="move-dial"><b></b><span>steps a minute</span></div>
    <input type="range" min="100" max="200" value="${s.steps}" aria-label="Steps a minute">
    <div class="chips flat">${PACES.map(([n, v]) => `<button class="chip" data-steps="${v}">${n}</button>`).join("")}${counts ? `<button class="chip" data-count>Count my steps</button>` : ""}</div>
    <div class="move-form"><label class="field">Minutes<input type="number" name="minutes" min="5" max="360" inputmode="numeric" value="${s.minutes}"></label><label class="field">Songs from<select name="source">${sources(s.source)}</select></label></div>
    <label class="switch"><input type="checkbox" name="warm"${s.warm ? " checked" : ""}>Start easy, finish strong</label>
    <div class="settings-row"><button class="pill big" data-go>Start running</button><a class="ghost" href="#/intervals">Interval workout</a></div></div>`;
  const dial = $(".move-dial b", main), slide = $("input[type=range]", main);
  const draw = () => {
    dial.textContent = s.steps;
    dial.parentElement.style.setProperty("--step", `${60 / s.steps}s`);
    slide.value = s.steps;
    slide.style.setProperty("--fill", `${s.steps - 100}%`);
    $$("[data-steps]", main).forEach((b) => b.setAttribute("aria-pressed", String(Number(b.dataset.steps) === s.steps)));
    keep("pulsar.run", s);
  };
  slide.oninput = () => { s.steps = Number(slide.value); draw(); };
  main.onchange = (e) => { if (e.target.name === "warm") s.warm = e.target.checked; if (e.target.name === "source") s.source = e.target.value; if (e.target.name === "minutes") s.minutes = Math.max(5, Math.min(360, Number(e.target.value) || 30)); keep("pulsar.run", s); };
  main.onclick = async (e) => {
    const b = e.target.closest("button");
    if (b?.dataset.steps) { s.steps = Number(b.dataset.steps); draw(); }
    if (b && "count" in b.dataset) {
      const got = await count(b, (f) => { stop = f; });
      if (alive() && got) { s.steps = got; draw(); toast(`${got} steps a minute`); }
    }
    if (b && "go" in b.dataset) {
      b.disabled = true;
      const r = await attempt(() => post("/api/player/run", s));
      b.disabled = false;
      if (r) done(r, `${plural(r.songs, "song")} at ${s.steps} steps a minute, about ${r.minutes} minutes`);
    }
  };
  draw();
}

/** Steps a minute from how the phone shook: samples [{t: ms, v: how hard}]. */
export function cadence(samples) {
  if (samples.length < 50) return 0;
  const mean = samples.reduce((n, s) => n + s.v, 0) / samples.length, x = samples.map((s) => s.v - mean);
  const dt = (samples.at(-1).t - samples[0].t) / (samples.length - 1);
  let best = 0, top = 0;
  const all = x.reduce((n, v) => n + v * v, 0) / x.length;
  for (let spm = 100; spm <= 200; spm++) {
    const lag = 60000 / spm / dt, i = Math.floor(lag), f = lag - i;
    let sum = 0, n = 0;
    for (let k = 0; k + i + 1 < x.length; k++, n++) sum += x[k] * (x[k + i] * (1 - f) + x[k + i + 1] * f);
    if (sum / n > top) { top = sum / n; best = spm; }
  }
  return top > all * 0.25 ? best : 0;
}
async function count(b, onStop) {
  if (DeviceMotionEvent.requestPermission && await DeviceMotionEvent.requestPermission().catch(() => "") !== "granted") { toast("The phone didn't allow it"); return 0; }
  const got = [], hear = (e) => { const a = e.accelerationIncludingGravity; if (a?.x != null) got.push({ t: performance.now(), v: Math.hypot(a.x, a.y, a.z) }); }, was = b.textContent;
  addEventListener("devicemotion", hear);
  b.disabled = true;
  let off = false;
  onStop(() => { off = true; });
  for (let i = 12; i && !off; i--) { b.textContent = `Keep moving, ${i}`; await new Promise((ok) => setTimeout(ok, 1000)); }
  removeEventListener("devicemotion", hear);
  b.textContent = was; b.disabled = false;
  const steps = cadence(got.slice(Math.floor(got.length / 6)));
  if (!steps && !off) toast("Couldn't feel your steps. Hold the phone in your hand while you run.");
  return steps;
}

// ---------- intervals ----------
/** Where a workout is at a second: { part: "ready"|"work"|"rest"|"done", round, left, of }. */
export function at(sec, w) {
  if (sec < w.ready) return { part: "ready", round: 1, left: w.ready - sec, of: w.ready };
  const t = sec - w.ready, both = w.work + w.rest, round = Math.floor(t / both) + 1, inside = t % both;
  if (round > w.rounds || (round === w.rounds && inside >= w.work)) return { part: "done", round: w.rounds, left: 0, of: 1 };  // no rest after the last one
  return inside < w.work ? { part: "work", round, left: w.work - inside, of: w.work } : { part: "rest", round, left: both - inside, of: w.rest };
}
const SLEPT = 90e3;  // a tab out of sight still gets a turn every minute: longer than this and the device slept
const PLANS = [["Tabata", 20, 10, 8], ["Classic", 40, 20, 10], ["Long", 60, 30, 10], ["Boxing", 180, 60, 6]];
export function intervals(main, alive, onLeave) {
  const s = kept("pulsar.intervals", { work: 40, rest: 20, rounds: 10, source: "all", ready: 10 });
  let going = null;
  const stop = () => { if (!going) return; clearInterval(going.timer); going.awake?.release?.().catch(() => {}); going.ac.close(); going = null; ctx.loud(1); };
  onLeave(stop);
  const total = () => s.ready + s.rounds * (s.work + s.rest) - s.rest, mins = (n) => `${Math.floor(n / 60)}:${String(Math.round(n % 60)).padStart(2, "0")}`;
  const setup = () => {
    main.innerHTML = `<div class="page move-page"><h1 class="page-title">Interval workout</h1><p class="lede">Your hardest-hitting songs, loud while you work and quiet while you rest. It counts you in and beeps when to switch.</p>
      <div class="chips flat">${PLANS.map(([n, w, r, c]) => `<button class="chip" data-plan="${w},${r},${c}" aria-pressed="${s.work === w && s.rest === r && s.rounds === c}">${n}</button>`).join("")}</div>
      <div class="move-form three"><label class="field">Work, seconds<input type="number" name="work" min="5" max="600" inputmode="numeric" value="${s.work}"></label><label class="field">Rest, seconds<input type="number" name="rest" min="5" max="600" inputmode="numeric" value="${s.rest}"></label><label class="field">Rounds<input type="number" name="rounds" min="1" max="50" inputmode="numeric" value="${s.rounds}"></label></div>
      <label class="field">Songs from<select name="source">${sources(s.source)}</select></label>
      <div class="settings-row"><button class="pill big" data-go>Start, ${mins(total())}</button><a class="ghost" href="#/run">Running mode</a></div></div>`;
  };
  main.onchange = (e) => { const n = e.target.name; if (n === "source") s.source = e.target.value; else if (n) s[n] = Math.max(Number(e.target.min), Math.min(Number(e.target.max), Math.round(Number(e.target.value)) || s[n])); keep("pulsar.intervals", s); setup(); };
  main.onclick = async (e) => {
    const b = e.target.closest("button");
    if (b?.dataset.plan) { [s.work, s.rest, s.rounds] = b.dataset.plan.split(",").map(Number); keep("pulsar.intervals", s); setup(); }
    if (b && "stop" in b.dataset) { stop(); setup(); }
    if (b && "hold" in b.dataset && going) { going.held ? (going.from += performance.now() - going.held, going.held = null, going.seen = performance.now()) : (going.held = performance.now()); b.textContent = going.held ? "Go on" : "Hold"; }
    if (b && "go" in b.dataset) {
      const ac = new AudioContext();  // made while the tap still counts, or phones keep it silent
      b.disabled = true;
      const r = await attempt(() => post("/api/player/workout", { minutes: total() / 60, source: s.source }));
      if (!r || !alive()) { b.disabled = false; ac.close(); return; }
      start(ac);
    }
  };
  function beep(f, long = 0.13, v = 0.35) {
    const { ac } = going, o = ac.createOscillator(), g = ac.createGain(), t = ac.currentTime;
    o.type = "square"; o.frequency.value = f; o.connect(g).connect(ac.destination);
    g.gain.setValueAtTime(v * 0.4, t); g.gain.setValueAtTime(v * 0.4, t + long - 0.02); g.gain.linearRampToValueAtTime(0, t + long);
    o.start(t); o.stop(t + long);
  }
  function start(ac) {
    going = { ac, from: performance.now(), seen: performance.now(), held: null };
    navigator.wakeLock?.request("screen").then((l) => (going ? (going.awake = l) : l.release()), () => {});
    main.innerHTML = `<div class="page move-page"><div class="interval" data-part="ready"><svg viewBox="0 0 200 200" aria-hidden="true"><circle cx="100" cy="100" r="92"/><circle cx="100" cy="100" r="92" pathLength="100" class="go"/></svg><div><b></b><strong></strong><small></small></div></div>
      <p class="sr-only" role="status"></p><div class="settings-row"><button class="pill big" data-hold>Hold</button><button class="ghost" data-stop>Stop</button></div></div>`;
    const box = $(".interval", main), says = { ready: "Get ready", work: "Go", rest: "Rest", done: "Done" };
    let part = "", second = 0;
    ctx.loud(0.35);
    const tick = () => {
      if (!going || going.held) return;
      const now = performance.now();
      if (now - going.seen > SLEPT) { going.held = going.seen; $("[data-hold]", main).textContent = "Go on"; return toast("On hold while this device was asleep", { seen: true }); }
      going.seen = now;
      const n = at((performance.now() - going.from) / 1000, s), sec = Math.ceil(n.left);
      if (n.part !== part) {
        part = n.part;
        box.dataset.part = part;
        $("strong", box).textContent = says[part];
        $("[role=status]", main).textContent = says[part];
        ctx.loud(part === "work" || part === "done" ? 1 : 0.35);
        if (part === "work") beep(1050, 0.5); else if (part === "rest") beep(520, 0.5);
        navigator.vibrate?.(part === "work" ? [200, 80, 200] : 300);
      } else if (sec !== second && sec <= 3 && sec > 0) beep(780);
      second = sec;
      $("b", box).textContent = part === "done" ? "" : sec;
      $("small", box).textContent = part === "done" ? `${plural(s.rounds, "round")}. Nice work.` : `Round ${n.round} of ${s.rounds}`;
      box.style.setProperty("--left", n.left / n.of);
      if (part === "done") { [660, 880, 1100].forEach((f, i) => setTimeout(() => going && beep(f, 0.2), i * 160)); clearInterval(going.timer); setTimeout(stop, 1200); $("[data-hold]", main)?.remove(); $("[data-stop]", main).textContent = "Again"; }
    };
    tick();
    going.timer = setInterval(tick, 100);
  }
  setup();
}
