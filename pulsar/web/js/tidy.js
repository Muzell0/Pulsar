// Keeping your library in order: duplicates, songs that went away, better copies, two playlists side by
// side, smart playlists, the older weeks of discoveries, and files you drop on Pulsar.

import { api, post } from "./api.js";
import * as store from "./store.js";
import * as sift from "./sift.js";
import { eqRow } from "./equalizer.js";
import { partyRow } from "./mood.js";
import { $, $$, artists, attempt, clock, confirmBox, coverHTML, esc, openDialog, plural, toast, totalTime, undoToast } from "./ui.js";

let ctx, TrackList, page;  // page: heroHTML, actionsHTML, wireActions from views.js
export const init = (k) => { ({ ctx, TrackList, page } = k); };

const again = () => { store.refreshLibrary(); ctx.go(); };
const day = (s) => new Date(s * 1000).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
const FROM = { youtube: "YouTube", soundcloud: "SoundCloud", local: "Your files" };

// ---------- the Tidy up page ----------
export async function tidy(main, arg, alive) {
  if (arg === "duplicates") return duplicates(main, alive);
  if (arg === "gone") return gone(main, alive);
  main.innerHTML = `<div class="page look"><h1 class="page-title">Tidy up</h1>
    <p class="lede">Your library came from a few different apps, so it picks up doubles and songs that have since been taken down.</p>
    <ul class="tidy-list">
      <li><a href="#/tidy/duplicates"><svg aria-hidden="true"><use href="#i-library"/></svg><span><b>Duplicates</b><small data-n="twins">Counting…</small></span><svg aria-hidden="true"><use href="#i-chev-right"/></svg></a></li>
      <li><a href="#/tidy/gone"><svg aria-hidden="true"><use href="#i-x"/></svg><span><b>Songs that went away</b><small data-n="gone">Counting…</small></span><svg aria-hidden="true"><use href="#i-chev-right"/></svg></a></li>
      ${sift.rowsHTML()}
      <li><a href="#/compare"><svg aria-hidden="true"><use href="#i-grid"/></svg><span><b>Compare two playlists</b><small>What's in both, and what's only in one</small></span><svg aria-hidden="true"><use href="#i-chev-right"/></svg></a></li>
      <li><button data-smart><svg aria-hidden="true"><use href="#i-tune"/></svg><span><b>New smart playlist</b><small>Set the rules and it fills itself</small></span><svg aria-hidden="true"><use href="#i-chev-right"/></svg></button></li>
      <li><a href="#/trash"><svg aria-hidden="true"><use href="#i-trash"/></svg><span><b>Trash</b><small>Playlists you deleted in the last 30 days</small></span><svg aria-hidden="true"><use href="#i-chev-right"/></svg></a></li>
    </ul></div>`;
  sift.wireRows(main);
  $("[data-smart]", main).addEventListener("click", () => editRules());
  const [twins, dead] = await Promise.all([api("/api/tidy/duplicates").catch(() => null), api("/api/tidy/dead").catch(() => null)]);
  if (!alive()) return;
  $("[data-n=twins]", main).textContent = !twins ? "Couldn't count them" : twins.count ? `${plural(twins.count, "song")} you have more than once` : "None. Every song is there once.";
  $("[data-n=gone]", main).textContent = !dead ? "Couldn't count them" : dead.songs.length ? `${plural(dead.songs.length, "song")} YouTube doesn't have anymore`
    : dead.checked ? `None when you checked on ${day(dead.checked)}` : "Check your library for songs YouTube took down";
}

// ---------- duplicates ----------
const placesOf = (c) => [...(c.liked ? ["Liked Songs"] : []), ...c.places.map((p) => p.name)];

async function duplicates(main, alive) {
  const d = await api("/api/tidy/duplicates");
  if (!alive()) return;
  main.innerHTML = `<div class="page look"><a class="look-back" href="#/tidy">Tidy up</a><h1 class="page-title">Duplicates</h1>
    ${d.count ? `<p class="lede">${plural(d.count, "song")} you have more than once. Merging leaves the copy you pick everywhere the others were, with the date you first got it. You can undo it.</p>
      <div class="marks-act"><button class="pill" data-all>Merge all ${d.count.toLocaleString()}</button></div>
      <div class="twins">${d.groups.map((g, i) => `<section class="block twin" data-g="${i}">
        <h2>${esc(g.copies[0].track.title)}<small>${esc(artists(g.copies[0].track))}</small></h2>
        ${g.copies.map((c, k) => `<div class="twin-row"><label>${g.copies.length > 1 ? `<input type="radio" name="twin${i}" value="${esc(c.track.id)}"${k ? "" : " checked"}>` : ""}${coverHTML(c.track.cover)}
          <span><b>${esc(c.track.title)}</b><small>${esc([FROM[c.track.source], c.track.album, clock(c.track.duration), c.saved ? "downloaded" : ""].filter(Boolean).join(", "))}</small><small>In ${esc(placesOf(c).slice(0, 4).join(", "))}${placesOf(c).length > 4 ? ` and ${placesOf(c).length - 4} more` : ""}</small></span></label>
          <button class="icon-btn" data-hear="${i}.${k}" aria-label="Play this copy"><svg><use href="#i-play"/></svg></button></div>`).join("")}
        ${g.twice.length ? `<p class="setting-sub">Twice in ${esc(g.twice.map((p) => p.name).join(", "))}.</p>` : ""}
        <div class="twin-acts"><button class="ghost small" data-merge>${g.copies.length > 1 ? "Keep the picked one" : "Keep one"}</button><button class="ghost small" data-leave>Leave them both</button></div>
      </section>`).join("")}</div>${d.count > d.groups.length ? `<p class="lede">The first ${d.groups.length}. The rest show up once these are done.</p>` : ""}`
    : `<p class="empty">No duplicates. Every song in your library is there once.</p>`}</div>`;
  $("[data-all]", main)?.addEventListener("click", async () => {
    if (!await confirmBox(`Merge ${plural(d.count, "song")}?`, "Each one keeps the copy at the top of its list: the one from a synced playlist, then a downloaded one. Playlists with a song twice keep it once.", "Merge them")) return;
    const r = await attempt(() => post("/api/tidy/merge", { all: true }));
    if (r) { again(); undoToast(`Merged ${plural(r.groups, "song")}`, r.undo, again); }
  });
  $(".twins", main)?.addEventListener("click", async (e) => {
    const box = e.target.closest("[data-g]"), g = box && d.groups[box.dataset.g], hear = e.target.closest("[data-hear]");
    if (hear) return ctx.play(store.absorb([g.copies[hear.dataset.hear.split(".")[1]].track]), 0, { source: null });
    const drop = () => { box.remove(); store.refreshLibrary(); };
    if (e.target.closest("[data-merge]")) {
      const r = await attempt(() => post("/api/tidy/merge", { key: g.key, keep: $("input:checked", box)?.value ?? "" }));
      if (r) { drop(); undoToast(`${g.copies[0].track.title} is one song now`, r.undo, again); }
    }
    if (e.target.closest("[data-leave]")) {
      const r = await attempt(() => post("/api/tidy/leave", { key: g.key }));
      if (r) { drop(); undoToast("They both stay, and won't show up here again", r.undo, again); }
    }
  });
}

// ---------- songs that went away ----------
async function gone(main, alive) {
  let d = await api("/api/tidy/dead");
  if (!alive()) return;
  const found = {};  // song -> its stand-in (null: there's none)
  main.innerHTML = `<div class="page look"><a class="look-back" href="#/tidy">Tidy up</a><h1 class="page-title">Songs that went away</h1>
    <p class="lede">Songs in your library that YouTube has since taken down. Pulsar looks for the same song somewhere else, and you say yes or no.</p>
    <div class="marks-act"><button class="pill" data-check>Check my library</button><button class="ghost" data-yes hidden>Use all of them</button></div>
    <p class="setting-sub" data-job role="status"></p><div data-songs></div>
    <section class="block"><label class="switch"><input type="checkbox" data-stand${d.stand_in ? " checked" : ""}> Play another copy when a song won't start</label>
      <p class="setting-sub">If YouTube won't play a song, Pulsar plays the same one from your files, another upload or SoundCloud instead of skipping it. Your library stays as it is.</p></section></div>`;
  const box = $("[data-songs]", main);
  const draw = () => {
    const j = d.job;
    $("[data-check]", main).disabled = j?.status === "running";
    $("[data-job]", main).textContent = !j ? (d.checked ? `Last checked ${day(d.checked)}.` : "")
      : j.status === "running" ? `Asked about ${j.done.toLocaleString()} of ${plural(j.total, "song")}. ${j.gone ? `${j.gone} gone so far.` : ""}` : j.error ?? `Checked ${plural(j.done, "song")}.`;
    $("[data-yes]", main).hidden = !d.songs.some((t) => found[t.id]);
    box.innerHTML = d.songs.length ? `<ul class="gone-list">${d.songs.map((t, i) => `<li>
      <div class="gone-song">${coverHTML(t.cover)}<span><b>${esc(t.title)}</b><small>${esc(artists(t))}</small></span></div>
      <svg aria-hidden="true"><use href="#i-chev-right"/></svg>
      ${found[t.id] ? `<div class="gone-song"><button data-hear="${i}" aria-label="Listen to the stand-in">${coverHTML(found[t.id].cover)}</button><span><b>${esc(found[t.id].title)}</b><small>${esc(artists(found[t.id]))}, ${clock(found[t.id].duration)}</small></span></div>
        <div class="gone-acts"><button class="pill small" data-use="${i}">Use it</button><button class="ghost small" data-pick="${i}">Others</button></div>`
      : `<div class="gone-song"><span><small>${t.id in found ? "Nothing that's surely the same song" : "Looking for the same song…"}</small></span></div>
        <div class="gone-acts">${t.id in found ? `<button class="ghost small" data-pick="${i}">Look wider</button>` : ""}<button class="ghost small" data-keep="${i}">Leave it</button></div>`}</li>`).join("")}</ul>`
      : `<p class="empty">${d.checked || d.job?.status === "done" ? "Everything in your library still plays." : "Nothing found so far. A check asks YouTube about every song, which takes a few minutes for a big library."}</p>`;
  };
  const suggest = async () => {
    for (const t of d.songs) {
      if (!alive()) return;
      if (t.id in found) continue;
      const r = await api("/api/tidy/instead", { method: "POST", body: { track: store.clean(t) } }).catch(() => undefined);
      if (!r) return;  // YouTube didn't answer: the rest waits for the next visit
      found[t.id] = r.track;
      if (alive()) draw();
    }
  };
  let looking = null;
  const look = () => { looking ??= suggest().finally(() => { looking = null; }); };
  const poll = async () => {
    if (!alive()) return;
    d = await api("/api/tidy/dead").catch(() => d);
    if (!alive()) return;
    draw();
    look();
    if (d.job?.status === "running") setTimeout(poll, 2000);
  };
  const use = async (t, by) => {
    const r = await attempt(() => post("/api/tidy/swap", { old: t.id, track: store.clean(by) }));
    if (r) d.songs = d.songs.filter((x) => x !== t);
    return r;
  };
  main.onclick = async (e) => {
    const b = e.target.closest("button");
    if (!b || !main.contains(b)) return;
    const t = d.songs[b.dataset.use ?? b.dataset.keep ?? b.dataset.pick ?? b.dataset.hear];
    if ("check" in b.dataset) { const r = await attempt(() => post("/api/tidy/dead/check")); if (r) { d.job = r.job; draw(); setTimeout(poll, 1500); } }
    if ("hear" in b.dataset) ctx.play(store.absorb([found[t.id]]), 0, { source: null });
    if ("pick" in b.dataset) copies(t, poll);
    if ("use" in b.dataset) { b.disabled = true; const r = await use(t, found[t.id]); draw(); store.refreshLibrary(); if (r) undoToast(`${t.title} is back`, r.undo, again); }
    if ("keep" in b.dataset && await attempt(() => post("/api/tidy/dead/keep", { old: t.id, track: store.clean(t) }))) { d.songs = d.songs.filter((x) => x !== t); draw(); }
    if ("yes" in b.dataset) {
      b.disabled = true;
      let done = 0;
      for (const x of d.songs.filter((s) => found[s.id])) { if (!await use(x, found[x.id])) break; done += 1; }
      b.disabled = false;
      draw(); store.refreshLibrary();
      toast(`${plural(done, "song")} ${done === 1 ? "is" : "are"} back`);
    }
  };
  $("[data-stand]", main).addEventListener("change", (e) => attempt(() => api("/api/tidy/stand-in", { method: "PUT", body: { on: e.target.checked } })));
  draw();
  look();
  if (d.job?.status === "running") setTimeout(poll, 1500);
}

/** Other uploads of a song, to listen to and swap in. */
export async function copies(t, done = again) {
  const d = openDialog("copies-dialog", "copies-dialog");
  d.innerHTML = `<h2>Other copies</h2><p class="page-sub">${esc(t.title)} by ${esc(artists(t))}</p><p class="setting-sub" role="status"><span class="spinner" aria-hidden="true"></span> Looking on YouTube and SoundCloud</p>
    <div class="dialog-actions"><button class="ghost" data-close>Close</button></div>`;
  d.onclick = (e) => { if (e.target.closest("[data-close]")) d.close(); };
  d.showModal();
  const r = await attempt(() => post("/api/tidy/copies", { track: store.clean(t) }));
  if (!d.open) return;
  if (!r) return d.close();
  store.absorb(r.copies.map((c) => c.track));
  const off = (c) => { const s = c.track.duration - t.duration; return t.duration && c.track.duration && Math.abs(s) >= 2 ? `, ${Math.round(Math.abs(s))} s ${s > 0 ? "longer" : "shorter"}` : ""; };
  $("[role=status]", d).outerHTML = r.copies.length ? `<ul class="copy-list">${r.copies.map((c, i) => `<li><button class="copy-hear" data-hear="${i}" aria-label="Listen to ${esc(c.track.title)}">${coverHTML(c.track.cover)}<svg aria-hidden="true"><use href="#i-play"/></svg></button>
      <span><b>${esc(c.track.title)}</b><small>${esc(artists(c.track))}</small><small>${esc(c.where)}, ${clock(c.track.duration)}${off(c)}</small><small data-sound="${i}"></small></span>${r.have ? `<button class="ghost small" data-use="${i}">Use this one</button>` : ""}</li>`).join("")}</ul>
      ${r.have ? `<p class="setting-sub">Listen first. The one you pick takes this song's place in every playlist and in Liked Songs.</p>` : ""}`
    : `<p class="setting-sub">No other copy that's surely the same song.</p>`;
  // How the likeliest ones sound, next to the one you have: each has to be asked, so they fill in one by one.
  const sound = (x) => api(`/api/format/${encodeURIComponent(x.id)}`).catch(() => null);
  const mine = r.copies.length ? sound(t) : null;
  r.copies.slice(0, 4).forEach(async (c, i) => {
    const [had, f] = await Promise.all([mine, sound(c.track)]), el = $(`[data-sound="${i}"]`, d);
    if (!f?.quality || !el) return;
    const better = had?.quality && f.quality > had.quality * 1.1;
    el.textContent = `${f.words}${better ? ". Better than yours" : had?.quality && had.quality > f.quality * 1.1 ? ". Yours is better" : ""}`;
    el.classList.toggle("better", !!better);
  });
  d.onclick = async (e) => {
    if (e.target.closest("[data-close]")) return d.close();
    const hear = e.target.closest("[data-hear]"), use = e.target.closest("[data-use]");
    if (hear) ctx.play([r.copies[hear.dataset.hear].track], 0, { source: null });
    if (use) {
      const got = await attempt(() => post("/api/tidy/swap", { old: t.id, track: store.clean(r.copies[use.dataset.use].track) }));
      if (got) { d.close(); store.refreshLibrary(); done(); undoToast(`Swapped the copy of ${t.title}`, got.undo, done); }
    }
  };
}

// ---------- two playlists side by side ----------
export async function compare(main, arg, alive) {
  const [a, b] = (arg || "").split("~");
  const lists = [{ id: "liked", name: "Liked Songs" }, ...(store.summary.playlists ?? [])];
  const pick = (which, now) => `<select data-${which} aria-label="${which === "a" ? "First" : "Second"} playlist"><option value="">Pick a playlist</option>${lists.map((p) => `<option value="${esc(p.id)}"${p.id === now ? " selected" : ""}>${esc(p.name)}</option>`).join("")}</select>`;
  main.innerHTML = `<div class="page look"><a class="look-back" href="#/tidy">Tidy up</a><h1 class="page-title">Compare</h1>
    <div class="compare-pick">${pick("a", a)}<button class="icon-btn" data-flip aria-label="Swap sides"><svg><use href="#i-repeat"/></svg></button>${pick("b", b)}</div><div data-out></div></div>`;
  const go = () => { location.hash = `#/compare/${$("[data-a]", main).value}~${$("[data-b]", main).value}`; };
  $$("select", main).forEach((s) => s.addEventListener("change", go));
  $("[data-flip]", main).addEventListener("click", () => { location.hash = `#/compare/${b || ""}~${a || ""}`; });
  const out = $("[data-out]", main);
  if (!a || !b) { out.innerHTML = `<p class="empty">Pick two playlists to see what they share.</p>`; return; }
  if (a === b) { out.innerHTML = `<p class="empty">That's the same playlist twice. Pick another one.</p>`; return; }
  const d = await api(`/api/compare?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}`);
  if (!alive()) return;
  const all = d.both.length + d.only_a.length + d.only_b.length, share = (k) => (d[k].length ? `flex:${Math.max(d[k].length, all / 60)}` : "display:none");
  const part = (key, title, to) => `<section class="compare-part"><div class="compare-head"><h2 class="shelf-title">${title}<small>${d[key].length.toLocaleString()}</small></h2>
    ${d[key].length && to?.editable ? `<button class="ghost small" data-copy="${key}">Copy to ${esc(to.name)}</button>` : ""}</div><div data-list="${key}"></div></section>`;
  out.innerHTML = `<div class="compare-bar" role="img" aria-label="${plural(d.only_a.length, "song")} only in ${esc(d.a.name)}, ${d.both.length} in both, ${d.only_b.length} only in ${esc(d.b.name)}">
      <span style="${share("only_a")}"></span><span class="both" style="${share("both")}"></span><span style="${share("only_b")}"></span></div>
    <div class="compare-key"><span>Only ${esc(d.a.name)}, ${d.only_a.length.toLocaleString()}</span><b>Both, ${d.both.length.toLocaleString()}</b><span>Only ${esc(d.b.name)}, ${d.only_b.length.toLocaleString()}</span></div>
    ${part("only_a", `Only in ${esc(d.a.name)}`, d.b)}${part("only_b", `Only in ${esc(d.b.name)}`, d.a)}${part("both", "In both")}`;
  for (const k of ["only_a", "only_b", "both"]) {
    const el = $(`[data-list=${k}]`, out);
    if (d[k].length) new TrackList(el, store.absorb(d[k]));
    else el.innerHTML = `<p class="lede">Nothing here.</p>`;
  }
  $$("[data-copy]", out).forEach((x) => x.addEventListener("click", async () => {
    const to = x.dataset.copy === "only_a" ? d.b : d.a, tracks = d[x.dataset.copy];
    x.disabled = true;
    const ok = to.id === "liked" ? await store.likeAll(tracks) : await store.addToPlaylist(to.id, tracks);
    if (ok && alive()) ctx.go();
    else x.disabled = false;
  }));
}

// ---------- smart playlists ----------
let FIELDS;  // what a rule can be about, from the server
const fields = async () => (FIELDS ??= await api("/api/smart"));
const START = { all: true, sort: "plays", limit: 100, rules: [["plays", "over", 10], ["played", "out", 30]] };
const IDEAS = [
  ["Loved, then forgotten", { all: true, sort: "oldest", limit: 100, rules: [["plays", "over", 10], ["played", "out", 90]] }],
  ["Liked in another year", { all: true, sort: "newest", limit: null, rules: [["liked_year", "is", new Date().getFullYear() - 2]] }],
  ["Saved and never played", { all: true, sort: "random", limit: 50, rules: [["plays", "under", 1]] }],
  ["This month's favorites", { all: true, sort: "plays", limit: 50, rules: [["first", "in", 30], ["plays", "over", 3]] }],
];

const tail = { days: (f, op) => (op === "out" && f !== "played" ? "days ago" : "days"), minutes: () => "minutes", stars: () => "stars", number: () => "times" };

function valueHTML(f, op, v) {
  const kind = FIELDS.fields[f].kind, opts = (list) => `<select data-v aria-label="Value">${list.map(([k, w]) => `<option value="${esc(k)}"${String(k) === String(v) ? " selected" : ""}>${esc(w)}</option>`).join("")}</select>`;
  if (!kind) return "";
  if (kind === "playlist") return opts((store.summary.playlists ?? []).map((p) => [p.id, p.name]));
  if (kind === "tag") return opts((store.summary.tags ?? []).map((t) => [t.tag, t.tag]));
  if (kind === "genre") return opts(FIELDS.genres.map((g) => [g, g]));
  if (kind === "source") return opts(Object.entries(FROM));
  if (kind === "text") return `<input data-v type="text" value="${esc(v ?? "")}" aria-label="Value" autocomplete="off">`;
  return `<input data-v type="number" min="0" step="${kind === "stars" ? 0.5 : 1}" value="${esc(v ?? { year: new Date().getFullYear(), days: 30, stars: 4 }[kind] ?? 5)}" aria-label="Value"><i>${tail[kind]?.(f, op) ?? ""}</i>`;
}

/** The rules of a smart playlist, new or not. */
export async function editRules(list) {
  if (!await attempt(fields)) return;
  let r = structuredClone(list?.rules ?? START), timer, turn = 0;
  const d = openDialog("smart-dialog", "smart-dialog");
  d.innerHTML = `<form method="dialog"><h2>${list ? "Edit the rules" : "New smart playlist"}</h2>
    ${list ? "" : `<div class="chips flat smart-ideas">${IDEAS.map(([n], i) => `<button type="button" class="chip" data-idea="${i}">${esc(n)}</button>`).join("")}</div>`}
    <label class="smart-name">Name <input name="name" required maxlength="120" value="${esc(list?.name ?? "Loved, not lately")}" autocomplete="off"></label>
    <p class="smart-all">Songs that match <select data-all aria-label="How many rules have to match"><option value="1">every rule</option><option value="0">any rule</option></select></p>
    <ul class="smart-rules"></ul><button type="button" class="ghost small" data-add>Add a rule</button>
    <p class="smart-all">Order <select data-sort aria-label="Order">${Object.entries(FIELDS.sorts).map(([k, w]) => `<option value="${k}">${esc(w)}</option>`).join("")}</select> up to <input data-limit type="number" min="1" max="2000" placeholder="all" aria-label="Most songs"> songs</p>
    <p class="setting-sub" data-count role="status"></p>
    <div class="dialog-actions"><button type="button" class="ghost" data-close>Cancel</button><button class="pill">${list ? "Save" : "Create"}</button></div></form>`;
  const rows = $(".smart-rules", d);
  const row = ([f, op, v]) => `<li><select data-f aria-label="What">${Object.entries(FIELDS.fields).filter(([k]) => k !== "tag" || store.summary.tags?.length || k === f).map(([k, x]) => `<option value="${k}"${k === f ? " selected" : ""}>${esc(x.name)}</option>`).join("")}</select>
    <select data-op aria-label="How">${FIELDS.fields[f].ops.map(([k, w]) => `<option value="${k}"${k === op ? " selected" : ""}>${esc(w)}</option>`).join("")}</select>${valueHTML(f, op, v)}
    <button type="button" class="icon-btn" data-less aria-label="Remove this rule"><svg><use href="#i-x"/></svg></button></li>`;
  const draw = () => {
    rows.innerHTML = r.rules.map(row).join("");
    $("[data-all]", d).value = r.all ? "1" : "0";
    $("[data-sort]", d).value = r.sort;
    $("[data-limit]", d).value = r.limit ?? "";
    count();
  };
  const read = () => {
    r = { all: $("[data-all]", d).value === "1", sort: $("[data-sort]", d).value, limit: Number($("[data-limit]", d).value) || null,
      rules: $$("li", rows).map((li) => [$("[data-f]", li).value, $("[data-op]", li).value, $("[data-v]", li)?.value ?? null]) };
  };
  const count = () => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const mine = ++turn, box = $("[data-count]", d);
      try {
        const x = await post("/api/smart/look", { rules: r });
        if (mine === turn) box.innerHTML = x.count ? `${plural(x.count, "song")} right now: ${esc(x.tracks.slice(0, 3).map((t) => t.title).join(", "))}${x.count > 3 ? " and more" : ""}` : "Nothing matches right now.";
      } catch (e) { if (mine === turn) box.textContent = e.message; }
    }, 300);
  };
  d.oninput = () => { read(); count(); };
  d.onchange = (e) => {
    const li = e.target.closest("li");
    read();
    if (e.target.matches("[data-f]")) {
      const i = $$("li", rows).indexOf(li), f = e.target.value;
      r.rules[i] = [f, FIELDS.fields[f].ops[0][0], undefined];
      draw(); read(); count();
      $$("[data-f]", rows)[i].focus();
    } else if (e.target.matches("[data-op]")) { const i = $$("li", rows).indexOf(li); li.outerHTML = row(r.rules[i]); $$("[data-op]", rows)[i].focus(); }
  };
  d.onclick = (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if ("close" in b.dataset) d.close();
    if ("add" in b.dataset) { read(); r.rules.push(["liked", "is", null]); draw(); }
    if ("less" in b.dataset) { read(); r.rules.splice($$("li", rows).indexOf(b.closest("li")), 1); draw(); }
    if (b.dataset.idea) { const [n, x] = IDEAS[b.dataset.idea]; r = structuredClone(x); $("[name=name]", d).value = n; draw(); }
  };
  $("form", d).onsubmit = async (e) => {
    e.preventDefault();
    read();
    const body = { name: $("[name=name]", d).value.trim(), rules: r };
    const ok = await attempt(() => (list ? api(`/api/smart/${list.id}`, { method: "PUT", body }) : post("/api/smart", body)));
    if (!ok) return;
    d.close();
    await store.refreshLibrary();
    if (list) ctx.go(); else location.hash = `#/smart/${ok.id}`;
  };
  draw();
  d.showModal();
}

export async function deleteSmart(id, name) {
  const r = await attempt(() => api(`/api/smart/${id}`, { method: "DELETE" }));
  if (!r) return;
  await store.refreshLibrary();
  if (location.hash === `#/smart/${id}`) location.hash = "#/library";
  undoToast(`Deleted ${name}`, r.undo, () => store.refreshLibrary());
}

/** "Times played is more than 10, Last played not in the last 30 days" */
export function ruleWords(r, f = FIELDS.fields) {
  const word = ([k, op, v]) => {
    const kind = f[k].kind, shown = kind === "playlist" ? store.summary.playlists?.find((p) => p.id === v)?.name ?? "a deleted playlist" : kind === "source" ? FROM[v] : v;
    return [f[k].name, Object.fromEntries(f[k].ops)[op], kind ? `${shown}` : k === "saved" ? "downloaded" : "", tail[kind]?.(k, op)].filter((x) => x || x === 0).join(" ").replace(/^Downloaded (is|isn't) downloaded$/, (_, x) => (x === "is" ? "Downloaded" : "Not downloaded")).replace(/^(Liked Songs) (is|isn't) in $/, "$2");
  };
  return r.rules.map(word).join(r.all ? ", and " : ", or ");
}

export async function smart(main, id, alive) {
  const [d] = await Promise.all([api(`/api/smart/${encodeURIComponent(id)}`), fields()]);
  if (!alive()) return;
  store.absorb(d.tracks);
  const sorted = FIELDS.sorts[d.rules.sort];
  main.innerHTML = page.heroHTML({ kind: "Smart playlist", title: d.name, coverHtml: d.tracks.length ? coverHTML([...new Set(d.tracks.map((t) => t.cover).filter(Boolean))].slice(0, 4)) : coverHTML(null, { kind: "smart" }),
    desc: ruleWords(d.rules), meta: `${plural(d.tracks.length, "song")}, ${totalTime(d.tracks) || "0 min"}, ${esc(sorted.toLowerCase())}` })
    + page.actionsHTML({ more: true }) + `<div id="list"></div>`;
  new TrackList($("#list"), d.tracks, { empty: "No song fits these rules right now. They fill in as you listen, or change the rules from the menu." });
  page.wireActions(main, () => d.tracks, { "page-more": (b) => ctx.menu(b, [
    { text: "Edit the rules", icon: "i-tune", run: () => editRules(d) },
    eqRow(`#/smart/${d.id}`),
    partyRow(`#/smart/${d.id}`),
    { text: "Save today's songs as a playlist", icon: "i-plus", run: () => store.createPlaylist(d.tracks).then((pid) => pid && (location.hash = `#/playlist/${pid}`)) },
    { sep: true }, { text: "Delete smart playlist", icon: "i-x", run: () => deleteSmart(d.id, d.name) }]) });
}

// ---------- the older weeks of Weekly discovery ----------
export async function weeks(main, now, alive) {
  const { weeks: w } = await api("/api/discoveries").catch(() => ({ weeks: [] }));
  if (!alive() || w.length < 2) return;
  const name = (m) => { const d = new Date(`${m}T12:00`); return d.toLocaleDateString(undefined, { month: "short", day: "numeric", ...(d.getFullYear() !== new Date().getFullYear() ? { year: "numeric" } : {}) }); };
  $(".actions", main)?.insertAdjacentHTML("afterend", `<nav class="chips flat week-chips" aria-label="Earlier weeks">${w.map((x, i) => `<a class="chip" href="#/mix/${encodeURIComponent(x.id)}" ${x.id === now ? 'aria-current="page"' : ""}>${i ? name(x.monday) : "This week"}</a>`).join("")}</nav>`);
}

// ---------- files dropped on the window ----------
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

export function dropZone(open) {
  let box = null, leave;
  const hasFiles = (e) => [...(e.dataTransfer?.types ?? [])].includes("Files");
  const here = () => { const id = /^#\/playlist\/([\w-]+)/.exec(location.hash)?.[1]; return store.summary.playlists?.find((p) => p.id === id && p.origin !== "spotify-sync"); };
  const close = () => { box?.remove(); box = null; };
  const busy = (e) => document.querySelector("dialog[open]") || document.querySelector("#main .drop") || e.target.closest?.(".drop");
  addEventListener("dragover", (e) => {
    if (!hasFiles(e) || (!box && busy(e))) return;
    e.preventDefault();
    clearTimeout(leave);
    leave = setTimeout(close, 400);  // the pointer left the window: no more of these arrive
    if (!box) {
      const p = here();
      box = Object.assign(document.createElement("div"), { className: "file-drop" });
      box.innerHTML = [["play", "i-play", "Play now"], ["queue", "i-list", "Add to the queue"], ...(p ? [["list", "i-plus", `Add to ${esc(p.name)}`]] : [])]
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
    const to = e.target.closest?.("[data-to]")?.dataset.to ?? "play", list = box.list;
    close();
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
    if (to === "play") await ctx.play(r.tracks, 0, { shuffle: false, source: null }, `Playing ${names}`);
    if (to === "queue" && await attempt(() => post("/api/player/add", { tracks: r.tracks.map(store.clean) }))) toast(`Added ${names} to the queue`);
    if (to === "list" && await store.addToPlaylist(list.id, r.tracks)) open?.(list.id);
    if (r.skipped.length) toast(`Couldn't read ${r.skipped.slice(0, 2).join(", ")}${r.skipped.length > 2 ? ` and ${r.skipped.length - 2} more` : ""}`);
  });
}
