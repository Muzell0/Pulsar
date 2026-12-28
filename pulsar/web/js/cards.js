// Tap a card, hear an album (#/cards): cards to print, each with a cover and a code (pulsar/cards.py, card.html).

import { api, post } from "./api.js";
import { $, $$, attempt, copyText, coverHTML, esc, openDialog, plural, toast, undoToast } from "./ui.js";
import * as store from "./store.js";

const PER_PAGE = 10;
const qr = (q) => (q ? `<svg class="mc-qr" viewBox="-2 -2 ${q.size + 4} ${q.size + 4}" role="img" aria-label="The card's code"><path fill="#fff" d="M-2-2h${q.size + 4}v${q.size + 4}h-${q.size + 4}z"/><path d="${q.d}"/></svg>` : `<div class="mc-qr empty"></div>`);
const card = (c) => `<article class="music-card" data-code="${esc(c.code)}">${coverHTML(c.cover)}<div class="mc-words"><b>${esc(c.title)}</b><small>${esc(c.sub)}</small>${qr(c.qr)}</div>
  <div class="mc-acts"><button class="icon-btn" data-tag aria-label="Address for a tag" title="Address for an NFC tag"><svg><use href="#i-link"/></svg></button><button class="icon-btn" data-off aria-label="Take ${esc(c.title)} away" title="Take it away"><svg><use href="#i-x"/></svg></button></div></article>`;

export async function page(main, alive) {
  let s = await api("/api/cards");
  if (!alive()) return;
  const load = async () => { s = await api("/api/cards"); if (alive()) draw(); };
  const draw = () => {
    const sheets = [];
    for (let i = 0; i < s.cards.length; i += PER_PAGE) sheets.push(s.cards.slice(i, i + PER_PAGE));
    main.innerHTML = `<div class="page look yearbook cards-page"><h1 class="page-title">Cards you can scan</h1>
      <p class="lede">Print a card for each album you love. Point any phone's camera at one and it plays in the room. Scan it again to pause.</p>
      ${s.base ? "" : `<p class="empty">Cards need Pulsar to be open to phones on your Wi-Fi. Turn on "Use Pulsar on other devices" in <a href="#/settings/devices">Settings</a>, then print.</p>`}
      <div class="yb-acts"><button class="pill" data-add>Add cards</button>${s.cards.length && s.base ? `<button class="ghost" data-print>Print ${plural(s.cards.length, "card")}</button>` : ""}</div>
      ${s.cards.length ? `<div class="yb-pages">${sheets.map((l) => `<section class="yb card-sheet">${l.map(card).join("")}</section>`).join("")}</div>
      ${s.base ? `<p class="page-sub">Cut along the edges and put them in card sleeves, or glue them to cardboard. The codes hold this PC's address, ${esc(s.base.replace("http://", ""))}. If your router ever gives the PC another one, print them again (or reserve the address in your router's settings).</p>` : ""}` : `<p class="empty">No cards yet.</p>`}</div>`;
  };
  main.onclick = async (e) => {
    const b = e.target.closest("button"), code = b?.closest("[data-code]")?.dataset.code;
    if (!b) return;
    if ("add" in b.dataset) return add(s.cards, load);
    if ("off" in b.dataset) { const r = await attempt(() => api(`/api/cards/${code}`, { method: "DELETE" })); if (r) { await load(); if (r.undo) undoToast("Card taken away", r.undo, load); } }
    if ("tag" in b.dataset) return tag(s.cards.find((c) => c.code === code));
    if ("print" in b.dataset) {
      await Promise.all($$(".yb img", main).map((i) => { i.loading = "eager"; return i.complete ? null : new Promise((ok) => { i.onload = i.onerror = ok; setTimeout(ok, 6000); }); }));
      print();
    }
  };
  draw();
}

async function tag(c) {
  if (!c.url) return toast("Turn on \"Use Pulsar on other devices\" first");
  if (!("NDEFReader" in window)) return copyText(c.url, "Copied. Write it to an NFC tag as a link, with a free app like NFC Tools.");
  toast("Hold a tag to the back of the phone");
  const wrote = await new NDEFReader().write({ records: [{ recordType: "url", data: c.url }] }).then(() => true, () => false);
  toast(wrote ? `That tag plays ${c.title} now` : "The tag couldn't be written");
}

async function add(have, done) {
  const { albums } = await api("/api/shelf").catch(() => ({ albums: [] })), has = new Set(have.map((c) => c.kind + c.id));
  const all = [...store.summary.playlists.filter((p) => p.count).map((p) => ({ kind: "playlist", id: p.id, title: p.name, sub: plural(p.count, "song"), cover: p.image ?? p.covers?.[0] })),
    ...albums.filter((a) => a.id).map((a) => ({ kind: "album", id: a.id, title: a.title, sub: a.artists.join(", "), cover: a.cover }))].filter((c) => !has.has(c.kind + c.id));
  const d = openDialog("cards-add", "sift-dialog cards-add"), on = new Set();
  const show = (q = "") => all.map((c, i) => [c, i]).filter(([c]) => !q || `${c.title} ${c.sub}`.toLowerCase().includes(q)).slice(0, 80)
    .map(([c, i]) => `<button type="button" data-i="${i}" aria-pressed="${on.has(i)}">${coverHTML(c.cover)}<span><b>${esc(c.title)}</b><small>${esc(c.sub)}</small></span></button>`).join("") || `<p class="page-sub">Nothing by that name.</p>`;
  d.innerHTML = `<h2>Add cards</h2><input type="search" placeholder="Find an album or playlist" aria-label="Find an album or playlist"><div class="cards-pick">${show()}</div>
    <div class="dialog-actions"><button class="ghost" data-close>Cancel</button><button class="pill" data-go disabled>Add</button></div>`;
  $("input", d).oninput = (e) => { $(".cards-pick", d).innerHTML = show(e.target.value.trim().toLowerCase()); };
  d.onclick = async (e) => {
    if (e.target === d || e.target.closest("[data-close]")) return d.close();
    const b = e.target.closest("[data-i]"), go = $("[data-go]", d);
    if (b) { const i = Number(b.dataset.i); on.has(i) ? on.delete(i) : on.add(i); b.setAttribute("aria-pressed", on.has(i)); go.disabled = !on.size; go.textContent = on.size ? `Add ${on.size}` : "Add"; }
    if (!e.target.closest("[data-go]")) return;
    go.disabled = true;
    for (const i of on) if (!await attempt(() => post("/api/cards", all[i]))) break;
    d.close();
    done();
  };
  d.showModal();
}
