// The player's own options: speed, looping a section, stopping after this song, and this device's
// sound (night listening, mono, balance). The small labels under the title show what's on.

import { api, post } from "./api.js";
import { $, $$, esc, clock, toast, notice, attempt, openMenu, openDialog, zoom } from "./ui.js";
import { loadSound, saveSound, balanceWords } from "./sound.js";
import * as store from "./store.js";
import * as wave from "./wave.js";

export const SPEEDS = [0.5, 0.75, 0.9, 1, 1.1, 1.25, 1.5, 1.75, 2];
export const speedWords = (s) => `${Number(s)}x`;
const LONG = 1200;

let ctx;  // { state, position, setSleep }
export const init = (k) => { ctx = k; };

const setSpeed = async (speed) => {
  const long = (ctx.state().current?.duration || 0) >= LONG;
  if (await attempt(() => post("/api/player/speed", { speed }))) toast(speed === 1 ? "Normal speed" : `${speedWords(speed)} speed${long ? ". Long mixes and podcasts keep it." : ""}`);
};
const loop = (body) => attempt(() => post("/api/player/loop", body));
async function loopSection() {
  const t = ctx.state().current, now = ctx.position(), had = ctx.state().loop;
  const r = await pickSection({ title: "Loop a section", text: "Plays only this part, over and over, until you stop it or change songs.", track: t, ok: "Loop it",
    start: had?.start ?? Math.max(0, now - 5), end: had?.end ?? Math.min(t.duration || now + 15, now + 10) });
  if (r && await loop(r)) toast(`Looping ${clock(r.start)} to ${clock(r.end)}`);
}

/** Your own start and end for a song, wherever it plays. */
export async function songEnds(t) {
  const had = await attempt(() => api(`/api/songs/${encodeURIComponent(t.id)}`));
  if (!had) return;
  const r = await pickSection({ title: "Where it starts and ends", text: `${t.title} will always play this part. Good for long intros and outros.`, track: t, ok: "Save",
    start: had.start ?? 0, end: had.end ?? t.duration, clear: had.start || had.end ? "Play all of it" : "" });
  if (!r) return;
  const whole = r === "clear";
  const body = { track: store.clean(t), start: whole || r.start < 0.5 ? null : r.start, end: whole || r.end > t.duration - 0.5 ? null : r.end };
  if (await attempt(() => api("/api/songs", { method: "PUT", body }))) toast(body.start || body.end ? `${t.title} plays from ${clock(body.start || 0)} to ${clock(body.end || t.duration)} now` : `${t.title} plays all the way through`);
}

/** Two handles on the song's waveform. Resolves to { start, end }, "clear", or null. */
function pickSection({ title, text, track, start, end, ok, clear = "" }) {
  const d = openDialog("section-dialog", "section-dialog"), dur = track.duration || Math.max(end, 60);
  const here = () => ctx.state().current?.id === track.id;
  d.innerHTML = `<form method="dialog"><h2>${esc(title)}</h2><p>${esc(text)}</p>
    <div class="section-wave"><canvas aria-hidden="true"></canvas><i class="section-on"></i><i class="section-now"></i></div>
    ${[["start", "Start", start], ["end", "End", end]].map(([k, l, v]) => `<div class="section-row"><label for="section-${k}">${l}</label>
      <input type="range" id="section-${k}" data-k="${k}" min="0" max="${dur}" step="0.1" value="${v}"><output></output>
      <button type="button" class="ghost small" data-now="${k}" ${here() ? "" : "hidden"}>Right here</button></div>`).join("")}
    <div class="dialog-actions">${clear ? `<button type="button" class="ghost" data-close="clear">${esc(clear)}</button>` : ""}<button type="button" class="ghost" data-close="">Cancel</button><button class="pill" value="ok">${esc(ok)}</button></div></form>`;
  const inputs = { start: $("#section-start", d), end: $("#section-end", d) }, canvas = $("canvas", d);
  const draw = () => {
    const a = Number(inputs.start.value), b = Number(inputs.end.value);
    for (const x of Object.values(inputs)) { x.nextElementSibling.textContent = clock(Number(x.value)); x.style.setProperty("--fill", `${(x.value / dur) * 100}%`); }
    Object.assign($(".section-on", d).style, { left: `${(a / dur) * 100}%`, width: `${((b - a) / dur) * 100}%` });
  };
  const change = (k, v) => {
    inputs[k].value = v;
    if (k === "start" && Number(v) > inputs.end.value - 1) inputs.end.value = Math.min(dur, Number(v) + 1);
    if (k === "end" && Number(v) < Number(inputs.start.value) + 1) inputs.start.value = Math.max(0, v - 1);
    draw();
  };
  Object.entries(inputs).forEach(([k, x]) => x.addEventListener("input", () => change(k, x.value)));
  $$("[data-now]", d).forEach((b) => b.addEventListener("click", () => change(b.dataset.now, ctx.position())));
  const follow = setInterval(() => { const n = $(".section-now", d); n.hidden = !here(); n.style.left = `${Math.min(1, ctx.position() / dur) * 100}%`; }, 200);
  $$("[data-close]", d).forEach((b) => b.addEventListener("click", () => d.close(b.dataset.close)));
  d.returnValue = "";
  d.showModal();
  draw();
  wave.draw(canvas, wave.peaksOf(track.id), 1);
  wave.load(track.id, () => d.open).then(() => d.open && wave.draw(canvas, wave.peaksOf(track.id), 1));
  return new Promise((done) => d.addEventListener("close", () => {
    clearInterval(follow);
    const out = d.returnValue;
    done(out === "clear" ? "clear" : out === "ok" ? { start: Number(inputs.start.value), end: Number(inputs.end.value) } : null);
  }, { once: true }));
}

export async function hearing(t = ctx.state().current) {
  if (!t) return toast("Play something first");
  const r = await attempt(() => api(`/api/format/${encodeURIComponent(t.id)}`));
  if (!r) return;
  const s = loadSound();
  notice("What you're hearing", [`${t.title}: ${r.where}.`, `${r.words}.`, r.lufs != null ? `It's mastered at ${r.lufs.toFixed(1)} LUFS.` : "",
    s.night ? "Night listening is on." : "", s.mono ? "Mono is on." : "", s.balance ? `Balance: ${balanceWords(s.balance)}.` : ""].filter(Boolean).join(" "));
}

const stopAfter = () => ctx.setSleep(ctx.state().sleep?.end_of_song ? {} : { end_of_song: true }, ctx.state().sleep?.end_of_song ? "The music keeps going" : "The music stops when this song ends");

export function menu(el) {
  const s = ctx.state(), t = s?.current;
  if (!t) return toast("Play something first");
  const sound = loadSound(), speed = s.speed ?? 1;
  const flip = (k, name) => ({ text: name, checked: sound[k], run: () => { saveSound({ [k]: !sound[k] }); toast(`${name} ${sound[k] ? "off" : "on"} for this device`); } });
  openMenu(el, [
    { text: "Stop after this song", icon: "i-stop", checked: !!s.sleep?.end_of_song, run: stopAfter },
    ...(s.external ? [] : [
      { text: `Speed: ${speedWords(speed)}`, icon: "i-speed", sub: () => SPEEDS.map((x) => ({ text: x === 1 ? "Normal" : speedWords(x), checked: x === speed, run: () => setSpeed(x) })) },
      { text: s.loop ? "Change the looping section" : "Loop a section", icon: "i-loop", run: loopSection },
      ...(s.loop ? [{ text: "Stop looping", icon: "i-x", run: () => loop({}) }] : []),
      { text: "Where this song starts and ends", icon: "i-cut", run: () => songEnds(t) },
      { text: "Sound", icon: "i-tune", sub: () => [flip("night", "Night listening"), flip("mono", "Mono sound"), { sep: true },
        { text: `Balance: ${balanceWords(sound.balance).toLowerCase()}`, run: () => ctx.openSettings("quality", "#sound-block") },
        { text: "Equalizer", run: () => ctx.openSettings("quality", "#eq-block") }] }]),
    { sep: true },
    ...(matchMedia("(min-width: 721px)").matches ? [{ text: "Mini player", icon: "i-mini", run: ctx.mini }] : []),
    { text: "Car mode", icon: "i-car", run: ctx.car },
    { text: "What am I hearing?", icon: "i-info", run: () => hearing(t) },
  ]);
}

/** The labels under the song's title: what's changed about how it plays. Tap one to undo it. */
let drawn = "";
export function draw(s) {
  const on = s.current && !s.external ? [
    s.speed && s.speed !== 1 && ["speed", `${speedWords(s.speed)} speed`],
    s.loop && ["loop", `Looping ${clock(s.loop.start)} to ${clock(s.loop.end)}`]] : [];
  if (s.sleep?.end_of_song) on.push(["stop", "Stops after this song"]);
  if (ctx?.focus?.words()) on.push(["focus", ctx.focus.words()]);
  const list = on.filter(Boolean), key = JSON.stringify(list);
  for (const id of ["#seek", "#m-seek", "#w-seek"]) {
    const el = $(id), dur = s.current?.duration;
    el.classList.toggle("looping", !!s.loop && !!dur);
    if (s.loop && dur) { el.style.setProperty("--loop-a", `${(s.loop.start / dur) * 100}%`); el.style.setProperty("--loop-b", `${(s.loop.end / dur) * 100}%`); }
  }
  if (key === drawn) return;
  drawn = key;
  $$('[data-ctl="tune"]').forEach((b) => b.classList.toggle("on", list.length > 0));
  $("#np-on").innerHTML = list.map(([k, text]) => `<button class="chip small" data-off="${k}" aria-label="${esc(text)}. Turn it off">${esc(text)}<svg><use href="#i-x"/></svg></button>`).join("");
}
globalThis.document?.querySelector?.("#np-on")?.addEventListener("click", (e) => {
  const k = e.target.closest("[data-off]")?.dataset.off;
  if (k) ({ speed: () => setSpeed(1), loop: () => loop({}), stop: stopAfter, focus: ctx.focus.stop })[k]();
});

// ---------- Settings > Media quality ----------
export function soundHTML(apple) {
  const s = loadSound();
  return `<section class="block" id="sound-block"><h2>Sound on this device</h2>
    ${apple ? "<p>iPhones and iPads can't change the sound of music in a web app, so these only work when a PC or Android phone is the speaker.</p>" : ""}
    <label class="switch"><input type="checkbox" data-sound="night" ${s.night ? "checked" : ""}>Night listening</label>
    <p class="setting-sub">Brings the loud parts down so you can hear the quiet ones without waking anyone.</p>
    <label class="switch"><input type="checkbox" data-sound="mono" ${s.mono ? "checked" : ""}>Mono sound</label>
    <p class="setting-sub">The same in both ears, for one earbud or one speaker.</p>
    <div class="settings-row balance-row"><label for="sound-balance">Balance</label><span>Left</span>
      <input type="range" id="sound-balance" min="-1" max="1" step="0.05" value="${s.balance}"><span>Right</span><output>${balanceWords(s.balance)}</output></div></section>`;
}
export function wireSound(main) {
  $$("[data-sound]", main).forEach((b) => b.addEventListener("change", () => { saveSound({ [b.dataset.sound]: b.checked }); }));
  const slider = $("#sound-balance", main);
  const show = () => { slider.style.setProperty("--fill", `${((Number(slider.value) + 1) / 2) * 100}%`); slider.parentElement.querySelector("output").textContent = balanceWords(Number(slider.value)); };
  if (!slider) return;
  show();
  slider.addEventListener("input", () => { if (Math.abs(slider.value) < 0.08) slider.value = 0; saveSound({ balance: slider.value }); show(); });
}
