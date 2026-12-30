// Words: the lines you love (kept from the lyrics, one comes back to Home every day), and the words an artist sings most.

import { api, post } from "./api.js";
import * as store from "./store.js";
import { $, $$, artists, attempt, copyText, coverHTML, esc, plural, toast } from "./ui.js";

let ctx;
export const init = (k) => { ctx = k.ctx; };
const from = (x) => `${esc(x.track.title)} <small>${esc(artists(x.track))}</small>`;
const play = (x) => ctx.play([store.clean(x.track)], 0, { source: null, ...(x.at ? { at: Math.max(0, x.at - 2) } : {}) });
const text = (x) => esc(x.text).replaceAll("\n", "<br>");

export async function save(t, lines, at = null) {
  if (await attempt(() => post("/api/lines", { text: lines.join("\n"), track: store.clean(t), at }))) toast("Kept in Lines you love", { action: "See them", run: () => (location.hash = "#/lines") });
}
export async function drawLine(box, alive) {
  const { today: x } = await api("/api/lines").catch(() => ({}));
  if (!x || !alive() || !box.isConnected) return;
  box.innerHTML = `<figure class="line-card">${coverHTML(x.track.cover)}<blockquote>${text(x)}</blockquote><figcaption><button data-play>${from(x)}</button><a href="#/lines">Lines you love</a></figcaption></figure>`;
  $("[data-play]", box).onclick = () => play(x);
}
export async function page(main, _, alive) {
  let { lines } = await api("/api/lines");
  if (!alive()) return;
  const draw = () => {
    main.innerHTML = `<div class="page"><h1 class="page-title">Lines you love</h1><p class="lede">One of them comes back to Home every day.</p>
      ${lines.length ? `<ul class="lines">${lines.map((x, i) => `<li data-i="${i}"><blockquote>${text(x)}</blockquote><div><button data-play>${coverHTML(x.track.cover)}<span>${from(x)}</span></button>
        <button class="icon-btn" data-copy aria-label="Copy these lines"><svg><use href="#i-link"/></svg></button><button class="icon-btn" data-drop aria-label="Remove these lines"><svg><use href="#i-trash"/></svg></button></div></li>`).join("")}</ul>`
        : `<p class="empty">Open the lyrics of a song, tap ••• and pick <b>Pick lines to keep or share</b>.</p>`}</div>`;
  };
  main.onclick = async (e) => {
    const x = lines[e.target.closest("li")?.dataset.i];
    if (!x) return;
    if (e.target.closest("[data-play]")) play(x);
    if (e.target.closest("[data-copy]")) copyText(`${x.text}\n\n${x.track.title}, ${artists(x.track)}`, "Copied");
    if (e.target.closest("[data-drop]")) {
      const r = await attempt(() => api(`/api/lines/${x.id}`, { method: "DELETE" }));
      if (!r) return;
      const was = lines;
      lines = lines.filter((y) => y !== x);
      draw();
      toast("Removed", { action: "Undo", run: async () => { if (await attempt(() => post(`/api/undo/${r.undo}`))) { lines = was; if (alive()) draw(); } } });
    }
  };
  draw();
}

/** #/artist-words/<id>/<name> */
export async function words(main, id, alive) {
  const name = decodeURIComponent(location.hash.split("/")[3] ?? "");
  main.innerHTML = `<div class="page"><h1 class="page-title">${esc(name)}'s favorite words</h1><p class="empty">Reading the lyrics. The first time takes up to a minute…</p></div>`;
  const r = await api(`/api/artist-words?name=${encodeURIComponent(name)}&id=${encodeURIComponent(id)}`);
  if (!alive()) return;
  const top = r.words.slice(0, 60), most = top[0]?.times ?? 1, mixed = top.map((w, i) => ({ ...w, i })).sort((a, b) => ((a.i * 7919) % 61) - ((b.i * 7919) % 61));
  main.innerHTML = `<div class="page"><h1 class="page-title">${esc(name)}'s favorite words</h1><p class="lede">${top.length ? `From the lyrics of ${plural(r.songs, "song")}, without the small words everyone uses. Bigger means sung more.` : ""}</p>
    ${top.length ? `<div class="word-cloud">${mixed.map((w) => `<button data-w="${w.i}" aria-pressed="false" style="--s:${(0.25 + 0.75 * Math.sqrt(w.times / most)).toFixed(2)}" title="${w.times} times">${esc(w.word)}</button>`).join("")}</div><section class="word-songs" aria-live="polite"></section>`
      : `<p class="empty">Pulsar found no lyrics for these songs yet.</p>`}</div>`;
  const show = (i) => {
    const w = top[i];
    $$("[data-w]", main).forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.w === String(i))));
    $(".word-songs", main).innerHTML = `<h2 class="shelf-title">"${esc(w.word)}", ${plural(w.times, "time")}</h2><ul class="word-list">${w.songs.map((s, k) => `<li><button data-s="${k}">${coverHTML(s.cover)}<span><b>${esc(s.title)}</b><small>${plural(s.times, "time")}</small></span></button></li>`).join("")}</ul>`;
    $$("[data-s]", main).forEach((b) => { b.onclick = () => ctx.play(w.songs.map(store.clean), Number(b.dataset.s), { source: null, shuffle: false }); });
  };
  $$("[data-w]", main).forEach((b) => { b.onclick = () => show(b.dataset.w); });
  if (top.length) show(0);
}
