// This PC and its safety net: the YouTube light, helper updates, backups, keys that work everywhere,
// Discord, Siri, the alarm's snooze buttons, the mini player and the focus timer's menu.

import { api, post, getToken } from "./api.js";
import { $, $$, esc, toast, notice, attempt, confirmBox, openDialog, copyText, topSpot } from "./ui.js";
import * as store from "./store.js";
import * as safe from "./safe.js";

export const init = () => refreshHealth();

// ---------- the YouTube light ----------
let health = { light: "ok" };
export async function refreshHealth() {
  const r = await api("/api/health").catch(() => null);
  if (r) drawHealth(r.health);
  return r;
}
function drawHealth(h) {
  health = h;
  let b = $("#btn-health");
  if (h.light === "ok") return void b?.remove();
  if (!b) {
    b = Object.assign(document.createElement("button"), { id: "btn-health", className: "health-btn" });
    b.addEventListener("click", showHealth);
    topSpot().prepend(b);
  }
  b.dataset.light = h.light;
  const what = h.fix === "backup" ? "Backups" : "YouTube";
  b.innerHTML = `<i></i><span>${h.light === "red" ? "YouTube isn't working" : what}</span>`;
  b.title = h.title;
  b.setAttribute("aria-label", `${what}: ${h.title}`);
}
async function showHealth() {
  const was = health.fix, r = await refreshHealth();
  if (!r) return;
  if (r.health.light === "ok") return toast(was === "backup" ? "Backups work again" : "YouTube is working again");
  notice(r.health.title, r.health.text, fixes(r));
}
const fixes = (r) => r.health.fix === "signin" ? [["Sign in to YouTube", () => (location.hash = "#/settings/devices")]]
  : r.health.fix === "backup" ? [["See your backups", () => (location.hash = "#/settings/about")]]
  : r.health.fix === "restart" && r.can_restart ? [["Restart Pulsar", restart]]
  : r.can_restart ? [["Update the helpers", updateHelpers], ["Test YouTube", () => (location.hash = "#/settings/about")]] : [];
async function restart() {
  if (await attempt(() => post("/api/restart"))) { toast("Restarting Pulsar…"); setTimeout(() => location.reload(), 8000); }
}
async function updateHelpers() {
  toast("Getting the newest YouTube helpers…");
  const r = await attempt(() => post("/api/diagnostics/update-helpers"));
  if (!r) return;
  if (r.will_restart) { toast("Updated. Restarting Pulsar…"); setTimeout(() => location.reload(), 8000); }
  else toast(r.restart_needed ? "Updated. Restart Pulsar to use them." : "Already on the newest versions");
}

export const troubleHTML = () => `<div id="health-body" class="health-line"></div>
  <label class="switch"><input type="checkbox" id="helpers-auto" checked>Get YouTube fixes on their own</label>
  <p class="setting-sub" id="helpers-words">Checks twice a day and uses a new version the next time Pulsar starts, without waiting for a Pulsar update.</p>`;
export async function wireTrouble() {
  const r = await refreshHealth(), body = $("#health-body");
  if (!r || !body) return;
  const h = r.health, help = r.helpers;
  body.innerHTML = `<i data-light="${h.light}"></i><div><b>${esc(h.title)}</b>${h.text ? `<p>${esc(h.text)}</p>` : ""}</div>`;
  const box = $("#helpers-auto");
  box.checked = help.auto;
  $("#helpers-words").textContent += ` Now on yt-dlp ${help.version ?? "?"}${help.waiting ? `, and ${help.waiting} is ready for the next start` : ""}.`;
  box.addEventListener("change", () => attempt(() => api("/api/helpers", { method: "PUT", body: { auto: box.checked } })));
}

// ---------- backups ----------
const size = (n) => (n > 1e6 ? `${(n / 1e6).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1e3))} KB`);
export async function drawBackups() {
  const r = await api("/api/backups").catch(() => null), body = $("#backup-body");
  if (!r || !body) return;
  const name = (b) => new Date(b.at * 1000).toLocaleString(undefined, { weekday: "long", month: "long", day: "numeric", hour: "numeric", minute: "2-digit" });
  const KIND = { night: "", hand: "Made by you", restore: "From just before you put one back" };
  body.innerHTML = `<p>Every night Pulsar copies your likes, playlists, plays, tags and settings for every profile. It keeps two weeks of them, then one a month. Downloaded songs aren't in it.</p>
    ${r.error ? `<p role="alert"><b>The last backup didn't work (${esc(new Date(r.error.at * 1000).toLocaleString(undefined, { weekday: "long", hour: "numeric", minute: "2-digit" }))}).</b> ${esc(r.error.text)}</p>` : ""}
    ${r.editable ? `<div class="settings-row"><button class="pill" id="backup-now">Back up now</button></div>` : ""}
    ${r.backups.length ? `<ul class="backup-list">${r.backups.map((b, i) => `<li${i > 4 ? " hidden" : ""}><div><b>${esc(name(b))}</b><small>${[KIND[b.kind], size(b.size)].filter(Boolean).join(" • ")}</small></div>
      ${r.editable ? `<button class="ghost small" data-back="${esc(b.name)}">Put back</button>` : ""}</li>`).join("")}</ul>
      ${r.backups.length > 5 ? `<button class="ghost small" id="backup-more">Show all ${r.backups.length}</button>` : ""}` : `<p>The first one is made tonight.</p>`}
    ${r.folder ? `<p class="setting-sub">They're in <code>${esc(r.folder)}</code>. </p><div id="copies-body"></div>` : ""}`;
  safe.drawCopies();
  $("#backup-now")?.addEventListener("click", async (e) => {
    e.target.disabled = true;
    if (await attempt(() => post("/api/backups"))) toast("Backed up");
    drawBackups();
    refreshHealth();
  });
  $("#backup-more")?.addEventListener("click", (e) => { $$(".backup-list li", body).forEach((li) => (li.hidden = false)); e.target.remove(); });
  $$("[data-back]", body).forEach((b) => b.addEventListener("click", async () => {
    const which = r.backups.find((x) => x.name === b.dataset.back);
    if (!(await confirmBox("Put this backup back?", `Every profile goes back to how it was on ${name(which)}. Pulsar copies how things are now first, so you can undo this.`, "Put it back"))) return;
    const got = await attempt(() => post("/api/backups/restore", { name: which.name }));
    if (got) {
      toast(safe.cameBack(got));
      store.refreshLibrary();
      drawBackups();
    }
  }));
}

// ---------- keys that work everywhere, Discord ----------
const NAMES = { " ": "Space", ArrowLeft: "Left", ArrowRight: "Right", ArrowUp: "Up", ArrowDown: "Down", ",": "Comma", ".": "Period", "-": "Minus", "=": "Equal" };
/** "Ctrl+Alt+M" for a key press, or "" while only Ctrl, Alt or Shift is down. */
export function combo(e) {
  if (["Control", "Alt", "Shift", "Meta"].includes(e.key)) return "";
  const code = /^(Key|Digit)(.)$/.exec(e.code)?.[2] ?? (/^Numpad\d$/.test(e.code) ? `Num${e.code[6]}` : null);
  const key = code ?? NAMES[e.key] ?? e.key;
  return [e.ctrlKey && "Ctrl", e.altKey && "Alt", e.shiftKey && "Shift", e.metaKey && "Win", key].filter(Boolean).join("+");
}
const setKeys = (body) => attempt(() => api("/api/pc/hotkeys", { method: "PUT", body }));
export async function drawPc() {
  const r = await api("/api/pc").catch(() => null), keys = $("#hotkeys-body"), disc = $("#discord-body");
  if (!r || !keys) return;
  $("#discord-block").hidden = !r.editable;
  $("#hotkeys-block").hidden = !r.editable || !r.keys_work;
  $("#calls-block").hidden = !r.editable;
  $("#calls-body").innerHTML = `<p>When Discord, Zoom, Teams or a call in your browser uses the microphone, your music steps back. It comes back when the call ends.</p>
    <label class="switch"><input type="checkbox" id="calls-on" ${r.calls.on ? "checked" : ""}>Quiet for calls</label>
    ${r.calls.on ? `<div class="chips flat">${[["lower", "Turn it down"], ["pause", "Pause it"]].map(([k, t]) => `<button class="chip" data-calls="${k}" aria-pressed="${r.calls.how === k}">${t}</button>`).join("")}</div>` : ""}
    <p class="setting-sub">${r.calls.works ? "Pulsar only sees that an app is using the microphone. It never listens." : "This works on Windows."}</p>`;
  const setCalls = async (x) => { if (await attempt(() => api("/api/pc/calls", { method: "PUT", body: { on: r.calls.on, how: r.calls.how, ...x } }))) drawPc(); };
  $("#calls-on").addEventListener("change", (e) => setCalls({ on: e.target.checked }));
  $$("[data-calls]").forEach((b) => b.addEventListener("click", () => setCalls({ how: b.dataset.calls })));
  const h = r.hotkeys;
  keys.innerHTML = `<p>These work in any game or app, even with Pulsar hidden. Each one stops doing anything else on your PC while it's on. Click one to change it.</p>
    <label class="switch"><input type="checkbox" id="hotkeys-on" ${h.on ? "checked" : ""}>Shortcuts everywhere</label>
    ${h.on ? `<dl class="keys hot">${Object.entries(r.actions).map(([a, name]) => `<div><dt><button class="ghost small" data-key="${a}" aria-label="Change the shortcut for ${esc(name)}">${esc(h.keys[a] || "None")}</button></dt>
      <dd>${esc(name)}${r.taken.includes(a) ? `<small>Another program already uses this one</small>` : ""}</dd></div>`).join("")}</dl>` : ""}
    ${r.app ? "" : `<p class="setting-sub">They work when Pulsar runs as the app on your PC.</p>`}`;
  $("#hotkeys-on").addEventListener("change", async (e) => { await setKeys({ on: e.target.checked }); drawPc(); });
  $$("[data-key]", keys).forEach((b) => b.addEventListener("click", () => {
    b.textContent = "Press the keys";
    const press = async (e) => {
      e.preventDefault();
      e.stopPropagation();
      if (e.key === "Escape") return stop();
      const c = e.key === "Backspace" || e.key === "Delete" ? "" : combo(e);
      if (c === "" && !["Backspace", "Delete"].includes(e.key)) return;
      stop(false);
      await setKeys({ keys: { [b.dataset.key]: c } });
      drawPc();
    };
    const stop = (redraw = true) => { window.removeEventListener("keydown", press, true); b.removeEventListener("blur", stop); if (redraw) drawPc(); };
    window.addEventListener("keydown", press, true);
    b.addEventListener("blur", stop);
  }));
  const d = r.discord;
  disc.innerHTML = `<p>Shows the song and its cover on your Discord profile while it plays. A private session hides it.</p>
    <label class="switch"><input type="checkbox" id="discord-on" ${d.on ? "checked" : ""}>Show what I'm playing on Discord</label>
    <label class="field">Application ID<input id="discord-id" inputmode="numeric" autocomplete="off" value="${esc(d.app_id)}" placeholder="17 to 20 digits"></label>
    <ol class="how-list"><li>Open <b>discord.com/developers/applications</b> and sign in.</li><li>Choose <b>New Application</b> and name it <b>Pulsar</b>. That name is what your friends see.</li><li>Copy its <b>Application ID</b> and paste it here. It's free and isn't secret.</li></ol>
    ${d.on ? `<p class="setting-sub">${esc(d.words)}</p>` : ""}`;
  const save = async () => {
    const on = $("#discord-on").checked, app_id = $("#discord-id").value.trim();
    if (await attempt(() => api("/api/pc/discord", { method: "PUT", body: { on, app_id } }))) setTimeout(drawPc, 1200);
    else $("#discord-on").checked = false;
  };
  $("#discord-on").addEventListener("change", save);
  $("#discord-id").addEventListener("change", () => $("#discord-on").checked && save());
}

// ---------- Siri ----------
export function drawSiri(st) {
  const body = $("#siri-body");
  if (!body) return;
  const from = st.pair_url ? new URL(st.pair_url) : getToken() ? new URL(`${location.origin}/?token=${getToken()}`) : null;
  if (!from) { body.innerHTML = `<p>Turn on <b>Your phone and other devices</b> first. Then you can say things like "Hey Siri, Pulsar" and "shuffle gym".</p>`; return; }
  const link = `${from.origin}/api/say${from.search}`;
  body.innerHTML = `<p>Tell Siri what to play. It works when your iPhone can reach this PC, the same as the Pulsar app on it.</p>
    <ol class="how-list"><li>On your iPhone, open Apple's <b>Shortcuts</b> app and make a new shortcut named <b>Pulsar</b>.</li>
      <li>Add <b>Dictate Text</b>.</li>
      <li>Add <b>Get Contents of URL</b> and paste the address below. Tap the arrow, set Method to <b>POST</b>, Request Body to <b>JSON</b>, and add a Text field named <b>text</b> with <b>Dictated Text</b> as its value.</li>
      <li>Add <b>Get Dictionary Value</b> for the key <b>text</b>, then <b>Speak Text</b>.</li></ol>
    <p>Say <b>"Hey Siri, Pulsar"</b>, then "shuffle gym", "sleep 30", "what's playing" or "play" and any song. For one playlist without the question, type "shuffle gym" in the text field and name the shortcut "Gym music".</p>
    <div class="settings-row"><input class="copy-field" readonly aria-label="The address for Shortcuts" value="${esc(link)}"><button class="pill" id="siri-copy">Copy</button></div>
    <p class="setting-sub">The address has your Pulsar key in it. Don't share a shortcut that uses it.</p>`;
  $("#siri-copy").addEventListener("click", () => copyText(link));
}

// ---------- the mini player ----------
export async function mini() {
  if (await post("/api/pc/mini").then(() => true, () => false)) return;  // the app opens its own window
  const w = window.open(`mini.html`, "pulsar-mini", "popup,width=340,height=132");
  if (!w) toast("Your browser blocked the mini player. Allow popups for Pulsar.");
}

// ---------- the alarm is going off ----------
export function onAlarm(m) {
  const el = $("#notice");
  if (!m.ringing) {
    if (el?.dataset.alarm) { el.hidden = true; delete el.dataset.alarm; }
    if (m.missed) notice("Your alarm didn't go off", `This PC was asleep at ${new Date(m.missed).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" })}. Pulsar can't wake it, so turn off sleep in Windows for the next one.`, [["See your alarm", () => (location.hash = "#/settings/playback")]]);
    if (m.again_at) toast(`Snoozing until ${new Date(m.again_at).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" })}`);
    return;
  }
  notice("Good morning", "Your alarm is playing.", [[`Snooze ${m.snooze} minutes`, () => attempt(() => post("/api/alarm/snooze"))], ["I'm up", () => attempt(() => post("/api/alarm/up"))]]);
  $("#notice").dataset.alarm = "1";
}

// ---------- the focus timer ----------
let focus = null, focusEnds = 0;
export function onFocus(f) {
  const was = focus;
  focus = f;
  focusEnds = f?.left != null ? performance.now() + f.left * 1000 : 0;
  if (f && was && f.part !== was.part) toast(f.part === "break" ? "Break time. One song you love." : `Back to it. Round ${f.round}.`);
}
export const focusOn = () => focus;
export const focusWords = () => (!focus ? "" : focus.part === "break" ? "Break song" : `Focus: ${Math.max(1, Math.ceil((focusEnds - performance.now()) / 60000))} min left`);
export const focusStop = async () => { if (await attempt(() => api("/api/focus", { method: "DELETE" }))) toast("Focus timer off. The music keeps going."); };
export function focusDialog() {
  const d = openDialog("focus-dialog", "focus-dialog");
  const lists = (store.summary.playlists ?? []).filter((p) => p.count);
  d.innerHTML = `<form method="dialog"><h2>Focus timer</h2><p>Music without words while you work, then one song you love as a break. It goes around until you stop it.</p>
    <label>Focus for<select name="minutes">${[15, 25, 45, 60, 90].map((m) => `<option value="${m}"${m === 25 ? " selected" : ""}>${m} minutes</option>`).join("")}</select></label>
    <label>Play<select name="source"><option value="instrumental">Music without words</option>${lists.map((p) => `<option value="playlist:${esc(p.id)}">${esc(p.name)}</option>`).join("")}</select></label>
    <div class="dialog-actions"><button class="ghost" value="">Cancel</button><button class="pill" value="ok">Start</button></div></form>`;
  d.returnValue = "";
  d.showModal();
  d.onclose = async () => {
    if (d.returnValue !== "ok") return;
    const f = $("form", d).elements;
    toast("Finding your music…");
    if (await attempt(() => post("/api/focus", { minutes: Number(f.minutes.value), source: f.source.value }))) toast(`Focus for ${f.minutes.value} minutes`);
  };
}

export function onEvent(m) {
  if (m.type === "health") drawHealth(m.health);
  else if (m.type === "alarm") onAlarm(m);
  else if (m.type === "focus") onFocus(m.focus);
}
