// Lyrics that run early or late, that have no timing, or that nobody has written down: move them all,
// tap along while the song plays, or type them in.

import { api, post } from "./api.js";
import { $, $$, attempt, clock, esc, openDialog, plural, toast, undoToast } from "./ui.js";
import * as nowlyrics from "./nowlyrics.js";

let ctx;  // { go, position, seek, current, playing, toggle }
export const init = (k) => { ctx = k; };
const changed = () => { nowlyrics.again(); nowlyrics.load(ctx.current()); if (/^#\/lyrics/.test(location.hash)) ctx.go(); };
const write = async (t, body, said) => {
  const r = await attempt(() => api("/api/lyrics", { method: "PUT", body: { track_id: t.id, ...body } }));
  if (r) { changed(); undoToast(said, r.undo, changed); }
  return r;
};

export function fixTiming(t, data, said) {
  if (!data.lines?.length) return tapAlong(t, said);
  const d = openDialog("timing-dialog", "timing-dialog");
  let total = 0;
  d.innerHTML = `<form method="dialog"><h2>Fix the timing</h2><p>Play the song and move the lyrics until they match. It's saved for this song, on all your devices.</p>
    <div class="nudges"><button type="button" class="chip" data-by="-0.5">Half a second earlier</button><button type="button" class="chip" data-by="-0.1">A bit earlier</button><button type="button" class="chip" data-by="0.1">A bit later</button><button type="button" class="chip" data-by="0.5">Half a second later</button></div>
    <p class="nudged" aria-live="polite">Where they were</p>
    <div class="dialog-actions"><button type="button" class="ghost" data-tap>Tap along instead</button><button class="pill">Done</button></div></form>`;
  $$("[data-by]", d).forEach((b) => b.addEventListener("click", async () => {
    const by = Number(b.dataset.by);
    if (!await attempt(() => post("/api/lyrics/nudge", { track_id: t.id, by }))) return;
    total = Math.round((total + by) * 10) / 10;
    $(".nudged", d).textContent = total ? `${Math.abs(total)} seconds ${total < 0 ? "earlier" : "later"}` : "Where they were";
    changed();
  }));
  $("[data-tap]", d).addEventListener("click", () => { d.close(); tapAlong(t, said); });
  d.show();  // not a modal: the lyrics keep moving behind it
}

export function tapAlong(t, said) {
  const lines = said.map((x) => x.trim()).filter(Boolean), times = [];
  if (!lines.length) return typeWords(t, "");
  if (ctx.current()?.id !== t.id) return toast("Play the song first, then tap along");
  const d = openDialog("tap-dialog", "tap-dialog");
  d.innerHTML = `<h2>Tap along</h2><p class="tap-how">The song starts over. Each time a line begins, press Space or the big button.</p>
    <ol class="tap-lines">${lines.map((l) => `<li>${esc(l)}</li>`).join("")}</ol>
    <button class="tap-big" data-tap><b>Tap when it starts</b><span></span></button>
    <div class="dialog-actions"><button class="ghost" data-close>Cancel</button><button class="ghost" data-back disabled>Back a line</button><button class="pill" data-save disabled>Save</button></div>`;
  const rows = $$("li", d), draw = () => {
    rows.forEach((r, i) => { r.classList.toggle("done", i < times.length); r.classList.toggle("next", i === times.length); });
    rows[Math.min(times.length, rows.length - 1)].scrollIntoView({ block: "center", behavior: "smooth" });
    $("[data-back]", d).disabled = !times.length;
    $("[data-save]", d).disabled = !times.length;
    $("[data-save]", d).textContent = times.length === lines.length ? "Save" : `Save ${times.length || ""}`.trim();
    $("[data-tap]", d).disabled = times.length === lines.length;
  };
  const tap = () => { if (times.length < lines.length) { times.push(Math.max(0, Math.round((ctx.position() - 0.15) * 100) / 100)); draw(); } };  // a finger is a little late
  const clockTimer = setInterval(() => { if (!d.open) return clearInterval(clockTimer); $("[data-tap] span", d).textContent = clock(ctx.position()); }, 200);
  d.onclick = async (e) => {
    if (e.target.closest("[data-tap]")) tap();
    if (e.target.closest("[data-close]")) d.close();
    if (e.target.closest("[data-back]")) { times.pop(); draw(); ctx.seek(Math.max(0, (times.at(-1) ?? 0) - 2)); }
    if (e.target.closest("[data-save]")) {
      // Lines you didn't get to follow the last one, so they're still there to read.
      const last = times.at(-1), all = lines.map((text, i) => ({ t: times[i] ?? last + (i - times.length + 1) * 3, text }));
      if (await write(t, { lines: all, plain: lines.join("\n") }, `Timed ${plural(times.length, "line")}`)) d.close();
    }
  };
  d.onkeydown = (e) => { if (e.code === "Space" && !e.repeat) { e.preventDefault(); e.stopPropagation(); tap(); } };
  d.showModal();
  $("[data-tap]", d).focus();
  draw();
  ctx.seek(0);
  if (!ctx.playing()) ctx.toggle();
}

export function typeWords(t, text) {
  const d = openDialog("typewords-dialog", "typewords-dialog");
  d.innerHTML = `<form method="dialog"><h2>The words of ${esc(t.title)}</h2><textarea rows="14" aria-label="Lyrics, one line each" placeholder="One line each"></textarea>
    <p class="setting-sub">They're kept on your PC. After saving, Fix the timing lets you tap along so they follow the song.</p>
    <div class="dialog-actions"><button class="ghost" value="no">Cancel</button><button type="button" class="pill" data-save>Save</button></div></form>`;
  const box = $("textarea", d);
  box.value = text;
  $("[data-save]", d).addEventListener("click", async () => {
    if (box.value.trim() === text.trim()) return d.close();
    if (await write(t, { plain: box.value.trim() }, "Saved your lyrics")) d.close();
  });
  d.showModal();
}
