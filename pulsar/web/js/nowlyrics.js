// The lyrics card under Now playing, and the line shown in the full-screen player: the
// words being sung right now, following along. The whole page of lyrics is views.js.

import { api } from "./api.js";
import { $, esc } from "./ui.js";
import { clean } from "./store.js";

const card = $("#np-lyrics");
let songId = null;   // the song `lines` belongs to
let lines = [];
let drawn = null;

/** The line at `pos` seconds, and the ones around it. */
export function lineAt(all, pos) {
  let i = -1;
  while (i + 1 < all.length && all[i + 1].t <= pos + 0.15) i += 1;
  return i;
}

export async function load(t) {
  if (t?.id === songId) return;
  songId = t?.id ?? null;
  lines = [];
  drawn = null;
  card.hidden = true;
  if (!t) return;
  const data = await api("/api/lyrics", { method: "POST", body: clean(t) }).catch(() => null);
  if (songId !== t.id) return;  // skipped on while it loaded
  if (data?.status === "synced") lines = data.lines;
  card.hidden = !lines.length;
}

export function tick(pos) {
  if (!lines.length) return;
  const i = lineAt(lines, pos);
  if (i === drawn) return;
  drawn = i;
  const from = Math.max(0, i - 1);
  $(".np-lines", card).innerHTML = lines.slice(from, from + 5).map((l, j) =>
    `<p class="${j + from === i ? "now" : j + from < i ? "past" : ""}">${esc(l.text) || "&nbsp;"}</p>`).join("");
}

export const currentLine = (pos) => lines[lineAt(lines, pos)]?.text ?? "";
