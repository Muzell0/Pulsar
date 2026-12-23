// The lyrics card under Now playing, and the line shown in the full-screen player: the
// words being sung right now, following along. The whole page of lyrics is views.js.

import { api } from "./api.js";
import { $, esc } from "./ui.js";
import { clean } from "./store.js";

const card = $("#np-lyrics");
let songId = null;   // the song `lines` belongs to
let lines = [];
let drawn = null;
let full = null;    // the server's whole answer, for the full-page player
let told = () => {};
export const onLoad = (fn) => { told = fn; };
/** What we know about this song's lyrics, or null while they're loading. */
export const current = (id) => (id === songId ? full : null);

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
  full = null;
  drawn = null;
  card.hidden = true;
  if (!t) return;
  const data = await api("/api/lyrics", { method: "POST", body: clean(t) }).catch(() => null);
  if (songId !== t.id) return;  // skipped on while it loaded
  full = data ?? { status: "none" };
  if (data?.status === "synced") lines = data.lines;
  card.hidden = !lines.length;
  told();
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

/** After you changed them: look again. */
export const again = () => { songId = null; };
export const currentLine = (pos) => lines[lineAt(lines, pos)]?.text ?? "";
