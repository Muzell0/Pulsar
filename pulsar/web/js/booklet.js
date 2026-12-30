// Liner notes (#/notes/<album>): an album to read, with its art, its story, the words in order and who made it.
// Band family (#/band/<name>): who was in a band and when, and what else they played in. (pulsar/family.py)

import { api, post } from "./api.js";
import * as store from "./store.js";
import { $, $$, artists, clock, coverHTML, esc, plural, totalTime } from "./ui.js";

let ctx;
export const init = (k) => { ctx = k.ctx; };
const day = (d) => (/^\d{4}-\d\d-\d\d$/.test(d) ? new Date(`${d}T12:00`).toLocaleDateString(undefined, { day: "numeric", month: "long", year: "numeric" }) : d);

/** [1, 2, 3, 7] as "1 to 3, 7". */
export function runs(list) {
  const out = [];
  for (const n of [...list].sort((a, b) => a - b)) { const r = out.at(-1); r && r[1] === n - 1 ? (r[1] = n) : out.push([n, n]); }
  return out.map(([a, b]) => (a === b ? a : b === a + 1 ? `${a}, ${b}` : `${a} to ${b}`)).join(", ");
}

export async function notes(main, id, alive) {
  const a = await api(`/api/album/${encodeURIComponent(id)}`);
  if (!alive()) return;
  store.absorb(a.tracks);
  const who = a.artists.join(", ");
  main.innerHTML = `<article class="page notes-page"><header>${coverHTML(a.cover)}<div><h1>${esc(a.name)}</h1><p>${a.artist_id ? `<a href="#/artist/${esc(a.artist_id)}">${esc(who)}</a>` : esc(who)}</p>
      <p class="notes-facts">${esc([a.year, plural(a.tracks.length, "song"), totalTime(a.tracks)].filter(Boolean).join(" • "))}</p>
      <div class="settings-row"><button class="pill" data-play="0">Play</button><a class="ghost" href="#/album/${esc(id)}">The album</a><button class="ghost" data-print>Print</button></div></div></header>
    ${a.description ? `<section class="notes-story">${a.description.split(/\n+/).filter(Boolean).map((p) => `<p>${esc(p)}</p>`).join("")}</section>` : ""}
    <ol class="notes-songs">${a.tracks.map((t, i) => `<li data-i="${i}"><button class="notes-song" data-play="${i}"><span>${i + 1}</span><b>${esc(t.title)}</b><small>${artists(t) !== who ? esc(artists(t)) : ""}</small><time>${t.duration ? clock(t.duration) : ""}</time></button><div class="notes-words" aria-busy="true"></div></li>`).join("")}</ol>
    <section class="notes-credits"><h2>Credits</h2><p class="page-sub">Asking MusicBrainz…</p></section></article>`;
  const words = (li) => {
    if (li.dataset.read) return li.words;
    li.dataset.read = "1";
    const box = $(".notes-words", li), t = a.tracks[li.dataset.i];
    return (li.words = post("/api/lyrics", store.clean(t)).catch(() => ({})).then((r) => {
      const text = r.lines?.length ? r.lines.map((l) => l.text).join("\n") : r.plain ?? "";
      box.removeAttribute("aria-busy");
      box.innerHTML = text.trim() ? text.trim().split(/\n\s*\n/).map((v) => `<p>${esc(v).replaceAll("\n", "<br>")}</p>`).join("") : `<p class="fine">${r.status === "instrumental" ? "Instrumental" : "No words written down for this one."}</p>`;
    }));
  };
  // The words of a song are only asked for once you're near it.
  const near = new IntersectionObserver((seen) => seen.forEach((x) => { if (x.isIntersecting) { near.unobserve(x.target); words(x.target); } }), { root: main, rootMargin: "600px 0px" });
  $$(".notes-songs li", main).forEach((li) => near.observe(li));
  main.onclick = async (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.play) ctx.play(a.tracks, Number(b.dataset.play), { source: { title: a.name, href: `#/album/${id}` } });
    if ("print" in b.dataset) { b.disabled = true; b.textContent = "Getting every song's words…"; for (const li of $$(".notes-songs li", main)) await words(li); b.disabled = false; b.textContent = "Print"; if (alive()) window.print(); }
  };
  const c = await post("/api/booklet", { album: a.name, artist: a.artists[0] ?? "", count: a.tracks.length }).catch((e) => ({ error: e.message }));
  const el = $(".notes-credits", main);
  if (!alive() || !el) return near.disconnect();
  const facts = [c.day && `Out ${esc(day(c.day))}`, c.label && `on ${esc(c.label)}`].filter(Boolean).join(" ");
  el.innerHTML = `<h2>Credits</h2>${c.error ? `<p>${esc(c.error)}</p>` : c.groups?.length ? c.groups.map((g) => `<h3>${esc(g.title)}</h3><ul>${g.people.map((p) => `<li><b>${esc(p.name)}</b> ${esc(p.did)}${p.songs.length ? ` <small>on ${esc(runs(p.songs))}</small>` : ""}</li>`).join("")}</ul>`).join("") : "<p>Nobody has written down who made this one yet.</p>"}
    ${facts || c.places?.length ? `<p>${[facts, ...(c.places ?? []).map(esc)].filter(Boolean).join(". ")}.</p>` : ""}<p class="fine">Credits from MusicBrainz, which anyone can fill in${a.description ? ". The story comes with the album on YouTube Music" : ""}.</p>`;
}

/** Where each span goes on a line from `a` to `b`, in percent. A year that isn't written down runs to the edge. */
export function bars(spans, a, b) {
  const at = (y) => ((Math.max(a, Math.min(b, y)) - a) / Math.max(1, b - a)) * 100;
  return spans.map((s) => { const from = at(s.from ?? a), to = at(s.to ?? b); return { left: from, width: Math.max(1.5, to - from), vague: !s.from || (s.left && !s.to) }; });
}
export const years = (s) => (s.from && s.to ? (s.from === s.to ? `${s.from}` : `${s.from} to ${s.to}`) : s.from ? (s.left ? `From ${s.from}` : `Since ${s.from}`) : s.to ? `Until ${s.to}` : s.left ? "Left" : "");

export async function band(main, arg, alive) {
  const name = decodeURIComponent(arg || "");
  main.innerHTML = `<div class="page"><h1 class="page-title">${esc(name)}</h1><p class="page-sub">Asking MusicBrainz…</p></div>`;
  const d = await api(`/api/band?name=${encodeURIComponent(name)}`);
  if (!alive()) return;
  if (!d.people?.length) { main.innerHTML = `<div class="page"><h1 class="page-title">${esc(name)}</h1><p class="empty">${d.id && !d.group ? "No bands are written down for them." : "Nobody has written down who's in this one yet."}</p></div>`; return; }
  const now = new Date().getFullYear(), all = d.people.flatMap((p) => p.spans.flatMap((s) => [s.from, s.to])).concat(d.from, d.to).filter(Boolean);
  const a = all.length ? Math.min(...all) : now - 10, b = d.over || d.people.every((p) => p.spans.every((s) => s.left && s.to)) ? Math.max(...all, a + 1) : now;
  const every = [1, 2, 5, 10, 20].find((n) => (b - a) / n <= 7) ?? 25, ticks = [];
  for (let y = Math.ceil(a / every) * every; y <= b; y += every) ticks.push(y);
  const here = (p) => p.spans.some((s) => !s.left) && !d.over;
  const at = (y) => ((y - a) / Math.max(1, b - a)) * 100;
  main.innerHTML = `<div class="page band-page"><h1 class="page-title">${esc(d.name)}</h1><p class="lede">${d.group ? `${plural(d.people.length, "person").replace("persons", "people")}${d.from ? `, ${d.over && d.to ? `${d.from} to ${d.to}` : `since ${d.from}`}` : ""}` : `${plural(d.people.length, "band")} they've been in`}</p>
    ${d.group && !d.over ? `<p class="band-key"><i></i>In the band now<i class="left"></i>Left</p>` : ""}
    <div class="band-years" aria-hidden="true">${ticks.map((y) => `<span style="left:${at(y)}%">${y}</span>`).join("")}</div>
    <ul class="band-list">${d.people.map((p) => `<li data-id="${esc(p.id)}"><div class="band-who"><a href="#/band/${encodeURIComponent(p.name)}"><b>${esc(p.name)}</b></a><small>${esc([p.did, p.spans.map(years).filter(Boolean).map((y, i) => (i ? y[0].toLowerCase() + y.slice(1) : y)).join(", ")].filter(Boolean).join(" • "))}</small></div>
      <div class="band-line" aria-hidden="true">${ticks.map((y) => `<u style="left:${at(y)}%"></u>`).join("")}${bars(p.spans, a, b).map((x, i) => `<i class="${here(p) && !p.spans[i].left ? "" : "left"}${x.vague ? " vague" : ""}" style="left:${x.left}%;width:${x.width}%" title="${esc(`${p.name}, ${years(p.spans[i]) || "nobody wrote down when"}`)}"></i>`).join("")}</div>
      <p class="band-also"></p></li>`).join("")}</ul><p class="fine">From MusicBrainz, which anyone can fill in. A faded end means nobody wrote down the year.</p></div>`;
  if (!d.group) return;
  for (const li of $$(".band-list li", main).slice(0, 20)) {  // one a second is what MusicBrainz asks for
    const r = await api(`/api/band/${li.dataset.id}`).catch(() => null);
    if (!alive()) return;
    const more = (r?.bands ?? []).filter((x) => x.id !== d.id);
    if (more.length) $(".band-also", li).innerHTML = `Also in ${more.slice(0, 8).map((x) => `<a href="#/band/${encodeURIComponent(x.name)}" title="${esc(x.spans.map(years).filter(Boolean).join(", "))}">${esc(x.name)}</a>`).join(", ")}${more.length > 8 ? ` and ${more.length - 8} more` : ""}`;
  }
}
