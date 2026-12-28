// Your albums as records on wooden shelves (#/shelf). Pull one out, and it goes onto the player.

import { api } from "./api.js";
import * as store from "./store.js";
import { $, $$, art, attempt, coverHTML, esc, openDialog, plural } from "./ui.js";
import { motion } from "./theme.js";

let ctx;
export const init = (k) => { ctx = k; };

const SORTS = { added: ["Newest first", null], artist: ["Artist", (a, b) => a.artists[0].localeCompare(b.artists[0]) || a.title.localeCompare(b.title)], most: ["Most songs", (a, b) => b.count - a.count] };
let how = "added";

export async function shelf(main, alive) {
  const { albums } = await api("/api/shelf");
  if (!alive()) return;
  if (!albums.length) {
    main.innerHTML = `<div class="page"><h1 class="page-title">Your record shelf</h1><p class="lede">Albums you have songs from stand here as records. Like a few songs and come back.</p></div>`;
    return;
  }
  main.innerHTML = `<div class="page shelf-page"><h1 class="page-title">Your record shelf</h1>
    <p class="page-sub">${plural(albums.length, "album")} you have songs from. Pull one out to play it.</p>
    <div class="shelf-tools"><input type="search" placeholder="Find a record" aria-label="Find a record" autocomplete="off" spellcheck="false">
      <div class="chips flat">${Object.entries(SORTS).map(([k, [n]]) => `<button class="chip" data-sort="${k}" aria-pressed="${k === how}">${n}</button>`).join("")}</div></div>
    <div class="shelf-wood"></div></div>`;
  const wood = $(".shelf-wood", main), find = $("input", main);
  const draw = () => {
    const q = find.value.trim().toLowerCase();
    const list = albums.filter((a) => !q || `${a.title} ${a.artists.join(" ")}`.toLowerCase().includes(q));
    if (SORTS[how][1]) list.sort(SORTS[how][1]);
    wood.innerHTML = list.map((a) => `<button class="sleeve" data-key="${esc(a.key)}" aria-label="${esc(a.title)} by ${esc(a.artists.join(", "))}"><i class="disc"></i>${coverHTML(a.cover)}<span class="sleeve-name"><b>${esc(a.title)}</b><small>${esc(a.artists.join(", "))}</small></span></button>`).join("")
      || `<p class="lede">No record like that.</p>`;
  };
  find.addEventListener("input", draw);
  $$("[data-sort]", main).forEach((b) => b.addEventListener("click", () => { how = b.dataset.sort; $$("[data-sort]", main).forEach((x) => x.setAttribute("aria-pressed", String(x === b))); draw(); }));
  wood.addEventListener("click", (e) => { const b = e.target.closest(".sleeve"); if (b) pull(albums.find((a) => a.key === b.dataset.key), b); });
  draw();
}

export function pull(a, from) {
  const d = openDialog("record-dialog", "record-dialog");
  const whole = String(a.id ?? "").startsWith("MPRE");
  d.innerHTML = `<div class="record-out"><div class="record"><span style="${a.cover ? `background-image:url('${esc(art(a.cover))}')` : ""}"></span></div><div class="record-sleeve">${coverHTML(a.cover)}</div></div>
    <h2>${esc(a.title)}</h2><p class="page-sub">${esc(a.artists.join(", "))}. You have ${plural(a.count, "song")} from it.</p>
    <div class="record-does">${whole ? `<button class="pill" data-play="whole">Play the album</button><button class="ghost" data-play="mine">Only my songs</button><button class="ghost" data-open>Open it</button>` : `<button class="pill" data-play="mine">Play it</button>`}<button class="ghost" data-close>Put it back</button></div>`;
  d.onclick = async (e) => {
    if (e.target === d || e.target.closest("[data-close]")) return d.close();
    if (e.target.closest("[data-open]")) { d.close(); location.hash = `#/album/${encodeURIComponent(a.id)}`; return; }
    const b = e.target.closest("[data-play]");
    if (!b) return;
    b.disabled = true;
    const r = await attempt(() => api(b.dataset.play === "whole" ? `/api/album/${encodeURIComponent(a.id)}` : `/api/shelf/songs?key=${encodeURIComponent(a.key)}`));
    b.disabled = false;
    if (!r?.tracks?.length) return;
    fly($(".record", d));
    d.close();
    ctx.play(store.absorb(r.tracks), 0, { shuffle: false, source: { href: whole ? `#/album/${a.id}` : "#/shelf", title: a.title, kind: "Album" } });
  };
  d.showModal();
  if (motion() === "full") {
    const to = $(".record-sleeve", d), r = from.getBoundingClientRect(), t = to.getBoundingClientRect();
    to.animate([{ transform: `translate(${r.x - t.x}px, ${r.y - t.y}px) scale(${r.width / t.width})`, transformOrigin: "0 0" }, { transform: "none", transformOrigin: "0 0" }], { duration: 420, easing: "cubic-bezier(.2,.9,.25,1)" });
    $(".record", d).animate([{ transform: "translateX(0) rotate(-120deg)", opacity: 0 }, { transform: "translateX(0) rotate(-120deg)", opacity: 0, offset: 0.45 }, { transform: "translateX(46%) rotate(0)", opacity: 1 }], { duration: 950, easing: "cubic-bezier(.2,.8,.2,1)" });
  }
}

/** The record leaves the page and lands on whatever shows the song. */
function fly(record) {
  const to = [$("#np-art"), $("#np-blank"), $("#bar-art")].map((x) => x?.getBoundingClientRect()).find((r) => r?.width && r.x < innerWidth && r.bottom > 0 && r.y < innerHeight);
  if (motion() !== "full" || !to) return;
  const r = record.getBoundingClientRect(), c = record.cloneNode(true);
  Object.assign(c.style, { position: "fixed", left: `${r.x}px`, top: `${r.y}px`, width: `${r.width}px`, height: `${r.height}px`, margin: 0, zIndex: 200, transform: "none", pointerEvents: "none" });
  document.body.append(c);
  const x = to.x + to.width / 2 - r.x - r.width / 2, y = to.y + to.height / 2 - r.y - r.height / 2, k = to.width / r.width;
  c.animate([{ transform: "none" }, { transform: `translate(${x * 0.6}px, ${y * 0.6 - 120}px) scale(${(1 + k) / 2}) rotate(260deg)`, offset: 0.6 }, { transform: `translate(${x}px, ${y}px) scale(${k}) rotate(420deg)`, opacity: 1, offset: 0.9 }, { transform: `translate(${x}px, ${y}px) scale(${k}) rotate(450deg)`, opacity: 0 }], { duration: 950, easing: "cubic-bezier(.4,.1,.2,1)" }).onfinish = () => c.remove();
}
