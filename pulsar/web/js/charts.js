// Your listening as a weekly chart (#/chart), two years side by side (#/versus), a river of genres (#/river),
// a yearbook to print (#/yearbook) and a page that answers questions (#/ask). The numbers come from pulsar/charts.py.

import { api, post } from "./api.js";
import * as store from "./store.js";
import * as people from "./people.js";
import { rowsHTML, wire } from "./past.js";
import { $, $$, artists, attempt, coverHTML, esc, plural, toast } from "./ui.js";

let ctx;
export const init = (k) => { ctx = k; };
const icon = (id) => `<svg aria-hidden="true"><use href="#${id}"/></svg>`;
const n = (x) => Number(x).toLocaleString();
const back = `<a class="look-back" href="#/look">Look back</a>`;
const day = (iso, how = { month: "long", day: "numeric", year: "numeric" }) => new Date(`${iso}T12:00`).toLocaleDateString(undefined, how);

// ---------- the weekly chart ----------
function moveHTML(c) {
  if (!c.last) return `<i class="move new">${c.weeks === 1 ? "New" : "Back"}</i>`;
  const by = c.last - c.at;
  return by ? `<i class="move ${by > 0 ? "up" : "down"}" title="${by > 0 ? "Up" : "Down"} ${Math.abs(by)}, from ${c.last}">${icon("i-chev-down")}${Math.abs(by)}</i>` : `<i class="move same" title="Same place">•</i>`;
}
export async function chart(main, arg, alive) {
  const d = await api(`/api/chart?day=${encodeURIComponent(arg ?? "")}`).catch((e) => ({ error: e.message }));
  if (!alive()) return;
  if (d.error) { main.innerHTML = `<div class="page look">${back}<h1 class="page-title">Your chart</h1><p class="empty">${esc(d.error)}</p></div>`; return; }
  const one = d.rows[0], c = one.chart, lists = { c: d.rows, o: d.out, n: d.ones };
  main.innerHTML = `<div class="page look chart-page">${back}<h1 class="page-title">Your top ${d.rows.length}</h1>
    <div class="chart-nav"><a class="round-btn${d.before ? "" : " off"}" ${d.before ? `href="#/chart/${esc(d.before)}"` : ""} aria-label="The week before">${icon("i-chev-left")}</a><b>${day(d.date)}</b><a class="round-btn${d.after ? "" : " off"}" ${d.after ? `href="#/chart/${esc(d.after)}"` : ""} aria-label="The week after">${icon("i-chev-right")}</a>${d.date === d.newest ? `<small>A new one every Friday</small>` : `<a class="ghost small" href="#/chart">Newest</a>`}</div>
    <div class="chart-one"><button data-play="c.0" aria-label="Play ${esc(one.title)}">${coverHTML(one.cover)}</button><div><small>Number one${c.ones > 1 ? `, ${plural(c.ones, "week")}` : ""}</small><h2>${esc(one.title)}</h2><p>${esc(artists(one))}</p>
      <p class="lineup-acts"><button class="pill" data-show>${icon("i-radio")}Play the countdown</button><button class="ghost" data-all>Play from number one</button></p><small>The countdown goes from ${d.rows.length} to 1, and the DJ tells you the moves in between.</small></div></div>
    <ol class="chart-rows">${d.rows.map((t, i) => `<li><b class="at">${t.chart.at}</b>${moveHTML(t.chart)}<button data-play="c.${i}">${coverHTML(t.cover)}<span><b>${esc(t.title)}</b><small>${esc(artists(t))}</small></span></button><small class="num" title="Best place">Best ${t.chart.best}</small><small class="num">${plural(t.chart.weeks, "week")}</small></li>`).join("")}</ol>
    ${d.out.length ? `<h2 class="shelf-title">Dropped out</h2>${rowsHTML("o", d.out, () => "")}` : ""}
    <h2 class="shelf-title">Every number one</h2>${rowsHTML("n", d.ones, (t) => `${plural(t.weeks, "week")}<small>from ${day(t.date, { month: "short", day: "numeric", year: "numeric" })}</small>`)}</div>`;
  wire($(".look", main), lists);
  $("[data-all]", main).onclick = () => ctx.play(store.absorb(d.rows), 0, { shuffle: false, source: { href: `#/chart/${d.date}`, title: `Your top ${d.rows.length}`, kind: "Chart" } });
  $("[data-show]", main).onclick = async (e) => { const b = e.currentTarget; b.disabled = true; const r = await attempt(() => post(`/api/chart/show?day=${d.date}`)); b.disabled = false; if (r) toast(`Here we go: ${r.songs} songs, and number one comes last`); };
}

// ---------- two years ----------
export async function versus(main, arg, alive) {
  const [x, y] = (arg ?? "").split("-").map(Number), d = await api(`/api/versus?a=${x || 0}&b=${y || 0}`);
  if (!alive()) return;
  const v = d.versus, pick = (name, at) => `<select name="${name}" aria-label="${name === "a" ? "The earlier year" : "The later year"}">${d.years.map((z) => `<option${z === at ? " selected" : ""}>${z}</option>`).join("")}</select>`;
  const top = d.years.length > 1 ? `<form class="versus-pick">${pick("a", d.a)}<span>against</span>${pick("b", d.b)}</form>` : "";
  const wireTop = () => $("form", main)?.addEventListener("change", (e) => { const f = e.currentTarget; location.hash = `#/versus/${f.a.value}-${f.b.value}`; });
  if (!v) { main.innerHTML = `<div class="page look">${back}<h1 class="page-title">Two years</h1>${top}<p class="empty">${d.years.length > 1 ? "One of those has too little music to compare." : "This needs music from two different years. <a href=\"#/import\"><b>Import your history</b></a> to bring in older ones."}</p></div>`; return wireTop(); }
  const line = (label, a, b, how = n) => { const m = Math.max(a, b) || 1, by = a ? Math.round((b - a) / a * 100) : 0; return `<div class="versus-line"><b>${label}</b><span><i style="--w:${a / m}"></i>${how(a)}</span><span class="now"><i style="--w:${b / m}"></i>${how(b)}</span><small>${by ? `${by > 0 ? "+" : "−"}${Math.abs(by)}%` : "Same"}</small></div>`; };
  const names = (title, says, rows, what) => rows.length ? `<section><h3>${title}</h3><p class="page-sub">${says}</p><ol class="versus-names">${rows.map((r) => `<li><b>${esc(r.name)}</b><small>${what(r)}</small></li>`).join("")}</ol></section>` : "";
  const s = (k) => [v.then.sound[k], v.now.sound[k]], heard = ["energy", "mood", "bpm"].filter((k) => s(k).every((z) => z !== undefined));
  const word = { energy: ["calmer", "more energetic"], mood: ["sadder", "happier"], bpm: ["slower", "faster"] };
  const moved = heard.map((k) => { const [a, b] = s(k), by = k === "bpm" ? (b - a) / 6 : (b - a) / 0.04; return Math.abs(by) >= 1 ? word[k][by > 0 ? 1 : 0] : null; }).filter(Boolean);
  main.innerHTML = `<div class="page look">${back}<h1 class="page-title">${v.a} and ${v.b}</h1>${top}${v.part ? `<p class="page-sub">${v.b} isn't over, so both count up to ${new Date().toLocaleDateString(undefined, { month: "long", day: "numeric" })}.</p>` : ""}
    <div class="versus-key"><span>${v.a}</span><span class="now">${v.b}</span></div>
    ${line("Hours", v.then.minutes / 60, v.now.minutes / 60, (h) => n(Math.round(h)))}${line("Plays", v.then.plays, v.now.plays)}${line("Different songs", v.then.songs, v.now.songs)}${line("Artists", v.then.artists, v.now.artists)}
    ${heard.length ? `<h2 class="shelf-title">Your sound</h2><p class="lede">${moved.length ? `Your music got ${moved.join(" and ")}.` : "It sounds much the same."}</p>${heard.map((k) => { const [a, b] = s(k); return k === "bpm" ? line("Beats a minute", a, b, (z) => n(Math.round(z))) : line({ energy: "Energy", mood: "Happy" }[k], a * 100, b * 100, (z) => `${Math.round(z)}%`); }).join("")}` : ""}
    <div class="versus-cols">${names("Rose", `Played more in ${v.b}`, v.rose, (r) => `${n(r.then)} to ${n(r.now)} plays${r.was && r.is < r.was ? `, up from ${r.was} to ${r.is}` : ""}`)}${names("Faded", `Played less in ${v.b}`, v.fell, (r) => `${n(r.then)} to ${n(r.now)} plays`)}${names("New", `Not there in ${v.a}`, v.new, (r) => plural(r.now, "play"))}${names("Vanished", `Not once in ${v.b}`, v.gone, (r) => `${plural(r.then, "play")} in ${v.a}`)}</div>
    <div class="versus-cols two">${[["then", v.a], ["now", v.b]].map(([k, z]) => `<section><h2 class="shelf-title">Top songs of ${z}</h2>${rowsHTML(k, v[k].top, (t) => plural(t.plays, "play"))}</section>`).join("")}</div></div>`;
  wire($(".look", main), { then: v.then.top, now: v.now.top });
  wireTop();
}

// ---------- the river ----------
// Eight hues in a fixed order, checked for color blindness against dark and light pages (the dark steps, then the light ones).
const HUES = [["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef"], ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2"]];
const isLight = () => { const c = Object.assign(document.createElement("canvas"), { width: 1, height: 1 }).getContext("2d"); c.fillStyle = getComputedStyle(document.documentElement).getPropertyValue("--night").trim() || "#000"; c.fillRect(0, 0, 1, 1); const [r, g, b] = c.getImageData(0, 0, 1, 1).data; return r * 0.3 + g * 0.59 + b * 0.11 > 140; };
/** Each stream's top and bottom edge, around a middle line. */
export function bands(streams, W, H) {
  const len = streams[0].values.length, soft = streams.map((s) => s.values.map((_, i) => { let a = 0, w = 0; for (const [j, k] of [[-2, 1], [-1, 2], [0, 3], [1, 2], [2, 1]]) if (s.values[i + j] !== undefined) { a += s.values[i + j] * k; w += k; } return a / w; }));
  const sums = Array.from({ length: len }, (_, i) => soft.reduce((t, s) => t + s[i], 0)), k = H / (Math.max(...sums) || 1), x = (i) => (len > 1 ? i / (len - 1) * W : W / 2);
  const at = sums.map((s) => H / 2 - s * k / 2);
  return soft.map((s) => { const upper = [], lower = []; s.forEach((v, i) => { upper.push([x(i), at[i]]); at[i] += v * k; lower.push([x(i), at[i]]); }); return { upper, lower }; });
}
const smooth = (p) => p.slice(1).map(([x, y], i) => { const [a, b] = p[i], m = (a + x) / 2; return `C${m.toFixed(1)},${b.toFixed(1)} ${m.toFixed(1)},${y.toFixed(1)} ${x.toFixed(1)},${y.toFixed(1)}`; }).join("");
export async function river(main, _, alive) {
  const d = await api("/api/river");
  if (!alive()) return;
  const head = `${back}<h1 class="page-title">River of genres</h1>`, looking = d.status.on === "genres" && d.status.left;
  if (d.at.length < 3 || !d.streams.length) { main.innerHTML = `<div class="page look">${head}<p class="empty">${d.plays < 20 ? "This needs a few months of music. <a href=\"#/import\"><b>Import your history</b></a> to see it now." : looking ? `Pulsar is asking MusicBrainz what your artists play. ${plural(d.status.left, "artist")} to go, about one a second.` : "Not enough months yet. It grows as you listen."}</p></div>`; if (looking) setTimeout(() => alive() && river(main, _, alive), 8000); return; }
  const W = 1000, H = 420, b = bands(d.streams, W, H), hue = (i) => (d.streams[i].name === "Other" ? "color-mix(in srgb, var(--star) 34%, var(--night))" : HUES[isLight() ? 1 : 0][i]);
  const label = (iso) => (d.months === 3 ? `${["Winter", "Spring", "Summer", "Fall"][Math.floor(Number(iso.slice(5, 7)) / 3)] ?? ""} ${iso.slice(0, 4)}` : day(iso, { month: "long", year: "numeric" })), each = Math.max(1, Math.ceil(d.at.length / 5));
  const sums = d.at.map((_, i) => d.streams.reduce((s, x) => s + x.values[i], 0));
  main.innerHTML = `<div class="page look">${head}<p class="lede">How much of each you played, ${label(d.at[0])} to ${label(d.at.at(-1))}. ${looking ? `Still asking about ${plural(d.status.left, "artist")}.` : ""}</p>
    <div class="river"><svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="Your genres over time. The table below has the numbers.">${b.map((s, i) => `<path data-s="${i}" fill="${hue(i)}" d="M${s.upper[0].join(",")}${smooth(s.upper)}L${s.lower.at(-1).join(",")}${smooth([...s.lower].reverse())}Z"/>`).join("")}<line y1="0" y2="${H}" hidden/></svg><div class="river-tip" hidden></div>
      <div class="river-x">${d.at.map((a, i) => (i % each ? "" : `<span style="left:${i / (d.at.length - 1) * 100}%">${day(a, { month: "short", year: "2-digit" })}</span>`)).join("")}</div></div>
    <div class="river-key">${d.streams.map((s, i) => `<${s.name === "Other" ? "span" : `a href="#/mygenres/${encodeURIComponent(s.name)}"`} data-s="${i}"><i style="background:${hue(i)}"></i>${esc(s.name)}</${s.name === "Other" ? "span" : "a"}>`).join("")}</div>
    ${d.known < 0.9 ? `<p class="fine">${Math.round(d.known * 100)}% of your plays have a genre. The rest is by artists MusicBrainz has no genre for, or hasn't been asked about.</p>` : ""}
    <details class="river-table"><summary>Show the numbers</summary><div><table><thead><tr><th scope="col">When</th>${d.streams.map((s) => `<th scope="col">${esc(s.name)}</th>`).join("")}</tr></thead><tbody>${d.at.map((a, i) => `<tr><th scope="row">${label(a)}</th>${d.streams.map((s) => `<td>${Math.round(s.values[i])}</td>`).join("")}</tr>`).join("")}</tbody></table></div></details></div>`;
  const box = $(".river", main), svg = $("svg", box), tip = $(".river-tip", box), rule = $("line", svg);
  const lit = (i) => $$("[data-s]", main).forEach((p) => p.classList.toggle("dim", i !== null && p.dataset.s !== String(i)));
  svg.onpointermove = svg.onpointerdown = (e) => {
    const r = svg.getBoundingClientRect(), i = Math.round((e.clientX - r.left) / r.width * (d.at.length - 1)), on = e.target.dataset.s;
    if (i < 0 || i >= d.at.length) return;
    lit(on ?? null);
    rule.removeAttribute("hidden"); rule.setAttribute("x1", i / (d.at.length - 1) * W); rule.setAttribute("x2", i / (d.at.length - 1) * W);
    const rows = d.streams.map((s, j) => [s.name, s.values[i], j]).filter((x) => x[1] >= 0.5).sort((a, c) => c[1] - a[1]).slice(0, 5);
    tip.innerHTML = `<b>${label(d.at[i])}</b>${rows.map(([name, v, j]) => `<span${String(j) === on ? ' class="on"' : ""}><i style="background:${hue(j)}"></i>${esc(name)}<em>${Math.round(v / (sums[i] || 1) * 100)}%</em></span>`).join("") || "<span>Quiet</span>"}`;
    tip.hidden = false;
    tip.style.left = `${Math.min(Math.max(0, e.clientX - r.left + (e.clientX - r.left > r.width / 2 ? -tip.offsetWidth - 16 : 16)), r.width - tip.offsetWidth)}px`;
  };
  svg.onpointerleave = () => { lit(null); tip.hidden = true; rule.setAttribute("hidden", ""); };
  $$(".river-key [data-s]", main).forEach((k) => { k.onpointerenter = () => lit(k.dataset.s); k.onpointerleave = () => lit(null); });
}

// ---------- the yearbook ----------
export async function yearbook(main, arg, alive) {
  const year = Number(arg) || new Date().getFullYear() - (new Date().getMonth() < 1 ? 1 : 0);
  const [b, { years }] = await Promise.all([api(`/api/yearbook/${year}`).catch((e) => ({ error: e.message })), api("/api/versus")]);
  if (!alive()) return;
  const chips = `<div class="chips flat">${years.map((y) => `<a class="chip" href="#/yearbook/${y}" ${y === year ? 'aria-current="page"' : ""}>${y}</a>`).join("")}</div>`;
  if (b.error) { main.innerHTML = `<div class="page look">${back}<h1 class="page-title">Yearbook</h1>${chips}<p class="empty">${esc(b.error)}</p></div>`; return; }
  const month = (m, how = "long") => new Date(year, m - 1, 1).toLocaleDateString(undefined, { month: how }), most = Math.max(...b.months, 1);
  const note = (k, hint) => `<div class="yb-note" contenteditable="plaintext-only" data-note="${k}" role="textbox" aria-label="${hint}" data-hint="${hint}">${esc(b.notes[k] ?? "")}</div>`;
  const song = (t, i) => `<li>${coverHTML(t.cover)}<span><b>${i ? `${i}. ` : ""}${esc(t.title)}</b><small>${esc(artists(t))}</small></span><em>${plural(t.plays, "play")}</em></li>`;
  const pairs = []; for (let i = 0; i < b.month_pages.length; i += 2) pairs.push(b.month_pages.slice(i, i + 2));
  const sheet = (cls, inside) => `<section class="yb ${cls}">${inside}</section>`, who = people.active?.()?.name ?? "";
  main.innerHTML = `<div class="page look yearbook">${back}<h1 class="page-title">Yearbook ${year}</h1><p class="lede">Your year on paper. Click any line with dots to write on it, then print it or save it as a PDF.</p>
    <div class="yb-acts">${chips}<button class="pill" data-print>Print or save as PDF</button></div>
    <div class="yb-pages">${sheet("yb-front", `<div class="yb-wall">${b.ten.slice(0, 9).map((t) => coverHTML(t.cover)).join("")}</div><h2>${year}</h2><p>${who && !/^(you|me)$/i.test(who) ? `The year ${esc(who)} listened to` : "A year of listening"}</p>${note("front", "Write something under the title")}`)}
    ${sheet("yb-nums", `<h3>The year in numbers</h3><dl><div><dt>Hours</dt><dd>${n(Math.round(b.minutes / 60))}</dd></div><div><dt>Plays</dt><dd>${n(b.plays)}</dd></div><div><dt>Different songs</dt><dd>${n(b.songs)}</dd></div><div><dt>Artists</dt><dd>${n(b.artists)}</dd></div><div><dt>Days with music</dt><dd>${n(b.days)}</dd></div><div><dt>Days in a row</dt><dd>${n(b.streak)}</dd></div></dl>
      <h4>Hours each month</h4><div class="yb-bars">${b.months.map((m, i) => `<span><i style="--h:${m / most}"></i><b>${m === most ? n(Math.round(m / 60)) : ""}</b><small>${month(i + 1, "narrow")}</small></span>`).join("")}</div>
      <p><b>${esc(b.kind)}.</b> ${esc(b.why)}</p><p>The biggest day was ${day(b.big_day[0], { weekday: "long", month: "long", day: "numeric" })}, with ${b.big_day[1] >= 120 ? `${Math.round(b.big_day[1] / 60)} hours` : plural(b.big_day[1], "minute")}.</p>`)}
    ${sheet("yb-ten", `<h3>Songs of the year</h3><ol>${b.ten.map((t, i) => song(t, i + 1)).join("")}</ol>`)}
    ${sheet("yb-who", `<h3>Artists of the year</h3><ol>${b.top_artists.map(([a, c, m]) => `<li style="--w:${c / b.top_artists[0][1]}"><b>${esc(a)}</b><small>${plural(c, "play")}, ${m >= 120 ? `${Math.round(m / 60)} hours` : plural(m, "minute")}</small></li>`).join("")}</ol>${b.find ? `<h4>The find of the year</h4><ul>${song({ ...b.find, plays: b.find.plays ?? 0 }).replace(/<em>.*<\/em>/, "")}</ul><p class="page-sub">New to you in ${year}, along with ${n(b.new_songs - 1)} other songs.</p>` : ""}${note("who", "Who did you see, share or argue about?")}`)}
    ${pairs.map((p) => sheet("yb-months", p.map((m) => `<article><h3>${month(m.month)}</h3><p>${plural(m.plays, "song")} played, mostly ${esc(m.artist)}</p><ul>${m.songs.map((t) => song(t)).join("")}</ul>${note(`m${m.month}`, `What happened in ${month(m.month)}?`)}</article>`).join(""))).join("")}
    ${b.gigs.length ? sheet("yb-gigs", `<h3>Shows you went to</h3><ul>${b.gigs.map((g) => `<li><b>${esc(g.artist)}</b><small>${esc([g.venue, g.city, g.day && day(g.day, { month: "long", day: "numeric" })].filter(Boolean).join(", "))}</small>${g.note ? `<p>${esc(g.note)}</p>` : ""}</li>`).join("")}</ul>${note("gigs", "The one you'll remember")}`) : ""}
    ${sheet("yb-back", `<h3>Next year</h3>${note("back", "What do you want to hear next year?")}<p>Made with Pulsar</p>`)}</div></div>`;
  $(".yearbook", main).addEventListener("focusout", (e) => { const k = e.target.dataset?.note, text = e.target.innerText?.trim() ?? ""; if (k && text !== (b.notes[k] ?? "")) { b.notes[k] = text; attempt(() => api(`/api/yearbook/${year}`, { method: "PUT", body: { page: k, text: text.slice(0, 2000) } })); } });
  $("[data-print]", main).onclick = async () => {
    await Promise.all($$(".yb img", main).map((i) => { i.loading = "eager"; return i.complete ? null : new Promise((ok) => { i.onload = i.onerror = ok; setTimeout(ok, 6000); }); }));
    const was = document.title;
    document.title = `Yearbook ${year}`;  // the PDF's file name
    print();
    document.title = was;
  };
}

// ---------- questions ----------
const TRY = ["What did I play most last summer?", "When did I first hear my top artist?", "Who did I listen to on weekends?", "What did I discover this year?", "What was I playing yesterday evening?", "How much did I listen last month?"];
export async function ask(main, arg, alive) {
  main.innerHTML = `<div class="page look">${back}<h1 class="page-title">Ask about your listening</h1><p class="lede">In your own words. The answer comes from your history on this PC, and the question stays here.</p>
    <form class="ask-form"><input name="q" maxlength="300" autocomplete="off" placeholder="What did I play most the summer I moved?" aria-label="Your question"><button class="pill">Ask</button></form><div class="chips flat ask-try">${TRY.map((t) => `<button class="chip">${esc(t)}</button>`).join("")}</div><div class="ask-out" aria-live="polite"></div></div>`;
  const f = $(".ask-form", main), out = $(".ask-out", main);
  const go = async (text) => {
    f.q.value = text;
    if (/my top artist/i.test(text)) { const a = (await api("/api/ask-past", { method: "POST", body: { text: "who did I play most" } }).catch(() => null))?.names?.[0]?.[0]; if (a) f.q.value = text = text.replace(/my top artist/i, a); }
    const r = await attempt(() => post("/api/ask-past", { text }));
    if (!r || !alive()) return;
    if (r.when) {
      out.innerHTML = `<form class="ask-when"><p class="ask-says">${esc(r.says)}</p><div class="settings-row"><label class="field">From<input type="date" name="a" required max="${new Date().toISOString().slice(0, 10)}"></label><label class="field">To<input type="date" name="b" required></label><button class="pill">Remember it</button></div></form>`;
      const w = $("form", out);
      w.a.onchange = () => { if (!w.b.value) w.b.value = w.a.value; w.b.min = w.a.value; };
      w.onsubmit = async (e) => { e.preventDefault(); if (await attempt(() => api("/api/ask-past/event", { method: "PUT", body: { name: r.when, a: w.a.value, b: w.b.value } }))) go(text); };
      return;
    }
    const top = r.names?.[0]?.[1] ?? 1;
    out.innerHTML = `<p class="ask-says">${esc(r.says)}</p>${r.names ? `<ol class="ask-names">${r.names.map(([a, c]) => `<li style="--w:${c / top}"><b>${esc(a)}</b><small>${plural(c, "play")}</small></li>`).join("")}</ol>` : ""}
      ${r.tracks.length ? `${r.tracks.length > 2 ? `<p class="lineup-acts"><button class="pill" data-all>Play these</button></p>` : ""}${rowsHTML("a", r.tracks, (t) => esc(t.note))}` : ""}`;
    const box = document.createElement("div");  // a fresh one each time, so old clicks don't pile up
    box.append(...out.childNodes); out.append(box);
    wire(box, { a: r.tracks });
    $("[data-all]", box)?.addEventListener("click", () => ctx.play(store.absorb(r.tracks), 0, { shuffle: false, source: { href: "#/ask", title: text, kind: "Your history" } }));
  };
  f.onsubmit = (e) => { e.preventDefault(); if (f.q.value.trim()) go(f.q.value.trim()); };
  $(".ask-try", main).onclick = (e) => { if (e.target.closest(".chip")) go(e.target.textContent); };
  if (arg) go(arg); else if (matchMedia("(pointer: fine)").matches) f.q.focus();
}
