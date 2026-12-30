// The DJ (pulsar/dj.py): its page, and the voice between songs, which is this device's own. Also the
// settings for letting Claude control Pulsar (pulsar/claude.py) and for the panel in other apps (panel.html).

import { api, post } from "./api.js";
import { $, $$, esc, artists, coverHTML, toast, attempt, confirmBox, copyText } from "./ui.js";

let kit;
const KEY = "pulsar.dj", canTalk = "speechSynthesis" in window;
export const prefs = { talk: true, voice: "", ...(() => { try { return JSON.parse(localStorage.getItem(KEY) || "{}"); } catch { return {}; } })() };
const set = (p) => { Object.assign(prefs, p); try { localStorage.setItem(KEY, JSON.stringify(prefs)); } catch {} };
const on = (s) => s?.source?.href === "#/dj";
const speaks = (s) => ["#/dj", "#/chart/show", "#/morning"].includes(s?.source?.href);  // shows with a voice between songs

// ---------- the voice ----------
const voices = () => (canTalk ? speechSynthesis.getVoices().filter((v) => v.lang.startsWith("en")) : []);
/** The nicest one this device has, unless you picked. */
export function voice(list = voices()) {
  const rank = (v) => (/natural|neural|premium|enhanced|siri/i.test(v.name) ? 0 : /google|samantha|daniel|aria|jenny|guy/i.test(v.name) ? 1 : 2) + (v.lang === "en-US" ? 0 : .5);
  return list.find((v) => v.voiceURI === prefs.voice) ?? [...list].sort((a, b) => rank(a) - rank(b))[0];
}
let talking = 0;
function talk(text) {
  if (!canTalk || !text) return;
  hush();
  const my = ++talking, u = new SpeechSynthesisUtterance(text), v = voice();
  if (v) { u.voice = v; u.lang = v.lang; }
  u.rate = 1.03;
  const end = () => { if (my === talking) { talking++; kit.duck(false); } };
  u.onstart = () => my === talking && kit.duck(true);
  u.onend = u.onerror = end;
  speechSynthesis.speak(u);
  setTimeout(end, 4000 + text.length * 110);  // some browsers never say they're done
}
export function hush() { if (canTalk && (speechSynthesis.speaking || speechSynthesis.pending)) speechSynthesis.cancel(); talking++; kit?.duck(false); }

let last = "", line = "", lineFor = "";
/** Every change in what's playing. The device the music comes out of does the talking. */
export async function onState(s) {
  const id = speaks(s) ? s.current?.id ?? "" : "";
  if (!s?.playing && last && canTalk && speechSynthesis.speaking) hush();
  if (!id) { if (last) hush(); last = line = lineFor = ""; return; }
  if (!s.playing || id === last) return;
  last = id;
  const r = await api(`/api/dj?id=${encodeURIComponent(id)}`).catch(() => null);
  if (last !== id) return;
  if (r?.line) { line = r.line; lineFor = id; if (kit.mine() && prefs.talk) talk(r.line); }
  drawNow();
}

// ---------- its page ----------
const orb = (big) => `<span class="dj-orb${big ? " big" : ""}" aria-hidden="true"><i></i><i></i><i></i><i></i><i></i></span>`;
export const cardHTML = () => `<a class="dj-card" href="#/dj">${orb()}<span><b>DJ</b><small>Songs picked from your own history, and a voice that says why</small></span></a>`;

const start = () => attempt(() => post("/api/dj/start"));
function drawNow() {
  const el = $("#dj-now");
  if (!el) return;
  const s = kit.state(), live = on(s) && s.current;
  $(".dj-orb.big")?.classList.toggle("on", !!live && s.playing);
  el.innerHTML = live ? `${line ? `<p class="dj-line" role="status">${esc(line)}</p>` : ""}
      <div class="dj-song">${coverHTML([s.current.cover])}<span><b>${esc(s.current.title)}</b><small>${esc(artists(s.current))}</small></span></div>
      <div class="settings-row"><button class="pill" data-another>Something else</button><button class="ghost" data-restart>Start over</button></div>`
    : `<p class="dj-line">It plays a few songs at a time: what you have on repeat, a season you've left behind, likes you forgot, and new songs close to your favorites. Before each few, it says why.</p>
      <div class="settings-row"><button class="pill" data-start>Start the DJ</button></div>`;
}
export async function page(main) {
  main.innerHTML = `<div class="page dj-page">${orb(true)}<h1 class="page-title">DJ</h1><div id="dj-now"></div>
    <div class="dj-set">${canTalk ? `<label class="switch"><input type="checkbox" id="dj-talk" ${prefs.talk ? "checked" : ""}>Talk between songs</label>
      <label class="dj-voice">Voice <select id="dj-voice" aria-label="Voice"></select></label><button class="ghost small" id="dj-try">Hear it</button>` : `<p class="fine">This browser has no voice, so the DJ writes here instead.</p>`}
    <p class="setting-sub">What it knows stays on your PC. The voice is this device's own.</p></div></div>`;
  drawNow();
  const el = $(".dj-page", main);
  el.addEventListener("click", async (e) => {
    const b = e.target.closest("[data-start], [data-restart], [data-another]");
    if (!b) return;
    b.disabled = true;
    await (b.dataset.another !== undefined ? attempt(() => post("/api/dj/another")) : start());
    b.disabled = false;
  });
  if (!canTalk) return;
  const fill = () => {
    const box = $("#dj-voice"), list = voices(), now = voice(list);
    if (!box) return;
    box.innerHTML = list.map((v) => `<option value="${esc(v.voiceURI)}"${v === now ? " selected" : ""}>${esc(v.name.replace(/^Microsoft |\s*\(.*\)$/g, ""))}</option>`).join("");
    box.closest("label").hidden = list.length < 2;
  };
  fill();
  speechSynthesis.onvoiceschanged = fill;
  $("#dj-talk").addEventListener("change", (e) => { set({ talk: e.target.checked }); if (!e.target.checked) hush(); });
  $("#dj-voice").addEventListener("change", (e) => { set({ voice: e.target.value }); talk("Hi, this is what I sound like."); });
  $("#dj-try").addEventListener("click", () => talk(line || "Hi, I'm your DJ. Let's hear what you've been playing."));
}

// ---------- Claude, and the panel ----------
export const settingsHTML = () => `<section class="block" id="claude-block"><h2>Claude</h2><div id="claude-body"></div></section>
  <section class="block" id="panel-block"><h2>A panel for other apps</h2><p>A small page with what's playing and the buttons, to put inside another app like Mission Control, a dashboard or OBS.</p>
    <div class="settings-row"><button class="ghost small" id="copy-panel">Copy its address</button><a class="ghost small" href="panel.html" target="_blank" rel="noopener">Look at it</a></div>
    <p class="setting-sub">On this PC the address needs no code. It fits any size, and takes colors: add <code>?bg=101018&amp;accent=8fd3ff</code>.</p></section>`;

async function drawClaude(alive, given) {
  const el = $("#claude-body"), s = given ?? await api("/api/claude").catch(() => null);
  if (!el || !s || !alive()) return;
  const what = "Ask any Claude chat for a playlist, what you played last week, or to put something on. Claude can search, play, make playlists and read your stats. It can't delete anything or change settings.";
  if (!s.here) { el.innerHTML = `<p>${what}</p><p class="setting-sub">${s.on ? "It's on." : "It's off."} Change it in Pulsar on your PC.</p>`; return; }
  el.innerHTML = `<p>${what}</p><label class="switch"><input type="checkbox" data-c="on" ${s.on ? "checked" : ""}>Let Claude control Pulsar</label>
    ${s.on ? `<h3 class="setting-sub">Claude Code on this PC</h3><p>Run this once:</p><div class="settings-row"><button class="ghost small" data-copy="${esc(s.command)}">Copy the command</button></div>
      <h3 class="setting-sub">Any Claude chat, on the web or your phone</h3>
      <label class="switch"><input type="checkbox" data-c="outside" ${s.public ? "checked" : ""}>Open one address to the internet, for Claude only</label>
      ${s.error ? `<p role="alert">${esc(s.error)}</p>${s.fix ? `<div class="settings-row"><a class="ghost small" href="${esc(s.fix)}" target="_blank" rel="noopener">Open that page</a></div>` : ""}` : ""}
      ${s.public ? `<ol class="howto"><li><button class="ghost small" data-copy="${esc(s.public)}">Copy the address</button></li><li>In Claude, open Settings, then Connectors, and pick <b>Add custom connector</b>.</li><li>Name it Pulsar, paste the address, and add it.</li></ol>
        <p class="setting-sub">Anyone with this address can control your music, so keep it to yourself.</p>` : `<p class="setting-sub">Uses Tailscale. The rest of Pulsar stays closed.</p>`}
      <div class="settings-row"><button class="linkish" data-new>Make a new address</button></div>${s.last ? `<p class="setting-sub">Claude last used it ${esc(new Date(s.last * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }))}.</p>` : ""}` : ""}`;
  const put = async (body) => { $$("input, button", el).forEach((x) => (x.disabled = true)); drawClaude(alive, await attempt(() => api("/api/claude", { method: "PUT", body }))); };
  $$("[data-c]", el).forEach((i) => i.addEventListener("change", async () => {
    if (i.dataset.c === "outside" && i.checked && !await confirmBox("Open one address to the internet?", "Claude's servers have to reach your PC. Tailscale opens one long, secret address for that, and nothing else of Pulsar. You can close it here any time.", "Open it")) { i.checked = false; return; }
    put({ [i.dataset.c]: i.checked });
  }));
  $$("[data-copy]", el).forEach((b) => b.addEventListener("click", () => copyText(b.dataset.copy, "Copied")));
  $("[data-new]", el)?.addEventListener("click", async () => { if (await confirmBox("Make a new address?", "The old one stops working everywhere you put it.", "Make a new one")) put({ new_address: true }); });
}
export function wireSettings(alive) {
  drawClaude(alive);
  $("#copy-panel")?.addEventListener("click", () => copyText(new URL("panel.html", location.href).href.split("#")[0], "Address copied"));
}
export const init = (k) => { kit = k; };
