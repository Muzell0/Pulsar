// Your day as a soundtrack (#/day), the morning show, and getting ready for a concert (pulsar/day.py, setlists.py).
// Also Home Assistant's block in Settings (pulsar/web/ha).

import { api, post, getToken } from "./api.js";
import { setlists } from "./origins.js";
import { $, $$, attempt, copyText, esc, openMenu, plural, toast, undoToast } from "./ui.js";

const FEEL = { calm: ["Calm", "i-moon"], focus: ["Focus", "i-book"], happy: ["Happy", "i-heart"], loud: ["Loud", "i-volume"], usual: ["Your usual", "i-note"] };
const time = (d) => new Date(d).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
const icon = (id) => `<svg aria-hidden="true"><use href="#${id}"/></svg>`;
const span = (b) => { const m = Math.max(1, Math.round((new Date(b.end) - new Date(b.start)) / 60000)); return m < 60 ? plural(m, "minute") : `${plural(Math.floor(m / 60), "hour")}${m % 60 ? ` ${m % 60} min` : ""}`; };
const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

export async function morning() {
  const r = await attempt(() => post("/api/player/morning"));
  if (r) r.undo ? undoToast("Your morning show is on", r.undo) : toast("Your morning show is on");
}

export async function page(main, arg, alive) {
  const today = new Date(), day = arg === "tomorrow" ? new Date(today.getFullYear(), today.getMonth(), today.getDate() + 1) : today;
  const draw = async () => {
    const d = await api(`/api/day?on=${iso(day)}`), now = Date.now();
    if (!alive()) return;
    const ways = `<details class="day-how"><summary>Where do I find it?</summary><p><b>Google Calendar</b>, on a computer: Settings, your calendar on the left, then <b>Secret address in iCal format</b>.</p>
      <p><b>Apple</b>: in Calendar, tap the <b>i</b> next to a calendar, turn on <b>Public Calendar</b>, then Share Link.</p><p><b>Outlook</b> on the web: Settings, Calendar, Shared calendars, <b>Publish a calendar</b>, then the ICS link.</p></details>`;
    const set = `<section class="block day-set"><h2>${d.calendar ? "Settings" : "Connect your calendar"}</h2>
      <form data-cal class="inline-form"><input name="calendar" type="password" autocomplete="off" spellcheck="false" maxlength="1000" aria-label="Your calendar's address" placeholder="${d.calendar ? "Connected. Paste another to replace it" : "https://calendar.google.com/…/basic.ics"}"><button class="pill">${d.calendar ? "Replace" : "Connect"}</button></form>
      ${ways}<p class="setting-sub">Pulsar only reads it. The address and everything in it stay on your PC.</p>
      ${d.calendar ? `<label class="switch"><input type="checkbox" data-auto${d.auto ? " checked" : ""}>Do it by itself: half an hour before something, the next songs lean toward it</label>
        <div class="settings-row"><button class="ghost small" data-forget>Disconnect the calendar</button></div>` : ""}
      <h3 class="setting-h">Weather, for the morning show</h3><form data-place class="inline-form"><input name="place" maxlength="100" autocomplete="off" aria-label="Your city" placeholder="Chicago, or Portland, Maine" value="${esc(d.place)}"><button class="ghost">Save</button></form>
      ${d.place ? `<div class="chips flat"><button class="chip" data-f="1" aria-pressed="${!!d.f}">°F</button><button class="chip" data-f="" aria-pressed="${!d.f}">°C</button></div>` : ""}
      <p class="setting-sub">Your city goes to Open-Meteo, which knows the weather. To hear the show with your alarm, turn it on under <a href="#/settings/playback"><b>Alarm</b></a>.</p></section>`;
    const block = (b) => {
      const past = new Date(b.end) <= now, on = new Date(b.start) <= now && !past, [name, i] = FEEL[b.feel], long = Math.round((new Date(b.end) - Math.max(now, new Date(b.start))) / 60000);
      return b.kind === "event" ? `<li class="day-event${past ? " past" : ""}${on ? " on" : ""}"><time>${time(b.start)}</time><div><b>${esc(b.title)}</b><small>${esc([b.end !== b.start && `Until ${time(b.end)}`, b.place].filter(Boolean).join(" • "))}</small></div>
          <button class="ghost small" data-feel="${esc(b.title)}" data-is="${b.feel}" aria-haspopup="menu">${name}</button></li>`
        : `<li class="day-music ${b.feel}${past ? " past" : ""}${on ? " on" : ""}"><time>${time(b.start)}</time><div>${icon(i)}<span><b>${b.before ? `${name}, before ${esc(b.before)}` : name}</b><small>${span(b)}</small></span></div>
          ${past ? "" : `<button class="icon-btn" data-play="${b.feel}" data-long="${Math.max(5, Math.min(240, long))}" data-name="${esc(b.before ? `Before ${b.before}` : "Your day")}" aria-label="Play ${name.toLowerCase()} songs">${icon("i-play")}</button>`}</li>`;
    };
    main.innerHTML = `<div class="page day-page"><h1 class="page-title">Your day</h1><p class="page-sub">${esc(day.toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" }))}${d.whole.length ? `. ${esc(d.whole.join(", "))}` : ""}</p>
      <div class="actions-row settings-row">${arg === "tomorrow" ? "" : `${d.calendar ? `<button class="pill" data-go>Play my day</button>` : ""}<button class="${d.calendar ? "ghost" : "pill"}" data-morning>Morning show</button>`}${d.calendar ? `<a class="ghost" href="#/day${arg === "tomorrow" ? "" : "/tomorrow"}">${arg === "tomorrow" ? "Today" : "Tomorrow"}</a>` : ""}</div>
      ${d.error ? `<p class="status-line bad">${icon("i-x")}${esc(d.error)}</p>` : ""}
      ${d.calendar && !d.error ? `${d.blocks.some((b) => b.kind === "event") ? "" : `<p class="empty">Nothing in your calendar. The day is yours.</p>`}<ol class="day-list">${d.blocks.map(block).join("")}</ol>`
        : d.calendar ? "" : `<p class="lede">Connect your calendar and the music follows your day: calm before an exam, loud before the gym, your usual in between.</p>`}${set}</div>`;
    $("[data-cal]", main).onsubmit = async (e) => { e.preventDefault(); const v = e.target.calendar.value.trim(), b = $("button", e.target); if (!v) return; b.disabled = true; if (await put({ calendar: v })) toast("Your calendar is connected"); b.disabled = false; };
    $("[data-place]", main).onsubmit = async (e) => { e.preventDefault(); await put({ place: e.target.place.value.trim() }); };
    $("[data-auto]", main)?.addEventListener("change", (e) => put({ auto: e.target.checked }));
  };
  const put = async (body) => { const r = await attempt(() => api("/api/day", { method: "PUT", body })); if (r && alive()) await draw(); return r; };
  main.onclick = async (e) => {
    const b = e.target.closest("button"), d = b?.dataset;
    if (!b) return;
    if ("morning" in d) { b.disabled = true; await morning(); b.disabled = false; }
    if ("forget" in d) put({ calendar: "" });
    if (d.f !== undefined) put({ f: !!d.f });
    if ("go" in d || d.play) {
      b.disabled = true;
      const r = await attempt(() => post("/api/player/day", d.play ? { feel: d.play, minutes: Number(d.long), name: d.name } : {}));
      b.disabled = false;
      if (r) { const said = `${plural(r.songs, "song")}${r.until ? `, until ${r.until.title} at ${time(r.until.start)}` : ""}`; r.undo ? undoToast(said, r.undo) : toast(said); }
    }
    if (d.feel) openMenu(b, Object.entries(FEEL).map(([k, [name, i]]) => ({ text: name, icon: i, checked: k === d.is, run: async () => { if (await attempt(() => api("/api/day/feel", { method: "PUT", body: { title: d.feel, feel: k } }))) { toast(`${name} before every "${d.feel}"`); draw(); } } })));
  };
  await draw();
}
export const onEvent = (m) => toast(m.text, m.action ? { action: "Show", run: () => { location.hash = m.action; } } : {});

// ---------- a concert you're going to ----------
export async function ready(gig) {
  const r = await attempt(() => post(`/api/gigs/${gig.id}/ready`));
  const most = r && `${plural(r.songs, "song")} people play most`;
  if (r && !r.from && r.why === "key") toast(`It's ${most}. With a free setlist.fm key, it's what they really play.`, { action: "Add a key", run: () => setlists(gig.artist) });
  else if (r) toast(r.from ? `${plural(r.songs, "song")} from their last ${plural(r.from, "show")}. "Get ready: ${gig.artist}" shows up in your library.` : r.why === "down" ? `setlist.fm didn't answer, so it's ${most}` : `Nobody wrote down a setlist, so it's ${most}`);
  return r;
}

// ---------- Home Assistant ----------
export const settingsHTML = () => `<section class="block" id="ha-block"><h2>Home Assistant</h2><div id="ha-body"></div></section>`;
export async function drawHome() {
  const el = $("#ha-body");
  if (!el) return;
  const r = await api("/api/ha").catch(() => null);
  if (!r || !el.isConnected) return;
  const token = getToken(), zip = `/api/ha/addon.zip${token ? `?token=${encodeURIComponent(token)}` : ""}`;
  el.innerHTML = `<p>Pulsar as a real player in Home Assistant: its buttons, your playlists, and a song by name in any routine.</p>
    ${r.shared ? `<ol class="how-list"><li><a class="ghost small" href="${esc(zip)}" download="pulsar-home-assistant.zip">Get the integration</a></li><li>Unpack it into Home Assistant's <b>config</b> folder, so there's a <code>custom_components/pulsar</code>, and restart Home Assistant.</li>
      <li>There, open Settings, Devices and services, <b>Add integration</b>, and pick <b>Pulsar</b>.</li><li>Paste this address:${r.address ? `<div class="settings-row"><input class="copy-field" readonly aria-label="Pulsar's address" value="${esc(r.address)}"><button class="pill" data-copy>Copy</button></div>` : " it's in Pulsar's settings on your PC."}</li></ol>
      <p class="setting-sub">The address has your key in it, so keep it to yourself. If your PC's address changes, add it again with the new one.</p>` : `<p class="setting-sub">Turn on <b>Your phone and other devices</b> first, so Home Assistant can reach this PC.</p>`}`;
  $$("[data-copy]", el).forEach((b) => b.addEventListener("click", () => copyText(r.address)));
}
