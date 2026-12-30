// Settings > Debugging: what went wrong, what's slow, every device, and one button that turns it all
// into a report. #/debug and #/debug/events, /speed, /devices, /calls.

import { api, post, getToken, deviceName } from "./api.js";
import { $, $$, esc, toast, attempt, copyText, ask, confirmBox, plural } from "./ui.js";
import { subHead } from "./you.js";
import * as trace from "./trace.js";

const TABS = [["", "Problems"], ["events", "Everything"], ["speed", "Speed"], ["devices", "Devices"], ["calls", "What leaves this PC"]];
const ago = (at) => { const s = Date.now() / 1000 - at; return s < 60 ? "just now" : s < 3600 ? `${Math.round(s / 60)} min ago` : s < 86400 ? `${Math.round(s / 3600)} h ago` : new Date(at * 1000).toLocaleDateString(undefined, { month: "short", day: "numeric" }); };
const time = (at) => new Date(at * 1000).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", second: "2-digit" });
const ms = (n) => (n >= 1000 ? `${(n / 1000).toFixed(1)} s` : `${n} ms`);
const report = async () => {
  await trace.send();
  const headers = getToken() ? { "X-Pulsar-Token": getToken() } : {};
  const r = await fetch("/api/debug/report", { headers });
  if (!r.ok) throw new Error();
  return r.text();
};

/** "Something's wrong right now", from anywhere (Ctrl+Shift+D). */
export async function mark() {
  const text = await ask({ title: "Mark this moment", text: "What's wrong? Pulsar keeps the last minute and a half in the report, so it can be found.", value: "", placeholder: "The song stopped, the page is empty…", ok: "Mark it" });
  if (text === null) return;
  await trace.send();
  if (await attempt(() => post("/api/debug/mark", { text, device: deviceName }))) toast("Marked. The report has the minute before this.", { action: "Copy report", run: copyReport });
}
export async function copyReport() {
  const text = await report().catch(() => null);
  if (text) copyText(text, "Report copied. Paste it to Claude.");
  else toast("Couldn't make the report. Is Pulsar still running?");
}

const problemHTML = (g) => `<details class="prob" data-level="${g.level}"><summary><i></i><span><b>${esc(g.what)}</b><small>${g.count > 1 ? `${g.count.toLocaleString()} times, last ` : ""}${ago(g.last)}${g.data?.device ? `, ${esc(g.data.device)}` : ""}</small></span></summary>
  <pre>${esc(g.data?.stack || JSON.stringify(g.data ?? {}, null, 1))}</pre><button class="ghost small" data-copy="${esc(g.key)}">Copy</button></details>`;

export async function page(main, arg, alive, done) {
  const tab = TABS.some(([k]) => k === arg) ? arg : "";
  const d = await api("/api/debug");
  if (!alive()) return;
  const y = d.system;
  main.innerHTML = `<div class="page debug-page">${subHead("Debugging", "", "#/settings/about")}
    <h1 class="page-title">Debugging</h1>
    <p class="lede">Pulsar writes down what goes wrong, what's slow and what each of your devices notices. It stays on your PC. Keys, addresses and your user name are left out as it's written.</p>
    <div class="settings-row"><button class="pill" data-report>Copy the report</button><a class="ghost" href="/api/debug/report.zip${getToken() ? `?token=${encodeURIComponent(getToken())}` : ""}" download>Save it with the log</a>
      <button class="ghost" data-mark>Mark this moment</button><a class="ghost" href="#/checkup">Check this device</a></div>
    <label class="switch"><input type="checkbox" data-detail ${d.detail ? "checked" : ""}>Detailed tracking</label>
    <p class="setting-sub">Also writes down every answer, click and page. Turn it on, make the problem happen, copy the report, turn it off.</p>
    <nav class="chips debug-tabs" aria-label="Debugging">${TABS.map(([k, t]) => `<a class="chip" href="#/debug${k && `/${k}`}" ${k === tab ? 'aria-current="page"' : ""}>${t}</a>`).join("")}</nav>
    <div data-body></div></div>`;
  const body = $("[data-body]", main);
  $("[data-report]", main).addEventListener("click", copyReport);
  $("[data-mark]", main).addEventListener("click", mark);
  $("[data-detail]", main).addEventListener("change", async (e) => { if (await attempt(() => api("/api/debug", { method: "PUT", body: { detail: e.target.checked } }))) trace.setDetail(e.target.checked); });

  if (tab === "events") return events(body, alive, done);
  if (tab === "speed") {
    const most = Math.max(1, ...d.steps.map((s) => s[1]));
    body.innerHTML = `<h2 class="shelf-title">Starting Pulsar</h2><dl class="debug-bars">${d.steps.map(([k, v], i) => { const from = i ? d.steps[i - 1][1] : 0; return `<div><dt>${esc(k)}</dt><dd><i style="margin-left:${(from / most) * 100}%;width:${Math.max(0.5, ((v - from) / most) * 100)}%"></i></dd><b>${ms(v - from)}</b></div>`; }).join("")}</dl>
      <h2 class="shelf-title">How long answers take</h2><p class="setting-sub">Since Pulsar started. Slow is what 1 in 20 takes.</p>
      ${d.speed.length ? `<table class="debug-table"><thead><tr><th>What was asked</th><th>Times</th><th>Usually</th><th>Slow</th><th>Worst</th></tr></thead><tbody>${d.speed.map((r) => `<tr><td>${esc(r.route)}</td><td>${r.count}</td><td>${ms(r.usual)}</td><td${r.slow > 1500 ? ' class="hot"' : ""}>${ms(r.slow)}</td><td>${ms(r.worst)}</td></tr>`).join("")}</tbody></table>` : `<p class="empty">Nothing was asked yet.</p>`}`;
    return;
  }
  if (tab === "devices") {
    body.innerHTML = `<section class="block"><h2>This PC</h2><p>Pulsar ${esc(y.pulsar)} (${esc(y.app)}), ${esc(y.system)}<br>Python ${esc(y.python)}${y.memory ? "" : y.memory_mb ? `, ${y.memory_mb} MB of memory` : ""}, ${y.threads} threads, running for ${y.up_minutes < 90 ? `${y.up_minutes} min` : `${Math.round(y.up_minutes / 60)} h`}${y.memory ? `<br>Memory: <b>${y.memory.total} MB</b>${y.memory.window ? `. Pulsar itself is ${y.memory.program} and the web engine that draws its window is ${y.memory.window}. The window gives some back 20 seconds after you hide or minimize it.` : "."}` : ""}</p></section>
      ${d.devices.map((v) => { const c = d.checks.find((x) => x.name === v.name); return `<section class="block"><h2>${esc(v.name)}<small>${ago(v.seen)}</small></h2>
        <p>${v.starts ? `Songs usually start in ${ms(v.starts.usual)}, the slowest took ${ms(v.starts.worst)}.` : "No songs started here since Pulsar opened."}${v.about.installed ? " On the home screen." : ""}${v.about.secure ? "" : " Opened without the secure link."}</p>
        ${c ? `<ul class="check-list">${c.results.map((r) => `<li data-state="${r.state}"><i></i><span><b>${esc(r.name)}</b>${r.detail ? `<small>${esc(r.detail)}</small>` : ""}</span></li>`).join("")}</ul>` : ""}
        <p class="setting-sub">${esc(v.about.browser ?? "")}</p></section>`; }).join("")}`;
    return;
  }
  if (tab === "calls") {
    const c = await api("/api/debug/calls");
    if (!alive()) return;
    body.innerHTML = `<p>Everyone Pulsar on your PC opened a connection to since it started, ${ago(c.since)}. Pulsar has no server of its own and sends no statistics to anyone.</p>
      ${c.calls.length ? `<ul class="call-list">${c.calls.map((h) => `<li><span><b>${esc(h.who)}</b><small>${esc(h.why || "Something you added or opened")}</small><small class="hosts">${esc(h.hosts.slice(0, 4).join(", "))}${h.hosts.length > 4 ? ` and ${h.hosts.length - 4} more` : ""}</small></span><span><b>${plural(h.count, "connection")}</b><small>last ${ago(h.last)}</small></span></li>`).join("")}</ul>` : `<p class="empty">Nobody yet.</p>`}
      <p class="setting-sub">Covers load straight from YouTube, SoundCloud or Spotify on the device that shows them, so those aren't counted here.</p>`;
    return;
  }
  const real = d.problems;
  body.innerHTML = `${real.length ? real.map(problemHTML).join("") + `<button class="ghost small" data-clear>Clear the list</button>` : `<p class="empty">Nothing has gone wrong. When something does, it shows up here with where it came from.</p>`}`;
  body.addEventListener("click", async (e) => {
    const b = e.target.closest("[data-copy]");
    if (b) { const g = real.find((x) => x.key === b.dataset.copy); return copyText(`${g.what}\n${g.count} times, last ${new Date(g.last * 1000).toLocaleString()}\nPulsar ${y.pulsar}, ${y.system}\n${JSON.stringify({ ...g.data, stack: undefined })}\n${g.data?.stack ?? ""}`, "Copied"); }
    if (e.target.closest("[data-clear]") && await confirmBox("Clear everything Pulsar wrote down?", "The list starts empty again. Your music and settings aren't touched.", "Clear")) { await attempt(() => api("/api/debug", { method: "DELETE" })); page(main, arg, alive, done); }
  });
}

async function events(body, alive, done) {
  let after = 0, kind = "", level = "info", q = "", busy = false;
  body.innerHTML = `<div class="debug-tools"><input type="search" placeholder="Search" aria-label="Search the list"><select aria-label="What kind"><option value="">All kinds</option></select>
    <select aria-label="How bad">${[["", "Everything"], ["info", "Normal and up"], ["warn", "Problems"], ["error", "Errors"]].map(([v, t]) => `<option value="${v}" ${v === level ? "selected" : ""}>${t}</option>`).join("")}</select></div><ol class="debug-log" aria-live="off"></ol>`;
  const [find, kinds, how] = [$("input", body), ...$$("select", body)], log = $(".debug-log", body);
  const more = async (fresh) => {
    if (busy) return;
    busy = true;
    if (fresh) { after = 0; log.innerHTML = ""; }
    const r = await api(`/api/debug/events?after=${after}&kind=${kind}&level=${level}&q=${encodeURIComponent(q)}`).catch(() => null);
    busy = false;
    if (!r || !alive()) return;
    if (kinds.options.length < 2 || kinds.options.length !== r.kinds.length + 1) kinds.innerHTML = `<option value="">All kinds</option>${r.kinds.map((k) => `<option ${k === kind ? "selected" : ""}>${esc(k)}</option>`).join("")}`;
    after = r.last;
    const down = scrollGap(log) < 40;
    log.insertAdjacentHTML("beforeend", r.events.map((e) => `<li data-level="${e.level}"${e.kind === "mark" ? ' class="marked"' : ""}><time>${time(e.at)}</time><em>${esc(e.kind)}</em><span>${esc(e.what)}${e.data ? `<details><summary>${esc(Object.entries(e.data).filter(([k]) => k !== "stack").map(([k, v]) => `${k} ${typeof v === "object" ? JSON.stringify(v) : v}`).join(", ").slice(0, 160) || "Where")}</summary><pre>${esc(e.data.stack ?? JSON.stringify(e.data, null, 1))}</pre></details>` : ""}</span></li>`).join(""));
    while (log.children.length > 800) log.firstChild.remove();
    if (fresh || down) log.scrollTop = log.scrollHeight;
  };
  let t;
  find.addEventListener("input", () => { clearTimeout(t); t = setTimeout(() => { q = find.value; more(true); }, 250); });
  kinds.addEventListener("change", () => { kind = kinds.value; more(true); });
  how.addEventListener("change", () => { level = how.value; more(true); });
  await more(true);
  const live = setInterval(() => (alive() ? more() : clearInterval(live)), 2000);
  done(() => clearInterval(live));
}
const scrollGap = (el) => el.scrollHeight - el.scrollTop - el.clientHeight;

export const settingsHTML = () => `<section class="block" id="debug-block"><h2>Debugging</h2>
  <p>Something not working? Pulsar writes down errors, slow moments and what your phone notices. Copy the report and paste it to Claude.</p>
  <div class="settings-row"><button class="pill" id="debug-copy">Copy the report</button><button class="ghost" id="debug-mark">Mark this moment</button><a class="ghost" href="#/debug">Open Debugging</a><a class="ghost" href="#/checkup">Check this device</a></div></section>`;
export function wireSettings() {
  $("#debug-copy")?.addEventListener("click", copyReport);
  $("#debug-mark")?.addEventListener("click", mark);
}
