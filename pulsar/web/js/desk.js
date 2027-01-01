// Things around this PC (pulsar/routes/desk.py): keyboard lights through OpenRGB, music per game, safe for
// streaming, and the button for your browser and Stream Deck. "Hey Pulsar" is in hey.js, controllers in gamepad.js.

import { api, post } from "./api.js";
import * as store from "./store.js";
import { $, $$, attempt, esc, openDialog, openMenu, plural, toast } from "./ui.js";
import * as hey from "./hey.js";

let ctx, air = { on: false, count: 0 };
const here = () => ["127.0.0.1", "localhost"].includes(location.hostname);
export const init = (k) => { ctx = k; api("/api/onair").then(drawAir).catch(() => {}); hey.init(k); };
export function onEvent(msg) {
  if (msg.type === "onair") drawAir(msg);
  if (msg.type === "game") toast(msg.text);
}

// ---------- safe for streaming ----------
const WHY = "Not marked safe for streaming";
function drawAir(s) {
  const was = air.on;
  air = { on: s.on, count: s.count };
  let pill = $("#onair-pill");
  if (air.on && !pill) {
    pill = Object.assign(document.createElement("button"), { id: "onair-pill", type: "button", title: "Only songs you marked as safe play. Click to turn it off." });
    pill.innerHTML = `<i></i>Stream safe`;
    pill.onclick = () => setAir(false);
    document.body.append(pill);
  }
  if (!air.on) pill?.remove();
  dispatchEvent(new CustomEvent("pulsar:onair", { detail: air }));
  if (was !== air.on) ctx.refresh();
}
export async function setAir(on) {
  const r = await attempt(() => api("/api/onair", { method: "PUT", body: { on } }));
  if (r) toast(on ? r.count ? `Only your ${plural(r.count, "safe song")} play now` : "Nothing is marked safe yet, so nothing plays. Mark songs in their menu, or a whole playlist in Settings." : "Every song may play again");
  return r;
}
export async function mark(tracks, safe = true) {
  const r = await attempt(() => post("/api/onair/mark", { tracks: tracks.map(store.clean), safe }));
  if (r) { toast(safe ? `${tracks.length === 1 ? tracks[0].title : plural(tracks.length, "song")} marked safe for streaming` : "Not marked safe anymore"); if (r.on) ctx.refresh(); }
  return r;
}
/** Someone pressed a song that isn't marked. true: this took care of it. */
export function warn(tracks, start, again) {
  const t = tracks[start];
  if (t?.blocked !== WHY) return false;
  const d = openDialog("air-dialog", "air-dialog");
  d.innerHTML = `<h2>Not marked safe</h2><p>You're streaming, and <b>${esc(t.title)}</b> isn't on your safe list. It could get your stream muted.</p>
    <div class="dialog-actions"><button class="ghost" data-close>Don't play</button><button class="ghost" data-go="once">Just once</button><button class="pill" data-go="safe">It's safe</button></div>`;
  const at = performance.now();
  d.onclick = async (e) => {
    if ((e.target === d && performance.now() - at > 500) || e.target.closest("[data-close]")) return d.close();
    const go = e.target.closest("[data-go]")?.dataset.go;
    if (!go) return;
    d.close();
    if (!await attempt(() => post("/api/onair/mark", { tracks: [store.clean(t)], safe: true, once: go === "once" }))) return;
    delete t.blocked;
    again();
  };
  d.showModal();
  return true;
}
/** A row for a song's menu, once you use this at all. */
export const songRow = (t) => (air.on || air.count ? [{ text: "Safe for streaming", icon: "i-check", sub: () => [
  { text: "Yes, it's safe", icon: "i-check", run: () => mark([t]) }, { text: "Take it off the safe list", icon: "i-x", run: () => mark([t], false) }] }] : []);

// ---------- Settings ----------
export const settingsHTML = () => `<section class="block" id="hey-block"><h2>Hey Pulsar</h2><div id="hey-body"></div></section>
  <section class="block" id="air-block"><h2>Safe for streaming</h2><div id="air-body"></div></section>
  <section class="block" id="games-block" hidden><h2>Music per game</h2><div id="games-body"></div></section>
  <section class="block" id="keys-block" hidden><h2>Lights on your keyboard</h2><div id="keys-body"></div></section>
  <section class="block" id="send-block"><h2>Browser button and Stream Deck</h2><div id="send-body"></div></section>`;

export function wireSettings(main, alive) {
  hey.wireSettings($("#hey-body", main), alive);
  airSettings($("#air-body", main));
  gameSettings(main, alive);
  keySettings(main, alive);
  sendSettings($("#send-body", main));
}

let redrawAir = null;  // the switch on the page that's open
addEventListener("pulsar:onair", () => redrawAir?.());
const listPicker = (value = "") => `<option value="liked">Liked Songs</option>${(store.summary.playlists ?? []).filter((p) => p.count).map((p) => `<option value="${esc(p.id)}"${p.id === value ? " selected" : ""}>${esc(p.name)}</option>`).join("")}`;
function airSettings(el) {
  if (!el) return;
  const draw = () => {
    if (!el.isConnected) { redrawAir = null; return; }
    el.innerHTML = `<label class="switch"><input type="checkbox" data-air${air.on ? " checked" : ""}>Only play songs I marked as safe</label>
      <p class="setting-sub">For Twitch and YouTube streams. Pulsar can't know what gets muted, so it goes by your own list and asks before anything else. ${air.count ? `${plural(air.count, "song")} on it.` : "It's empty so far."}</p>
      <div class="settings-row"><select data-list aria-label="Playlist">${listPicker()}</select><button class="ghost" data-mark>Mark all its songs as safe</button></div>`;
  };
  redrawAir = draw;
  draw();
  el.onchange = (e) => { if (e.target.matches("[data-air]")) setAir(e.target.checked); };
  el.onclick = async (e) => {
    if (!e.target.closest("[data-mark]")) return;
    const id = $("[data-list]", el).value, r = await attempt(() => api(id === "liked" ? "/api/likes" : `/api/playlists/${encodeURIComponent(id)}`));
    const songs = r && store.songsOf(r);
    if (songs?.length) mark(songs);
  };
}

async function gameSettings(main, alive) {
  let s = await api("/api/pc/games").catch(() => null);
  const el = $("#games-body", main);
  if (!alive() || !el || !s?.editable) return;
  $("#games-block", main).hidden = false;
  const save = async (games) => { const r = await attempt(() => api("/api/pc/games", { method: "PUT", body: { games } })); if (r) { s = r; draw(); } };
  const draw = () => {
    el.innerHTML = `<p>Open a game and its playlist starts. Quit, and what you had on comes back at the same spot.</p>
      ${s.games.map((g, i) => `<div class="game-row"><span><b>${esc(g.name)}</b><small>${esc(g.exe)}${s.now === g.exe ? ", open now" : ""}</small></span><select data-for="${i}" aria-label="Playlist for ${esc(g.name)}">${listPicker(g.playlist)}</select><button class="icon-btn" data-off="${i}" aria-label="Remove ${esc(g.name)}"><svg><use href="#i-x"/></svg></button></div>`).join("")}
      <div class="settings-row"><button class="${s.games.length ? "ghost" : "pill"}" data-add>Add a game</button></div>${s.works ? "" : `<p class="setting-sub">This works on Windows.</p>`}`;
  };
  el.onchange = (e) => { const i = e.target.dataset.for; if (i) save(s.games.map((g, k) => (k === Number(i) ? { ...g, playlist: e.target.value } : g))); };
  el.onclick = async (e) => {
    const off = e.target.closest("[data-off]"), add = e.target.closest("[data-add]");
    if (off) return save(s.games.filter((_, k) => k !== Number(off.dataset.off)));
    if (!add) return;
    const open = (await api("/api/pc/programs").catch(() => ({ programs: [] }))).programs.filter((p) => !s.games.some((g) => g.exe === p.exe));
    const put = (exe, name) => save([...s.games, { exe, name, playlist: "liked" }]);
    openMenu(add, [{ label: open.length ? "Open right now" : "Open the game first, then come back here" }, ...open.map((p) => ({ text: p.title, run: () => put(p.exe, p.title) })), { sep: true },
      { text: "Type its file name", run: async () => {
        const { ask } = await import("./ui.js");
        const exe = (await ask({ title: "Add a game", text: "The name of its program, like RobloxPlayerBeta.exe. Task Manager shows it under Details.", placeholder: "game.exe" }))?.trim();
        if (exe) put(/\.exe$/i.test(exe) ? exe : `${exe}.exe`, exe.replace(/\.exe$/i, ""));
      } }]);
  };
  draw();
}

async function keySettings(main, alive) {
  let s = await api("/api/pc/keys").catch(() => null);
  const el = $("#keys-body", main);
  if (!alive() || !el || !s?.editable) return;
  $("#keys-block", main).hidden = false;
  const save = async (body) => { const r = await attempt(() => api("/api/pc/keys", { method: "PUT", body })); if (r) s = r; draw(); };
  const draw = () => {
    el.innerHTML = `<p>Your keyboard, mouse and case take the colors of the cover, through the free <a href="https://openrgb.org" target="_blank" rel="noopener">OpenRGB</a> app. Open it, go to SDK Server and press Start Server. If your keyboard's own app is running, close it, or the two fight over the lights.</p>
      <label class="switch"><input type="checkbox" data-k="on"${s.on ? " checked" : ""}>Follow the music</label>
      ${s.error ? `<p class="setting-sub warn">${esc(s.error)}</p>` : ""}
      ${s.on ? `<label class="switch"><input type="checkbox" data-k="beat"${s.beat ? " checked" : ""}>Swell with the beat</label>
        <div class="slide"><b id="keys-bright">Brightness</b><input type="range" min="0.1" max="1" step="0.05" value="${s.bright}" data-bright aria-labelledby="keys-bright" style="--fill:${((s.bright - 0.1) / 0.9) * 100}%"><output>${Math.round(s.bright * 100)}%</output></div>
        ${s.devices.length ? `<p class="label">Which ones</p><div class="chips flat">${s.devices.map((d) => `<button class="chip" data-dev="${esc(d.name)}" aria-pressed="${d.on}" title="${esc(d.kind)}">${esc(d.name)}</button>`).join("")}</div>` : ""}` : ""}`;
  };
  el.onchange = (e) => { if (e.target.dataset.k) save({ [e.target.dataset.k]: e.target.checked }); if ("bright" in e.target.dataset) save({ bright: Number(e.target.value) }); };
  el.onclick = (e) => { const d = e.target.closest("[data-dev]")?.dataset.dev; if (d) save({ skip: s.devices.filter((x) => (x.name === d ? x.on : !x.on)).map((x) => x.name) }); };
  draw();
}

function sendSettings(el) {
  if (!el) return;
  if (!here()) { el.innerHTML = `<p>Get these on the PC that runs Pulsar.</p>`; return; }
  el.innerHTML = `<p class="label">A button in your browser</p>
    <p>On any song page, one click puts it in your queue. Right-click the button, or any link, to play it now or save it. Chrome, Edge, Brave and Opera take it, and so does Firefox until you close it.</p>
    <div class="settings-row"><a class="pill" href="/api/addon.zip" download>Get the button</a><button class="ghost" data-how>How to add it</button></div>
    <p class="label">Stream Deck</p>
    <p>Keys for the live cover, like, skip, volume, stream safe and your playlists. Open the file and the Stream Deck app adds them.</p>
    <div class="settings-row"><a class="pill" href="/api/pulsar.streamDeckPlugin" download>Get the Stream Deck keys</a></div>
    <p class="label">Controllers</p><p>Plug in an Xbox or PlayStation controller and Pulsar's window listens to it. The stick or arrows move, A picks, B goes back, X pauses, Y likes, the bumpers skip and the triggers jump ten seconds.</p>`;
  $("[data-how]", el).onclick = () => {
    const d = openDialog("addon-how", "addon-how");
    d.innerHTML = `<h2>Adding the browser button</h2><ol class="how"><li>Unzip the file somewhere it can stay, like your Documents.</li><li>Open <b>chrome://extensions</b> (or edge://extensions).</li><li>Turn on <b>Developer mode</b>, at the top right.</li><li>Press <b>Load unpacked</b> and pick the send-to-pulsar folder.</li><li>Press the puzzle piece next to the address bar and pin Pulsar.</li></ol>
      <p class="page-sub">In Firefox: about:debugging, This Firefox, Load Temporary Add-on, and pick manifest.json.</p><div class="dialog-actions"><button class="pill" data-close>Got it</button></div>`;
    d.onclick = (e) => { if (e.target === d || e.target.closest("[data-close]")) d.close(); };
    d.showModal();
  };
}
