// Reading lyrics closer: tap a line for what it means (your Claude key, pulsar/brain.py), or tap a word to learn it
// (#/words, pulsar/vocab.py). Also names and covers for a playlist, and the key's place in Settings.

import { api, post } from "./api.js";
import * as store from "./store.js";
import { $, $$, artists, attempt, coverHTML, esc, openDialog, plural, toast, undoToast } from "./ui.js";
import { language, LANGUAGES } from "./words.js";

let ctx, mode = "";
export const init = (k) => { ctx = k.ctx; };
const mine = () => { const code = language() || (navigator.language || "en").split("-")[0]; return LANGUAGES.some(([k]) => k === code) ? code : "en"; };
const named = (code) => { try { return new Intl.DisplayNames([navigator.language || "en"], { type: "language" }).of(code); } catch { return code; } };
const closeOn = (d, more) => { d.onclick = (e) => (e.target.closest("[data-close]") || e.target === d ? d.close() : more?.(e)); };

export function say(text, lang) {
  if (!window.speechSynthesis) return;
  speechSynthesis.cancel();
  speechSynthesis.speak(Object.assign(new SpeechSynthesisUtterance(text), { lang, rate: 0.9 }));
}

/** The word at `at` letters into a line. Works for languages that don't put spaces between words too. */
export function wordAt(line, at) {
  const parts = [...new Intl.Segmenter(undefined, { granularity: "word" }).segment(line)];
  return parts.find((p) => p.isWordLike && at >= p.index && at <= p.index + p.segment.length)?.segment ?? "";
}
function tapped(e, row) {
  let node, at;
  if (document.caretPositionFromPoint) ({ offsetNode: node, offset: at } = document.caretPositionFromPoint(e.clientX, e.clientY) ?? {});
  else { const r = document.caretRangeFromPoint?.(e.clientX, e.clientY); node = r?.startContainer; at = r?.startOffset; }
  if (!node || !row.contains(node) || node.parentElement.closest("small")) return "";
  const before = document.createRange();
  before.setStart(row, 0); before.setEnd(node, at);
  return wordAt(textOf(row), before.toString().length);
}
const textOf = (row) => { const c = row.cloneNode(true); $$("small", c).forEach((x) => x.remove()); return c.textContent; };

/** The lyrics page calls this once its lines are drawn. */
export function wire(main, t) {
  const box = $(".lyrics", main);
  if (!box) return;
  const bar = () => {
    $(".tap-bar", main)?.remove();
    box.classList.toggle("tapping", !!mode);
    if (mode) box.insertAdjacentHTML("beforebegin", `<p class="tap-bar" role="status">${mode === "words" ? "Tap a word" : "Tap a line"}${mode === "words" ? `<a class="ghost small" href="#/words">Your words</a>` : ""}<button class="ghost small" data-tap-done>Done</button></p>`);
  };
  box.addEventListener("click", (e) => {
    const row = e.target.closest(".lyric");
    if (!mode || !row) return;
    e.stopImmediatePropagation();
    const rows = $$(".lyric", box), lines = rows.map(textOf), i = rows.indexOf(row), at = row.dataset.t ? Number(row.dataset.t) : null;
    if (!lines[i].trim()) return;
    if (mode === "words") { const w = tapped(e, row); w ? learn(w, lines[i], t, at) : toast("Tap right on a word"); } else explain(t, lines, i);
  }, true);
  box.parentElement.addEventListener("click", (e) => { if (e.target.closest("[data-tap-done]")) { mode = ""; bar(); } });
  bar();
  wire.bar = bar;
}
export const rows = () => [["line", "What does a line mean?", "i-chat"], ["words", "Learn the words", "i-book"]].map(([k, text, icon]) => ({ text, icon, checked: mode === k, run: () => { mode = mode === k ? "" : k; wire.bar?.(); } }));

const needsKey = `<p>This asks Claude, with a key of your own. It takes a minute to set up, and each question costs about a cent or two.</p><div class="dialog-actions"><button class="ghost" data-close>Not now</button><a class="pill" data-close href="#/settings/devices">Set it up</a></div>`;
async function askClaude(d, head, url, body, draw) {
  d.innerHTML = `${head}<p class="thinking">Asking Claude…</p>`;
  try { draw(await api(url, { method: "POST", ...(body ? { body } : {}) })); } catch (e) {
    const key = await api("/api/brain").catch(() => null);
    if (d.open) d.innerHTML = head + (key && !key.on ? needsKey : `<p role="alert">${esc(e.message)}</p><div class="dialog-actions"><button class="pill" data-close>Close</button></div>`);
  }
}
function explain(t, lines, i) {
  const d = openDialog("meaning-dialog", "meaning-dialog"), head = `<h2>What it means</h2><blockquote>${esc(lines[i])}</blockquote>`;
  closeOn(d);
  d.showModal();
  askClaude(d, head, "/api/brain/line", { title: t.title, artist: artists(t), lines, at: i }, (r) => {
    d.innerHTML = `${head}<p>${esc(r.meaning)}</p>${r.story ? `<h3>The story</h3><p>${esc(r.story)}</p>` : ""}<p class="fine">${r.sure ? "From Claude, which can be wrong." : "Claude's own reading. The artist may have meant something else."}</p>
      <div class="dialog-actions"><button class="pill" data-close>Done</button></div>`;
  });
}

// ---------- words to learn ----------
async function learn(word, line, t, at) {
  const d = openDialog("meaning-dialog", "meaning-dialog"), head = (lang) => `<h2 class="word-head">${esc(word)}${lang ? `<button class="icon-btn" data-say aria-label="Hear it"><svg><use href="#i-volume"/></svg></button>` : ""}</h2>`;
  d.innerHTML = `${head()}<p class="thinking">Looking it up…</p>`;
  closeOn(d);
  d.showModal();
  const r = await post("/api/words/meaning", { word, line, to: mine() }).catch((e) => ({ error: e.message }));
  if (!d.open) return;
  if (r.error || r.same) { d.innerHTML = `${head()}<p role="alert">${esc(r.error ?? `This one's already in ${named(mine())}.`)}</p><div class="dialog-actions"><button class="pill" data-close>Close</button></div>`; return; }
  d.innerHTML = `${head(r.lang)}<p class="page-sub">${esc(named(r.lang))}</p><p class="word-meaning">${esc(r.word || "The same word")}</p><blockquote>${esc(line)}<small>${esc(r.line)}</small></blockquote>
    <div class="dialog-actions"><button class="ghost" data-close>Close</button><button class="pill" data-keep>Keep it to learn</button></div>`;
  closeOn(d, async (e) => {
    if (e.target.closest("[data-say]")) say(word, r.lang);
    if (e.target.closest("[data-keep]") && await attempt(() => post("/api/words", { word, lang: r.lang, meaning: r.word || word, line: line.trim(), line_meaning: r.line, track: store.clean(t), at }))) { d.close(); toast("Kept", { action: "Your words", run: () => { location.hash = "#/words"; } }); }
  });
}

const marked = (w) => { const i = w.line.toLowerCase().indexOf(w.word.toLowerCase()); return i < 0 ? esc(w.line) : `${esc(w.line.slice(0, i))}<mark>${esc(w.line.slice(i, i + w.word.length))}</mark>${esc(w.line.slice(i + w.word.length))}`; };
const again = (due) => { const m = Math.round((due - Date.now() / 1000) / 60); return m <= 0 ? "now" : m < 90 ? `in ${plural(m, "minute")}` : m < 2160 ? `in ${plural(Math.round(m / 60), "hour")}` : `in ${plural(Math.round(m / 1440), "day")}`; };
export async function page(main, _, alive) {
  let { words } = await api("/api/words");
  if (!alive()) return;
  let shown = false;
  const due = () => words.filter((w) => w.due * 1000 <= Date.now()).sort((a, b) => a.due - b.due);
  const hear = (w) => ctx.play([store.clean(w.track)], 0, { source: null, ...(w.at ? { at: Math.max(0, w.at - 1) } : {}) });
  const draw = () => {
    const now = due(), w = now[0];
    main.innerHTML = `<div class="page words-page"><h1 class="page-title">Words to learn</h1><p class="lede">${words.length ? `${plural(words.length, "word")} from your songs. ${now.length ? `${now.length} to go over now.` : "All done for now."}` : "Tap words in the lyrics of a song in another language, and they turn into cards here."}</p>
      ${w ? `<section class="flash" data-id="${esc(w.id)}"><small>${esc(named(w.lang))}</small><h2>${esc(w.word)}<button class="icon-btn" data-say="${esc(w.id)}" aria-label="Hear it"><svg><use href="#i-volume"/></svg></button></h2><p>${marked(w)}</p>
          ${shown ? `<hr><b>${esc(w.meaning)}</b><p>${esc(w.line_meaning)}</p>${w.track ? `<button class="flash-song" data-hear="${esc(w.id)}">${coverHTML(w.track.cover)}<span>${esc(w.track.title)}<small>${esc(artists(w.track))}</small></span></button>` : ""}
            <div class="settings-row"><button class="ghost" data-knew="">Not yet</button><button class="pill" data-knew="1">Knew it</button></div>` : `<div class="settings-row"><button class="pill" data-show>Show me</button></div>`}</section>`
        : words.length ? `<p class="empty">The next one comes back ${again(Math.min(...words.map((x) => x.due)))}.</p>` : `<p class="empty">Open the lyrics of a song, tap ••• and pick <b>Learn the words</b>.</p>`}
      ${words.length ? `<h2 class="shelf-title">All your words</h2><ul class="word-list">${words.map((x) => `<li><button class="icon-btn" data-say="${esc(x.id)}" aria-label="Hear ${esc(x.word)}"><svg><use href="#i-volume"/></svg></button><div><b>${esc(x.word)}</b><small>${esc(x.meaning)}</small></div>
          <small>${esc(again(x.due))}</small><button class="icon-btn" data-drop="${esc(x.id)}" aria-label="Remove ${esc(x.word)}"><svg><use href="#i-x"/></svg></button></li>`).join("")}</ul>` : ""}</div>`;
  };
  main.onclick = async (e) => {
    const b = e.target.closest("button"), d = b?.dataset, by = (id) => words.find((x) => x.id === Number(id));
    if (!b) return;
    if (d.say) say(by(d.say).word, by(d.say).lang);
    if (d.hear) hear(by(d.hear));
    if ("show" in d) { shown = true; draw(); $("[data-knew='1']", main)?.focus(); }
    if (d.knew !== undefined) {
      const id = Number(b.closest("[data-id]").dataset.id), r = await attempt(() => post(`/api/words/${id}`, { knew: !!d.knew }));
      if (r && alive()) { words = words.map((x) => (x.id === id ? r : x)); shown = false; draw(); $("[data-show]", main)?.focus(); }
    }
    if (d.drop) {
      const was = words, r = await attempt(() => api(`/api/words/${d.drop}`, { method: "DELETE" }));
      if (r) { words = words.filter((x) => x.id !== Number(d.drop)); draw(); undoToast("Removed", r.undo, () => { words = was; if (alive()) draw(); }); }
    }
  };
  draw();
}

// ---------- names and covers for a playlist ----------
export function suggest(p, done) {
  const d = openDialog("names-dialog", "meaning-dialog"), head = `<h2>Names and covers</h2>`;
  let r, name = p.name, cover = -1, words = false;
  const go = (more) => askClaude(d, head, `/api/brain/playlist/${p.id}${more ? "?again=true" : ""}`, null, (x) => { r = x; name = r.names[0] ?? p.name; cover = r.covers.length ? 0 : -1; words = !!r.description; draw(); });
  const draw = async () => {
    const { gradient } = await import("./marks.js");
    d.innerHTML = `${head}<p class="page-sub">From Claude, after a look at the songs</p><h3>Name</h3><div class="chips flat">${[...r.names, ...(r.names.includes(p.name) ? [] : [p.name])].map((n) => `<button class="chip" data-name="${esc(n)}" aria-pressed="${n === name}">${esc(n)}</button>`).join("")}</div>
      <h3>Cover</h3><div class="cover-picks" data-covers></div><div class="chips flat"><button class="chip" data-none aria-pressed="${cover < 0}">Keep the one it has</button></div>
      ${r.description ? `<label class="switch"><input type="checkbox" data-words${words ? " checked" : ""}><span>Description<small>${esc(r.description)}</small></span></label>` : ""}
      <div class="dialog-actions"><button class="ghost" data-more>Other ideas</button><button class="ghost" data-close>Cancel</button><button class="pill" data-use>Use these</button></div>`;
    r.covers.forEach((c, i) => { const b = Object.assign(document.createElement("button"), { ariaLabel: `Cover ${i + 1}` }); b.setAttribute("aria-pressed", String(i === cover)); b.dataset.cover = i; b.append(gradient([c.top, c.bottom], name, c.symbol)); $("[data-covers]", d).append(b); });
  };
  closeOn(d, async (e) => {
    const b = e.target.closest("button"), x = b?.dataset;
    if (!b) return;
    if (x.name) { name = x.name; draw(); }
    if (x.cover) { cover = Number(x.cover); draw(); }
    if ("none" in x) { cover = -1; draw(); }
    if ("more" in x) go(true);
    if ("use" in x) {
      b.disabled = true;
      const ok = await attempt(async () => {
        await api(`/api/playlists/${p.id}`, { method: "PATCH", body: { name, ...(words ? { description: r.description } : {}) } });
        const pic = $(`[data-cover="${cover}"] canvas`, d);
        if (pic) { const form = new FormData(); form.append("file", await new Promise((f) => pic.toBlob(f, "image/jpeg", 0.9)), "cover.jpg"); await api(`/api/playlists/${p.id}/cover`, { method: "POST", form }); }
        return true;
      });
      if (ok) { d.close(); store.refreshLibrary(); done(); toast("Changed"); } else b.disabled = false;
    }
  });
  d.onchange = (e) => { if ("words" in e.target.dataset) words = e.target.checked; };
  d.showModal();
  go();
}

// ---------- the key ----------
export const settingsHTML = () => `<section class="block" id="brain-block"><h2>Ask Claude</h2><div id="brain-body"></div></section>`;
export async function drawKey(given) {
  const el = $("#brain-body"), s = given ?? await api("/api/brain").catch(() => null);
  if (!el || !s || !el.isConnected) return;
  el.innerHTML = `<p>What a line in a song means, and names and covers for your playlists.</p>${!s.here ? `<p class="setting-sub">${s.on ? "It's on." : "It needs a key."} Change it in Pulsar on your PC.</p>` : `
    ${s.on ? `<label class="field">Claude's model<select data-model>${s.models.map((m) => `<option value="${esc(m.id)}"${m.id === s.model ? " selected" : ""}>${esc(m.name)}</option>`).join("")}</select></label>
      <p class="setting-sub">${plural(s.asked, "question")} asked so far. A smaller model costs less.</p><div class="settings-row"><button class="ghost small" data-forget>Forget the key</button></div>`
    : `<form class="inline-form"><input name="key" type="password" required autocomplete="off" spellcheck="false" maxlength="400" aria-label="Your Claude key" placeholder="sk-ant-…"><button class="pill">Save</button></form>
      <p class="setting-sub">Make one at <a href="https://platform.claude.com/settings/keys" target="_blank" rel="noopener">platform.claude.com</a>. It's paid for by use, apart from a Claude subscription.</p>`}
    <p class="setting-sub">Only the lines around the one you tap, or a playlist's titles, are sent. The key stays on this PC and isn't in backups.</p>`}`;
  const put = async (body, b) => { if (b) b.disabled = true; const r = await attempt(() => api("/api/brain", { method: "PUT", body })); r ? drawKey(r) : b && (b.disabled = false); return r; };
  $("form", el)?.addEventListener("submit", async (e) => { e.preventDefault(); if (await put({ key: e.target.key.value.trim() }, $("button", e.target))) toast("Claude is ready"); });
  $("[data-model]", el)?.addEventListener("change", (e) => put({ model: e.target.value }));
  $("[data-forget]", el)?.addEventListener("click", (e) => put({ key: "" }, e.target));
}
