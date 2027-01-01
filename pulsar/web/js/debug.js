// Settings > Debugging: what went wrong, what's slow, every device, and one button that turns it all
// into a report. #/debug and #/debug/events, /speed, /devices, /calls.

import { api, post, getToken, clientId, deviceName } from "./api.js";
import { $, $$, esc, toast, attempt, copyText, ask, confirmBox, plural } from "./ui.js";
import { subHead } from "./you.js";
import * as trace from "./trace.js";

const TABS = [["", "Problems"], ["events", "Everything"], ["speed", "Speed"], ["devices", "Devices"], ["calls", "What leaves this PC"]];
const ago = (at) => { const s = Date.now() / 1000 - at; return s < 60 ? "just now" : s < 3600 ? `${Math.round(s / 60)} min ago` : s < 86400 ? `${Math.round(s / 3600)} h ago` : new Date(at * 1000).toLocaleDateString(undefined, { month: "short", day: "numeric" }); };
const time = (at) => new Date(at * 1000).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", second: "2-digit" });
const ms = (n) => (n >= 1000 ? `${(n / 1000).toFixed(1)} s` : `${n} ms`);
const report = async () => {
  await trace.send();
  const headers = { "X-Pulsar-Client": clientId, ...(getToken() ? { "X-Pulsar-Token": getToken() } : {}) };
  const r = await fetch("/api/debug/report", { headers });
  if (!r.ok) throw new Error();
  return r.text();
};

/** "Something's wrong right now", from anywhere (Ctrl+Shift+D, the command box, the player's options). */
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

// What a line knows besides its words. Some of it is only for the report.
const INNER = ["stack", "device", "when", "late_s", "ready", "asked_by", "page", "code"];
const NAMES = { ms: "took", seconds_in: "at", seconds: "for", parts: "things on the page", html_ms: "page arrived after", code_ms: "code after", ready_ms: "ready after", longest_ms: "longest", started: "opened" };
const shown = (k, v) => `${NAMES[k] ?? k.replaceAll("_", " ")} ${/(^|_)ms$/.test(k) ? ms(v) : /^seconds/.test(k) ? `${v} s` : k === "started" ? new Date(v * 1000).toLocaleString() : v === true ? "yes" : v}`;
/** The small line under an event, in words. */
export const facts = (d) => Object.entries(d ?? {}).filter(([k, v]) => !INNER.includes(k) && typeof v !== "object").map(([k, v]) => shown(k, v)).join(", ");
const inside = (d) => { const { stack, device, ...rest } = d ?? {}; return [Object.keys(rest).length ? JSON.stringify(rest, null, 1) : "", stack ?? ""].filter(Boolean).join("\n\n"); };

const problemHTML = (g) => `<details class="prob" data-level="${g.level}"><summary><i></i><span><b>${esc(g.plain ?? g.what)}</b><small>${g.count > 1 ? `${g.count.toLocaleString()} times, last ` : ""}${ago(g.last)}${g.data?.device ? `, on ${esc(g.data.device)}` : ""}</small></span></summary>
  <div class="prob-more">${g.fix ?? g.data?.fix ? `<p>${esc(g.fix ?? g.data.fix)}</p>` : ""}${g.plain ? `<p class="setting-sub">${esc(g.what)}</p>` : ""}${inside(g.data) ? `<pre tabindex="0">${esc(inside(g.data))}</pre>` : ""}<button class="ghost small" data-copy="${esc(g.key)}">Copy this one</button></div></details>`;

/** Trouble that began with an update, and the way back from it. */
function updateHTML(d) {
  const u = d.update;
  if (!u?.new.length || Date.now() / 1000 - u.at > 14 * 86400) return "";
  const back = d.back ? (d.local ? `<a class="ghost small" href="#/settings/about">Go back to ${esc(d.back)}</a>` : "On your PC, Settings, Updates and help, you can go back a version.") : "";
  return `<div class="debug-update"><p><b>${u.new.length === 1 ? "One problem is" : `${u.new.length} problems are`} new since the update from ${esc(u.from)} to ${esc(u.to)}.</b> ${back ? "If Pulsar worked before it, go back and keep what you have: your library stays as it is." : "Copy the report, so they can be found."}</p>${back}</div>`;
}

// ---- speed over time ----
const LINES = [[1, "Memory of Pulsar itself", "MB"], [2, "Memory of its window", "MB"], [3, "Processor", "%"], [4, "Longest it stood still", "ms"]];
const LEAST = { 3: 10, 4: 100 };  // a line that's nearly flat should look it
const GAP = 1500;  // seconds without a sample: Pulsar was closed, or the PC slept
const nice = (n) => { const p = 10 ** Math.floor(Math.log10(Math.max(n, 1))); return [1, 2, 5, 10].map((k) => k * p).find((k) => k >= n); };
/** One line: { d: the path, most: what the top stands for, pts: [x, y, at, value] }. 100 wide, 40 high. */
export function curve(rows, i) {
  const has = rows.filter((r) => r[i] != null), from = rows[0]?.[0] ?? 0, long = Math.max(1, (rows.at(-1)?.[0] ?? 1) - from), most = nice(Math.max(LEAST[i] ?? 1, ...has.map((r) => r[i])));
  const pts = has.map((r) => [((r[0] - from) / long) * 100, 40 - (r[i] / most) * 38, r[0], r[i]].map((n) => Math.round(n * 100) / 100));
  return { most, pts, d: pts.map(([x, y, at], k) => `${!k || at - pts[k - 1][2] > GAP ? "M" : "L"}${x} ${y}`).join("") };
}
const hm = (at) => new Date(at * 1000).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
const amount = (v, unit) => (unit === "ms" ? ms(Math.round(v)) : unit === "%" ? `${v}%` : `${Math.round(v).toLocaleString()} ${unit}`);
function pulseHTML(rows) {
  if (rows.length < 3) return `<p class="empty">Pulsar measures itself once a minute. Come back in a few minutes for the first lines.</p>`;
  return `<div class="pulse-lines">${LINES.map(([i, name, unit]) => {
    const c = curve(rows, i), v = c.pts.map((p) => p[3]);
    if (!v.length) return "";
    const top = Math.max(...v);
    return `<figure data-line="${i}"><figcaption><span>${name}</span><b>${amount(v.at(-1), unit)}</b></figcaption>
      <svg viewBox="0 0 100 40" preserveAspectRatio="none" role="img" aria-label="${name}: ${amount(v.at(-1), unit)} now, highest ${amount(top, unit)}, lowest ${amount(Math.min(...v), unit)}"><path class="pulse-base" d="M0 40H100M0 2H100"/><path d="${c.d}"/><path class="pulse-at" d=""/></svg>
      <small><span>${hm(rows[0][0])}</span><span>top of the picture is ${amount(c.most, unit)}</span><span>${hm(rows.at(-1)[0])}</span></small></figure>`;
  }).join("")}</div>
    <details class="pulse-table"><summary>As numbers</summary><table class="debug-table"><thead><tr><th>Time</th>${LINES.map(([, n]) => `<th>${n}</th>`).join("")}</tr></thead><tbody>${hourly(rows).map((r) => `<tr><td>${hm(r[0])}</td>${LINES.map(([i, , u]) => `<td>${r[i] == null ? "" : amount(r[i], u)}</td>`).join("")}</tr>`).join("")}</tbody></table></details>`;
}
/** The highest of each hour. */
const hourly = (rows) => [...rows.reduce((m, r) => { const k = Math.floor(r[0] / 3600), was = m.get(k); return m.set(k, was ? r.map((v, i) => (!i ? was[0] : v == null ? was[i] : Math.max(v, was[i] ?? v))) : r); }, new Map()).values()];
function pulseHover(box, rows) {
  $$("figure[data-line]", box).forEach((f) => {
    const i = Number(f.dataset.line), unit = LINES.find((l) => l[0] === i)[2], { pts } = curve(rows, i), svg = $("svg", f), b = $("b", f), at = $(".pulse-at", f), now = b.textContent;
    svg.addEventListener("pointermove", (e) => {
      const r = svg.getBoundingClientRect(), x = ((e.clientX - r.left) / r.width) * 100;
      const p = pts.reduce((a, q) => (Math.abs(q[0] - x) < Math.abs(a[0] - x) ? q : a));
      at.setAttribute("d", `M${p[0]} 0V40`);
      b.textContent = `${hm(p[2])}: ${amount(p[3], unit)}`;
    });
    svg.addEventListener("pointerleave", () => { at.setAttribute("d", ""); b.textContent = now; });
  });
}

// ---- test the recorder ----
const BREAK = [["page", "An error on this page"], ["freeze", "Freeze this page for 3 seconds"], ["answer", "An error in Pulsar's answer"], ["thread", "An error in the background"], ["job", "An error nobody waits for"], ["stall", "Stop all of Pulsar for 2.5 seconds"], ["secret", "A made-up password in the log"]];
const testHTML = () => `<details class="debug-test"><summary>Test the recorder</summary><p>Breaks something on purpose, so you can see whether it ends up in the list. Nothing of yours is touched.</p>
  <div class="settings-row">${BREAK.map(([k, t]) => `<button class="ghost small" data-break="${k}">${t}</button>`).join("")}</div><p role="status"></p></details>`;
async function breakIt(what) {
  if (what === "page") setTimeout(() => { throw new Error("A test error on the page"); });
  else if (what === "freeze") { await new Promise((ok) => setTimeout(ok, 60)); for (const end = performance.now() + 3000; performance.now() < end;); }
  else await post("/api/debug/break", { what }).catch(() => {});
  await new Promise((ok) => setTimeout(ok, 1500));
  await trace.send();
}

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
    <p class="setting-sub">The minute and a half before a problem is always kept. This writes down every answer, click and page all the time, for trouble that Pulsar doesn't notice by itself. Turn it off again after.</p>
    <nav class="chips debug-tabs" aria-label="Debugging">${TABS.map(([k, t]) => `<a class="chip" href="#/debug${k && `/${k}`}" ${k === tab ? 'aria-current="page"' : ""}>${t}</a>`).join("")}</nav>
    <div data-body></div>${testHTML()}</div>`;
  const body = $("[data-body]", main);
  $$("[data-break]", main).forEach((b) => b.addEventListener("click", async () => {
    const said = $(".debug-test [role=status]", main);
    b.disabled = true;
    said.textContent = "Breaking it…";
    await breakIt(b.dataset.break);
    b.disabled = false;
    if (!alive()) return;
    said.innerHTML = `Done. It should be at the top of <a href="#/debug">Problems</a> and in <a href="#/debug/events">Everything</a>, with the steps before it.`;
    if (!tab) problems(await api("/api/debug").catch(() => d));
  }));
  $("[data-report]", main).addEventListener("click", copyReport);
  $("[data-mark]", main).addEventListener("click", mark);
  $("[data-detail]", main).addEventListener("change", async (e) => { if (await attempt(() => api("/api/debug", { method: "PUT", body: { detail: e.target.checked } }))) trace.setDetail(e.target.checked); });

  if (tab === "events") return events(body, alive, done);
  if (tab === "speed") {
    const most = Math.max(1, ...d.steps.map((s) => s[1]));
    const { samples } = await api("/api/debug/pulse").catch(() => ({ samples: [] }));
    if (!alive()) return;
    body.innerHTML = `<h2 class="shelf-title">The last 24 hours</h2>${pulseHTML(samples)}
      <h2 class="shelf-title">Starting Pulsar</h2><dl class="debug-bars">${d.steps.map(([k, v], i) => { const from = i ? d.steps[i - 1][1] : 0; return `<div><dt>${esc(k)}</dt><dd><i style="margin-left:${(from / most) * 100}%;width:${Math.max(0.5, ((v - from) / most) * 100)}%"></i></dd><b>${ms(v - from)}</b></div>`; }).join("")}</dl>
      <h2 class="shelf-title">How long answers take</h2><p class="setting-sub">Since Pulsar started. Slow is what 1 in 20 takes.</p>
      ${d.speed.length ? `<table class="debug-table"><thead><tr><th>What was asked</th><th>Times</th><th>Usually</th><th>Slow</th><th>Worst</th></tr></thead><tbody>${d.speed.map((r) => `<tr><td>${esc(r.route)}</td><td>${r.count}</td><td>${ms(r.usual)}</td><td${r.slow > 1500 ? ' class="hot"' : ""}>${ms(r.slow)}</td><td>${ms(r.worst)}</td></tr>`).join("")}</tbody></table>` : `<p class="empty">Nothing was asked yet.</p>`}`;
    pulseHover(body, samples);
    return;
  }
  if (tab === "devices") {
    body.innerHTML = `<section class="block"><h2>This PC</h2><p>Pulsar ${esc(y.pulsar)} (${esc(y.app)}), ${esc(y.system)}<br>Python ${esc(y.python)}${y.memory ? "" : y.memory_mb ? `, ${y.memory_mb} MB of memory` : ""}, ${y.threads} threads, running for ${y.up_minutes < 90 ? `${y.up_minutes} min` : `${Math.round(y.up_minutes / 60)} h`}${y.memory ? `<br>Memory: <b>${y.memory.total} MB</b>${y.memory.window ? `. Pulsar itself is ${y.memory.program} and the web engine that draws its window is ${y.memory.window}. The window gives some back 20 seconds after you hide or minimize it.` : "."}` : ""}</p>${checksHTML(d.checks.find((x) => x.name === PC))}</section>
      ${d.devices.map((v) => { const c = d.checks.find((x) => x.name === v.name); return `<section class="block"><h2>${esc(v.name)}<small>${ago(v.seen)}</small></h2>
        <p>${v.starts ? `Songs usually start in ${ms(v.starts.usual)}, the slowest took ${ms(v.starts.worst)}.` : "No songs started here since Pulsar opened."}${v.about.installed ? " On the home screen." : ""}${v.about.secure ? "" : " Opened without the secure link."}</p>
        ${checksHTML(c)}
        <p class="setting-sub">${esc(v.about.browser ?? "")}</p></section>`; }).join("")}`;
    return;
  }
  if (tab === "calls") return calls(body, alive);
  const problems = (d) => {
    body.innerHTML = `${updateHTML(d)}${d.problems.length ? d.problems.map(problemHTML).join("") + `<button class="ghost small" data-clear>Clear the list</button>` : `<p class="empty">Nothing has gone wrong. When something does, it shows up here with what it means and where it came from.</p>`}`;
    body.onclick = async (e) => {
      const b = e.target.closest("[data-copy]");
      if (b) { const g = d.problems.find((x) => x.key === b.dataset.copy); return copyText(`${g.what}\n${g.count} times, last ${new Date(g.last * 1000).toLocaleString()}\nPulsar ${y.pulsar}, ${y.system}\n${inside(g.data)}`, "Copied"); }
      if (e.target.closest("[data-clear]") && await confirmBox("Clear everything Pulsar wrote down?", "The list starts empty again. Your music and settings aren't touched.", "Clear")) { await attempt(() => api("/api/debug", { method: "DELETE" })); page(main, arg, alive, done); }
    };
  };
  problems(d);
}

const PC = "Pulsar on your PC";  // checkpc.py
export const checksHTML = (c) => (c ? `<ul class="check-list">${c.results.map((r) => `<li data-state="${r.state}"><i></i><span><b>${esc(r.name)}</b>${r.detail ? `<small>${esc(r.detail)}</small>` : ""}</span></li>`).join("")}</ul>` : "");

const bytes = (n) => (n >= 1e9 ? `${(n / 1e9).toFixed(1)} GB` : n >= 1e6 ? `${(n / 1e6).toFixed(n < 1e7 ? 1 : 0)} MB` : n >= 1000 ? `${Math.round(n / 1000)} KB` : `${n} bytes`);
async function calls(body, alive, days = 1) {
  const c = await api(`/api/debug/calls?days=${days}`);
  if (!alive()) return;
  const sum = (k) => c.calls.reduce((n, h) => n + h[k], 0);
  body.innerHTML = `<p>Everyone Pulsar on your PC talked to. Pulsar has no server of its own and sends no statistics to anyone.</p>
    <div class="chips" role="group" aria-label="How far back">${[[1, "Today"], [7, "7 days"], [30, "30 days"]].map(([n, t]) => `<button class="chip" data-days="${n}" aria-pressed="${n === days}">${t}</button>`).join("")}</div>
    ${c.calls.length ? `<p class="call-sum">Sent <b>${bytes(sum("sent"))}</b>, received <b>${bytes(sum("got"))}</b>.</p><ul class="call-list">${c.calls.map((h) => `<li><span><b>${esc(h.who)}</b><small>${esc(h.why || "Something you added or opened")}</small>${h.sends ? `<small>What it gets: ${esc(h.sends[0].toLowerCase() + h.sends.slice(1))}</small>` : ""}<small class="hosts">${esc(h.hosts.slice(0, 4).join(", "))}${h.hosts.length > 4 ? ` and ${h.hosts.length - 4} more` : ""}</small></span>
      <span>${h.count ? `<b>Sent ${bytes(h.sent)}</b><b>Received ${bytes(h.got)}</b><small>${plural(h.count, "connection")}, last ${ago(h.last)}</small>` : `<small>Looked up ${ago(h.last)}, no secure connection</small>`}</span></li>`).join("")}</ul>` : `<p class="empty">Nobody yet.</p>`}
    <p class="setting-sub">Covers load straight from YouTube, SoundCloud or Spotify on the device that shows them, so those aren't counted here. Your own devices at home aren't counted either, or git and pip if you run Pulsar from its source.</p>`;
  $$("[data-days]", body).forEach((b) => b.addEventListener("click", () => calls(body, alive, Number(b.dataset.days)).then(() => $(`[data-days="${b.dataset.days}"]`, body)?.focus())));
}

const today = (at) => new Date(at * 1000).toDateString() === new Date().toDateString();
function eventHTML(e) {
  const on = e.data?.device, more = e.data ? inside(e.data) : "";
  const line = facts(e.data);
  return `<li data-level="${e.level}" data-at="${e.at}"${e.kind === "mark" ? ' class="marked"' : ""}><time datetime="${new Date(e.at * 1000).toISOString()}">${today(e.at) ? "" : `${new Date(e.at * 1000).toLocaleDateString(undefined, { month: "short", day: "numeric" })}<br>`}${time(e.at)}</time><em>${esc(e.kind)}</em>
    <span>${esc(e.what)}${on ? `<small>${esc(on)}</small>` : ""}${line || e.data?.stack ? `<details><summary>${esc(line.slice(0, 160) || "Where it came from")}</summary><pre tabindex="0">${esc(more)}</pre></details>` : ""}</span></li>`;
}
function fill(select, all, first, now) {
  if (select.options.length !== all.length + 1) select.innerHTML = `<option value="">${first}</option>${all.map((k) => `<option ${k === now ? "selected" : ""}>${esc(k)}</option>`).join("")}`;
}

async function events(body, alive, done) {
  let after = 0, kind = "", level = "", q = "", device = "", busy = false;
  body.innerHTML = `<div class="debug-tools"><input type="search" placeholder="Search" aria-label="Search the list"><select aria-label="What kind"><option value="">All kinds</option></select><select aria-label="Which device"><option value="">All devices</option></select>
    <select aria-label="How bad">${[["", "Everything"], ["info", "Normal and up"], ["warn", "Problems"], ["error", "Errors"]].map(([v, t]) => `<option value="${v}" ${v === level ? "selected" : ""}>${t}</option>`).join("")}</select></div><ol class="debug-log" aria-live="off"></ol>`;
  const [find, kinds, devices, how] = [$("input", body), ...$$("select", body)], log = $(".debug-log", body);
  const more = async (fresh) => {
    if (busy) return;
    busy = true;
    if (fresh) { after = 0; log.innerHTML = ""; }
    const r = await api(`/api/debug/events?after=${after}&kind=${kind}&level=${level}&q=${encodeURIComponent(q)}&device=${encodeURIComponent(device)}`).catch(() => null);
    busy = false;
    if (!r || !alive()) return;
    fill(kinds, r.kinds, "All kinds", kind);
    fill(devices, r.devices, "All devices", device);
    after = r.last;
    const down = scrollGap(log) < 40;
    for (const e of r.events) {  // a phone may tell something later: it goes where it happened
      let last = log.lastElementChild;
      while (last && Number(last.dataset.at) > e.at) last = last.previousElementSibling;
      last ? last.insertAdjacentHTML("afterend", eventHTML(e)) : log.insertAdjacentHTML("afterbegin", eventHTML(e));
    }
    while (log.children.length > 800) log.firstChild.remove();
    if (fresh || down) log.scrollTop = log.scrollHeight;
  };
  let t;
  find.addEventListener("input", () => { clearTimeout(t); t = setTimeout(() => { q = find.value; more(true); }, 250); });
  kinds.addEventListener("change", () => { kind = kinds.value; more(true); });
  devices.addEventListener("change", () => { device = devices.value; more(true); });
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
