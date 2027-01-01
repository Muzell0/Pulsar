// Your ears (#/ears): a two-minute tone test that tunes the sound to each ear, and how loud your week was.
// Everything here stays on this device.

import { clientId, getToken } from "./api.js";
import { $, $$, esc, notice, toast } from "./ui.js";
import { loadSound, saveSound } from "./sound.js";
import { isIOS } from "./engine.js";

export const TONES = [500, 1000, 2000, 4000, 8000, 12000];
const TEST = "pulsar.ears", WEEK = "pulsar.earweek";
const read = (k, d) => { try { return { ...d, ...JSON.parse(localStorage.getItem(k) || "{}") }; } catch { return { ...d }; } };
const write = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch {} };
const hz = (f) => (f >= 1000 ? `${f / 1000} kHz` : `${f} Hz`);

// ---------- the test ----------
// How much louder than at 1 kHz a tone has to be before a healthy ear hears it (ISO 389-7, rounded).
const USUAL = { 500: 2, 1000: 0, 2000: -3, 4000: -6, 8000: 9, 12000: 11 };
/** What to turn up for each ear, in dB, from where each tone was first heard (dB below full, so -60 is good). */
export function tuning(heard) {
  const all = ["l", "r"].flatMap((e) => TONES.map((f, i) => heard[e][i] - USUAL[f])), best = [...all].sort((a, b) => a - b).slice(0, 5).reduce((a, b) => a + b, 0) / 5;
  const side = (e) => TONES.map((f, i) => {
    const lost = heard[e][i] - USUAL[f] - best;
    return Math.round(Math.max(0, Math.min(9, (lost - 5) * 0.45)) * 2) / 2;  // under 5 dB is just the test being a test, and half of a loss is what sounds natural
  });
  return { l: side("l"), r: side("r") };
}

let testing = null;
function endTest() { testing?.(); testing = null; }
/** Plays each tone in each ear, rising from silence, and hands back where it was heard. */
function runTest(box, done) {
  const ac = new AudioContext(), order = ["l", "r"].flatMap((e) => TONES.map((f, i) => ({ e, f, i })));
  const heard = { l: [], r: [] };
  let at = -1, now = null, timer = 0, early = 0, over = false;
  const stopTone = () => { if (!now) return; now.g.gain.cancelScheduledValues(ac.currentTime); now.g.gain.setTargetAtTime(0, ac.currentTime, 0.02); now.o.stop(ac.currentTime + 0.15); now = null; };
  testing = () => { over = true; clearTimeout(timer); stopTone(); ac.close(); };
  box.innerHTML = `<div class="ear-test"><p class="ear-side"></p><div class="ear-dots">${order.map(() => "<i></i>").join("")}</div>
    <button class="ear-hear" data-hear>I hear it</button><p class="page-sub" role="status">Tap as soon as you hear beeping, even very faintly.</p><button class="ghost small" data-quit>Stop the test</button></div>`;
  const say = (t) => { $("[role=status]", box).textContent = t; };
  const next = () => {
    if (over) return;
    if (++at >= order.length) { const h = heard; endTest(); return done(h); }
    const { e } = order[at];
    $(".ear-side", box).textContent = e === "l" ? "Left ear" : "Right ear";
    $$(".ear-dots i", box).forEach((d, i) => d.classList.toggle("done", i < at));
    timer = setTimeout(tone, 700 + Math.random() * 1800);  // so you can't guess when it starts
  };
  const FROM = -96, RISE = 6;  // dB, and dB a second
  const tone = () => {
    const { e, f } = order[at], o = ac.createOscillator(), beat = ac.createGain(), g = ac.createGain(), pan = ac.createStereoPanner(), t = ac.currentTime + 0.05;
    o.frequency.value = f;
    pan.pan.value = e === "l" ? -1 : 1;
    beat.gain.value = 0;
    for (let k = 0; k < 60; k++) { beat.gain.setTargetAtTime(1, t + k * 0.45, 0.015); beat.gain.setTargetAtTime(0, t + k * 0.45 + 0.25, 0.015); }
    g.gain.setValueAtTime(10 ** (FROM / 20), t);
    g.gain.exponentialRampToValueAtTime(10 ** (-18 / 20), t + (-18 - FROM) / RISE);  // never louder than quiet music
    o.connect(beat).connect(g).connect(pan).connect(ac.destination);
    o.start(t);
    now = { o, g, t };
    timer = setTimeout(() => { note(-12); }, ((-18 - FROM) / RISE + 1.5) * 1000);  // not heard at all
  };
  const note = (db) => { clearTimeout(timer); const { e, i } = order[at]; heard[e][i] = db; stopTone(); next(); };
  box.onclick = (ev) => {
    if (ev.target.closest("[data-quit]")) { endTest(); return done(null); }
    if (!ev.target.closest("[data-hear]")) return;
    const secs = now ? ac.currentTime - now.t : 0;
    if (!now || secs < 0.6) { if (++early > 3) say("Wait until you really hear it. It's quiet between tones."); return; }
    say("");
    note(Math.min(-18, FROM + (secs - 0.35) * RISE));  // a finger is about a third of a second late
  };
  next();
}

const graph = (t) => {
  const x = (i) => 40 + i * 92, y = (g) => 150 - g * 13;
  const line = (list, cls) => `<path class="${cls}" d="${list.map((g, i) => `${i ? "L" : "M"}${x(i)} ${y(g)}`).join("")}"/>${list.map((g, i) => `<circle class="${cls}" cx="${x(i)}" cy="${y(g)}" r="6"/>`).join("")}`;
  return `<svg class="ear-graph" viewBox="0 0 540 190" role="img" aria-label="What each ear gets extra: ${esc(TONES.map((f, i) => `${hz(f)} left ${t.l[i]}, right ${t.r[i]} dB`).join("; "))}">
    ${[0, 3, 6, 9].map((g) => `<line x1="24" x2="520" y1="${y(g)}" y2="${y(g)}"/><text x="0" y="${y(g) + 4}">${g ? `+${g}` : 0}</text>`).join("")}${TONES.map((f, i) => `<text x="${x(i)}" y="180" text-anchor="middle">${hz(f)}</text>`).join("")}${line(t.l, "left")}${line(t.r, "right")}</svg>
    <p class="ear-legend"><span class="left">Left ear</span><span class="right">Right ear</span></p>`;
};

// ---------- the week ----------
// The WHO's advice: 80 dB for 40 hours a week. Every 3 dB more is half the time.
export const SAFE = 40 * 60;
export const dose = (db, minutes) => (db < 65 ? 0 : (minutes * 2 ** ((db - 80) / 3)) / SAFE);
/** A guess at how loud it is in your ears: headphones at full blast do about 102 dB with loud music. */
export function guessDb({ volume, lufs, level }) {
  if (!volume) return 0;
  return 102 + 20 * Math.log10(volume) + (level ?? 0) + Math.max(-20, Math.min(4, (lufs ?? -14) + 14));
}
export const LEVELS = [["Near the top", 0], ["Around three quarters", -8], ["Around half", -18], ["Low", -28]];
const setup = () => read(WEEK, { on: false, level: -8, cap: 0, days: {}, told: 0 });
const dayKey = (d = new Date()) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
export function week(w = setup(), now = new Date()) {
  const days = Array.from({ length: 7 }, (_, i) => { const d = new Date(now.getFullYear(), now.getMonth(), now.getDate() - 6 + i); return { d, ...(w.days[dayKey(d)] ?? { min: 0, dose: 0, sum: 0 }) }; });
  const minutes = days.reduce((n, d) => n + d.min, 0);
  return { days, minutes, dose: days.reduce((n, d) => n + d.dose, 0), db: minutes ? Math.round(days.reduce((n, d) => n + d.sum, 0) / minutes) : 0 };
}
let ctx, hot = 0;
const EVERY = 10;  // seconds
export function init(k) {
  ctx = k;
  cap();
  setInterval(() => {
    const w = setup(), p = w.on && ctx.playing();
    if (!p) { hot = 0; return; }
    const db = guessDb({ ...p, level: w.level }), m = EVERY / 60, day = w.days[dayKey()] ??= { min: 0, dose: 0, sum: 0 };
    day.min += m; day.dose += dose(db, m); day.sum += db * m;
    for (const key of Object.keys(w.days).sort().slice(0, -35)) delete w.days[key];
    hot = db >= 94 ? hot + m : 0;
    const total = week(w).dose, off = Date.now() - w.told > 12 * 3600e3;
    if (off && (total >= 1 || hot > 20)) {
      w.told = Date.now();
      notice(total >= 1 ? "Your ears had a full week" : "That's quite loud", total >= 1 ? "You've reached the amount of loud music that's safe for a week. Quieter from here, or a break, keeps your hearing the way it is." : `About ${Math.round(db)} dB for ${Math.round(hot)} minutes now. A bit lower makes a big difference.`,
        [...(isIOS() ? [] : [["Turn it down a bit", () => ctx.quieter()]]), ["See my week", () => { location.hash = "#/ears"; }]]);
    }
    write(WEEK, w);
  }, EVERY * 1000);
}
const cap = () => { const w = setup(); ctx.cap(w.on && w.cap ? w.cap : 1); };

export function page(main, alive, onLeave) {
  onLeave(endTest);
  const apple = isIOS();
  main.innerHTML = `<div class="page ears-page"><h1 class="page-title">Your ears</h1><section class="ear-tune"></section><section class="ear-week"></section></div>`;
  const tune = $(".ear-tune", main), wk = $(".ear-week", main);
  const drawTune = () => {
    const have = read(TEST, { at: 0 }), s = loadSound(), on = !!s.ears;
    tune.onclick = null;
    tune.innerHTML = `<h2 class="shelf-title">Tuned to your ears</h2>
      ${have.at ? `<p class="page-sub">Tested ${new Date(have.at).toLocaleDateString(undefined, { month: "long", day: "numeric" })}. ${[...have.tune.l, ...have.tune.r].some(Boolean) ? "This is what each ear gets a little more of:" : "Both ears hear everything about evenly, so nothing needs changing."}</p>${graph(have.tune)}
        <label class="switch"><input type="checkbox" data-on${on ? " checked" : ""}>Use this on this device</label>` : `<p class="lede">Nobody's two ears are the same, and the high notes fade with the years. Two minutes of quiet beeps show what yours hear, and Pulsar fills in the rest for each side.</p>`}
      ${apple ? `<p class="page-sub">iPhones can't change the sound of music in a web app, so this works on a PC or Android phone.</p>` : ""}
      <div class="settings-row"><button class="${have.at ? "ghost" : "pill"}" data-test>${have.at ? "Test again" : "Start the test"}</button></div>
      <p class="setting-sub">Use the headphones you usually listen with, in a quiet room, at the volume you usually have. It isn't a medical test. If one ear seems much worse, or anything changed suddenly, let a doctor look.</p>`;
    tune.onchange = (e) => { if ("on" in e.target.dataset) { saveSound({ ears: e.target.checked ? have.tune : null }); toast(e.target.checked ? "Tuned to your ears" : "Back to the way it was"); } };
    tune.onclick = async (e) => {
      if (!e.target.closest("[data-test]")) return;
      ctx.pause();
      runTest(tune, (heard) => {
        if (!alive()) return;
        if (heard) { const t = tuning(heard); write(TEST, { at: Date.now(), heard, tune: t }); saveSound({ ears: [...t.l, ...t.r].some(Boolean) ? t : null }); }
        drawTune();
      });
    };
  };
  const drawWeek = () => {
    const w = setup(), k = week(w), most = Math.max(60, ...k.days.map((d) => d.min)), part = Math.round(k.dose * 100);
    const words = k.dose < 0.5 ? "Easy on your ears." : k.dose < 1 ? "Still fine, getting closer." : "More than is safe for a week.";
    wk.innerHTML = `<h2 class="shelf-title">Your week</h2>
      <label class="switch"><input type="checkbox" data-week${w.on ? " checked" : ""}>Keep an eye on how loud I listen here</label>
      ${w.on ? `${k.minutes >= 1 ? `<div class="ear-nums"><div><b>${part}%</b><span>of what's safe in a week</span></div><div><b>${k.minutes >= 90 ? `${Math.round(k.minutes / 6) / 10} h` : `${Math.round(k.minutes)} min`}</b><span>of listening</span></div><div><b>~${k.db} dB</b><span>on average</span></div></div>
        <div class="ear-meter" role="img" aria-label="${part}% of a safe week"><i style="--w:${Math.min(100, part)}%"${k.dose >= 1 ? " class=over" : ""}></i></div><p>${words}</p>
        <div class="ear-days">${k.days.map((d) => `<span title="${Math.round(d.min)} minutes${d.min ? `, about ${Math.round(d.sum / d.min)} dB` : ""}"><i style="--h:${d.min / most}"></i><small>${d.d.toLocaleDateString(undefined, { weekday: "narrow" })}</small></span>`).join("")}</div>` : `<p class="page-sub">It starts counting with the next song you play here.</p>`}
        <h3 class="setting-h">Where's this device's own volume, usually?</h3><div class="chips flat">${LEVELS.map(([n, v]) => `<button class="chip" data-level="${v}" aria-pressed="${w.level === v}">${n}</button>`).join("")}</div>
        ${apple ? "" : `<h3 class="setting-h">Never louder than</h3><div class="chips flat">${[[0, "No limit"], [0.8, "80%"], [0.6, "60%"], [0.4, "40%"]].map(([v, n]) => `<button class="chip" data-cap="${v}" aria-pressed="${w.cap === v}">${n}</button>`).join("")}</div>`}
        <p class="setting-sub">A guess for ordinary headphones, from ${apple ? "what you picked above (a web app can't see an iPhone's volume)" : "Pulsar's volume"} and how loud each song is. Yours may be louder or quieter. The safe week is the World Health Organization's: 40 hours at 80 dB, half that for every 3 dB more.</p>` : `<p class="page-sub">It counts the minutes and how loud they were, and says so gently when a week gets to be too much.</p>`}`;
  };
  wk.onchange = (e) => { if ("week" in e.target.dataset) { write(WEEK, { ...setup(), on: e.target.checked }); cap(); drawWeek(); } };
  wk.onclick = (e) => {
    const b = e.target.closest("button")?.dataset;
    if (b?.level !== undefined) write(WEEK, { ...setup(), level: Number(b.level) }); else if (b?.cap !== undefined) write(WEEK, { ...setup(), cap: Number(b.cap) }); else return;
    cap(); drawWeek();
  };
  drawTune(); drawWeek();
}

/** Some seconds of a song as sound this page can look at (routes/sound.py). */
export async function clip(ac, body) {
  const r = await fetch("/api/sound/clip", { method: "POST", headers: { "Content-Type": "application/json", "X-Pulsar-Client": clientId, ...(getToken() ? { "X-Pulsar-Token": getToken() } : {}) }, body: JSON.stringify(body) });
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || "That song's sound couldn't be read");
  return ac.decodeAudioData(await r.arrayBuffer());
}
