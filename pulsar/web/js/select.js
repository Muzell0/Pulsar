// Picking several songs in a list: Ctrl+click adds one, Shift+click everything up to it, and
// "Select songs" in a song's menu does it on a phone. A bar above the player says what to do
// with them. One list at a time; leaving the page lets go of them.

import { post } from "./api.js";
import { attempt, openMenu, plural, toast } from "./ui.js";
import * as store from "./store.js";
import { tagMany } from "./marks.js";

let list = null;          // the TrackList they're in
let picked = new Set();   // places in list.all, so sorting or searching the list keeps them
let last = null;
let bar = null;
let ctx = null;

export const init = (context) => { ctx = context; };
export const active = (l) => list === l && picked.size > 0;
const songs = () => [...picked].sort((a, b) => a - b).map((i) => list.all[i]);

export function start(l, i) { clear(); toggle(l, i); }

export function toggle(l, i, range = false) {
  if (list !== l) { clear(); list = l; }
  if (range && last !== null) {
    const [a, b] = [Math.min(last, i), Math.max(last, i)];
    for (let n = a; n <= b; n += 1) picked.add(l.idx[n]);
  } else {
    const at = l.idx[i];
    picked.has(at) ? picked.delete(at) : picked.add(at);
  }
  last = i;
  draw();
}

export function clear() {
  const l = list;
  list = null; picked = new Set(); last = null;
  if (l) mark(l);
  if (bar) bar.hidden = true;
}

/** Color the picked rows (again after the list was redrawn). */
export function mark(l) {
  l.el.querySelectorAll(".row").forEach((r) => {
    const on = active(l) && picked.has(l.idx[Number(r.dataset.i)]);
    r.classList.toggle("is-picked", on);
    on ? r.setAttribute("aria-selected", "true") : r.removeAttribute("aria-selected");
  });
}

function draw() {
  if (!picked.size) return clear();
  mark(list);
  if (!bar) {
    bar = document.createElement("div");
    bar.className = "pick-bar";
    bar.setAttribute("role", "toolbar");
    bar.setAttribute("aria-label", "Selected songs");
    document.body.append(bar);
    bar.addEventListener("click", act);
  }
  const b = (id, icon, label) => `<button class="icon-btn" data-pick="${id}" aria-label="${label}" title="${label}"><svg><use href="#${icon}"/></svg></button>`;
  bar.innerHTML = `<b>${picked.size.toLocaleString()} selected</b>
    ${b("play", "i-play", "Play these")}${b("queue", "i-plus", "Add to queue")}${b("playlist", "i-library", "Add to playlist")}
    ${b("like", "i-heart", "Save to Liked Songs")}${b("tag", "i-tag", "Add a tag")}${b("download", "i-down", "Download")}
    ${list.opts.onRemoveMany ? b("remove", "i-trash", "Remove from this playlist") : ""}${b("done", "i-x", "Clear selection")}`;
  bar.hidden = false;
}

async function act(e) {
  const btn = e.target.closest("[data-pick]");
  if (!btn) return;
  const all = songs(), l = list, places = [...picked];
  switch (btn.dataset.pick) {
    case "play": clear(); return ctx.play(all, 0);
    case "queue": {
      if (await attempt(() => post("/api/player/add", { tracks: all.map(store.clean) }))) toast(`Added ${plural(all.length, "song")} to the queue`);
      return clear();
    }
    case "playlist": return openMenu(btn, store.playlistMenu(all, clear));
    case "like": {
      const n = await store.likeAll(all);
      toast(n ? `Added ${plural(n, "song")} to Liked Songs` : "You already like all of these");
      return clear();
    }
    case "download": clear(); return store.download(all);
    case "tag": { if (await tagMany(all)) clear(); return; }
    case "remove": clear(); return l.opts.onRemoveMany(places);
    default: return clear();
  }
}

document.addEventListener("keydown", (e) => { if (e.key === "Escape" && picked.size) clear(); });
