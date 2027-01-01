// Files dropped on Pulsar's window: music plays, joins the queue or goes into the playlist you have open,
// and a picture becomes a design.

import { api, post } from "./api.js";
import * as store from "./store.js";
import { $$, attempt, esc, plural, toast } from "./ui.js";
import { build } from "./worlds.js";

const AUDIO = /\.(mp3|flac|m4a|m4b|aac|ogg|opus|wav|zip)$/i;

async function filesIn(data) {
  const out = [];
  const walk = async (entry) => {
    if (out.length >= 200) return;
    if (entry.isFile) { const f = await new Promise((ok, no) => entry.file(ok, no)).catch(() => null); if (f && AUDIO.test(f.name)) out.push(f); return; }
    const reader = entry.createReader();
    for (;;) {
      const some = await new Promise((ok, no) => reader.readEntries(ok, no)).catch(() => []);
      if (!some.length) return;
      for (const e of some.sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true }))) await walk(e);
    }
  };
  const entries = [...(data.items ?? [])].map((i) => i.webkitGetAsEntry?.()).filter(Boolean);  // read now: the list empties after the event
  const plain = [...data.files];
  if (entries.length) for (const e of entries) await walk(e);
  else out.push(...plain.filter((f) => AUDIO.test(f.name)));
  return out;
}

export function dropZone(play, open) {
  let box = null, leave;
  const hasFiles = (e) => [...(e.dataTransfer?.types ?? [])].includes("Files");
  const here = () => { const id = /^#\/playlist\/([\w-]+)/.exec(location.hash)?.[1]; return store.summary.playlists?.find((p) => p.id === id && p.origin !== "spotify-sync"); };
  const close = () => { box?.remove(); box = null; };
  const busy = (e) => document.querySelector("dialog[open]") || document.querySelector("#main :is(.drop, .drop-pic)") || e.target.closest?.(".drop");
  const isPicture = (e) => { const all = [...(e.dataTransfer?.items ?? [])]; return all.length > 0 && all.every((i) => i.type.startsWith("image/")); };
  addEventListener("dragover", (e) => {
    if (!hasFiles(e) || (!box && busy(e))) return;
    e.preventDefault();
    clearTimeout(leave);
    leave = setTimeout(close, 400);  // the pointer left the window: no more of these arrive
    if (!box) {
      const p = here();
      box = Object.assign(document.createElement("div"), { className: "file-drop" });
      box.innerHTML = (isPicture(e) ? [["look", "i-paint", "Make a design from this picture"]] : [["play", "i-play", "Play now"], ["queue", "i-list", "Add to the queue"], ...(p ? [["list", "i-plus", `Add to ${esc(p.name)}`]] : [])])
        .map(([k, icon, words]) => `<div data-to="${k}"><svg aria-hidden="true"><use href="#${icon}"/></svg><b>${words}</b></div>`).join("");
      box.list = p;
      document.body.append(box);
    }
    const over = e.target.closest?.("[data-to]");
    $$("[data-to]", box).forEach((x) => x.classList.toggle("over", x === over));
  });
  addEventListener("drop", async (e) => {
    if (!box) return;
    e.preventDefault();
    clearTimeout(leave);
    const to = e.target.closest?.("[data-to]")?.dataset.to ?? $$("[data-to]", box)[0].dataset.to, list = box.list;
    close();
    if (to === "look") return build(e.dataTransfer.files[0]);
    const files = await filesIn(e.dataTransfer);
    if (!files.length) return toast("No songs in there. Pulsar plays mp3, flac, m4a, m4b, aac, ogg, opus and wav files.");
    toast(files.length > 1 ? `Reading ${plural(files.length, "song")}…` : `Reading ${files[0].name}…`);
    const form = new FormData();
    files.forEach((f) => form.append("files", f));
    const r = await attempt(() => api("/api/files/drop", { method: "POST", form }));
    if (!r) return;
    store.absorb(r.tracks);
    store.refreshLibrary();
    if (!r.tracks.length) return toast("Those files couldn't be read as music");
    const names = r.tracks.length > 1 ? plural(r.tracks.length, "song") : r.tracks[0].title;
    if (to === "play") await play(r.tracks, 0, { shuffle: false, source: null }, `Playing ${names}`);
    if (to === "queue" && await attempt(() => post("/api/player/add", { tracks: r.tracks.map(store.clean) }))) toast(`Added ${names} to the queue`);
    if (to === "list" && await store.addToPlaylist(list.id, r.tracks)) open?.(list.id);
    if (r.skipped.length) toast(`Couldn't read ${r.skipped.slice(0, 2).join(", ")}${r.skipped.length > 2 ? ` and ${r.skipped.length - 2} more` : ""}`);
  });
}
