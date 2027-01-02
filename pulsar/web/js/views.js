// Every page in the main panel. The router in main.js calls render(route).

import { api, post } from "./api.js";
import { shelfArrowsHTML, wireShelves } from "./shelves.js";
import {
  $, $$, esc, artists, plural, totalTime, toast, undoToast, attempt, ask, confirmBox,
  coverHTML, trackRowsHTML, srcHTML, cardHTML, skeletonHTML, art, openMenu, zoom, copyText, clock,
  pic,
} from "./ui.js";
import { tintOf } from "./tint.js";
import * as aura from "./aura.js";
import { enableSwipe, SWIPES } from "./swipe.js";
import * as touch from "./touch.js";
import * as tune from "./tune.js";
import * as marks from "./marks.js";
import * as find from "./find.js";
import * as pc from "./pc.js";
import * as tour from "./tour.js";
import { cleaning, setCleaning } from "./titles.js";
import * as store from "./store.js";
import * as safe from "./safe.js";
import * as trace from "./trace.js";
import * as sift from "./sift.js";
import * as lore from "./lore.js";
import * as lines from "./lines.js";
import * as worlds from "./worlds.js";
import * as meaning from "./meaning.js";
import * as day from "./day.js";
import * as ears from "./ears.js";
import * as sharein from "./sharein.js";
import * as shape from "./shape.js";
import * as waysToPlay from "./flow.js";
import * as calm from "./calm.js";
import * as desk from "./desk.js";
import * as watch from "./watch.js";
import * as home from "./home.js";
import * as lib from "./library.js";
import { later, setup, use } from "./later.js";
import { themeOf } from "./theme.js";
import * as syncui from "./syncui.js";
import * as select from "./select.js";
import { CROSSFADE_MAX, crossfadeWords, softPause } from "./crossfade.js";
import { LEVEL_NAMES } from "./loudness.js";
import { eqHTML, wireEq, eqRow } from "./equalizer.js";
import * as mood from "./mood.js";
import * as karaoke from "./karaoke.js";
import { floatRows } from "./floats.js";
import * as origins from "./origins.js";
import * as guests from "./guests.js";
import * as spoken from "./spoken.js";
import * as together from "./together.js";
import * as places from "./places.js";
import { scrobbleBlock } from "./scrobble.js";
import { fixTiming, typeWords } from "./timing.js";
import { SORTS, BY_SOUND, view as listView, isPlain } from "./listview.js";
import { shell, hasTab, linkHTML } from "./shell.js";
import * as account from "./account.js";
import * as you from "./you.js";
import * as people from "./people.js";
import * as words from "./words.js";
import * as creditsUI from "./credits.js";
import * as around from "./around.js";
import * as phone from "./phone.js";
import * as assist from "./assist.js";
import * as plugins from "./plugins.js";
import * as platforms from "./platforms.js";
import * as wave from "./wave.js";
import * as offline from "./offline.js";

let ctx;            // { play, trackMenu, enqueue, currentId, go }
let mounted = [];   // track lists on the current page, so likes/current-song can refresh in place
let pageToken = 0;  // ignore slow responses for pages we already left
let pageCleanup = null;  // called when leaving the current page
const storePlaylist = (id) => store.summary.playlists.find((p) => p.id === id);

let sidebar;        // the Your Library list on the left

export function init(context) {
  ctx = context;
  you.init({ ctx, TrackList });
  you.phoneHeads($("#main"), (name) => ["home", "search", "library"].includes(name) || hasTab(name));
  setup("past", (m) => m.init({ ctx, TrackList }));
  find.init({ ctx });
  setup("tidy", (m) => m.init({ ctx, TrackList, page: { heroHTML, actionsHTML, wireActions } }));
  sift.init({ ctx, TrackList, page: { heroHTML, actionsHTML, wireActions } });
  lore.init({ ctx });
  lines.init({ ctx });
  meaning.init({ ctx });
  setup("booklet", (m) => m.init({ ctx }));
  waysToPlay.init({ TrackList });
  setup("records", (m) => m.init({ play: ctx.play }));
  setup("charts", (m) => m.init({ play: ctx.play }));
  setup("scout", (m) => m.init({ TrackList, play: ctx.play }));
  shape.init({ TrackList, play: ctx.play, go: () => ctx.go() });
  setup("games", (m) => m.init(ctx));
  setup("story", (m) => m.init({ ctx }));
  people.init(ctx);
  select.init(context);
  sidebar = new lib.LibraryView($(".lib"));
  store.onChange((what) => {
    if (what === "likes" || what === "downloads") mounted.forEach((m) => m.refresh());
    if (what === "library") lib.redrawAll();
    if (what.marks) mounted.forEach((m) => {
      const hit = (m.all ?? []).filter((t) => t.id === what.marks);
      hit.forEach((t) => Object.assign(t, what));
      if (hit.length) m.render();
    });
  });
}

export const sidebarFolder = () => sidebar?.folder ?? null;

export function highlight(currentId) {
  $$(".row").forEach((row) => {
    const list = mounted.find((m) => m.el.contains(row));
    const t = list?.tracks[Number(row.dataset.i)];
    row.classList.toggle("is-current", !!t && t.id === currentId);
  });
}

// ---------- track lists ----------
const warmed = new Set();
function warm(t) {
  if (!t || warmed.has(t.id) || t.source === "local" || t.source === "podcast" || t.id === ctx.currentId()) return;
  warmed.add(t.id);
  post("/api/player/warm", store.clean(t)).catch(() => {});
}

class TrackList {
  constructor(el, tracks, opts = {}) {
    this.el = el;
    this.all = tracks;        // every song, in the list's own order
    this.idx = tracks.map((_, i) => i); // what's shown: indexes into this.all
    this.tracks = tracks;     // what's shown, in the order shown (Play follows this)
    this.opts = opts;
    el.classList.add("tracks");
    this.render();
    el.addEventListener("click", (e) => this.onClick(e));
    el.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && e.target.classList.contains("row")) { e.preventDefault(); this.playAt(Number(e.target.dataset.i)); }
    });
    el.addEventListener("contextmenu", (e) => {
      const row = e.target.closest(".row");
      if (!row) return;
      e.preventDefault();
      this.menu(row, Number(row.dataset.i), { x: e.clientX, y: e.clientY });
    });
    if (opts.onMove) this.enableDrag();
    // Touch screens: swipe a song to queue or like it, hold it to hear a bit.
    enableSwipe(el, { onSwipe: (row, action) => { const t = this.tracks[Number(row.dataset.i)]; action === "like" ? store.toggleLike(t) : ctx.enqueue(t, action === "next"); } });
    touch.enableHold(el, ".row", (row) => this.tracks[Number(row.dataset.i)]);
    // Resting the pointer on a song gets it ready, so the click starts faster.
    el.addEventListener("pointerover", (e) => {
      if (e.pointerType !== "mouse") return;
      const row = e.target.closest(".row");
      if (!row || row === this.hoverRow) return;
      this.hoverRow = row;
      clearTimeout(this.hoverTimer);
      this.hoverTimer = setTimeout(() => warm(this.tracks[Number(row.dataset.i)]), 350);
    });
    el.addEventListener("pointerleave", () => { clearTimeout(this.hoverTimer); this.hoverRow = null; });
    mounted.push(this);
  }

  // Find and sort: show some of the songs, or all of them in another order.
  setView(opts) {
    this.view = opts;
    this.idx = listView(this.all, opts);
    this.tracks = this.idx.map((i) => this.all[i]);
    this.plain = isPlain(this.idx, this.all.length);
    this.render();
  }

  render() {
    this.had = new Set(this.tracks.filter((t) => store.saved.has(t.id)).map((t) => t.id));  // downloaded, as drawn
    if (!this.tracks.length) {
      this.el.innerHTML = this.all.length
        ? `<p class="empty">No songs here match that. Try fewer words.</p>`
        : `<p class="empty">${this.opts.empty ?? "Nothing here yet."}</p>`;
      return;
    }
    this.el.innerHTML = trackRowsHTML(this.tracks, {
      currentId: ctx.currentId(), liked: store.liked, saved: store.saved, draggable: !!this.opts.onMove && this.plain !== false,
      added: !!this.opts.added, addedBy: this.opts.addedBy ?? null, notes: !!this.opts.notes,
    });
    this.el.classList.toggle("cols-added", !!this.opts.added && !this.opts.addedBy);
    this.el.classList.toggle("cols-added-by", !!this.opts.added && !!this.opts.addedBy);
    this.opts.after?.(this);
    if (select.active(this)) select.mark(this);
  }

  /** Hearts and download marks, in place: a playlist that's downloading calls this for every song that lands. */
  refresh() {
    const has = new Set();
    $$(".row", this.el).forEach((row) => {
      const t = this.tracks[Number(row.dataset.i)];
      if (!t) return;
      const like = $(".like", row), liked = String(store.liked.has(t.id)), saved = store.saved.has(t.id);
      if (like.getAttribute("aria-pressed") !== liked) like.setAttribute("aria-pressed", liked);
      if (saved) has.add(t.id);
      if (saved === this.had.has(t.id)) return;
      t.downloaded = saved;
      $(".src", row).outerHTML = srcHTML(t, saved);
    });
    this.had = has;
  }

  playAt(i) { this.opts.onPlay?.(); ctx.play(this.tracks, i); }

  menu(anchor, i, at) {
    ctx.trackMenu(anchor, this.tracks[i], {
      at,
      extra: [{ text: "Select songs", icon: "i-check", run: () => select.start(this, i) },
        ...(this.opts.rowMenu?.(this.idx[i], this) ?? []),
        ...(this.opts.onRemove ? [{ text: "Remove from this playlist", icon: "i-x", run: () => this.opts.onRemove(this.idx[i]) }] : [])],
    });
  }

  onClick(e) {
    const row = e.target.closest(".row");
    // Ctrl or Shift + click picks songs, and once some are picked a plain click does too.
    if (row && (e.ctrlKey || e.metaKey || e.shiftKey || select.active(this))) {
      e.preventDefault();
      return select.toggle(this, Number(row.dataset.i), e.shiftKey);
    }
    if (!row || e.target.closest("[data-stop]")) return; // artist/album links navigate instead
    const i = Number(row.dataset.i);
    const act = e.target.closest("[data-act]")?.dataset.act;
    if (act === "like") return store.toggleLike(this.tracks[i]);
    if (act === "more") return this.menu(e.target.closest("[data-act]"), i);
    if (e.detail > 1) return;  // the second half of a double click: it is playing already
    this.playAt(i);
  }

  enableDrag() {
    let from = null;
    this.el.addEventListener("dragstart", (e) => {
      const row = e.target.closest(".row");
      if (!row || this.plain === false) return; // sorted or filtered: there's no spot to drop into
      from = Number(row.dataset.i);
      e.dataTransfer.effectAllowed = "move";
    });
    this.el.addEventListener("dragover", (e) => {
      const row = e.target.closest(".row");
      if (from === null || !row) return;
      e.preventDefault();
      $$(".drop-before", this.el).forEach((r) => r.classList.remove("drop-before"));
      row.classList.add("drop-before");
    });
    this.el.addEventListener("drop", (e) => {
      const row = e.target.closest(".row");
      $$(".drop-before", this.el).forEach((r) => r.classList.remove("drop-before"));
      if (from === null || !row) return;
      e.preventDefault();
      let to = Number(row.dataset.i);
      if (to > from) to -= 1;
      if (to !== from) this.opts.onMove(from, to);
      from = null;
    });
    this.el.addEventListener("dragend", () => { from = null; $$(".drop-before", this.el).forEach((r) => r.classList.remove("drop-before")); });
  }
}

// "Find in this list" box and Sort button, at the right of the action row.
function listToolsHTML() {
  return `<div class="list-tools">
    <svg class="list-find-icon" aria-hidden="true"><use href="#i-search"/></svg>
    <input class="list-find" type="search" placeholder="Find in this list" aria-label="Find in this list">
    <button class="lib-sort list-sort" aria-haspopup="menu"><span>Custom order</span><svg><use href="#i-list"/></svg></button>
  </div>`;
}

// Wires the box and button to a TrackList. `key` remembers the sort for this page;
// `sorts` is which of SORTS make sense here, the first being the list's own order.
function wireListTools(root, list, key, { sorts = ["custom", "title", "artist", "album", "duration", "stars"], customName } = {}) {
  const box = root.querySelector(".list-find");
  const btn = root.querySelector(".list-sort");
  if (!box || !btn) return;
  const names = { ...SORTS, ...(customName ? { custom: customName } : {}) };
  const saved = (() => { try { return JSON.parse(localStorage.getItem(`pulsar.sort.${key}`) || "null"); } catch { return null; } })();
  const heard = (list.tracks ?? []).filter((t) => t.sound).length;
  if (heard) sorts = [...sorts, ...BY_SOUND];
  const st = { q: "", sort: sorts.includes(saved?.sort) ? saved.sort : sorts[0], desc: !!saved?.desc };
  const apply = () => {
    $("span", btn).textContent = names[st.sort] + (st.sort !== "custom" && st.desc ? ", reversed" : "");
    list.setView(st);
  };
  let timer;
  box.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => { st.q = box.value; apply(); }, 120); });
  box.addEventListener("keydown", (e) => { if (e.key === "Escape" && box.value) { e.stopPropagation(); box.value = ""; st.q = ""; apply(); } });
  btn.addEventListener("click", () => openMenu(btn, [
    { label: "Sort by" },
    ...sorts.map((k) => ({ text: names[k], checked: st.sort === k, run: () => {
      st.desc = st.sort === k ? !st.desc : k === "added" || k === "stars"; // same choice again flips it; newest first for dates
      st.sort = k;
      try { localStorage.setItem(`pulsar.sort.${key}`, JSON.stringify({ sort: st.sort, desc: st.desc })); } catch {}
      apply();
    } })),
    ...(heard < (list.tracks ?? []).length ? [{ sep: true }, { text: heard ? "Listen to the rest, to sort by sound" : "Sort by tempo, key or energy", icon: "i-tune", run: () => mood.listen(list.tracks, () => ctx.go()) }] : []),
  ]));
  if (st.sort !== sorts[0] || st.desc) apply();
  else $("span", btn).textContent = names[st.sort];
}

// Hero header + action row shared by playlists, albums, Liked Songs, etc.
function heroHTML({ kind, title, coverHtml, meta = "", desc = "", editable = false, tint }) {
  return `<header class="hero"${tint ? ` style="--tint:${tint}"` : ""}>
    ${coverHtml}
    <div class="hero-text">
      <p class="hero-kind">${esc(kind)}</p>
      <h1 ${editable ? 'data-editable title="Rename"' : ""}>${esc(title)}</h1>
      ${desc ? `<p class="hero-desc">${esc(desc)}</p>` : ""}
      <p class="hero-meta">${meta}</p>
    </div>
  </header>`;
}

function actionsHTML({ save = false, saved = false, download = true, keep = "", more = false, tools = false } = {}) {
  return `<div class="actions">
    <button class="big-play" data-act="play" aria-label="Play"><svg><use href="#i-play"/></svg><span class="act-word">Play</span></button>
    <button class="icon-btn" data-act="shuffle" aria-label="Shuffle play" title="Shuffle play"><svg><use href="#i-shuffle"/></svg><span class="act-word">Shuffle</span></button>
    ${save ? `<button class="icon-btn${saved ? " on" : ""}" data-act="save" aria-label="Save to Your Library" title="Save to Your Library"><svg><use href="#i-plus"/></svg></button>` : ""}
    ${keep ? offline.buttonHTML(keep) : download ? `<button class="icon-btn" data-act="download" aria-label="Download all" title="Download all"><svg><use href="#i-down"/></svg></button>` : ""}
    ${more ? `<button class="icon-btn" data-act="page-more" aria-label="More options" aria-haspopup="menu"><svg><use href="#i-more"/></svg></button>` : ""}
    ${tools ? listToolsHTML() : ""}
  </div>`;
}

function wireActions(root, getTracks, handlers = {}) {
  offline.paint(root);
  root.querySelector(".actions")?.classList.toggle("none-yet", !getTracks().length);  // no songs: nothing to play, sort or download
  root.querySelector(".actions")?.addEventListener("click", (e) => {
    const b = e.target.closest("[data-act]");
    if (!b) return;
    const tracks = getTracks();
    const act = b.dataset.act;
    if (handlers[act]) return handlers[act](b);
    if (!tracks.length) return toast("Nothing to play here yet");
    // Play starts at the top, or anywhere when shuffle is on. Shuffle play turns shuffle on.
    if (act === "play") ctx.play(tracks, null);
    if (act === "shuffle") ctx.play(tracks, null, { shuffle: true });
    if (act === "download") store.download(tracks);
  });
}

function shelfHTML(title, cards) {
  if (!cards.length) return "";
  const [prev, next] = shelfArrowsHTML(esc(title));
  return `<h2 class="shelf-title">${esc(title)}</h2><div class="shelf-wrap">${prev}<div class="shelf${cards.every((c) => c.type === "song") ? " songs" : ""}">${cards.map(cardHTML).join("")}</div>${next}</div>`;
}

function gridHTML(title, cards) {
  return cards.length ? `<h2 class="shelf-title">${esc(title)}</h2><div class="grid-cards">${cards.map(cardHTML).join("")}</div>` : "";
}

// The dot on the bell (What's new): how many releases you haven't looked at yet.
let unseenReleases = 0;
// ---------- the warning before any YouTube sign-in ----------
const WARN_SECONDS = 5;
const RING = 2 * Math.PI * 16; // circumference of the countdown ring (r = 16)

/** Shows the account warning; the X unlocks after 5 seconds and continues. Resolves true to go ahead. */
export function signinWarning() {
  const d = document.createElement("dialog");
  d.className = "warn-dialog";
  d.innerHTML = `
    <button class="warn-x" type="button" disabled aria-label="Wait ${WARN_SECONDS} seconds" title="Read this first">
      <svg class="warn-ring" viewBox="0 0 36 36" aria-hidden="true">
        <circle class="warn-track" cx="18" cy="18" r="16"/>
        <circle class="warn-prog" cx="18" cy="18" r="16" style="stroke-dasharray:${RING};--ring:${RING}"/>
      </svg>
      <svg class="warn-icon" aria-hidden="true"><use href="#i-x"/></svg>
    </button>
    <h2>Before you sign in</h2>
    <p>Pulsar plays YouTube the same way the free tool yt-dlp does. YouTube doesn't officially allow that, and now and then it flags an account that does it. Usually that's temporary, but rarely it's for good.</p>
    <ul class="warn-list">
      <li><b>Use a spare Google account</b>, not the one with your email, photos and files. A free one made just for Pulsar is perfect.</li>
      <li>Your sign-in stays on this PC and is only ever sent to YouTube. Nobody else sees it, including whoever made Pulsar.</li>
      <li>You can sign out any time in Settings.</li>
    </ul>
    <div class="warn-foot">
      <button class="ghost small" type="button" data-warn="cancel">Never mind</button>
      <span class="warn-hint" aria-live="polite">You can continue in ${WARN_SECONDS}…</span>
    </div>`;
  document.body.append(d);
  const x = d.querySelector(".warn-x"), hint = d.querySelector(".warn-hint");
  let left = WARN_SECONDS;
  const tick = setInterval(() => {
    left -= 1;
    if (left > 0) { hint.textContent = `You can continue in ${left}…`; return; }
    clearInterval(tick);
    x.disabled = false;
    x.classList.add("ready");
    x.setAttribute("aria-label", "Got it, continue to sign in");
    x.title = "Got it, continue";
    hint.textContent = "Close this to continue";
    x.focus();
  }, 1000);
  d.showModal();
  return new Promise((resolve) => {
    const finish = (ok) => { clearInterval(tick); d.close(); d.remove(); resolve(ok); };
    x.addEventListener("click", () => finish(true));
    d.querySelector("[data-warn=cancel]").addEventListener("click", () => finish(false));
    d.addEventListener("cancel", (e) => { e.preventDefault(); finish(false); }); // Esc backs out
  });
}

export function setNewDot(n) {
  if (n !== undefined) unseenReleases = Number(n) || 0;
  $$(".bell-btn .new-dot").forEach((d) => { d.hidden = !unseenReleases; d.textContent = unseenReleases > 9 ? "9+" : String(unseenReleases || ""); });
  $$(".bell-btn").forEach((b) => b.setAttribute("aria-label", unseenReleases ? `What's new: ${plural(unseenReleases, "new release")}` : "What's new"));
}

function wireCards(root, cardLists) {
  // cardLists: one array per .shelf/.grid-cards in document order
  $$(".shelf, .grid-cards", root).forEach((shelf, si) => {
    const cards = cardLists[si] ?? [];
    const open = (card, playIt) => {
      const c = cards[Number(card.dataset.i)];
      if (!c) return;
      if (c.type === "song" && c.track) return ctx.play(cards.filter((x) => x.type === "song" && x.track).map((x) => x.track), cards.filter((x) => x.type === "song" && x.track).indexOf(c));
      if (playIt) return playCollection(c);
      if (card.dataset.href) location.hash = card.dataset.href;
    };
    shelf.addEventListener("click", (e) => {
      const card = e.target.closest(".card");
      if (card) open(card, !!e.target.closest("[data-act=card-play]"));
    });
    touch.enableHold(shelf, ".card", (card) => { const c = cards[Number(card.dataset.i)]; return c?.track ?? (songsAt(c ?? {}) && { title: c.title, tracks: async () => (await api(songsAt(c))).tracks }); });
    shelf.addEventListener("keydown", (e) => {
      const card = e.target.closest(".card");
      if (card && e.key === "Enter") open(card, false);
    });
  });
}

/** Where a card's songs are, when it's something with songs in it. */
const songsAt = (c) => ({ mix: `/api/mixes/${c.id}`, album: `/api/album/${c.id}`, playlist: `/api/ytplaylist/${c.id}`, mine: `/api/playlists/${c.id}` }[c.type]);
async function playCollection(c) {
  const url = songsAt(c);
  if (!url) return;
  const data = await attempt(() => api(url));
  if (c.type === "mine" && data?.spotify_loaded === false) { location.hash = `#/playlist/${c.id}`; return; } // loads on open
  if (c.type === "mine") lib.touch(`playlist:${c.id}`);
  if (data?.tracks?.length) ctx.play(store.absorb(data.tracks), null, { source: c.type === "mix" ? { href: `#/mix/${c.id}`, title: c.title, kind: "Mix" }
    : { href: `#/${{ album: "album", playlist: "ytplaylist", mine: "playlist" }[c.type]}/${c.id}`, title: c.title, kind: c.type === "album" ? "Album" : "Playlist" } });
}

// Playlist, album and artist pages take the color of their cover. Pages with a drawn cover
// (Liked Songs, folders) keep the color they came with; the buttons row below matches either way.
async function tintPage(main, alive) {
  const hero = $(".hero", main);
  if (!hero) return;
  const paint = (c) => [hero, $(".actions", main)].forEach((el) => el?.style.setProperty("--tint", c));
  const given = hero.style.getPropertyValue("--tint");
  if (given) paint(given);
  const img = $(".cover img", hero);
  const c = img && await tintOf(img.getAttribute("src"));
  if (c && alive() && hero.isConnected) paint(c);
}

const greeting = () => { const h = new Date().getHours(); return h < 5 ? "Up late" : h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening"; };

// ---------- the router ----------
export async function render(route) {
  const main = $("#main");
  const token = ++pageToken;
  mounted = [];
  select.clear();
  pageCleanup?.();
  pageCleanup = null;
  main.classList.remove("with-side");
  main.onclick = main.onchange = main.onsubmit = main.onwheel = main.ontouchmove = null;  // people.js listens on the page itself
  const [name, ...rest] = route;
  worlds.leave(name);
  const arg = decodeURIComponent(rest.join("/"));
  const page = PAGES[name] ?? PAGES.home;
  main.dataset.page = name in PAGES ? name : "home";
  if (name !== "search") main.innerHTML = skeletonHTML();
  main.scrollTop = 0;
  try {
    await page(main, arg, () => token === pageToken);
  } catch (e) {
    trace.note("page", `The ${name} page didn't open: ${e.message}`, "error", { stack: String(e.stack ?? "").slice(0, 2500) });
    if (token === pageToken) {
      const gone = e.message === "Not Found";
      main.innerHTML = `<div class="page lost"><h1 class="page-title">${gone ? "Nothing here" : "This page didn't open"}</h1><p class="empty">${gone ? "This link doesn't lead anywhere anymore." : esc(e.message || "Something went wrong loading it.")}</p>${gone ? "" : `<button class="pill" data-again>Try again</button> `}<a class="${gone ? "pill" : "ghost"}" href="#/">Go home</a></div>`;
      $("[data-again]", main)?.addEventListener("click", () => render(route));
    }
  }
  if (token === pageToken) {
    tintPage(main, () => token === pageToken);
    wireShelves(main);  // arrows on the sideways shelves
    you.showChosen(main);
  }
  renderLibraryList();
}

let player = { dock() {}, undock() {} };
export const usePlayer = (p) => { player = p; };
/** A page whose script is only loaded when it's opened (later.js). */
const lazy = (file, draw) => async (main, arg, alive) => {
  const m = await later(file);
  if (alive()) return draw(m, main, arg, alive, (fn) => { pageCleanup = fn; });
};
const PAGES = {
  async player(main) {  // the player, big (stage.js)
    main.innerHTML = `<div class="now-page"></div>`;
    pageCleanup = () => player.undock();
    await player.dock($(".now-page", main));
  },
  async home(main, _, alive) {
    const data = await api("/api/home");
    if (!alive()) return;
    store.absorb(data.recent);
    const s = store.summary;
    const tiles = [
      { href: "#/liked", cover: coverHTML(null, { kind: "liked" }), name: "Liked Songs" },
      ...(s.downloads ? [{ href: "#/downloads", cover: coverHTML(null, { kind: "saved" }), name: "Downloads" }] : []),
      ...(s.local ? [{ href: "#/local", cover: coverHTML(null, { kind: "local" }), name: "Local files" }] : []),
      ...lib.allItems().filter((x) => x.kind === "playlist" && !x.saved).sort((a, b) => b.touched - a.touched)
        .slice(0, 5).map((x) => ({ href: x.href, cover: x.cover, name: x.name })),
    ].slice(0, 7);
    tiles.splice(6);
    if (tiles.length > 2) tiles.push({ mood: true, cover: coverHTML(null, { kind: "mood" }), name: "Pick a mood" });
    if (tiles.length > 1) tiles.push({ surprise: true, cover: coverHTML(null, { kind: "surprise" }), name: "Surprise me" });

    const recentCards = data.recent.map((t) => ({ type: "song", title: t.title, subtitle: artists(t), cover: t.cover, track: t }));
    const releaseCards = data.releases ?? [], newFrom = releaseCards.some((c) => c.id.startsWith("mb:")) ? "New from artists and labels you follow" : "New from artists you follow";
    const sections = data.sections.map((sec) => ({ title: sec.title, cards: sec.items }));
    const cardLists = [releaseCards, recentCards, ...sections.map((x) => x.cards)].filter((l) => l.length);
    setNewDot(data.unseen);

    main.innerHTML = `<div class="page">
      ${shell().side.length ? `<nav class="moods" aria-label="Moods"></nav>` : ""}
      <div class="greeting-row">${shell().account ? account.buttonHTML() : ""}<h1 class="greeting">${greeting()}</h1>
        ${shell().chips ? `<nav class="home-chips only-phone" aria-label="Home">${shell().chips.map((l, i) => `<a class="chip" href="${l.href}"${i ? "" : ' aria-current="page"'}>${esc(l.text)}</a>`).join("")}</nav>` : ""}
        ${hasTab("search") ? "" : `<a class="round-btn only-phone" href="#/search" aria-label="Search"><svg><use href="#i-search"/></svg></a>`}
        <button class="round-btn only-phone" data-designs aria-label="Change the design" aria-haspopup="menu"><svg><use href="#i-paint"/></svg></button>
        <a class="round-btn bell-btn only-phone" href="#/new" aria-label="What's new" title="What's new"><svg><use href="#i-bell"/></svg><i class="new-dot" hidden></i></a>
        ${hasTab("settings") || shell().account ? "" : `<a class="round-btn only-phone" href="#/settings" aria-label="Settings"><svg><use href="#i-gear"/></svg></a>`}</div>
      ${shell().flow ? `<section class="flow" aria-label="Flow"><button class="flow-main"><span class="flow-art"><svg aria-hidden="true"><use href="#i-play"/></svg></span><b>Flow</b><span>Your music, nonstop</span></button><div class="flow-moods"></div></section>` : ""}
      <div class="tiles">${tiles.map((t) => t.mood ? `<a class="tile" href="#/mood" title="Point at how you feel and play your own songs that sound like it">${t.cover}<span>${t.name}</span></a>` : t.surprise ? `<button class="tile" data-surprise title="Plays something you have and haven't heard in a year">${t.cover}<span>${t.name}</span></button>` : `<a class="tile" href="${esc(t.href)}">${t.cover}<span>${esc(t.name)}</span></a>`).join("")}</div>
      ${recentCards.length ? assist.cardHTML() : ""}
      <section id="goals"></section>
      <section id="line"></section>
      <section id="today"></section>
      <section id="made-for-you"></section>
      ${shelfHTML(newFrom, releaseCards).replace("</h2>", ' <a class="shelf-more" href="#/new">See all</a></h2>')}
      ${shelfHTML("Recently played", recentCards).replace('<h2 class="shelf-title">Recently played</h2>', '<h2 class="shelf-title">Recently played <a class="shelf-more" href="#/history">Show all</a> <a class="shelf-more" href="#/stats">Your stats</a></h2>')}
      <section id="unfinished"></section>
      ${sections.map((x) => shelfHTML(x.title, x.cards)).join("")}
      ${data.error ? `<p class="empty">${esc(data.error)} Your downloads and local files still work.</p>` : ""}
      ${!recentCards.length && !sections.length && !data.error ? `<p class="empty">Search for something to play, or <a href="#/import"><b>import your Spotify library</b></a>.</p>` : ""}
    </div>`;
    wireCards(main, cardLists);
    drawMoods(main, alive);
    aura.home($(".page", main), greeting());
    if (shell().waves) homeSide(main, data.recent, alive);
    if (shell().flow) flow(main, alive);
    $("[data-surprise]", main)?.addEventListener("click", find.surprise);
    const drop = (id, title, cards) => {
      const box = $(id, main);
      if (!alive() || !box || !cards.length) return;
      box.innerHTML = shelfHTML(title, cards);
      wireCards(box, [cards]);
      wireShelves(box);
    };
    sift.today($("#today", main), alive);
    lore.drawGoals($("#goals", main), alive);
    lines.drawLine($("#line", main), alive);
    lore.news();
    $(".page", main).insertAdjacentHTML("beforeend", `<p class="home-arrange"><a class="ghost small" href="#/ways">More ways to play</a> <button class="ghost small" data-arrange><svg aria-hidden="true"><use href="#i-list"/></svg>Arrange Home</button></p>`);
    $("[data-arrange]", main).onclick = () => home.dialog(main, ctx.go);
    home.arrange(main);
    api("/api/unfinished").then(({ albums }) => drop("#unfinished", "Finish the album", albums)).catch(() => {});
    // The mixes can take a few seconds the first time each day, so they drop in when ready.
    api("/api/mixes").then(({ mixes }) => drop("#made-for-you", "Made for you", mixes)).catch(() => {});
  },

  dj: assist.page,
  plugin: plugins.page,
  shop: plugins.shop,

  // YouTube Music's Explore: new releases, moods and genres.
  async explore(main, _, alive) {
    const { releases } = await api("/api/releases").catch(() => ({ releases: [] }));
    if (!alive()) return;
    main.innerHTML = `<div class="page explore"><h1 class="page-title">Explore</h1>
      <div class="explore-links"><a href="#/new"><svg><use href="#i-bell"/></svg>New releases</a><a href="#/stats"><svg><use href="#i-list"/></svg>Your top songs</a><a href="#/history"><svg><use href="#i-update"/></svg>History</a></div>
      ${shelfHTML("New albums & singles", releases)}<div id="genres"><p class="empty">Finding moods and genres…</p></div></div>`;
    if (releases.length) wireCards(main, [releases]);
    drawGenres(alive).then(() => { if (alive()) $("#genres > .empty")?.replaceChildren("Moods and genres didn't load. Are you online?"); });
  },

  // SoundCloud's Feed: one song after another, big, with its waveform.
  async feed(main, _, alive) {
    const [{ mixes }, { tracks: recent }] = await Promise.all([api("/api/mixes").catch(() => ({ mixes: [] })), api("/api/recent?limit=20")]);
    const pick = mixes.find((m) => m.id === "fresh-finds") ?? mixes.find((m) => m.id.startsWith("daily")) ?? mixes[0];
    const mix = pick && await api(`/api/mixes/${encodeURIComponent(pick.id)}`).catch(() => null);
    if (!alive()) return;
    const seen = new Set(), tracks = [], why = new Map();
    const add = (t, text) => { if (t && !seen.has(t.id)) { seen.add(t.id); tracks.push(t); why.set(t.id, text); } };
    for (let i = 0; i < 20; i += 1) { add(mix?.tracks[i], `From ${pick?.title}`); add(recent[i], "You played this"); }
    store.absorb(tracks);
    main.innerHTML = `<div class="page feed"><h1 class="page-title">Your feed: new finds and what you've been playing</h1><div id="feed"></div></div>`;
    if (!tracks.length) { $("#feed").innerHTML = `<p class="empty">Play some music and your feed fills up.</p>`; return; }
    drawFeed($("#feed"), tracks, why, alive);
  },

  async mix(main, id, alive) {
    const m = await api(`/api/mixes/${encodeURIComponent(id)}`);
    if (!alive()) return;
    store.absorb(m.tracks);
    if (m.blend) m.tracks.forEach((t) => { t.where = together.whoWords(m.blend.who[t.id], m.blend.name); });
    const covers = [...new Set(m.tracks.map((t) => t.cover).filter(Boolean))];
    main.innerHTML = heroHTML({ kind: m.blend ? "Blend" : "Made for you", title: m.name, coverHtml: coverHTML(covers), desc: m.description, meta: `${plural(m.tracks.length, "song")}, ${totalTime(m.tracks)}` })
      + actionsHTML({ save: true }) + (m.blend ? together.blendHead(m.blend) : "") + `<div id="list"></div>`;
    new TrackList($("#list"), m.tracks);
    $("[data-end-blend]", main)?.addEventListener("click", async () => { if (await together.endBlend({ id: m.blend.friend, name: m.blend.name })) location.hash = "#/friends"; });
    if (id.startsWith("fresh-finds")) use("tidy", (m) => alive() && m.weeks(main, id, alive));
    wireActions(main, () => m.tracks, { save: () => saveCopy(`${m.name}, ${new Date().toLocaleDateString(undefined, { month: "short", day: "numeric" })}`, m.tracks) });
  },

  // Everything you've played, by day and by the playlist it came from (js/you.js).
  history: (main, arg, alive) => you.recents(main, arg, alive),
  friends: (main, arg, alive) => people.friendsPage(main, arg, alive),
  messages: (main, arg, alive) => people.messagesPage(main, arg, alive),
  concerts: (main, arg, alive) => people.concertsPage(main, arg, alive),
  profiles: (main, arg, alive) => people.profilesPage(main, arg, alive),

  // A mood or genre from the Search page.
  async genre(main, id, alive) {
    const [{ playlists }, { sections }] = await Promise.all([api(`/api/browse/${encodeURIComponent(id)}`), api("/api/browse")]);
    if (!alive()) return;
    const name = sections.flatMap((s) => s.items).find((g) => g.id === id)?.title ?? "Playlists";
    main.innerHTML = `<div class="page"><h1 class="page-title">${esc(name)}</h1>
      ${playlists.length ? `<div class="grid-cards">${playlists.map(cardHTML).join("")}</div>` : `<p class="empty">Nothing here right now.</p>`}</div>`;
    wireCards(main, [playlists]);
  },

  async search(main, asked, alive) {
    if (asked) {  // a link that searches for something: #/search/<words>
      if (asked !== searchState.q) Object.assign(searchState, { q: asked, tracks: [], lib: [] });
      $("#search-input").value = asked;
      history.replaceState(null, "", "#/search");
    }
    await plugins.ready();
    if (searchState.kind.startsWith("plug:") && !plugins.nameOf(searchState.kind)) searchState.kind = "songs";  // its plugin is off now
    main.innerHTML = `
      <div class="chips" role="group" aria-label="Search in">
        <button class="chip" data-kind="songs"><svg><use href="#i-yt"/></svg>Songs</button>
        <button class="chip" data-kind="videos"><svg><use href="#i-yt"/></svg>YouTube videos</button>
        <button class="chip" data-kind="soundcloud"><svg><use href="#i-sc"/></svg>SoundCloud</button>
        ${plugins.chipsHTML()}
      </div>
      <div id="search-results"></div>`;
    $$(".chip", main).forEach((c) => {
      c.setAttribute("aria-pressed", String(c.dataset.kind === searchState.kind));
      c.addEventListener("click", () => {
        searchState.kind = c.dataset.kind;
        $$(".chip", main).forEach((x) => x.setAttribute("aria-pressed", String(x === c)));
        if (searchState.q) runSearch();
      });
    });
    if ((searchState.tracks.length || searchState.lib.length) && searchState.q) showResults();
    else if (asked) runSearch();
    else $("#search-results").innerHTML = `<div class="page"><h1 class="page-title">Search</h1>
      <div id="recent-searches"></div><div id="recent-plays"></div>
      <p class="empty" id="search-help"${recentSearches().length ? " hidden" : ""}>${matchMedia("(hover: none)").matches
        ? "Search your own songs plus YouTube Music, YouTube or SoundCloud. Songs you already have show first. You can also paste a YouTube, SoundCloud or Spotify link to open or import it."
        : "Type in the search bar at the top to search your own songs plus YouTube Music, YouTube or SoundCloud. Songs you already have (liked, downloaded, your files and playlists) show first. Paste any YouTube, SoundCloud or Spotify link and press Enter to open or import it. Press <b>/</b> or <b>Ctrl+K</b> from anywhere to jump there."}</p>
      <p><button class="ghost" id="what-song"><svg aria-hidden="true"><use href="#i-mic"/></svg>What song is this?</button></p><div id="genres"></div></div>`;
    $("#what-song")?.addEventListener("click", phone.whatSong);
    if ($("#genres")) { drawRecentSearches(); drawRecentPlays(alive); drawGenres(alive); }
    if (!matchMedia("(hover: none)").matches) $("#search-input")?.focus();
  },

  async library(main) {
    main.innerHTML = `<div class="page lib-page">
      <div class="lib-page-head">${shell().account ? account.buttonHTML() : ""}
        <h1 class="page-title">${esc(shell().words.library)}</h1>
        <button class="icon-btn" id="lib-page-new" aria-label="Create a playlist or folder" aria-haspopup="menu"><svg><use href="#i-plus"/></svg></button>
        <nav class="lib-links" aria-label="More of your library"><a class="ghost small" href="#/stats">Your stats</a>
        <a class="ghost small" href="#/timeline">Timeline</a>
        <a class="ghost small" href="#/shelf">Record shelf</a><a class="ghost small" href="#/coverflow">Cover Flow</a>
        <a class="ghost small" href="#/tidy">Tidy up</a>
        <a class="ghost small" href="#/import">Import</a></nav>
      </div>
      ${shell().rows ? `<nav class="lib-rows only-phone" aria-label="${esc(shell().words.library)}">${shell().rows.map((r) => (r.chip
        ? `<button data-go-chip="${r.chip}"><svg aria-hidden="true"><use href="#${r.icon}"/></svg><span>${esc(r.text)}</span></button>` : linkHTML(r))).join("")}</nav>` : ""}
      <div class="lib-chips" data-chips></div>
      <div class="lib-tools">
        <input class="lib-filter" data-filter type="search" placeholder="Search in Your Library" aria-label="Search in Your Library">
        <button class="lib-sort" data-sort aria-haspopup="menu"><span>Recents</span><svg><use href="#i-list"/></svg></button>
      </div>
      <div class="lib-crumb" data-crumb hidden></div>
      <ul class="lib-list big" data-list></ul>
    </div>`;
    const view = new lib.LibraryView($(".lib-page", main));
    pageCleanup = () => view.destroy();
    $(".lib-rows", main)?.addEventListener("click", (e) => {
      const b = e.target.closest("[data-go-chip]");
      if (!b) return;
      Object.assign(view, { chip: b.dataset.goChip, subChip: "" });
      view.render();
      $(".lib-page [data-chips]", main).scrollIntoView({ block: "start", behavior: "smooth" });
    });
    $("#lib-page-new").addEventListener("click", (e) => lib.createMenu(e.currentTarget, view.folder));
  },

  async folder(main, id, alive) {
    await store.refreshLibrary();
    if (!alive()) return;
    const it = lib.findItem(`folder:${id}`);
    if (!it) throw new Error("That folder doesn't exist anymore.");
    lib.touch(it.key);
    const all = lib.allItems();
    const toCard = (x) => (x.kind === "folder"
      ? { type: "folder", id: x.id, title: x.name, subtitle: x.sub }
      : { type: "mine", id: x.id, title: x.name, subtitle: x.owner ? `By ${x.owner}` : plural(storePlaylist(x.id)?.count ?? 0, "song"), cover: storePlaylist(x.id)?.image, covers: storePlaylist(x.id)?.covers });
    const kids = all.filter((x) => x.parent === id);
    const subs = kids.filter((x) => x.kind === "folder").sort((a, b) => a.name.localeCompare(b.name));
    const loose = kids.filter((x) => x.kind !== "folder").map(toCard);
    // Each subfolder is a section you can open and close (Settings > Appearance sets how they start).
    const sections = subs.map((f) => ({ f, cards: all.filter((x) => x.parent === f.id).map(toCard) }));
    const lists = [loose, ...sections.map((x) => x.cards)];
    const draw = () => {
      main.innerHTML = heroHTML({
        kind: it.spotify ? "Folder from Spotify" : "Folder", title: it.name, coverHtml: `<div class="cover folder"><svg><use href="#i-folder"/></svg></div>`,
        meta: [lib.folderPath(id).split(" / ").slice(0, -1).join(" / "), it.sub].filter(Boolean).map(esc).join(", "), tint: "#2a4a6b",
      }) + `<div class="actions"><button class="icon-btn" data-act="page-more" aria-label="More options" aria-haspopup="menu"><svg><use href="#i-more"/></svg></button></div>
        <div class="page" style="padding-top:0">
          ${loose.length ? `<div class="grid-cards">${loose.map(cardHTML).join("")}</div>` : ""}
          ${sections.map(({ f, cards }) => {
            const open = lib.isOpen(f.id);
            return `<section class="sub-section">
              <button class="sub-head" data-sub="${esc(f.id)}" aria-expanded="${open}"><svg class="li-chev${open ? " open" : ""}"><use href="#i-chev-right"/></svg>
                <span>${esc(f.name)}</span><small>${esc(f.sub)}</small></button>
              ${open ? (cards.length ? `<div class="grid-cards">${cards.map(cardHTML).join("")}</div>` : `<div class="grid-cards" hidden></div><p class="empty">Empty folder.</p>`) : `<div class="grid-cards" hidden></div>`}
            </section>`;
          }).join("")}
          ${!loose.length && !sections.length ? `<p class="empty">This folder is empty. Drag playlists onto it in Your Library, or use <b>Move to folder</b> on any playlist.</p>` : ""}
        </div>`;
      $("[data-act=page-more]", main).addEventListener("click", (e) => ctx.menu(e.currentTarget, lib.itemMenu(lib.findItem(`folder:${id}`))));
      $$("[data-sub]", main).forEach((b) => b.addEventListener("click", () => { lib.toggleOpen(b.dataset.sub); const y = main.scrollTop; draw(); main.scrollTop = y; }));
      wireCards(main, loose.length ? lists : lists.slice(1));
    };
    draw();
  },

  async saved(main, _, alive) {
    await store.refreshLibrary();
    if (!alive()) return;
    lib.touch("saved");
    const list = store.summary.playlists.filter((p) => p.saved).sort((a, b) => (a.lib_pos ?? 0) - (b.lib_pos ?? 0));
    const cards = list.map((p) => ({ type: "mine", id: p.id, title: p.name, subtitle: `By ${p.owner}`, cover: p.image, covers: p.covers }));
    main.innerHTML = heroHTML({
      kind: "Group", title: "Saved playlists", coverHtml: `<div class="cover group"><svg><use href="#i-library"/></svg></div>`,
      meta: `${plural(list.length, "playlist")} you saved on Spotify from other people. Songs load the first time you open one.`, tint: "#4a3b6b",
    }) + `<div class="page" style="padding-top:8px">${cards.length ? `<div class="grid-cards">${cards.map(cardHTML).join("")}</div>`
      : `<p class="empty">Playlists you save on Spotify from other people show up here.</p>`}</div>`;
    wireCards(main, [cards]);
  },

  mood: (main, _, alive) => mood.page(main, alive),

  async liked(main, _, alive) {
    const { tracks } = await api("/api/likes");
    if (!alive()) return;
    store.absorb(tracks);
    lib.touch("liked");
    main.innerHTML = heroHTML({ kind: "Playlist", title: "Liked Songs", coverHtml: coverHTML(null, { kind: "liked" }), meta: `${plural(tracks.length, "song")}${totalTime(tracks) ? `, ${totalTime(tracks)}` : ""}`, tint: "#5b3cc4" })
      + actionsHTML({ more: true, tools: true, keep: "liked" }) + `<div id="list"></div>`;
    const list = new TrackList($("#list"), tracks, { empty: "Songs you like show up here. Tap the heart on any song.", added: true });
    wireListTools(main, list, "liked", { sorts: ["custom", "title", "artist", "album", "duration", "stars"], customName: "Recently added" });
    wireActions(main, () => list.tracks, { offline: () => offline.toggle("liked", "Liked Songs"), "page-more": (b) => ctx.menu(b, lib.itemMenu(lib.findItem("liked")).filter((x) => !["Play", "Download", "Remove download"].includes(x.text)).concat(eqRow("#/liked"), mood.partyRow("#/liked"), { text: "Shuffle whole albums", icon: "i-disc", run: () => sift.albums() }, { text: "Songs in no playlist", icon: "i-heart", run: () => (location.hash = "#/picks/unsorted") }, { text: "Split it up", icon: "i-cut", run: () => sift.split("liked", "Liked Songs") })) });
  },

  async stats(main, arg, alive) {
    if (!["month", "half", "all"].includes(arg)) return you.week(main, arg, alive);
    const range = arg;
    const data = await api(`/api/stats?range=${range}`);
    if (!alive()) return;
    store.absorb(data.top_tracks);
    const hours = data.minutes >= 120 ? `about ${Math.round(data.minutes / 60).toLocaleString()} hours` : `about ${plural(data.minutes, "minute")}`;
    const meta = data.plays
      ? `${plural(data.plays, "play")}, ${plural(data.songs, "song")} and ${plural(data.artists, "artist")}, ${hours}`
      : "Nothing played in this time yet";
    const artistCards = data.top_artists.slice(0, 12).map((a) => ({
      type: "artist", id: a.artist_id, title: a.name, subtitle: plural(a.plays, "play"), cover: a.cover,
    }));
    const cardsHtml = artistCards.map((c, i) => {
      const html = cardHTML(c, i);
      return c.id ? html : html.replace(/ data-href="[^"]*"/, ""); // no artist page to open
    }).join("");
    main.innerHTML = you.subHead("Listening stats") + heroHTML({ kind: "Your listening", title: "Your stats", coverHtml: coverHTML(data.top_tracks.slice(0, 4).map((t) => t.cover)), meta: esc(meta) })
      + you.rangeChips(range)
      + (data.plays ? actionsHTML({ download: false }).replace(/<\/div>\s*$/, `<button class="ghost" data-act="picture">Make a picture</button><a class="ghost" href="#/look">Look back</a></div>`) : "")
      + `<div class="page stats-page">
          ${artistCards.length ? `<h2 class="shelf-title">Top artists</h2><div class="grid-cards">${cardsHtml}</div>` : ""}
          ${data.top_tracks.length ? `<h2 class="shelf-title">Top songs</h2>` : ""}
        </div><div id="list"></div>
        <p class="empty stats-note">Counted from what Pulsar played on any of your devices. Minutes count each play as the whole song.</p>`;
    wireCards(main, [artistCards]);
    new TrackList($("#list"), data.top_tracks, { empty: "Play some songs and your most played ones show up here." });
    if (data.plays) wireActions(main, () => data.top_tracks, { picture: () => use("past", (m) => m.picture({ title: { month: "My last 4 weeks", half: "My last 6 months", all: "All my music" }[range], big: data.minutes.toLocaleString(), unit: "minutes of music", songs: data.top_tracks, names: data.top_artists.map((a) => a.name) })) });
  },

  async downloads(main, _, alive) {
    const { tracks } = await api("/api/downloads");
    if (!alive()) return;
    store.absorb(tracks);
    main.innerHTML = heroHTML({ kind: "Saved on this computer", title: "Downloads", coverHtml: coverHTML(null, { kind: "saved" }), meta: `${plural(tracks.length, "song")}${store.summary.offline?.used ? `, ${offline.sizeWords(store.summary.offline.used)}` : ""}. These play without internet.`, tint: "#1d6f7d" })
      + (tracks.length ? actionsHTML({ download: false, tools: true }) : "") + `<div id="list"></div>`;
    const list = new TrackList($("#list"), tracks, { empty: "Download songs, albums or playlists with the download button and they'll play offline." });
    if (!tracks.length) return;
    wireListTools(main, list, "downloads", { customName: "Recently downloaded" });
    wireActions(main, () => list.tracks);
  },

  async local(main, _, alive) {
    const { tracks, total } = await api("/api/library?limit=5000");
    if (!alive()) return;
    store.absorb(tracks);
    main.innerHTML = heroHTML({ kind: "Your files", title: "Local files", coverHtml: coverHTML(null, { kind: "local" }), meta: plural(total, "song") })
      + actionsHTML({ download: false, more: true, tools: true }) + `<div id="list"></div>`;
    const list = new TrackList($("#list"), tracks, { empty: "Add your music folders in <a href=\"#/settings\"><b>Settings</b></a>, and every song in them shows up here." });
    wireListTools(main, list, "local", { sorts: ["custom", "title", "artist", "album", "duration"], customName: "Folder order" });
    wireActions(main, () => list.tracks, {
      "page-more": (b) => ctx.menu(b, [{ text: "Rescan folders", icon: "i-folder", run: async () => {
        const r = await attempt(() => post("/api/library/rescan"));
        if (r) { toast(`Found ${plural(r.total, "song")}`); store.refreshLibrary(); ctx.go(); }
      } }]),
    });
  },

  async playlist(main, id, alive) {
    const p = await api(`/api/playlists/${encodeURIComponent(id)}`);
    if (!alive()) return;
    const parts = shape.whole(p), own = parts.own;
    p.tracks = store.absorb(parts.all);
    p.count = p.tracks.length;
    lib.touch(`playlist:${id}`);
    const synced = p.origin === "spotify-sync";
    const waiting = synced && p.spotify_loaded === false;  // someone else's playlist, songs not loaded yet
    if (waiting && !p.spotify_loading && !p.spotify_load_error) {
      await attempt(() => post(`/api/spotify/load/${id}`));
      p.spotify_loading = true;
    }
    const origin = p.platform !== "pulsar" && !synced ? `From ${platforms.NAMES[p.platform]}` : "";
    const dates = waiting ? "" : [platforms.madeWords(p), p.last_added && p.count > 1 ? `last song added ${platforms.day(p.last_added)}` : ""].filter(Boolean).join(", ");
    const kind = p.shared ? "Shared playlist" : p.collaborative ? "Collaborative playlist" : p.owner && synced ? "Saved playlist" : "Playlist";
    const by = p.shared ? `<b>${esc(together.withWho(p.shared).replace(/^With /, "You, "))}</b>` : p.owner ? `<b>${esc(p.owner)}</b>` : "<b>You</b>";
    const counts = synced && p.spotify_total != null && p.spotify_found < p.spotify_total
      ? `${p.spotify_found} of ${plural(p.spotify_total, "song")} found on YouTube Music`
      : plural(p.count, "song");
    const folder = p.folder_id ? `<a href="#/folder/${esc(p.folder_id)}">${esc(lib.folderPath(p.folder_id))}</a>` : "";
    main.innerHTML = heroHTML({
      kind, title: p.name, coverHtml: lib.coverFor(p), desc: p.description,
      editable: !synced, tint: synced ? "#1d6b46" : undefined,
      meta: [by, folder, waiting ? "" : counts, waiting ? "" : totalTime(p.tracks), synced ? "Synced from Spotify" : origin].filter(Boolean).join(", ") + (dates ? `<span class="hero-dates">${esc(dates)}</span>` : ""),
    }) + actionsHTML({ more: true, tools: !waiting, keep: `playlist:${id}` }) + together.fullHTML(p.shared) + `<div id="list"></div>`;
    const reload = () => ctx.go();
    let list = null;
    const nameOf = (uid) => (!uid ? "" : uid === p.me ? "You" : uid);
    const cols = { after: (l) => shape.draw(l, p, parts, reload, !synced), rowMenu: (i, l) => (i < own && l.plain !== false ? [shape.sectionRow(p, i, reload)] : []), added: p.tracks.some((t) => t.added_at), addedBy: p.collaborative || p.shared ? nameOf : null };
    if (waiting) {
      $("#list").innerHTML = p.spotify_load_error
        ? `<p class="empty">${esc(p.spotify_load_error)} <button class="ghost small" id="load-again">Try again</button></p>`
        : `<p class="empty"><span class="spinner" aria-hidden="true"></span> Loading the songs from Spotify. This takes a few seconds the first time.</p>`;
      $("#load-again")?.addEventListener("click", async () => { await attempt(() => post(`/api/spotify/load/${id}`)); reload(); });
      if (!p.spotify_load_error) setTimeout(() => alive() && reload(), 1500);
    } else {
      list = new TrackList($("#list"), p.tracks, synced ? {
        ...cols, empty: "Pulsar couldn't find these songs yet, or the playlist is empty on Spotify.",
      } : {
        ...cols, empty: "Nothing in here yet. <a href=\"#/search\"><b>Find songs</b></a>, then pick <b>Add to playlist</b> from their ••• menu.",
        onRemove: async (i) => {
          const from = p.tracks[i].from ?? { list: id, index: i };  // a song from a playlist inside this one
          const r = await attempt(() => post(`/api/playlists/${from.list}/remove`, { index: from.index }));
          store.refreshLibrary();
          reload();
          if (r) undoToast(`Removed from ${p.name}`, r.undo, () => { store.refreshLibrary(); if (location.hash === `#/playlist/${id}`) reload(); });
        },
        onRemoveMany: async (places) => {
          const undos = [];
          for (const i of places.filter((x) => x < own).sort((a, b) => b - a)) {  // from the end, so the places before stay right
            const r = await attempt(() => post(`/api/playlists/${id}/remove`, { index: i }));
            if (!r) break;
            undos.unshift(r.undo);
          }
          const redo = () => { store.refreshLibrary(); if (location.hash === `#/playlist/${id}`) reload(); };
          redo();
          toast(`Removed ${plural(undos.length, "song")} from ${p.name}`, { action: "Undo", run: async () => {
            for (const u of undos) if (!(await attempt(() => post(`/api/undo/${encodeURIComponent(u)}`)))) break;
            redo();
          } });
        },
        onMove: async (src, dst) => { if (src >= own || dst >= own) return toast("Those songs belong to a playlist inside this one. Open it to move them."); await attempt(() => post(`/api/playlists/${id}/move`, { src, dst })); reload(); },
      });
      wireListTools(main, list, `playlist.${id}`, { sorts: ["custom", "title", "artist", "album", ...(cols.added ? ["added"] : []), "duration", "stars"] });
    }
    if (!synced && p.tracks.length) suggestFor(main, id, list, alive);
    const describe = async () => {
      const description = await ask({ title: "Description", text: "Shown under the playlist's name.", value: p.description ?? "", placeholder: "What's this playlist for?" });
      if (description !== null && description !== p.description) { await attempt(() => api(`/api/playlists/${id}`, { method: "PATCH", body: { description } })); reload(); }
    };
    const rename = async () => {
      const name = await ask({ title: "Rename playlist", value: p.name });
      if (name && name !== p.name) { await attempt(() => api(`/api/playlists/${id}`, { method: "PATCH", body: { name } })); store.refreshLibrary(); reload(); }
    };
    if (!synced) $(".hero h1", main).addEventListener("click", rename);
    const queueAll = { text: "Add all to queue", run: () => p.tracks.length && attempt(() => post("/api/player/add", { tracks: p.tracks.map(store.clean) })).then((r) => r && toast("Added to queue")) };
    const cover = { text: "Change the cover", icon: "i-paint", run: () => marks.pickCover(p, reload) };
    const named = { text: "Ideas for a name and cover", icon: "i-chat", run: () => meaning.suggest(p, reload) };
    const older = { text: "How it changed over time", icon: "i-clock", run: () => marks.showHistory(p, reload) };
    const item = () => lib.findItem(`playlist:${id}`) ?? { key: `playlist:${id}`, kind: "playlist", id, name: p.name, parent: p.folder_id };
    const organise = () => { const it = item(); return lib.itemMenu(it).filter((x) => x.icon === "i-pin" || x.text === "Move to folder"); };
    wireActions(main, () => list?.tracks ?? p.tracks, {
      offline: () => offline.toggle(`playlist:${id}`, p.name),
      "page-more": (b) => ctx.menu(b, synced ? [
        ...phone.saveRow(`playlist:${id}`, p.name),
        ...organise(),
        eqRow(`#/playlist/${id}`),
        mood.partyRow(`#/playlist/${id}`),
        { sep: true },
        { text: "Make an editable copy", icon: "i-plus", run: async () => {
          const r = await attempt(() => post("/api/playlists", { name: `${p.name} (copy)`, tracks: p.tracks.map(store.clean) }));
          if (r) { await store.refreshLibrary(); location.hash = `#/playlist/${r.id}`; toast("Made an editable copy"); }
        } },
        cover,
        older,
        queueAll,
        { text: "Split it up", icon: "i-cut", run: () => sift.split(id, p.name) },
        { text: "Merge with others", icon: "i-plus", run: () => sift.merge(id) },
        { text: "Compare with another playlist", icon: "i-grid", run: () => (location.hash = `#/compare/${id}~`) },
        ...platforms.copyRows(p),
        { text: "Sync with Spotify now", run: () => attempt(() => post("/api/spotify/sync")).then((r) => r && toast("Syncing with Spotify…")) },
        ...(p.origin_url ? [{ text: "Copy Spotify link", icon: "i-link", run: () => copyText(p.origin_url, "Link copied") }] : []),
      ] : [
        ...phone.saveRow(`playlist:${id}`, p.name),
        ...organise(),
        eqRow(`#/playlist/${id}`),
        mood.partyRow(`#/playlist/${id}`),
        { sep: true },
        { text: "Rename", run: rename },
        { text: p.description ? "Edit description" : "Add a description", run: describe },
        cover,
        named,
        older,
        queueAll,
        { sep: true },
        { text: "Playlists inside it", icon: "i-folder", run: () => shape.insideDialog(p, reload) },
        { text: "Split it up", icon: "i-cut", run: () => sift.split(id, p.name) },
        { text: "Merge with others", icon: "i-plus", run: () => sift.merge(id) },
        { text: "Seal it until a date", icon: "i-clock", run: () => sift.seal(id, p.name) },
        { text: "Compare with another playlist", icon: "i-grid", run: () => (location.hash = `#/compare/${id}~`) },
        ...platforms.copyRows(p),
        ...together.menuRows(p),
        { text: "Link anyone can open", icon: "i-link", run: () => use("gifts", (m) => m.linkFor(p.name, p.tracks)) },
        { sep: true },
        { text: "Delete playlist", icon: "i-x", run: async () => {
          if (!await confirmBox(`Delete ${p.name}?`, (p.shared ? (p.shared.mine ? "Sharing it ends, and everyone keeps their copy. " : "You leave it, and everyone else keeps it. ") : "") + (offline.isOn(`playlist:${id}`) ? "It waits in the trash for 30 days. The songs it kept downloaded on this PC go." : "It waits in the trash for 30 days. Downloaded songs stay downloaded."))) return;
          await attempt(() => api(`/api/playlists/${id}`, { method: "DELETE" }));
          await store.refreshLibrary();
          location.hash = "#/library";
          marks.deleted(id, p.name, () => { location.hash = `#/playlist/${id}`; });
        } },
      ]),
    });
  },

  async album(main, id, alive) {
    const a = await api(`/api/album/${encodeURIComponent(id)}`);
    if (!alive()) return;
    store.absorb(a.tracks);
    const by = a.artist_id ? `<a href="#/artist/${esc(a.artist_id)}"><b>${esc(a.artists.join(", "))}</b></a>` : `<b>${esc(a.artists.join(", "))}</b>`;
    main.innerHTML = heroHTML({ kind: a.kind, title: a.name, coverHtml: coverHTML(a.cover), meta: [by, a.year, plural(a.tracks.length, "song"), totalTime(a.tracks)].filter(Boolean).join(", ") })
      + actionsHTML({ save: true }).replace(/<\/div>\s*$/, `<span class="act-more"><a class="ghost" href="#/notes/${esc(id)}">Liner notes</a><button class="ghost" data-act="label">Record label</button><button class="ghost" data-own>I own this</button><button class="ghost" data-act="give">Give to a friend</button></span></div>`) + `<div id="list"></div>`;
    new TrackList($("#list"), a.tracks);
    use("records", (m) => m.mark($("[data-own]", main), a));
    worlds.enter(a, alive);
    wireActions(main, () => a.tracks, { save: () => saveCopy(a.name, a.tracks), label: (b) => find.albumLabel(b, a), give: (b) => use("gifts", (m) => m.giveMenu(b, a, id)) });
  },

  async ytplaylist(main, id, alive) {
    const p = await api(`/api/ytplaylist/${encodeURIComponent(id)}`);
    if (!alive()) return;
    store.absorb(p.tracks);
    main.innerHTML = heroHTML({ kind: "Playlist on YouTube", title: p.name, coverHtml: coverHTML(p.cover), desc: p.description, meta: [p.author && `<b>${esc(p.author)}</b>`, plural(p.tracks.length, "song"), totalTime(p.tracks)].filter(Boolean).join(", ") })
      + actionsHTML({ save: true }) + `<div id="list"></div>`;
    new TrackList($("#list"), p.tracks);
    wireActions(main, () => p.tracks, { save: () => saveCopy(p.name, p.tracks) });
  },

  // What's new (the bell): releases from artists you follow.
  async new(main, _, alive) {
    const [data, shows] = await Promise.all([api("/api/releases"), api("/api/concerts").then((r) => r.concerts).catch(() => [])]);
    if (!alive()) return;
    const fresh = data.releases.filter((r) => r.new), older = data.releases.filter((r) => !r.new);
    const lists = [fresh, older, data.artists].filter((l) => l.length);
    const following = [data.artists.length && plural(data.artists.length, "artist"), data.labels && plural(data.labels, "label")].filter(Boolean).join(" and ");
    const when = data.last_check ? `Last checked ${new Date(data.last_check * 1000).toLocaleString(undefined, { weekday: "short", hour: "numeric", minute: "2-digit" })}. ` : "";
    main.innerHTML = `<div class="page updates-page">
      ${you.subHead("What's new")}<h1 class="page-title">What's new</h1>
      ${following ? `<p class="page-sub">${when}Pulsar looks for new albums and singles from the ${following} you follow every few hours.
        <button class="ghost small" id="check-now">Check now</button></p>` : ""}
      ${shows.length ? `<h2 class="shelf-title">Concerts near you <a class="shelf-more" href="#/concerts">Show all</a></h2><div class="shows">${shows.slice(0, 3).map((c) => people.showHTML(c)).join("")}</div>` : ""}
      ${fresh.length ? gridHTML("New releases", fresh) : following ? `<p class="empty">Nothing new yet. When someone you follow puts out an album or single, it shows up here and you get a message.</p>` : ""}
      ${older.length ? gridHTML(`Earlier this year`, older) : ""}
      <p class="page-sub"><a href="#/labels"><b>Follow record labels</b></a> to hear what they put out too.</p>
      ${data.artists.length ? shelfHTML("Artists you follow", data.artists)
        : `<p class="empty">Follow artists to hear about their new music. Open an artist's page and press <b>Follow</b>.</p>`}
    </div>`;
    wireCards(main, lists);
    $("#check-now", main)?.addEventListener("click", async (e) => {
      e.target.disabled = true;
      e.target.textContent = "Checking…";
      const r = await attempt(() => post("/api/releases/check"));
      if (!r || !alive()) return;
      toast(r.found.length ? `Found ${plural(r.found.length, "new release")}` : "Nothing new right now");
      ctx.go();
    });
    if (data.unseen) post("/api/releases/seen").catch(() => {});
    setNewDot(0);
  },

  async artist(main, id, alive) {
    const a = await api(`/api/artist/${encodeURIComponent(id)}`);
    if (!alive()) return;
    store.absorb(a.songs);
    const following = a.following || lib.isFollowing(id);
    main.innerHTML = heroHTML({ kind: "Artist", title: a.name, coverHtml: coverHTML(a.cover, { round: true }), desc: a.description })
      + actionsHTML({ download: false }).replace('data-act="shuffle"', 'data-act="radio" title="Start artist radio"').replace("#i-shuffle", "#i-radio").replace(">Shuffle<", ">Radio<")
        .replace(/<\/div>\s*$/, `<span class="act-more"><button class="ghost follow-btn" data-act="follow" aria-pressed="${following}">${following ? "Following" : "Follow"}</button>${a.related.length ? `<a class="ghost" href="#/map/${esc(id)}">Family tree</a>` : ""}<a class="ghost" href="#/band/${encodeURIComponent(a.name)}">Band family</a><a class="ghost" href="#/deep/${esc(id)}">Deep cuts</a><a class="ghost" href="#/discography/${esc(id)}">Checklist</a><a class="ghost" href="#/artist-words/${esc(id)}/${encodeURIComponent(a.name)}">Words</a>${a.albums.length > 1 ? `<button class="ghost" data-act="albums">Shuffle albums</button>` : ""}<button class="ghost" data-act="shows">Setlists</button></span></div>`)
      + `<h2 class="shelf-title" data-over-list>Popular</h2><div id="list"></div>
         <div class="page">${shelfHTML("Albums", a.albums)}${shelfHTML("Singles and EPs", a.singles)}${shelfHTML("Fans also like", a.related)}</div>`;
    creditsUI.facts(a.name, $(".hero-meta", main));
    new TrackList($("#list"), a.songs, { empty: "No songs found for this artist." });
    wireActions(main, () => a.songs, {
      radio: () => a.songs[0] && ctx.radio(a.songs[0]),
      albums: () => sift.albums(id),
      shows: () => origins.setlists(a.name),
      follow: async (b) => {
        const on = b.getAttribute("aria-pressed") === "true";
        const ok = on ? await lib.unfollowArtist(id, a.name) : await lib.followArtist(id, a.name, a.cover);
        if (!ok) return;
        b.setAttribute("aria-pressed", String(!on));
        b.textContent = on ? "Follow" : "Following";
      },
    });
    wireCards(main, [a.albums, a.singles, a.related].filter((l) => l.length));
    const tour = await api(`/api/concerts?artist=${encodeURIComponent(a.name)}`).catch(() => null);
    if (alive() && tour?.concerts.length) $(".page", main).insertAdjacentHTML("afterbegin", `<h2 class="shelf-title">Near you</h2><div class="shows">${tour.concerts.slice(0, 5).map((c) => people.showHTML(c, false)).join("")}</div>`);
  },

  timeline: (main, _, alive) => platforms.timeline(main, alive, ctx),
  tags: (main, arg, alive) => marks.page(main, arg, alive, { ctx, list: (el, tracks, opts) => new TrackList(el, tracks, opts) }),
  trash: (main, _, alive) => marks.trash(main, alive, () => ctx.go()),

  debug: lazy("debug", (m, main, arg, alive, leave) => m.page(main, arg, alive, leave)),
  picks: (main, arg, alive) => sift.picks(main, arg, alive),
  deep: (main, id, alive) => sift.deep(main, id, alive),
  story: (main, id, alive) => lore.story(main, id, alive),
  lines: lines.page,
  chart: lazy("charts", (m, main, arg, alive) => m.chart(main, arg, alive)),
  versus: lazy("charts", (m, main, arg, alive) => m.versus(main, arg, alive)),
  river: lazy("charts", (m, main, arg, alive) => m.river(main, arg, alive)),
  yearbook: lazy("charts", (m, main, arg, alive) => m.yearbook(main, arg, alive)),
  ask: lazy("charts", (m, main, arg, alive) => m.ask(main, arg, alive)),
  looks: lazy("looks", (m, main, arg, alive, leave) => m.page(main, alive, leave)),
  cards: lazy("cards", (m, main, arg, alive) => m.page(main, alive)),
  run: lazy("run", (m, main, arg, alive, leave) => m.page(main, alive, leave)),
  intervals: lazy("run", (m, main, arg, alive, leave) => m.intervals(main, alive, leave)),
  notes: lazy("booklet", (m, main, arg, alive) => m.notes(main, arg, alive)),
  band: lazy("booklet", (m, main, arg, alive) => m.band(main, arg, alive)),
  words: (main, arg, alive) => meaning.page(main, arg, alive),
  day: (main, arg, alive) => day.page(main, arg, alive),
  ears: (main, _, alive) => ears.page(main, alive, (fn) => { pageCleanup = fn; }),
  blind: lazy("blind", (m, main, arg, alive, leave) => m.blind(main, alive, leave)),
  match: lazy("blind", (m, main, arg, alive) => m.match(main, alive)),
  pad: lazy("pad", (m, main, arg, alive, leave) => m.page(main, alive, leave)),
  coverflow: lazy("coverflow", (m, main, arg, alive, leave) => m.page(main, alive, leave)),
  tapes: lazy("gifts", (m, main, arg, alive, leave) => m.tapes(main, alive, leave)),
  tape: lazy("gifts", (m, main, arg, alive) => m.tape(main, arg, alive)),
  mixtape: lazy("gifts", (m, main, arg, alive) => m.makeTape(main, arg, alive)),
  swap: lazy("gifts", (m, main, arg, alive, leave) => m.swap(main, arg, alive, leave)),
  battle: lazy("gifts", (m, main, arg, alive, leave) => m.battle(main, arg, alive, leave)),
  records: lazy("records", (m, main, arg, alive, leave) => m.page(main, arg, alive, leave)),
  cd: lazy("records", (m, main, arg, alive, leave) => m.cd(main, arg, alive, leave)),
  festival: lazy("scout", (m, main, arg, alive) => m.festival(main, arg, alive)),
  picture: lazy("scout", (m, main, arg, alive, leave) => m.picture(main, leave)),
  globe: lazy("scout", (m, main, arg, alive, leave) => m.globe(main, arg, alive, leave)),
  coming: lazy("scout", (m, main, arg, alive) => m.coming(main, arg, alive)),
  mygenres: (main, name, alive) => shape.genres(main, name, alive),
  ways: (main) => waysToPlay.ways(main),
  year: (main, y, alive) => waysToPlay.year(main, y, alive),
  swipe: (main, _, alive) => waysToPlay.swipe(main, _, alive, (fn) => { pageCleanup = fn; }),
  "artist-words": lines.words,
  breathe: (main) => calm.breathe(main),
  trophies: (main, _, alive) => lore.trophies(main, _, alive),
  world: (main, _, alive) => lore.world(main, _, alive),
  discography: (main, id, alive) => lore.discography(main, id, alive),
  games: lazy("games", (m, main, arg, alive, leave) => m.page(main, arg, alive, leave)),
  capsules: (main, _, alive) => sift.capsules(main, _, alive),
  checkup: lazy("checkup", (m, main, arg, alive) => m.page(main, arg, alive)),
  labels: (main, arg, alive) => find.labels(main, arg, alive),
  shelf: lazy("vinyl", (m, main, arg, alive) => m.shelf(main, alive)),
  podcasts: (main, _, alive) => spoken.podcasts(main, alive),
  podcast: (main, id, alive) => spoken.podcast(main, id, alive),
  books: (main, _, alive) => spoken.books(main, alive),
  book: (main, id, alive) => spoken.book(main, id, alive),
  party: (main, _, alive) => guests.page(main, alive, (fn) => { pageCleanup = fn; }),
  guess: lazy("guess", (m, main, arg, alive, leave) => m.page(main, alive, leave)),
  places: (main, _, alive) => places.page(main, alive),
  look: lazy("past", (m, main, arg, alive) => m.look(main, arg, alive)),
  apps: lazy("past", (m, main, arg, alive) => m.apps(main, arg, alive)),
  tidy: lazy("tidy", (m, main, arg, alive) => m.tidy(main, arg, alive)),
  compare: lazy("tidy", (m, main, arg, alive) => m.compare(main, arg, alive)),
  smart: lazy("tidy", (m, main, arg, alive, leave) => m.smart(main, arg, alive, leave)),
  when: lazy("story", (m, main, arg, alive) => m.when(main, arg, alive)),
  eras: lazy("story", (m, main, arg, alive) => m.eras(main, arg, alive)),
  wrapped: lazy("story", (m, main, arg, alive) => m.wrapped(main, arg, alive)),
  map: lazy("story", (m, main, arg, alive, leave) => m.map(main, arg, alive, leave)),

  async import(main, _, alive) {
    const past = await later("past");
    if (!alive()) return;
    main.innerHTML = `<div class="page">
      <h1 class="page-title">Bring your music</h1>
      <p class="lede">Every app you've used, in one library. Songs keep the dates they had when the app gives them, and your <a href="#/timeline">timeline</a> puts it all in order.</p>
      ${platforms.importHTML()}
      <section class="block">
        <h2>Keep Spotify in sync</h2>
        <p>Connect your Spotify account once and Pulsar copies your Liked Songs and every playlist, then keeps them up to date every 30 minutes.</p>
        <a class="pill" href="#/settings">Set up Connect Spotify</a>
      </section>
      <section class="block">
        <h2>Paste a link</h2>
        <p>YouTube or YouTube Music videos and playlists, SoundCloud songs and sets, public Spotify playlists and albums, or public Deezer playlists. Playlists get saved to Your Library.</p>
        <form class="inline-form" id="link-form">
          <input id="link-input" type="url" required placeholder="https://open.spotify.com/playlist/..." aria-label="Link">
          <button class="pill">Import</button>
        </form>
      </section>
      <section class="block">
        <h2>Your YouTube Music library</h2>
        <p>Copies your liked songs and every playlist you made or saved on YouTube Music. It uses the YouTube sign-in from Settings, so there's nothing else to log in to. New songs keep coming in after that. YouTube Music doesn't say when you added them.</p>
        <div class="settings-row"><button class="pill" id="ytm-import">Import my YouTube Music</button>
          <a class="ghost small" href="#/settings">YouTube sign-in</a></div>
      </section>
      ${platforms.tidalHTML()}
      <section class="block">
        <h2>A SoundCloud profile</h2>
        <p>Copies a profile's liked songs and its sets (playlists). Paste your profile link, or a friend's. Only what's public on the profile can be read.</p>
        <form class="inline-form" id="sc-form">
          <input id="sc-input" required placeholder="soundcloud.com/yourname" aria-label="SoundCloud profile" autocomplete="off" spellcheck="false">
          <button class="pill">Import</button>
        </form>
      </section>
      <section class="block">
        <h2>A Deezer profile</h2>
        <p>Copies the playlists and favorite tracks on a public profile, with the dates they were made and added.</p>
        <form class="inline-form" id="dz-form">
          <input id="dz-input" required placeholder="deezer.com/profile/123456" aria-label="Deezer profile" autocomplete="off" spellcheck="false">
          <button class="pill">Import</button>
        </form>
      </section>
      <section class="block">
        <h2>Apple Music, Amazon Music and any other app</h2>
        ${platforms.fileHTML()}
        <label class="drop" id="drop"><b>Choose files or drop them here</b><span>.zip, .xml, .json or .csv</span>
          <input type="file" id="file-input" multiple accept=".zip,.xml,.json,.csv" hidden></label>
      </section>
      ${platforms.boughtHTML()}
      ${platforms.claudeHTML()}
      ${past.importHTML()}
      <section class="block">
        <h2>Take it with you</h2>
        <p>Your liked songs and every playlist as one CSV file, with dates. Transfer sites can put it into Apple Music, Amazon Music and others.</p>
        <a class="pill" href="/api/platforms/file" download>Save my library as a file</a>
      </section>
      <section class="block" id="jobs-block" hidden><h2>Imports</h2><div id="jobs"></div></section>
    </div>`;

    past.wireImport(main, alive);
    platforms.wireTidal(main, alive, () => pollJobs(alive));
    platforms.wireBought(main, alive);
    platforms.wireClaude(main, (files) => upload(files));
    const bring = await platforms.wireImport(main, alive, () => pollJobs(alive));
    $("#link-form").addEventListener("submit", (e) => {
      e.preventDefault();
      openLink($("#link-input").value.trim());
    });
    $("#ytm-import").addEventListener("click", async (e) => {
      const b = e.currentTarget;
      b.disabled = true;
      await bring("youtube");
      b.disabled = false;
    });
    $("#sc-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      if (await bring("soundcloud", $("#sc-input").value.trim())) $("#sc-input").value = "";
    });
    $("#dz-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      if (await bring("deezer", $("#dz-input").value.trim())) $("#dz-input").value = "";
    });
    const input = $("#file-input"), drop = $("#drop");
    input.addEventListener("change", () => upload([...input.files]));
    drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
    drop.addEventListener("dragleave", () => drop.classList.remove("over"));
    drop.addEventListener("drop", (e) => { e.preventDefault(); drop.classList.remove("over"); upload([...e.dataTransfer.files]); });
    pollJobs(alive);
  },
};

const settingsTabs = (on) => `<nav class="seg" aria-label="Settings pages">
  <a class="chip${on === "settings" ? " on" : ""}" href="#/settings"${on === "settings" ? ' aria-current="page"' : ""}>Settings</a>
  <a class="chip${on === "customize" ? " on" : ""}" href="#/settings/customize"${on === "customize" ? ' aria-current="page"' : ""}>Customize</a>
  <a class="chip${on === "history" ? " on" : ""}" href="#/settings/history"${on === "history" ? ' aria-current="page"' : ""}>Version history</a></nav>`;

// Settings > Version history: what each update changed, newest first.
async function renderHistory(main, alive) {
  const h = await api("/api/update/history");
  if (!alive()) return;
  const day = (d) => new Date(`${d}T12:00`).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
  const groups = [];  // updates in a row that belong to the same version share one card
  for (const e of h.entries) {
    const g = groups[groups.length - 1];
    if (g && g.version === e.version) g.entries.push(e); else groups.push({ version: e.version, date: e.date, entries: [e] });
  }
  main.innerHTML = `<div class="page history">${you.subHead("Version history", "", "#/settings")}
    <h1 class="page-title">Settings</h1>
    ${settingsTabs("history")}
    ${groups.length ? groups.map((g, i) => `<section class="block">
      <h2>${g.version ? `Version ${esc(g.version)}` : "Early builds"}${i === 0 && g.version === h.version ? '<span class="badge">Installed</span>' : ""}<small>${esc(day(g.date))}</small></h2>
      ${g.entries.map((e) => `<p class="h-subject">${esc(e.subject)}</p>${e.notes.length ? `<ul>${e.notes.map((n) => `<li>${esc(n)}</li>`).join("")}</ul>` : ""}`).join("")}
    </section>`).join("") : `<p class="empty">You're on version ${esc(h.version)}. The list of past updates shows up on copies installed with Pulsar-Setup.exe or install.bat.</p>`}
  </div>`;
}

PAGES.settings = async function settings(main, arg, alive) {
  if (arg === "history") return renderHistory(main, alive);
  if (arg === "customize") return lazy("customize", (m) => m.page(main, alive, settingsTabs("customize"), you.subHead("Customize", "", "#/settings")))(main, arg, alive);
  const [st, debug] = await Promise.all([api("/api/settings"), later("debug")]);
  if (!alive()) return;
  const status = (ok, good, bad) => `<p class="status-line ${ok ? "ok" : "bad"}"><svg><use href="#${ok ? "i-check" : "i-x"}"/></svg>${ok ? good : bad}</p>`;
  const lock = st.editable ? "" : " disabled";
  const yts = st.youtube_signin || {};
  main.innerHTML = `<div class="page">
    <h1 class="page-title">Settings</h1>
    ${settingsTabs("settings")}
    ${syncui.backHTML()}
    ${st.editable ? "" : `<p class="empty">You're on another device. Settings can only be changed on the computer running Pulsar.</p>`}
    <section class="block" id="updates-block">
      <h2>Updates</h2>
      <div id="update-body"><p>Checking…</p></div>
    </section>
    <section class="block" id="appearance-block">
      <h2>Appearance</h2>
      <div class="settings-row"><p style="margin:0">This device uses <b>${esc(themeOf().name)}</b>. Themes, colors, fonts, Spicetify themes and more are in Customize.</p>
        <a class="pill" href="#/settings/customize">Customize</a></div>
      <p style="margin:18px 0 10px">When you go into a folder, its subfolders are</p>
      <div class="chips" style="padding:0">
        ${[["open", "Open every time"], ["remember", "How I left them"], ["closed", "Closed until I open one"]].map(([k, label]) =>
          `<button class="chip" data-subfolders="${k}" aria-pressed="${lib.subMode() === k}">${label}</button>`).join("")}
      </div>
      <label class="switch" style="margin-top:18px"><input type="checkbox" id="set-titles" ${cleaning() ? "checked" : ""}>Clean up song names</label>
      <p class="setting-sub">Leaves out YouTube's "(Official Video) [4K]" and the like. Dates, under About this song, still shows the whole name.</p>
    </section>
    ${playbackHTML(ctx.crossfade(), ctx.normalize(), ctx.autoplay(), ctx.skipSilence())}
    ${touch.settingsHTML(Object.fromEntries(touch.SWIPE_CHOICES.map((k) => [k, SWIPES[k].label || "Nothing"])))}
    ${eqHTML()}
    ${tune.soundHTML(isAppleMobile())}
    <section class="block" id="alarm-block"><h2>Alarm</h2><div id="alarm-body"><p>Loading…</p></div></section>
    <section class="block" id="tuner-block"><h2>Tune the radio</h2><p>For song radio, autoplay, smart shuffle and Recommended.</p><div class="settings-row"><button class="pill" id="tune-radio">Tune the radio</button></div></section>
    <section class="block" id="radio-block" hidden><h2>Kept out of radio</h2><div id="radio-body"></div></section>
    <section class="block" id="spotify-block">
      <h2>Spotify</h2>
      <div id="spotify-body"><p>Loading…</p></div>
    </section>
    <section class="block" id="people-block">
      <h2>Profiles, friends and concerts</h2>
      <p>Everyone who shares this Pulsar can have their own profile, and kid profiles come with limits.</p>
      <div class="settings-row"><a class="pill" href="#/profiles">Profiles</a><a class="ghost" href="#/profiles/parental">Parental controls</a><a class="ghost" href="#/friends">Friends</a><a class="ghost" href="#/concerts">Concerts</a></div>
    </section>
    <section class="block" id="folders-block">
      <h2>Music folders</h2>
      <p>Pulsar plays every song in these folders and their subfolders. One folder per line.</p>
      <textarea id="set-dirs" aria-label="Your music folders, one on each line" spellcheck="false"${lock}>${esc(st.music_dirs.join("\n"))}</textarea>
      <div class="settings-row"><button class="pill" id="save-dirs"${lock}>Save and rescan</button></div>
    </section>
    <section class="block" id="quality-block">
      <h2>Sound quality</h2>
      <p>Compatible plays on every device, iPhone included. Best quality picks the highest bitrate YouTube offers, which some iPhones can't play.</p>
      <div class="chips" style="padding:0">
        <button class="chip" data-q="compat" aria-pressed="${st.audio_quality === "compat"}"${lock}>Compatible</button>
        <button class="chip" data-q="best" aria-pressed="${st.audio_quality === "best"}"${lock}>Best quality</button>
      </div>
    </section>
    ${offline.settingsHTML()}
    <section class="block" id="youtube-block">
      <h2>YouTube sign-in</h2>
      <p>If songs won't play and YouTube says to "confirm you're not a bot", Pulsar can use a YouTube sign-in. It's optional, it stays on this PC, and it's only ever sent to YouTube.</p>
      <div class="settings-row">
        ${yts.window ? `<button class="pill" id="yt-signin"${lock}>${yts.saved ? "Sign in again" : "Sign in here"}</button>` : ""}
        <button class="ghost${yts.window ? " small" : ""}" id="yt-cookies"${lock}>Use a cookies file</button>
        <input type="file" id="yt-cookies-file" accept=".txt,text/plain" hidden>
        ${yts.saved ? `<button class="ghost small" id="yt-signout"${lock}>Sign out</button>` : ""}
      </div>
      <p class="setting-sub">${yts.window ? "Sign in here opens a small window on YouTube's sign-in page and closes by itself once you're in. If Google won't allow it there, export" : "Export"} a cookies.txt from youtube.com with a browser extension (like "Get cookies.txt LOCALLY") and pick it with Use a cookies file.</p>
      <p class="setting-sub">Or borrow the sign-in from a browser on this PC, the same way Harvest does. Firefox works best: Chrome, Edge and Brave lock their cookies on Windows.</p>
      <div class="chips" style="padding:0">
        ${[["", "Off"], ...(yts.saved ? [["pulsar", "Signed in here"]] : []), ["firefox", "Firefox"], ["chrome", "Chrome"], ["edge", "Edge"], ["brave", "Brave"]].map(([v, n]) =>
          `<button class="chip" data-cookies="${v}" aria-pressed="${(st.youtube_cookies || "") === v}"${lock}>${n}</button>`).join("")}
      </div>
    </section>
    <section class="block" id="share-block">
      <h2>Your phone and other devices</h2>
      <p>Let your phone, laptop or Stella reach this Pulsar over your Wi-Fi or Tailscale. They share one queue, and you can move the music between them.</p>
      <label class="switch"><input type="checkbox" id="set-share" ${st.share ? "checked" : ""}${lock}>Use Pulsar on other devices</label>
      ${st.share && st.listening_on === "local" ? `<p style="margin-top:12px"><b>Restart Pulsar</b> to finish turning this on.</p>` : ""}
      ${st.share && st.pair_url && st.listening_on === "shared" ? `<div class="pair">
        <img src="/api/settings/pair.svg?${Date.now()}" alt="QR code to open Pulsar on your phone">
        <div>
          <p>Scan this with your phone's camera. On iPhone, tap <b>Share</b> then <b>Add to Home Screen</b> to get the Pulsar app icon.</p>
          ${st.pair_code ? `<p>If a device asks for a code, type <b style="font:700 22px var(--display);letter-spacing:.12em;color:var(--star)">${esc(st.pair_code.slice(0, 3))} ${esc(st.pair_code.slice(3))}</b> <span style="font-size:13px">(works once, for 10 minutes)</span></p>` : ""}
          <p>Or open <code>${esc(st.pair_url)}</code></p>
          <p class="fine">To sync another PC with this one, copy this link and paste it into that PC's <b>Settings</b>, under <b>Sync with your main PC</b>.</p>
          <div class="settings-row">
            <button class="pill" id="copy-pair">Copy link</button>
            <button class="ghost small" id="new-token">Sign out other devices</button>
          </div>
        </div>
      </div>` : ""}
    </section>
    ${phone.settingsHTML()}
    ${assist.settingsHTML()}
    ${plugins.settingsHTML()}
    ${around.settingsHTML(st)}
    <section class="block" id="siri-block"><h2>Siri</h2><div id="siri-body"></div></section>
    <section class="block" id="scrobble-block"><h2>Last.fm and ListenBrainz</h2><div id="scrobble-body"></div></section>
    <section class="block" id="discord-block" hidden><h2>Discord</h2><div id="discord-body"></div></section>
    <section class="block" id="calls-block" hidden><h2>Quiet for calls</h2><div id="calls-body"></div></section>
    <section class="block" id="hotkeys-block" hidden><h2>Shortcuts everywhere</h2><div id="hotkeys-body"></div></section>
    ${watch.settingsHTML()}
    ${desk.settingsHTML()}
    ${sharein.settingsHTML()}
    ${day.settingsHTML()}
    ${meaning.settingsHTML()}
    ${syncui.sectionHTML()}
    <section class="block" id="whisper-block">
      <h2>Whisper lyrics</h2>
      <p>When no lyrics site has a song, Whisper can listen to it on this PC and write timed lyrics. Bigger models hear singing better but take longer. Your graphics card is used if it can be, otherwise the processor.</p>
      ${st.whisper_installed ? `<div class="chips" style="padding:0">
        ${[["off", "Off"], ["base", "Fast"], ["small", "Balanced"], ["medium", "Most accurate"]].map(([v, label]) =>
          `<button class="chip" data-w="${v}" aria-pressed="${st.whisper_model === v}"${lock}>${label}</button>`).join("")}
      </div>` : `<p><b>Whisper isn't installed.</b> Update Pulsar (or run install.bat again) to add it.</p>`}
    </section>
    <section class="block" id="backup-block"><h2>Backups</h2><div id="backup-body"><p>Loading…</p></div></section>
    ${safe.settingsHTML(st)}
    ${debug.settingsHTML()}
    <section class="block" id="trouble-block">
      <h2>Troubleshooting</h2>
      ${pc.troubleHTML()}
      <p>If songs won't play, Test YouTube checks each step a song goes through and shows which one breaks. YouTube changes things every few weeks; Update YouTube helpers gets the newest fixes.</p>
      <div class="settings-row"><button class="pill" id="yt-test">Test YouTube</button>
      <button class="ghost" id="yt-update"${lock}>Update YouTube helpers</button></div>
      <div id="yt-result" style="margin-top:14px"></div>
      ${st.log_file ? `<p style="margin-top:8px">Log file: <code>${esc(st.log_file)}</code></p>` : ""}
    </section>
    <section class="block only-desktop">
      <h2>Keyboard shortcuts</h2>
      <dl class="keys">
        ${[["Space", "Play or pause"], ["Ctrl + Right / Left", "Next or previous song"], ["Shift + Right / Left", "Jump 5 seconds"],
          ["Ctrl + Up / Down", "Volume"], ["Ctrl + K", "Type what you want, like \"shuffle gym\""], ["/ or Ctrl + L", "Search"], ["L", "Like the song that's playing"], ["F", "Full screen"], ["V", "The next player or lyric style (Shift + V goes back)"], ["Ctrl or Shift + Click", "Pick several songs"], ["N / P", "Next or previous song"]]
          .map(([k, what]) => `<div><dt>${k.split(" ").map((w) => (/^(\+|\/|or)$/.test(w) ? w : `<kbd>${w}</kbd>`)).join(" ")}</dt><dd>${what}</dd></div>`).join("")}
      </dl>
    </section>
    <section class="block" id="helpers-block">
      <h2>Helpers</h2>
      <div class="settings-row" style="margin-bottom:14px"><button class="ghost" id="tour-open">Show me around again</button></div>
      ${status(st.tools.deno, "YouTube unlocker (Deno) is ready", "YouTube unlocker (Deno) is missing. Reinstall Pulsar, or run: winget install DenoLand.Deno")}
      ${status(st.tools.ffmpeg, "SoundCloud converter (ffmpeg) is ready", "SoundCloud converter (ffmpeg) is missing. SoundCloud songs won't play.")}
      ${st.config_path ? `<p style="margin-top:12px">Settings file: <code>${esc(st.config_path)}</code><br>Downloads and library: <code>${esc(st.data_dir)}</code></p>` : ""}
    </section>
  </div>`;

  const save = async (body, msg) => {
    const r = await attempt(() => api("/api/settings", { method: "PUT", body }));
    if (!r) return;
    toast(r.restart_needed ? "Saved. Restart Pulsar to apply." : r.message || msg);
    ctx.go();
  };
  you.settingsList(main, arg);
  offline.wireSettings(main);
  $("#save-dirs")?.addEventListener("click", () => save({ music_dirs: $("#set-dirs").value.split("\n") }, "Saved. Scanning your folders now."));
  $$("[data-q]", main).forEach((b) => b.addEventListener("click", () => save({ audio_quality: b.dataset.q }, "Sound quality saved")));
  $$("[data-cookies]", main).forEach((b) => b.addEventListener("click", async () => {
    const v = b.dataset.cookies;
    if (v && v !== "pulsar") { // a new sign-in from a browser: warn first
      if (!(await signinWarning())) return;
      toast(`Reading your sign-in from ${b.textContent}…`);
    }
    save({ youtube_cookies: v }, v ? "YouTube sign-in is on" : "YouTube sign-in is off");
  }));
  $("#yt-signin")?.addEventListener("click", async () => {
    if (!(await signinWarning())) return;
    const r = await attempt(() => post("/api/settings/youtube-signin"));
    if (r) toast("Sign in to YouTube in the new window. It closes by itself once you're in.");
  });
  $("#yt-cookies")?.addEventListener("click", async () => {
    if (await signinWarning()) $("#yt-cookies-file").click();
  });
  $("#yt-cookies-file")?.addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    if (file.size > 2_000_000) return toast("That file is too big to be a cookies.txt.");
    const text = await file.text();
    const r = await attempt(() => api("/api/settings/youtube-cookies", { method: "PUT", body: { text } }));
    if (r) { toast(r.message); ctx.go(); }
  });
  $("#yt-signout")?.addEventListener("click", async () => {
    if (!(await confirmBox("Sign out of YouTube?", "Pulsar forgets the sign-in it saved. A browser sign-in you picked below keeps working.", "Sign out"))) return;
    if (await attempt(() => api("/api/settings/youtube-signin", { method: "DELETE" }))) { toast("Signed out of YouTube"); ctx.go(); }
  });
  $("#set-share")?.addEventListener("change", (e) => save({ share: e.target.checked }, "Saved"));
  $$("[data-w]", main).forEach((b) => b.addEventListener("click", () => save({ whisper_model: b.dataset.w }, b.dataset.w === "off" ? "Whisper lyrics are off" : "Whisper lyrics are on")));
  renderUpdates(st.editable, alive, false, st.auto_update);
  $("#set-titles", main).addEventListener("change", (e) => { setCleaning(e.target.checked); location.reload(); });
  $$("[data-subfolders]", main).forEach((b) => b.addEventListener("click", () => {
    lib.setSubMode(b.dataset.subfolders);
    $$("[data-subfolders]", main).forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
  }));
  $("#yt-test")?.addEventListener("click", async (e) => {
    const out = $("#yt-result");
    e.target.disabled = true;
    out.innerHTML = `<p>Testing… this takes up to a minute.</p>`;
    const r = await attempt(() => post("/api/diagnostics/youtube"));
    e.target.disabled = false;
    if (!r || !$("#yt-result")) return;
    out.innerHTML = r.steps.map((s) => `<div class="status-line ${s.ok || s.fallback_ok ? "ok" : "bad"}" style="align-items:flex-start;margin-bottom:8px">
        <svg style="margin-top:3px"><use href="#${s.ok || s.fallback_ok ? "i-check" : "i-x"}"/></svg>
        <div><b style="color:var(--star)">${esc(s.name)}</b> <span style="font-size:12px">${(s.ms / 1000).toFixed(1)}s</span><br>
        <span style="white-space:pre-wrap;font-size:13px">${esc(s.detail)}</span></div></div>`).join("")
      + `<p><b>${r.ok ? "YouTube works. Songs should play now." : "Something's broken. Screenshot this and send it to Claude."}</b></p>`;
  });
  $("#yt-update")?.addEventListener("click", async (e) => {
    e.target.disabled = true;
    $("#yt-result").innerHTML = `<p>Updating yt-dlp and ytmusicapi… up to a couple of minutes.</p>`;
    const r = await attempt(() => post("/api/diagnostics/update-helpers"));
    e.target.disabled = false;
    if (!r || !$("#yt-result")) return;
    const what = Object.entries(r.changed).map(([k, v]) => `${k} ${v}`).join(", ");
    $("#yt-result").innerHTML = `<p>${what ? `Updated ${esc(what)}.` : "Already on the newest versions."}${r.will_restart ? " Restarting Pulsar…" : r.restart_needed ? " Restart Pulsar to use them." : ""}</p>`;
    if (r.will_restart) setTimeout(() => location.reload(), 8000);
  });
  wirePlayback(main);
  touch.wireSettings(main);
  wireEq(main);
  tune.wireSound(main);
  watch.wireSettings(main);
  desk.wireSettings(main, alive);
  $("#tune-radio", main)?.addEventListener("click", mood.tuneRadio);
  renderAlarm(alive);
  around.wireSettings(main, st, alive);
  phone.wireSettings(alive);
  assist.wireSettings(alive);
  plugins.wireSettings(alive);
  pc.wireTrouble();
  debug.wireSettings();
  pc.drawBackups();
  safe.wireSettings(main);
  pc.drawPc();
  scrobbleBlock();
  pc.drawSiri(st);
  sharein.draw(st); day.drawHome(); meaning.drawKey();
  $("#tour-open")?.addEventListener("click", () => tour.open());
  renderRadioHidden(alive);
  renderSpotify(st.editable, alive);
  syncui.wire(alive);
  $("#copy-pair")?.addEventListener("click", () => copyText(st.pair_url, "Link copied. Paste it on your other PC."));
  $("#new-token")?.addEventListener("click", async () => {
    if (!await confirmBox("Sign out other devices?", "Every phone and browser will need to scan the new QR code. This computer stays signed in.", "Sign them out")) return;
    save({ new_token: true }, "Other devices are signed out. Scan the new code to reconnect.");
  });
};

// ---------- playback (crossfade) ----------
// A player setting, like shuffle: any device can change it, and it works on whichever one plays.
const DEFAULT_CROSSFADE = 6;
const NORMALIZE_HELP = {
  off: "Every song plays as loud as it was made.",
  quiet: "Turns everything down to a softer level. Good for background music and late nights.",
  normal: "Every song plays at about the same volume, so you don't have to reach for the volume between songs.",
  loud: "Like Normal, but louder overall. Quiet songs come up only as far as they can without crackling.",
};
const isAppleMobile = () => /iP(hone|ad|od)/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);

function playbackHTML(cf, normalize = "normal", autoplay = true, silence = false) {
  const on = cf > 0, secs = on ? cf : DEFAULT_CROSSFADE;
  return `<section class="block" id="playback-block">
      <h2>Playback</h2>
      <p style="margin-bottom:10px"><b style="color:var(--star)">Autoplay.</b> When your queue runs out, keep going with similar songs. Songs you keep out of radio stay out of this too.</p>
      <label class="switch" style="margin-bottom:22px"><input type="checkbox" id="set-autoplay" ${autoplay ? "checked" : ""}>Autoplay similar songs</label>
      <p style="margin-bottom:10px"><b style="color:var(--star)">Skip silence.</b> Jumps over the quiet gaps some songs have at the start and the end. Pulsar has to have looked at a song once, so a song's first play may still have them. In podcasts and audiobooks it hurries through the pauses too, when a PC or Android phone plays them.</p>
      <label class="switch" style="margin-bottom:22px"><input type="checkbox" id="set-silence" ${silence ? "checked" : ""}>Skip silence</label>
      <p style="margin-bottom:10px"><b style="color:var(--star)">Fade when you pause.</b> Pausing and playing fades for half a second, not a hard cut. On this device only. iPhones don't let an app do this.</p>
      <label class="switch" style="margin-bottom:22px"><input type="checkbox" id="set-softpause" ${softPause() ? "checked" : ""}>Fade when you pause</label>
      <p style="margin-bottom:10px"><b style="color:var(--star)">Private session.</b> While it's on, what you play isn't added to Recents or your stats. It turns off when Pulsar restarts.</p>
      <label class="switch" style="margin-bottom:22px"><input type="checkbox" data-private ${ctx.isPrivate() ? "checked" : ""}>Private session</label>
      <p style="margin-bottom:10px"><b style="color:var(--star)">Even out volume.</b> YouTube, SoundCloud and your own files are all mixed at different volumes. Pulsar measures each song once and turns it up or down to match the rest. One setting for every device; it works on whichever one plays, except iPhones and iPads.</p>
      <div class="chips" style="padding:0">
        ${Object.entries(LEVEL_NAMES).map(([k, label]) => `<button class="chip" data-normalize="${k}" aria-pressed="${normalize === k}">${label}</button>`).join("")}
      </div>
      <p class="normalize-help" style="margin:10px 0 22px;font-size:13px">${NORMALIZE_HELP[normalize] || ""}</p>
      <p><b style="color:var(--star)">Crossfade.</b> Songs follow each other with no gap. Turn on crossfade to fade each song into the next one instead. It works on whichever device is playing, except iPhones and iPads (Safari can't fade) and songs playing in the Spotify app.</p>
      <label class="switch"><input type="checkbox" id="set-smart-fade" ${ctx.smartFade() ? "checked" : ""}>Smart crossfade</label>
      <p class="setting-sub">Listens to how each song ends and the next one starts. Quiet endings blend for as long as they last, hard endings go straight on, and albums play the way they were made. It's used instead of a set length.</p>
      <label class="switch"><input type="checkbox" id="set-crossfade" ${on ? "checked" : ""}>Crossfade songs, always the same length</label>
      <div class="settings-row crossfade-row"${on ? "" : " hidden"}>
        <input type="range" id="crossfade-secs" min="1" max="${CROSSFADE_MAX}" step="1" value="${secs}" aria-label="Crossfade length" style="--fill:${((secs - 1) / (CROSSFADE_MAX - 1)) * 100}%">
        <span class="crossfade-secs">${crossfadeWords(secs)}</span>
      </div>
    </section>`;
}

function wirePlayback(main) {
  $("[data-private]", main)?.addEventListener("change", (e) => you.setPrivate(e.target.checked));
  $("#set-autoplay", main)?.addEventListener("change", async (e) => {
    const on = e.target.checked;
    if (await attempt(() => post("/api/player/autoplay", { on }))) toast(on ? "Autoplay on" : "Autoplay off. The music stops when the queue ends.");
    else e.target.checked = !on;
  });
  $("#set-softpause", main)?.addEventListener("change", (e) => { localStorage.setItem("pulsar.softpause", e.target.checked ? "on" : "off"); toast(e.target.checked ? "Pausing fades out" : "Pausing stops right away"); });
  $("#set-silence", main)?.addEventListener("change", async (e) => {
    const on = e.target.checked;
    if (await attempt(() => post("/api/player/skip-silence", { on }))) toast(on ? "Skipping silence" : "Songs play with their silence again");
    else e.target.checked = !on;
  });
  $$("[data-normalize]", main).forEach((b) => b.addEventListener("click", async () => {
    const level = b.dataset.normalize;
    const r = await attempt(() => post("/api/player/normalize", { level }));
    if (!r) return;
    $$("[data-normalize]", main).forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    const help = $(".normalize-help", main);
    if (help) help.textContent = NORMALIZE_HELP[r.normalize] || "";
    toast(r.normalize === "off" ? "Volume isn't evened out anymore" : `Even out volume: ${LEVEL_NAMES[r.normalize]}`);
  }));
  $("#set-smart-fade", main)?.addEventListener("change", async (e) => {
    const on = e.target.checked;
    if (await attempt(() => post("/api/player/smart-fade", { on }))) toast(on ? "Smart crossfade on" : "Smart crossfade off");
    else e.target.checked = !on;
  });
  const box = $("#set-crossfade", main), slider = $("#crossfade-secs", main), label = $(".crossfade-secs", main);
  if (!box) return;
  const send = async (seconds) => {
    const r = await attempt(() => post("/api/player/crossfade", { seconds }));
    if (!r) return;
    toast(r.crossfade > 0 ? `Crossfade: ${crossfadeWords(r.crossfade)}` : "Crossfade off. Songs follow each other with no gap.");
  };
  const show = () => {
    const v = Number(slider.value);
    label.textContent = crossfadeWords(v);
    slider.style.setProperty("--fill", `${((v - 1) / (CROSSFADE_MAX - 1)) * 100}%`);
  };
  box.addEventListener("change", () => {
    $(".crossfade-row", main).hidden = !box.checked;
    send(box.checked ? Number(slider.value) : 0);
  });
  slider.addEventListener("input", show);
  slider.addEventListener("change", () => { show(); if (box.checked) send(Number(slider.value)); });
}

// ---------- alarm clock ----------
const DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];  // Monday = 0, like the server

async function renderAlarm(alive) {
  const a = await api("/api/alarm").catch(() => null);
  const body = $("#alarm-body");
  if (!a || !alive() || !body) return;
  const lists = (store.summary.playlists ?? []).filter((p) => p.count !== 0);
  const next = a.next ? new Date(a.next).toLocaleString(undefined, { weekday: "long", hour: "numeric", minute: "2-digit" }) : null;
  body.innerHTML = `<p>Wake up to your music. At the time you pick, Pulsar plays your songs shuffled on the device that's the speaker, starting quiet and getting louder. Your PC has to be on with Pulsar open (closing the window keeps it running in the tray).</p>
    <label class="switch"><input type="checkbox" id="alarm-on" ${a.on ? "checked" : ""}>Alarm</label>
    <div class="alarm-grid">
      <label>Time <input type="time" id="alarm-time" value="${esc(a.time)}"></label>
      <label>Play <select id="alarm-source">
        <option value="liked"${a.source === "liked" ? " selected" : ""}>Liked Songs</option>
        ${lists.map((p) => `<option value="playlist:${esc(p.id)}"${a.source === `playlist:${p.id}` ? " selected" : ""}>${esc(p.name)}</option>`).join("")}
      </select></label>
      <label>Gets louder over <select id="alarm-rise">
        ${[[0, "Starts at full volume"], [1, "1 minute"], [2, "2 minutes"], [5, "5 minutes"], [10, "10 minutes"]].map(([v, l]) => `<option value="${v}"${Number(a.rise_minutes) === v ? " selected" : ""}>${l}</option>`).join("")}
      </select></label>
      <label>Up to <input type="range" id="alarm-volume" min="0.05" max="1" step="0.05" value="${a.volume}" aria-label="Alarm volume" style="--fill:${a.volume * 100}%"></label>
    </div>
    <div class="chips alarm-days" style="padding:4px 0 0">${DAY_NAMES.map((d, i) => `<button class="chip" data-day="${i}" aria-pressed="${a.days.includes(i)}">${d}</button>`).join("")}</div>
    <details class="alarm-more"${Object.keys(a.by_day).length ? " open" : ""}><summary>Different music each day</summary>
      <div class="alarm-grid">${DAY_NAMES.map((d, i) => `<label>${d} <select data-by="${i}"><option value="">The same</option><option value="liked"${a.by_day[i] === "liked" ? " selected" : ""}>Liked Songs</option>
        ${lists.map((p) => `<option value="playlist:${esc(p.id)}"${a.by_day[i] === `playlist:${p.id}` ? " selected" : ""}>${esc(p.name)}</option>`).join("")}</select></label>`).join("")}</div></details>
    <label class="alarm-snooze">Snooze for <select id="alarm-snooze">${[5, 9, 10, 15, 20, 30].map((m) => `<option value="${m}"${a.snooze_minutes === m ? " selected" : ""}>${m} minutes</option>`).join("")}</select></label>
    <label class="switch"><input type="checkbox" id="alarm-light" ${a.light ? "checked" : ""}>Wake-up light</label>
    <p class="setting-sub">Your Philips Hue lights go from a dim red to daylight over the 20 minutes before the alarm. Connect them under Apps and devices.</p>
    <label class="switch"><input type="checkbox" id="alarm-show" ${a.show ? "checked" : ""}>Morning show</label>
    <p class="setting-sub">Between the first songs, the DJ's voice tells you the weather, what's in your calendar and what came out. Set up both on <a href="#/day"><b>Your day</b></a>.</p>
    <p class="setting-sub">While it's going off, every device shows Snooze and I'm up.</p>
    <p class="alarm-next" style="margin:12px 0 0;font-size:13px">${a.on ? (next ? `Next alarm: <b style="color:var(--star)">${esc(next)}</b>` : "Pick at least one day.") : "The alarm is off."}${a.missed ? ` The last one couldn't go off, because this PC was asleep.` : ""}</p>
    <div class="settings-row"><button class="ghost small" id="alarm-try">Try it now</button><button class="ghost small" id="alarm-stand">Nightstand clock</button></div>`;
  const save = async (changes, msg) => {
    const r = await attempt(() => api("/api/alarm", { method: "PUT", body: changes }));
    if (!r) return;
    if (msg) toast(msg);
    renderAlarm(alive);
  };
  $("#alarm-on").addEventListener("change", (e) => save({ on: e.target.checked }, e.target.checked ? `Alarm set for ${$("#alarm-time").value}` : "Alarm off"));
  $("#alarm-time").addEventListener("change", (e) => e.target.value && save({ time: e.target.value }, `Alarm time: ${e.target.value}`));
  $("#alarm-source").addEventListener("change", (e) => save({ source: e.target.value }));
  $("#alarm-rise").addEventListener("change", (e) => save({ rise_minutes: Number(e.target.value) }));
  const vol = $("#alarm-volume");
  vol.addEventListener("input", () => vol.style.setProperty("--fill", `${vol.value * 100}%`));
  vol.addEventListener("change", () => save({ volume: Number(vol.value) }));
  $$("[data-day]", body).forEach((b) => b.addEventListener("click", () => {
    const d = Number(b.dataset.day);
    const days = a.days.includes(d) ? a.days.filter((x) => x !== d) : [...a.days, d];
    save({ days: days.sort() });
  }));
  $$("[data-by]", body).forEach((s) => s.addEventListener("change", () => save({ by_day: Object.fromEntries($$("[data-by]", body).filter((x) => x.value).map((x) => [x.dataset.by, x.value])) })));
  $("#alarm-light").addEventListener("change", (e) => save({ light: e.target.checked }, e.target.checked ? "Your lights come up before the alarm" : "Wake-up light off"));
  $("#alarm-show").addEventListener("change", (e) => save({ show: e.target.checked }, e.target.checked ? "Your alarm comes with a morning show" : "Just the music"));
  $("#alarm-stand").addEventListener("click", calm.nightstand);
  $("#alarm-snooze").addEventListener("change", (e) => save({ snooze_minutes: Number(e.target.value) }));
  $("#alarm-try").addEventListener("click", async () => {
    if (await attempt(() => post("/api/alarm/try"))) toast("This is what your alarm sounds like. Pause when you've heard enough.");
  });
}

// ---------- songs and artists kept out of radio ----------
async function renderRadioHidden(alive) {
  const r = await api("/api/radio-hidden").catch(() => null);
  const block = $("#radio-block"), body = $("#radio-body");
  if (!r || !alive() || !block) return;
  block.hidden = !r.hidden.length;
  body.innerHTML = `<p>Radio skips these. Add more from a song's menu: <b>Radio options</b>.</p>
    <ul class="hidden-list">${r.hidden.map((h, i) => `<li><span>${h.kind === "artist" ? "Everything by " : ""}<b>${esc(h.label)}</b></span>
      <button class="icon-btn" data-unhide="${i}" aria-label="Let radio play ${esc(h.label)} again" title="Let radio play it again"><svg><use href="#i-x"/></svg></button></li>`).join("")}</ul>`;
  $$("[data-unhide]", body).forEach((b) => b.addEventListener("click", async () => {
    const h = r.hidden[Number(b.dataset.unhide)];
    if (await attempt(() => api("/api/radio-hidden", { method: "DELETE", body: { kind: h.kind, key: h.key, label: h.label } }))) {
      toast(`Radio can play ${h.label} again`);
      renderRadioHidden(alive);
    }
  }));
}

// ---------- updates ----------
async function renderUpdates(editable, alive, refresh = false, autoUpdate = null) {
  const body = $("#update-body");
  if (!body) return;
  const u = refresh ? await attempt(() => post("/api/update/check")) : await api("/api/update").catch(() => null);
  if (u) window.dispatchEvent(new CustomEvent("pulsar:update", { detail: u }));  // the button at the top right follows along
  if (!u || !alive() || !$("#update-body")) return;
  const exe = u.mode === "exe";  // the installed app: updates come as a new Pulsar-Setup.exe from GitHub
  const version = exe ? `You're on version <b>${esc(u.version ?? "")}</b>.`
    : u.commit ? `You're on version <b>${esc(u.version ?? "")}</b> <code>${esc(u.commit)}</code>${u.commit_date ? ` from ${esc(new Date(`${u.commit_date.slice(0, 10)}T12:00`).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" }))}` : ""}.` : "";
  if (u.mode !== "git" && !exe) {
    body.innerHTML = `<p>Install Pulsar with <b>Pulsar-Setup.exe</b> from GitHub to get one-click updates.</p>`;
    return;
  }
  const checked = u.last_checked ? `Last checked ${new Date(u.last_checked * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}.` : "";
  const autoSwitch = autoUpdate === null ? "" : `<label class="switch" style="margin-top:16px"><input type="checkbox" id="auto-update" ${autoUpdate ? "checked" : ""}${editable ? "" : " disabled"}>Install updates automatically when I quit Pulsar</label>`;
  const wireAuto = () => $("#auto-update")?.addEventListener("change", async (e) => {
    const r = await attempt(() => api("/api/settings", { method: "PUT", body: { auto_update: e.target.checked } }));
    if (r) toast(e.target.checked ? "Updates will install when you quit Pulsar" : "Updates will wait for you to click Update");
  });
  if (u.behind > 0) {
    body.innerHTML = `<p>${version} <b>${exe && u.latest ? `Pulsar ${esc(u.latest)} is ready` : "An update is ready"}</b> with ${plural(u.behind, "change")}:</p>
      <ul style="color:var(--haze);margin:0 0 16px;padding-left:20px">${u.incoming.map((m) => `<li>${esc(m)}</li>`).join("")}</ul>
      <div class="settings-row"><button class="pill" id="update-now"${editable ? "" : " disabled"}>Update and restart</button></div>${autoSwitch}`;
  } else {
    body.innerHTML = `<p>${version} ${u.error ? `<br><b>Couldn't check:</b> ${esc(u.error)}` : `You're up to date. ${checked}`}</p>
      <div class="settings-row"><button class="ghost" id="update-check"${editable ? "" : " disabled"}>Check for updates</button></div>${autoSwitch}`;
  }
  if (editable) safe.versions(body, u, () => renderUpdates(editable, alive, false, autoUpdate));
  wireAuto();
  $("#update-check")?.addEventListener("click", () => {
    body.querySelector("p").insertAdjacentHTML("beforeend", " Checking…");
    renderUpdates(editable, alive, true, autoUpdate);
  });
  $("#update-now")?.addEventListener("click", async () => {
    body.innerHTML = exe ? `<p>Downloading the update…</p>` : `<p>Updating… this can take a minute if there are new packages.</p>`;
    const r = await applyUpdate();
    if (!r || !r.will_restart) return renderUpdates(editable, alive);
    body.innerHTML = exe ? `<p>Installing Pulsar ${esc(u.latest ?? "")}. It opens again by itself in a moment.</p>`
      : `<p>Updated to <code>${esc(r.commit)}</code>. Restarting Pulsar…</p>`;
  });
}

/** Install the waiting update and restart (Settings and the button at the top right both use this). */
export async function applyUpdate() {
  const r = await attempt(() => post("/api/update/apply"));
  if (!r) return null;
  if (r.will_restart) waitForRestart(r.commit);
  else toast(r.updated ? "Updated. Restart Pulsar to use the new version." : "Already up to date");
  return r;
}

function waitForRestart(commit) {
  const started = Date.now();
  const poll = async () => {
    const info = await api("/api/info").catch(() => null);
    if (info && info.commit === commit) return location.reload();
    if (Date.now() - started > 120000) return toast("Pulsar is taking a while to restart. Open it again from the Start menu.");
    setTimeout(poll, 1000);
  };
  setTimeout(poll, 2500);
}

// ---------- Connect Spotify ----------
let spotifyTimer;
async function renderSpotify(editable, alive) {
  clearTimeout(spotifyTimer);
  const body = $("#spotify-body");
  if (!body || !alive()) return;
  const s = await api("/api/spotify").catch(() => null);
  if (!s || !$("#spotify-body")) return;
  const lock = editable ? "" : " disabled";
  const when = (t) => new Date(t * 1000).toLocaleString([], { weekday: "short", hour: "numeric", minute: "2-digit" });

  if (!s.client_id_set) {
    body.innerHTML = `<p>Keep Pulsar in sync with your Spotify Liked Songs and playlists. It needs your own free Spotify developer app (Spotify requires Premium for that).</p>
      <ol>
        <li>Go to <b>developer.spotify.com/dashboard</b> and click <b>Create app</b>.</li>
        <li>Name it Pulsar, add this Redirect URI exactly: <code>${esc(s.redirect_uri)}</code>, tick <b>Web API</b>, and save.</li>
        <li>Open the app's Settings, copy the <b>Client ID</b> (not the secret), and paste it here.</li>
      </ol>
      <form class="inline-form" id="client-form"><input id="client-id" aria-label="Spotify Client ID" placeholder="Client ID" autocomplete="off" spellcheck="false"${lock}><button class="pill"${lock}>Save</button></form>`;
    $("#client-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const r = await attempt(() => api("/api/spotify/client", { method: "PUT", body: { client_id: $("#client-id").value.trim() } }));
      if (r) { toast("Client ID saved"); renderSpotify(editable, alive); }
    });
    return;
  }

  if (!s.connected) {
    body.innerHTML = `<p>Your Spotify app is set up. Connect to log in on Spotify's page; Pulsar never sees your password.</p>
      <div class="settings-row"><button class="pill" id="sp-connect"${lock}>Connect Spotify</button>
      <button class="ghost small" id="sp-change"${lock}>Change Client ID</button></div>
      <p id="sp-wait" hidden style="margin-top:14px">Finish logging in on the Spotify page that opened in your browser. <a id="sp-link" target="_blank" rel="noopener"><b>Open it again</b></a></p>`;
    $("#sp-connect")?.addEventListener("click", async () => {
      const r = await attempt(() => post("/api/spotify/connect"));
      if (!r) return;
      $("#sp-wait").hidden = false;
      $("#sp-link").href = r.url;
      const poll = async () => {
        if (!alive() || !$("#spotify-body")) return;
        const now = await api("/api/spotify").catch(() => null);
        if (now?.connected) { toast(`Connected to Spotify as ${now.user}`); return renderSpotify(editable, alive); }
        spotifyTimer = setTimeout(poll, 2000);
      };
      poll();
    });
    $("#sp-change")?.addEventListener("click", async () => {
      await attempt(() => api("/api/spotify/client", { method: "PUT", body: { client_id: "" } }));
      renderSpotify(editable, alive);
    });
    return;
  }

  const pct = s.total ? Math.round((s.done / s.total) * 100) : 0;
  const progress = s.running ? `<p>Syncing ${esc(s.phase || "")}… ${s.total ? `${s.done} of ${s.total} songs` : ""}</p><div class="progress"><i style="width:${s.total ? pct : 30}%"></i></div>` : "";
  const last = s.last_sync ? `Last synced ${when(s.last_sync)}: ${plural(s.liked, "liked song")} and ${plural(s.playlists - (s.saved_playlists || 0), "playlist")} of yours.` : "Not synced yet.";
  const missing = s.unmatched_count ? `<details style="color:var(--haze);margin-top:10px"><summary>${plural(s.unmatched_count, "song")} not found on YouTube Music</summary><ul>${s.unmatched.map((m) => `<li>${esc(m)}</li>`).join("")}</ul></details>` : "";
  const hiccups = s.search_errors ? `<p style="margin-top:10px">${plural(s.search_errors, "song")} couldn't be checked because YouTube Music didn't answer. They'll be tried again on the next sync.</p>` : "";
  const unreadable = s.unreadable.length ? `<p style="margin-top:10px">Couldn't read: ${esc(s.unreadable.join(", "))}. Spotify keeps some of its own mixes private.</p>` : "";
  const backlog = s.backlog ? `<p style="margin-top:10px">${plural(s.backlog, "playlist")} still coming over. Pulsar brings 100 at a time, every 10 minutes, so Spotify doesn't block it.</p>` : "";
  const saved = s.saved_playlists ? `<p style="margin-top:10px">${plural(s.saved_playlists, "playlist")} you saved from other people ${s.saved_playlists === 1 ? "is" : "are"} grouped in <a href="#/saved"><b>Saved playlists</b></a>. Their songs load the first time you open one.</p>` : "";
  const folders = s.folders != null ? `<p style="margin-top:10px">${plural(s.folders, "folder")} brought over from the Spotify app on this PC.</p>`
    : s.folders_note ? `<p style="margin-top:10px">${esc(s.folders_note)}</p>` : "";
  const pb = s.playback || {};
  const playback = `<div style="margin-top:18px">
      <label class="switch"><input type="checkbox" id="sp-play"${pb.enabled ? " checked" : ""}${lock}>Play through Spotify</label>
      <p style="margin-top:6px;color:var(--haze)">Songs that came from your Spotify library play in the Spotify app (real Spotify audio), with Pulsar as the remote. Everything else still plays in Pulsar. The Spotify app needs to be open.</p>
      ${pb.enabled && !pb.can_control ? `<p style="margin-top:8px"><b>One more step:</b> Spotify needs to give Pulsar permission to control playback. <button class="pill small" id="sp-reauth"${lock}>Reconnect Spotify</button></p>` : ""}
      ${pb.active && pb.device ? `<p style="margin-top:8px;color:var(--haze)">Using ${esc(pb.device)}.</p>` : ""}
      ${pb.note ? `<p style="margin-top:8px">Last time: ${esc(pb.note)} That song played in Pulsar instead.</p>` : ""}
    </div>`;
  body.innerHTML = `<p>Connected as <b>${esc(s.user || "you")}</b>. Pulsar checks Spotify every 30 minutes. Synced playlists say <b>From Spotify</b> in Your Library; change them in Spotify, or make a copy to edit here.</p>
    ${progress}
    ${s.error ? `<p><b>Last sync had a problem:</b> ${esc(s.error)}</p>` : s.running ? "" : `<p>${last}</p>`}
    ${backlog}${saved}${folders}${missing}${hiccups}${unreadable}${playback}
    <div class="settings-row" style="margin-top:14px"><button class="pill" id="sp-sync"${s.running ? " disabled" : ""}>Sync now</button>
    ${s.unmatched_count && !s.running ? `<button class="ghost small" id="sp-retry">Try missing songs again</button>` : ""}
    <button class="ghost small" id="sp-off"${lock}>Disconnect</button></div>`;
  $("#sp-sync")?.addEventListener("click", async () => { await attempt(() => post("/api/spotify/sync")); renderSpotify(editable, alive); });
  $("#sp-play")?.addEventListener("change", async (e) => {
    const r = await attempt(() => api("/api/spotify/playback", { method: "PUT", body: { enabled: e.target.checked } }));
    if (r) toast(e.target.checked ? (r.can_control ? "Spotify songs now play in the Spotify app" : "Almost: reconnect Spotify to allow playback control") : "Everything plays in Pulsar again");
    renderSpotify(editable, alive);
  });
  $("#sp-reauth")?.addEventListener("click", async () => {
    const r = await attempt(() => post("/api/spotify/connect"));
    if (r) toast("Approve it on the Spotify page that just opened, then come back here.");
    const poll = async () => {
      if (!alive() || !$("#spotify-body")) return;
      const now = await api("/api/spotify").catch(() => null);
      if (now?.playback?.can_control) { toast("Spotify playback control is on"); return renderSpotify(editable, alive); }
      spotifyTimer = setTimeout(poll, 2000);
    };
    poll();
  });
  $("#sp-retry")?.addEventListener("click", async () => {
    const r = await attempt(() => post("/api/spotify/retry"));
    if (r) toast(`Searching again for ${plural(r.forgotten, "song")}…`);
    renderSpotify(editable, alive);
  });
  $("#sp-off")?.addEventListener("click", async () => {
    if (!await confirmBox("Disconnect Spotify?", "Syncing stops. Your synced playlists stay in Pulsar as normal playlists you can edit.", "Disconnect")) return;
    await attempt(() => post("/api/spotify/disconnect"));
    store.refreshLibrary();
    renderSpotify(editable, alive);
  });
  if (s.running) {
    spotifyTimer = setTimeout(async () => {
      await renderSpotify(editable, alive);
      store.refreshLibrary();
    }, 1500);
  }
}

// ---------- lyrics ----------
let lyricsTimer = null;

PAGES.lyrics = async function lyrics(main, _, alive) {
  clearInterval(lyricsTimer);
  const t = ctx.current();
  if (!t) {
    main.innerHTML = `<div class="lyrics-page"><div class="lyrics-empty"><h2>Lyrics</h2><p>Play something and its lyrics show up here.</p></div></div>`;
    return;
  }
  const head = (note) => `<header class="lyrics-head"><a class="round-btn only-phone" data-back href="#/now" aria-label="Back"><svg><use href="#i-chev-left"/></svg></a>${coverHTML(t.cover)}<div class="meta"><b>${esc(t.title)}</b><span>${note}</span></div>
    <button class="icon-btn" data-act="lyrics-more" aria-label="Lyrics options" aria-haspopup="menu"><svg><use href="#i-more"/></svg></button></header>`;
  const wrap = (inner) => `<div class="lyrics-page">${inner}</div>`;
  main.innerHTML = wrap(head("Finding lyrics…"));

  let data;
  try {
    data = await api("/api/lyrics", { method: "POST", body: store.clean(t) });
  } catch (e) {
    if (!alive()) return;
    main.innerHTML = wrap(head(esc(t.artists.join(", "))) + `<div class="lyrics-empty"><h2>Lyrics didn't load</h2><p>${esc(e.message)}</p></div>`);
    return;
  }
  if (!alive() || ctx.current()?.id !== t.id) return;

  const sourceNote = data.source === "whisper"
    ? "Made by Whisper on this PC, so a few words may be off"
    : data.source === "lrclib" ? "Lyrics from LRCLIB" : data.source === "yours" ? "Your own lyrics" : esc(artists(t));
  const job = data.job;

  if (data.status === "synced") {
    main.innerHTML = wrap(head(sourceNote) + `<div class="lyrics" id="lyrics">${data.lines.map((l, i) =>
      l.text ? `<p class="lyric" data-i="${i}" data-t="${l.t}">${esc(l.text)}</p>` : `<p class="lyric gap" data-i="${i}" data-t="${l.t}"></p>`).join("")}</div>`);
    followAlong(main, data.lines, alive);
    meaning.wire(main, t);
    words.spell(t.id, $$(".lyric", main), data.lines.map((l) => l.text));
  } else if (data.status === "plain") {
    main.innerHTML = wrap(head(`${sourceNote}. These aren't timed.`) + `<div class="lyrics plain">${(data.plain || "").split("\n").map((l) =>
      `<p class="lyric">${esc(l) || "&nbsp;"}</p>`).join("")}</div>`);
    meaning.wire(main, t);
    words.spell(t.id, $$(".lyric", main), (data.plain || "").split("\n"));
  } else if (data.status === "instrumental") {
    main.innerHTML = wrap(head(esc(artists(t))) + `<div class="lyrics-empty"><h2>It's an instrumental</h2><p>No words in this one. Enjoy it.</p></div>`);
  } else if (job && (job.status === "queued" || job.status === "running")) {
    const pct = Math.round((job.progress || 0) * 100);
    main.innerHTML = wrap(head(esc(artists(t))) + `<div class="lyrics-empty"><h2>Whisper is listening</h2>
      <p>${esc(job.message || "Working")}${pct ? ` (${pct}%)` : ""}. Keep listening, the lyrics show up here when they're ready.</p>
      <div class="progress"><i style="width:${pct}%"></i></div></div>`);
    lyricsTimer = setTimeout(() => alive() && ctx.current()?.id === t.id && ctx.go(), 1500);
  } else {
    const failed = job?.status === "failed" ? `<p>Last try didn't work: ${esc(job.error)}</p>` : "";
    const action = data.can_generate
      ? `<button class="pill" id="make-lyrics">Make lyrics with Whisper</button>`
      : `<p>Turn on <b>Whisper lyrics</b> in <a href="#/settings"><b>Settings</b></a> and Pulsar can write them by listening to the song.</p>`;
    main.innerHTML = wrap(head(esc(artists(t))) + `<div class="lyrics-empty"><h2>No lyrics for this one yet</h2>
      <p>Nobody has added lyrics for this song.${data.can_generate ? " Whisper can listen to it on your PC and write them, with timing. It takes about a minute." : ""}</p>${failed}${action}</div>`);
    $("#make-lyrics")?.addEventListener("click", () => makeLyrics(t));
  }

  const said = data.lines?.length ? data.lines.map((l) => l.text) : (data.plain || "").split("\n").filter((l) => l.trim());
  $("[data-act=lyrics-more]", main)?.addEventListener("click", (e) => ctx.menu(e.currentTarget, [
    ...(said.length ? [
      { text: "Lyric styles", icon: "i-paint", run: () => { try { localStorage.setItem("pulsar.scene", localStorage.getItem("pulsar.scene.words") || "cine:beside"); } catch {} location.hash = "#/player"; } },
      { text: "Fill a screen with them", icon: "i-full", run: words.wall },
      ...(matchMedia("(pointer: coarse)").matches ? [] : [{ text: "Float them", icon: "i-desktop", sub: floatRows }]),
      { text: "Pick lines to keep or share", icon: "i-heart", run: () => words.pickLines(t, said, $$(".lyric", main).filter((p) => p.textContent.trim()).findIndex((p) => p.classList.contains("now")), data.lines?.map((l) => l.t)) },
      { text: "Copy the lyrics", icon: "i-link", run: () => words.copyLines(said) },
      ...(data.lines?.length ? [{ text: karaoke.on() ? "Karaoke is on" : "Karaoke", icon: "i-mic", sub: () => [{ text: "Light up each word", checked: karaoke.on(), run: () => { karaoke.set(!karaoke.on()); ctx.go(); } }, karaoke.voiceRow()] }] : []),
      words.translateRow(() => ctx.go()),
      ...meaning.rows(),
      { text: "Fix the timing", icon: "i-clock", run: () => fixTiming(t, data, said) },
      ...(words.canSpell(said) ? [{ text: words.spellingOn() ? "Hide sing-along spelling" : "Show sing-along spelling", icon: "i-mic", run: async () => { if (await words.toggleSpelling(data.lines?.length ? data.lines.map((l) => l.text) : (data.plain || "").split("\n"))) ctx.go(); } }] : []),
      { sep: true }] : []),
    ...(data.can_generate && data.source !== "whisper" ? [{ text: "Wrong lyrics? Make them with Whisper", icon: "i-mic", run: async () => {
      await attempt(() => api(`/api/lyrics/${encodeURIComponent(t.id)}`, { method: "DELETE" }));
      makeLyrics(t);
    } }] : []),
    { text: said.length ? "Change the words" : "Type or paste the words", icon: "i-note", run: () => typeWords(t, said.join("\n")) },
    { text: "Look them up again", run: async () => {
      await attempt(() => api(`/api/lyrics/${encodeURIComponent(t.id)}`, { method: "DELETE" }));
      ctx.go();
    } },
  ]));
};

async function makeLyrics(t) {
  const r = await attempt(() => post("/api/lyrics/generate", store.clean(t)));
  if (r) { toast("Whisper is listening to the song"); ctx.go(); }
}

function followAlong(main, lines, alive) {
  const box = $("#lyrics", main);
  const rows = $$(".lyric", box);
  let current = -1;
  let userScrolledAt = 0;
  const holdScroll = () => (userScrolledAt = performance.now());
  main.onwheel = main.ontouchmove = holdScroll;
  box.addEventListener("click", (e) => {
    const p = e.target.closest(".lyric");
    if (p) { ctx.seek(Number(p.dataset.t)); userScrolledAt = 0; }
  });
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const tick = () => {
    if (!alive() || !box.isConnected) return clearInterval(lyricsTimer);
    const pos = ctx.position() + 0.2; // show a line a hair early, like Spotify
    let i = -1;
    for (let k = 0; k < lines.length && lines[k].t <= pos; k++) i = k;
    if (karaoke.on() && i >= 0) karaoke.sing(rows[i], lines[i], lines[i + 1], pos);
    if (i === current) return;
    if (current >= 0) karaoke.stop(rows[current]);
    current = i;
    rows.forEach((r, k) => { r.classList.toggle("now", k === i); r.classList.toggle("past", k < i); });
    if (i >= 0 && performance.now() - userScrolledAt > 3500) {
      // Scroll only the main panel (scrollIntoView can nudge the whole window too).
      const r = rows[i].getBoundingClientRect(), m = main.getBoundingClientRect();
      main.scrollTo({ top: main.scrollTop + (r.top - m.top + r.height / 2) / zoom() - main.clientHeight / 2, behavior: reduce ? "auto" : "smooth" });
    }
  };
  lyricsTimer = setInterval(tick, 150);
  tick();
}

// ---------- search ----------
// Your own songs (liked, files, downloads, playlists) show first, then the chosen source.
const searchState = { q: "", kind: "songs", tracks: [], lib: [], libAll: false };
let searchSeq = 0;
const LIB_FIRST = 4;  // library matches shown before "Show all"

export const searchQuery = () => searchState.q;

// Called by the top bar's search box (as you type, and on Enter).
export async function search(q) {
  searchState.q = q;
  if (!location.hash.startsWith("#/search")) { location.hash = "#/search"; await new Promise((r) => setTimeout(r, 0)); }
  if (!q) { searchState.tracks = []; searchState.lib = []; return render(["search"]); }
  if (!$("#search-results")) await render(["search"]);
  return runSearch();
}

async function runSearch() {
  const q = searchState.q;
  if (!q || !$("#search-results")) return;
  const seq = ++searchSeq;
  const sameQuery = searchState.libFor === q;
  searchState.libAll = sameQuery && searchState.libAll;
  if (!sameQuery) searchState.lib = [];
  searchLayout();
  showLibrary();
  $("#search-web").innerHTML = skeletonHTML(6);
  // Your library answers from this PC (fast, works offline), so it lands first.
  api(`/api/library/search?q=${encodeURIComponent(q)}`).then((d) => {
    if (seq !== searchSeq || !$("#search-lib")) return;
    searchState.lib = store.absorb(d.tracks);
    searchState.libFor = q;
    showLibrary();
  }).catch(() => {});
  words.searchLines($("#search-words"), q, { TrackList, still: () => seq === searchSeq && !!$("#search-words") }).then(webHeading);
  const data = await attempt(() => api(`/api/search?q=${encodeURIComponent(q)}&kind=${searchState.kind}`));
  if (seq !== searchSeq || !$("#search-web")) return;
  searchState.tracks = store.absorb(data?.tracks ?? []);
  if (!data) {
    $("#search-web").innerHTML = `<p class="empty">Search didn't go through. Try again in a moment.${searchState.lib.length ? " Your own songs above still play." : ""}</p>`;
    return;
  }
  showWeb();
}

const searchSources = () => ({ songs: "YouTube Music", videos: "YouTube", soundcloud: "SoundCloud" }[searchState.kind] ?? plugins.nameOf(searchState.kind));

function searchLayout() {
  const box = $("#search-results");
  if (!box || $("#search-web", box)) return;
  box.innerHTML = `<section class="search-lib" id="search-lib" aria-label="In your library" hidden></section><section class="search-lib" id="search-words" aria-label="Lyrics" hidden></section><section id="search-web"></section>`;
  mounted = mounted.filter((m) => m.el.isConnected);
}

function showResults() {
  searchLayout();
  showLibrary();
  showWeb();
}

// The source gets its own heading only when something of yours is showing above it.
function webHeading() {
  const head = $("#search-web .shelf-title"), words = $("#search-words");
  if (head) head.hidden = !searchState.lib.length && !(words?.childElementCount && !words.hidden);
}

function showLibrary() {
  const sec = $("#search-lib");
  if (!sec) return;
  const hits = searchState.lib;
  sec.hidden = !hits.length;
  webHeading();
  if (!hits.length) { sec.innerHTML = ""; mounted = mounted.filter((m) => m.el.isConnected); return; }
  const more = hits.length > LIB_FIRST;
  sec.innerHTML = `<div class="search-head"><h2 class="shelf-title">In your library</h2>${more
    ? `<button class="ghost small" data-lib-more>${searchState.libAll ? "Show less" : `Show all ${hits.length}`}</button>` : ""}</div><div></div>`;
  mounted = mounted.filter((m) => m.el.isConnected);
  new TrackList(sec.lastElementChild, searchState.libAll ? hits : hits.slice(0, LIB_FIRST), { onPlay: () => rememberSearch(searchState.q) });
  $("[data-lib-more]", sec)?.addEventListener("click", () => { searchState.libAll = !searchState.libAll; showLibrary(); });
}

function showWeb() {
  const sec = $("#search-web");
  if (!sec) return;
  sec.innerHTML = `<h2 class="shelf-title">On ${searchSources()}</h2><div></div>`;
  webHeading();
  mounted = mounted.filter((m) => m.el.isConnected);
  new TrackList(sec.lastElementChild, searchState.tracks, {
    onPlay: () => rememberSearch(searchState.q),
    empty: `Nothing on ${searchSources()} for "${esc(searchState.q)}". Try fewer words or another source.`,
  });
}

// ---------- the Search page before you type: recent searches and genres ----------
const RECENT_KEY = "pulsar.searches", RECENT_PLAYS = 6;
const recentSearches = () => { try { return JSON.parse(localStorage.getItem(RECENT_KEY) || "[]"); } catch { return []; } };
const keepSearches = (list) => { try { localStorage.setItem(RECENT_KEY, JSON.stringify(list.slice(0, 12))); } catch {} };

/** Remember a search once it was useful: you pressed Enter or played something from it. */
export function rememberSearch(q) {
  if (q) keepSearches([q, ...recentSearches().filter((x) => x.toLowerCase() !== q.toLowerCase())]);
}

function drawRecentSearches() {
  const box = $("#recent-searches"), list = recentSearches();
  if (!box) return;
  box.innerHTML = list.length ? `<h2 class="shelf-title">Recent searches <button class="shelf-more" data-clear>Clear</button></h2>
    <div class="recents">${list.map((q, i) => `<span class="chip"><button data-i="${i}">${esc(q)}</button><button class="recent-x" data-x="${i}" aria-label="Forget ${esc(q)}"><svg><use href="#i-x"/></svg></button></span>`).join("")}</div>` : "";
  box.onclick = (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.hasAttribute("data-clear")) keepSearches([]);
    else if (b.dataset.x) keepSearches(list.filter((_, i) => i !== Number(b.dataset.x)));
    else { const q = list[Number(b.dataset.i)]; $("#search-input").value = q; return search(q); }
    drawRecentSearches();
  };
}

/** The songs you played last, under your searches. */
async function drawRecentPlays(alive) {
  const r = await api(`/api/recent?limit=${RECENT_PLAYS}`).catch(() => null), box = $("#recent-plays");
  if (!r?.tracks.length || !alive() || !box) return;
  $("#search-help").hidden = true;  // you know your way around
  box.innerHTML = `<h2 class="shelf-title">Recently played <a class="shelf-more" href="#/history">Show all</a></h2><div></div>`;
  new TrackList(box.lastElementChild, store.absorb(r.tracks));
}

async function drawGenres(alive) {
  const r = await api("/api/browse").catch(() => null);  // offline: the page is fine without it
  const box = $("#genres");
  if (!r || !alive() || !box) return;
  box.innerHTML = r.sections.map((s) => `<h2 class="shelf-title">${esc(s.title)}</h2><div class="genres">${s.items.map((g) => {
    const hue = [...g.title].reduce((n, c) => (n * 31 + c.charCodeAt(0)) % 360, 7);  // the same color every time
    return `<a class="genre" href="#/genre/${encodeURIComponent(g.id)}" style="--hue:${hue}">${esc(g.title)}</a>`;
  }).join("")}</div>`).join("");
}

// ---------- pieces only some designs use (shell.js) ----------
// YouTube Music: moods as chips across the top of Home.
async function drawMoods(main, alive) {
  const box = $(".moods", main);
  const r = box && await api("/api/browse").catch(() => null);
  if (!r?.sections[0] || !alive()) return;
  box.innerHTML = r.sections[0].items.slice(0, 14).map((g) => `<a class="chip" href="#/genre/${encodeURIComponent(g.id)}">${esc(g.title)}</a>`).join("");
}

// Deezer's Flow: one button for a mix made for right now (autoplay carries it on), and the
// other mixes beside it as colored circles.
async function flow(main, alive) {
  const box = $(".flow", main);
  const { mixes } = await api("/api/mixes").catch(() => ({ mixes: [] }));
  if (!alive()) return;
  const daily = mixes.find((m) => m.id.startsWith("daily")) ?? mixes[0];
  $(".flow-main", box).addEventListener("click", () => (daily ? playCollection({ ...daily, type: "mix" }) : toast("Play some music first. Flow learns from what you play.")));
  $(".flow-moods", box).innerHTML = mixes.filter((m) => m !== daily).slice(0, 8).map((m, i) => `<button data-i="${i}" style="--hue:${(i * 47 + 300) % 360}"><i></i><span>${esc(m.title)}</span></button>`).join("");
  $(".flow-moods", box).addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (b) playCollection({ ...mixes.filter((m) => m !== daily)[Number(b.dataset.i)], type: "mix" });
  });
}

// SoundCloud: your likes and what you played, down the right side of Home.
async function homeSide(main, recent, alive) {
  const { tracks: likes } = await api("/api/likes").catch(() => ({ tracks: [] }));
  if (!alive()) return;
  store.absorb(likes);
  const lists = [["Likes", "#/liked", plural(likes.length, "like"), likes.slice(0, 4)], ["Listening history", "#/history", "Listening history", recent.slice(0, 4)]].filter((l) => l[3].length);
  if (!lists.length) return;
  const side = document.createElement("aside");
  side.className = "home-side";
  side.innerHTML = lists.map(([, href, title, tracks], n) => `<section><h2><span>${esc(title)}</span><a href="${href}">View all</a></h2>${tracks.map((t, i) => `<button class="side-song" data-list="${n}" data-i="${i}" aria-label="Play ${esc(t.title)}">
    ${t.cover ? `<img class="thumb" ${pic(t.cover)} alt="" loading="lazy">` : `<span class="thumb blank"><svg><use href="#i-pulsar"/></svg></span>`}
    <span class="r-main"><span class="r-sub"><span>${esc(artists(t))}</span></span><span class="r-title">${esc(t.title)}</span></span></button>`).join("")}</section>`).join("");
  side.addEventListener("click", (e) => {
    const b = e.target.closest(".side-song");
    if (b) ctx.play(lists[b.dataset.list][3], Number(b.dataset.i));
  });
  main.classList.add("with-side");
  main.append(side);
}

let feed = null;  // the feed on screen: { box, tracks }
function drawFeed(box, tracks, why, alive) {
  feed = { box, tracks };
  box.innerHTML = tracks.map((t, i) => `<article class="feed-item" data-i="${i}">
    <button class="feed-art" data-act="play" tabindex="-1" aria-hidden="true">${coverHTML(t.cover)}</button>
    <div class="feed-body">
      <p class="feed-why">${esc(why.get(t.id))}</p>
      <div class="feed-head"><button class="play-btn" data-act="play" aria-label="Play ${esc(t.title)}"><svg><use href="#i-play"/></svg></button>
        <div class="feed-text">${t.artist_id ? `<a href="#/artist/${esc(t.artist_id)}">${esc(artists(t))}</a>` : `<span>${esc(artists(t))}</span>`}<b>${esc(t.title)}</b></div></div>
      <div class="feed-wave" data-act="wave"><canvas></canvas><span class="feed-pos" hidden></span><span class="feed-dur">${t.duration ? clock(t.duration) : ""}</span></div>
      <div class="feed-acts">
        <button class="ghost small like" data-act="like" aria-pressed="${store.liked.has(t.id)}"><svg><use href="#i-heart"/></svg>Like</button>
        <button class="ghost small" data-act="next"><svg><use href="#i-next"/></svg>Play next</button>
        <button class="ghost small" data-act="more" aria-haspopup="menu"><svg><use href="#i-more"/></svg>More</button>
      </div></div></article>`).join("");
  box.addEventListener("click", (e) => {
    const act = e.target.closest("[data-act]")?.dataset.act;
    const i = Number(e.target.closest(".feed-item")?.dataset.i), t = tracks[i];
    if (!act || !t) return;
    const isThis = ctx.currentId() === t.id;
    if (act === "like") store.toggleLike(t);
    else if (act === "next") ctx.enqueue(t, true);
    else if (act === "more") ctx.trackMenu(e.target.closest("[data-act]"), t);
    else if (act === "play") isThis ? ctx.toggle() : ctx.play(tracks, i);
    else if (act === "wave") {  // jump to where you clicked, or start the song
      if (!isThis) return ctx.play(tracks, i);
      const r = e.target.closest(".feed-wave").getBoundingClientRect();
      ctx.seek(((e.clientX - r.left) / r.width) * (t.duration || 0));
    }
  });
  mounted.push({ el: box, tracks, refresh: () => $$(".feed-item", box).forEach((el, i) => $(".like", el).setAttribute("aria-pressed", String(store.liked.has(tracks[i].id)))) });
  const redraw = () => $$(".feed-item", box).forEach((el, i) => { if (tracks[i].id !== ctx.currentId()) wave.draw($("canvas", el), wave.peaksOf(tracks[i].id)); });
  redraw();
  playing(ctx.current());
  wave.preload(tracks.map((t) => t.id)).then(() => alive() && redraw());
  window.addEventListener("resize", redraw);
  pageCleanup = () => { window.removeEventListener("resize", redraw); feed = null; };
}

/** A song started: light it up in the feed, and show its waveform once the server has read it. */
export function playing(t) {
  if (!feed) return;
  $$(".feed-item", feed.box).forEach((el, i) => {
    const on = !!t && feed.tracks[i].id === t.id;
    if (el.classList.contains("is-current") && !on) wave.draw($("canvas", el), wave.peaksOf(feed.tracks[i].id));
    el.classList.toggle("is-current", on);
    $(".feed-pos", el).hidden = !on;
  });
  if (t && feed.tracks.some((x) => x.id === t.id)) wave.load(t.id, () => ctx.currentId() === t.id);
}
export function tick(pos, dur) {
  const el = feed && $(".feed-item.is-current", feed.box);
  if (!el) return;
  wave.draw($("canvas", el), wave.peaksOf(ctx.currentId()), dur ? pos / dur : 0);
  $(".feed-pos", el).textContent = clock(pos);
  $(".play-btn use", el).setAttribute("href", ctx.isPlaying() ? "#i-pause" : "#i-play");
}

// ---------- songs that would fit, under your own playlists ----------
async function suggestFor(main, id, list, alive) {
  const box = document.createElement("section");
  box.className = "suggest";
  main.append(box);
  const load = async () => {
    const r = await api(`/api/playlists/${id}/suggestions`).catch(() => null);
    if (!alive() || !r?.tracks.length) return;
    const left = store.absorb(r.tracks);
    const draw = () => {
      if (!left.length) return load();
      box.innerHTML = `<div class="search-head"><div><h2 class="shelf-title">Recommended</h2><p class="fine">Songs that go with what's in this playlist</p></div><button class="ghost small" data-more>Refresh</button></div>
        ${left.map((t, i) => `<div class="suggest-row" data-i="${i}">
          <button class="suggest-song" data-play aria-label="Play ${esc(t.title)}">${t.cover ? `<img class="thumb" ${pic(t.cover)} alt="" loading="lazy">` : `<span class="thumb blank"><svg><use href="#i-pulsar"/></svg></span>`}
            <span class="r-main"><span class="r-title">${esc(t.title)}</span><span class="r-sub"><span>${esc(artists(t))}</span></span></span></button>
          <button class="ghost small" data-add aria-label="Add ${esc(t.title)}">Add</button></div>`).join("")}`;
    };
    box.onclick = async (e) => {
      if (e.target.closest("[data-more]")) return load();
      const i = Number(e.target.closest(".suggest-row")?.dataset.i);
      if (!(i >= 0)) return;
      if (e.target.closest("[data-play]")) return ctx.play(left, i);
      if (!e.target.closest("[data-add]")) return;
      const t = left[i];
      if (!(await store.addToPlaylist(id, [t])) || !alive()) return;
      left.splice(left.indexOf(t), 1);
      list.all.push({ ...t, added_at: Date.now() / 1000 });
      list.setView(list.view ?? { q: "", sort: "custom", desc: false });
      draw();
    };
    draw();
  };
  load();
}

// ---------- links & imports ----------
export async function openLink(url, save = true) {
  toast("Opening link…");
  const r = await attempt(() => post("/api/import/link", { url, save }));
  if (!r) return;
  if (r.kind === "tracks") {
    store.absorb(r.tracks);
    ctx.play(r.tracks, 0);
    toast(r.tracks.length === 1 ? `Playing ${r.tracks[0].title}` : `Playing ${plural(r.tracks.length, "song")}`);
  } else if (r.kind === "playlist") {
    await store.refreshLibrary();
    location.hash = `#/playlist/${r.id}`;
    toast(`Saved to Your Library with ${plural(r.count, "song")}`);
  } else if (r.kind === "album" || r.kind === "artist") {
    location.hash = `#/${r.kind}/${r.id}`;
  } else if (r.kind === "job") {
    toast(`Matching ${plural(r.job.total, "song")}…`);
    location.hash = "#/import";
  }
}

async function upload(files) {
  if (!files.length) return;
  const form = new FormData();
  files.forEach((f) => form.append("files", f, f.name));
  form.append("platform", platforms.pickedApp());
  toast("Reading your files…");
  const r = await attempt(() => api("/api/import/spotify-export", { method: "POST", form }));
  if (r) toast(`Found ${plural(r.liked, "liked song")} and ${plural(r.playlists, "playlist")}. Matching them now.`);
}

let jobTimer;
async function pollJobs(alive) {
  clearTimeout(jobTimer);
  if (!alive()) return;
  const data = await api("/api/import/jobs").catch(() => null);
  const el = $("#jobs");
  if (!el || !data) return;
  $("#jobs-block").hidden = !data.jobs.length;
  el.innerHTML = data.jobs.map((j) => {
    const pct = j.total ? Math.round((j.done / j.total) * 100) : 100;
    const liked = j.liked_added ? `, ${j.liked_added} added to Liked Songs` : "";
    const status = j.status === "reading" ? "Reading…"
      : j.status === "running" ? `${j.done} of ${j.total}`
      : j.status === "failed" ? `Stopped: ${esc(j.error ?? "unknown error")}`
      : j.direct ? `Done. ${plural(j.playlist_ids.length, "playlist")}${liked}`
      : `Done. Found ${j.matched} of ${j.total}${liked}`;
    const links = j.playlist_ids.length > 3 ? `<a class="ghost small" href="#/library">Open Your Library</a>`
      : j.playlist_ids.map((id) => `<a class="ghost small" href="#/playlist/${esc(id)}">Open playlist</a>`).join(" ");
    const missed = j.missed_count ? `<details><summary>${plural(j.missed_count, "song")} not found on YouTube Music</summary><ul>${j.missed.map((m) => `<li>${esc(m)}</li>`).join("")}</ul></details>` : "";
    return `<div class="job"><div class="job-top">${esc(j.label)}<span>${status}</span></div>
      <div class="progress"><i style="width:${pct}%"></i></div>${links ? `<p style="margin:6px 0">${links}</p>` : ""}${missed}</div>`;
  }).join("");
  const running = data.jobs.some((j) => j.status === "running" || j.status === "reading");
  if (data.jobs.some((j) => j.status === "done")) store.refreshLibrary();
  if (running) jobTimer = setTimeout(() => pollJobs(alive), 1200);
}

async function saveCopy(name, tracks) {
  if (!tracks.length) return;
  const r = await attempt(() => post("/api/playlists", { name, tracks: tracks.map(store.clean) }));
  if (!r) return;
  await store.refreshLibrary();
  toast(`Saved ${name} to Your Library`);
}

// ---------- Your Library sidebar ----------
export function renderLibraryList() {
  sidebar?.follow(location.hash);
  sidebar?.render();
}
