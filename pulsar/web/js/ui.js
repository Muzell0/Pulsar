// Small shared helpers: DOM, formatting, toasts, menus, dialogs, and the
// HTML for the building blocks every page uses (track rows, cards, covers).

import { ApiError, getToken, post } from "./api.js";

export const $ = (s, root = document) => root.querySelector(s);
// Customize > UI size zooms the page. Mouse positions and getBoundingClientRect() are on
// screen, while style.left/top are in the zoomed page: divide by this to go from one to the other.
export const zoom = () => parseFloat(document.documentElement.style.zoom) || 1;
export const $$ = (s, root = document) => [...root.querySelectorAll(s)];

export const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
export const artists = (t) => (t.artists?.length ? t.artists.join(", ") : "Unknown artist");
export const plural = (n, word) => `${n.toLocaleString()} ${word}${n === 1 ? "" : "s"}`;

// Covers of your own files come from Pulsar itself. On a phone those need the token too,
// and an <img> can't send headers, so it goes in the address.
export function art(url) {
  if (!url || !url.startsWith("/api/")) return url;
  const t = getToken();
  return t ? `${url}${url.includes("?") ? "&" : "?"}token=${encodeURIComponent(t)}` : url;
}

/** A picture's address inside a style: url("..."). Nothing in the address can end it early. */
export const cssUrl = (url) => `url("${String(art(url)).replace(/["\\\n\r]/g, encodeURIComponent)}")`;

// Covers come in several sizes, and the browser takes the one that fits: a 544 pixel picture in a 40 pixel
// row costs over a megabyte of memory each time.
const SIZES = [
  [/^(https:\/\/[\w-]+\.(?:googleusercontent|ggpht)\.com\/.+=)w\d+-h\d+(.*)$/, (m) => [120, 226, 360, 544].map((n) => [`${m[1]}w${n}-h${n}${m[2]}`, n])],
  [/^(https:\/\/i\d?\.sndcdn\.com\/.+-)t500x500(\.\w+.*)$/, (m) => [["large", 100], ["t300x300", 300], ["t500x500", 500]].map(([s, n]) => [m[1] + s + m[2], n])],
  [/^(https:\/\/i\.scdn\.co\/image\/ab67616d0000)(?:b273|1e02|4851)(\w+)$/, (m) => [["4851", 64], ["1e02", 300], ["b273", 640]].map(([s, n]) => [m[1] + s + m[2], n])],
  [/^(https:\/\/i\.ytimg\.com\/vi\/[\w-]+\/)hqdefault\.jpg$/, (m) => [["mqdefault", 320], ["hqdefault", 480]].map(([s, n]) => [`${m[1]}${s}.jpg`, n])],
  [/^(\/api\/cover\/[^?]+)$/, (m) => [120, 300, 600].map((n) => [`${m[1]}?s=${n}`, n])],  // your own files (covers.py)
];
export const sizesOf = (url) => { for (const [re, all] of SIZES) { const m = re.exec(url ?? ""); if (m) return all(m); } return null; };
/** The address of a cover for an <img loading="lazy">, in every size there is. */
export function pic(url) {
  const all = sizesOf(url);
  return `src="${esc(art(url))}"${all ? ` srcset="${all.map(([u, n]) => `${esc(art(u))} ${n}w`).join(", ")}" sizes="auto, 200px"` : ""}`;
}

export const skeletonHTML = (rows = 7) => `<div class="skeleton" role="status" aria-busy="true" aria-label="Loading">${"<i></i>".repeat(rows)}</div>`;

export function clock(s) {
  if (!Number.isFinite(s) || s < 0) return "0:00";
  s = Math.floor(s);
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = String(s % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${sec}` : `${m}:${sec}`;
}

export function totalTime(tracks) {
  const s = tracks.reduce((a, t) => a + (t.duration || 0), 0);
  if (!s) return "";
  const h = Math.floor(s / 3600), m = Math.round((s % 3600) / 60);
  return h ? `${h} hr ${m} min` : `${m} min`;
}

// ---------- toast ----------
// toast("Saved"), or with a button: toast("Removed from the queue", { action: "Undo", run }).
// seen: it may come while you look at something else, so its time only starts once Pulsar is in front.
// stale: () => true when it makes no sense anymore by then.
let toastTimer, unseen;
export function toast(msg, { action, run, actions = action && run ? [[action, run]] : [], seen, stale } = {}) {
  const el = $("#toast");
  el.textContent = msg;
  for (const [words, go] of actions) {
    const b = document.createElement("button");
    b.className = "toast-btn";
    b.textContent = words;
    b.addEventListener("click", () => { el.hidden = true; clearTimeout(toastTimer); go(); }, { once: true });
    el.append(b);
  }
  el.hidden = false;
  clearTimeout(toastTimer);
  if (unseen) removeEventListener("focus", unseen);
  unseen = null;
  const count = () => { toastTimer = setTimeout(() => (el.hidden = true), Math.max(actions.length ? 6500 : 3400, 1500 + 65 * String(msg).length)); };  // time to read it, and to reach Undo
  if (!seen || document.hasFocus()) return count();
  unseen = () => { unseen = null; stale?.() ? (el.hidden = true) : count(); };
  addEventListener("focus", unseen, { once: true });
}

/** Something went wrong and there's something to read or do: stays until you close it, apart from the
 *  passing toasts. Another one takes its place. actions: [["Fix it", fn], ...] */
export function notice(title, text, actions = []) {
  let el = $("#notice");
  if (!el) {
    el = Object.assign(document.createElement("div"), { id: "notice", className: "notice" });
    el.setAttribute("role", "alert");
    document.body.append(el);
  }
  el.innerHTML = `<div><b>${esc(title)}</b><p>${esc(text)}</p>${actions.length ? `<div class="notice-acts">${actions.map(([t], i) => `<button data-i="${i}">${esc(t)}</button>`).join("")}</div>` : ""}</div>
    <button class="icon-btn" data-x aria-label="Close"><svg><use href="#i-x"/></svg></button>`;
  el.hidden = false;
  el.onclick = (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    el.hidden = true;
    actions[b.dataset.i]?.[1]();
  };
}

// A "Removed from ..." message with Undo. `token` comes from the server; after the undo
// worked, `done` redraws whatever the page shows.
export function undoToast(msg, token, done) {
  if (!token) return toast(msg);
  toast(msg, {
    action: "Undo",
    run: async () => {
      if (await attempt(() => post(`/api/undo/${encodeURIComponent(token)}`))) {
        toast("Put back");
        done?.();
      }
    },
  });
}

export async function attempt(fn) {
  try {
    return await fn();
  } catch (e) {
    const said = e instanceof ApiError ? e.message : "Couldn't reach Pulsar. Is it still running?";
    said.length > 110 ? notice("That didn't work", said) : toast(said);
    return undefined;
  }
}

// ---------- menus (with one level of submenus) ----------
const menu = () => $("#menu");
let menuAnchor = null;

/** On a phone a menu is a sheet that slides up from the bottom, like the apps have. `about` puts a song on top of it. */
export function openMenu(anchor, items, at, about = null) {
  const el = menu();
  const sheet = matchMedia("(max-width: 720px)").matches;
  el.classList.toggle("sheet", sheet);
  el.style.translate = "";
  el.scrollTop = 0;
  menuAnchor = anchor;
  const anyIcon = items.some((it) => it.icon);  // then every row leaves room for one, so the words line up
  el.innerHTML = (sheet && about ? `<header>${coverHTML(about.cover)}<span><b>${esc(about.title)}</b><small>${esc(artists(about))}</small></span></header>` : "") + items.map((it, i) => {
    if (it.sep) return "<hr>";
    if (it.label) return `<p>${esc(it.label)}</p>`;
    const role = it.checked !== undefined ? "menuitemradio" : "menuitem";
    const checked = it.checked !== undefined ? ` aria-checked="${it.checked}"` : "";
    const icon = it.icon ? `<svg><use href="#${it.icon}"/></svg>` : anyIcon ? "<svg></svg>" : "";
    return `<button role="${role}" data-i="${i}"${checked} class="${it.cls ?? ""}">${icon}<span>${esc(it.text)}</span></button>`;
  }).join("");
  el.hidden = false;
  if (sheet) el.style.left = el.style.top = "";
  else {
  const z = zoom();
  const box = at ?? anchor.getBoundingClientRect();
  const r = { x: box.x / z, y: box.y / z, top: box.top / z, right: box.right / z, bottom: box.bottom / z };
  const vw = innerWidth / z, vh = innerHeight / z;
  const mw = el.offsetWidth, mh = el.offsetHeight;
  const left = at ? r.x : r.right - mw;
  const top = at ? r.y : r.bottom + 6;
  el.style.left = `${Math.max(8, Math.min(vw - mw - 8, left))}px`;
  el.style.top = `${top + mh + 8 > vh ? Math.max(8, (at ? r.y : r.top) - mh - 6) : top}px`;
  }
  el.onclick = (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    const it = items[Number(b.dataset.i)];
    if (it.sub) return openMenu(anchor, [{ text: "Back", cls: "back", sub: null, icon: "i-chev-left", run: () => openMenu(anchor, items, at, about) }, { sep: true }, ...it.sub()], at, about);
    closeMenu();
    it.run?.();
  };
  $("button", el)?.focus({ preventScroll: true });
}

export function closeMenu() {
  menu().hidden = true;
  menuAnchor = null;
}

document.addEventListener("pointerdown", (e) => {
  const el = menu();
  if (!el.hidden && !el.contains(e.target) && !(menuAnchor && !el.classList.contains("sheet") && menuAnchor.contains?.(e.target))) {
    closeMenu();
    if (el.classList.contains("sheet")) {  // the tap that puts the sheet away does nothing else
      const eat = (c) => { c.preventDefault(); c.stopPropagation(); };
      addEventListener("click", eat, { capture: true, once: true });
      setTimeout(() => removeEventListener("click", eat, { capture: true }), 500);
    }
  }
});

// Drag a sheet down to put it away.
{
  let from = null, by = 0;
  document.addEventListener("touchstart", (e) => { const el = e.target.closest?.("#menu.sheet"); from = el && el.scrollTop <= 0 ? e.touches[0].clientY : null; by = 0; }, { passive: true });
  document.addEventListener("touchmove", (e) => {
    if (from === null) return;
    by = Math.max(0, e.touches[0].clientY - from);
    if (menu().scrollTop > 0) { from = null; by = 0; }
    if (by) e.preventDefault();
    menu().style.transition = "none";
    menu().style.translate = `0 ${by}px`;
  }, { passive: false });
  const drop = () => {
    if (from === null) return;
    from = null;
    menu().style.transition = menu().style.translate = "";
    if (by > 90) closeMenu();
  };
  document.addEventListener("touchend", drop);
  document.addEventListener("touchcancel", drop);
}
document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeMenu(); });

// Up, down, Home, End and the first letter move through an open menu.
document.addEventListener("keydown", (e) => {
  const el = menu();
  if (!el || el.hidden) return;
  const rows = $$("button", el), at = rows.indexOf(document.activeElement);
  if (!rows.length) return;
  const to = { ArrowDown: (at + 1) % rows.length, ArrowUp: (at - 1 + rows.length) % rows.length, Home: 0, End: rows.length - 1 }[e.key]
    ?? (e.key.length === 1 && !e.ctrlKey && !e.metaKey && e.key !== " " ? [...rows.keys()].map((i) => (at + 1 + i) % rows.length).find((i) => rows[i].textContent.trim().toLowerCase().startsWith(e.key.toLowerCase())) : undefined);
  if (to === undefined) return;
  e.preventDefault();
  e.stopPropagation();
  rows[to].focus();
}, true);

/** A dialog's title is its name, so a screen reader says it when it opens. */
export function nameDialog(d) {
  const show = d.showModal?.bind(d);
  if (show) d.showModal = () => { const h = $("h2", d); if (h) d.setAttribute("aria-label", h.textContent.trim()); show(); };
}

/** An empty <dialog> to fill and show, made the first time it's needed. */
export function openDialog(id, cls) {
  let d = document.getElementById(id);
  if (!d) { d = Object.assign(document.createElement("dialog"), { id, className: cls }); document.body.append(d); nameDialog(d); }
  return d;
}

// ---------- prompt dialog ----------
export function ask({ title, text = "", value = "", ok = "Save", placeholder = "", pin = false }) {
  const d = $("#prompt-dialog");
  $("#prompt-title").textContent = title;
  $("#prompt-text").textContent = text;
  $("#prompt-ok").textContent = ok;
  const input = $("#prompt-input");
  input.value = value;
  input.placeholder = placeholder;
  input.hidden = value === null;
  input.type = pin ? "password" : "text";
  input.inputMode = pin ? "numeric" : "";
  d.showModal();
  if (!input.hidden) { input.focus(); input.select(); }
  return new Promise((resolve) => {
    d.addEventListener("close", () => {
      resolve(d.returnValue === "ok" ? (input.hidden ? true : input.value.trim()) : null);
    }, { once: true });
  });
}

/** Where a button goes that has to be seen on every page: the bar at the top, which phones don't have. */
export const topSpot = () => (matchMedia("(max-width: 720px)").matches ? document.body : $(".top-right"));
export const confirmBox = (title, text, ok = "Delete") => ask({ title, text, value: null, ok });

// Copy text to the clipboard. The desktop window can't select text, so every link or code
// the user might need gets a Copy button that ends here. If the clipboard is blocked, the old
// copy command is tried, and as a last resort the text is shown selected in a box.
export async function copyText(text, msg = "Copied") {
  try { await navigator.clipboard.writeText(text); return toast(msg); } catch {}
  const t = document.createElement("textarea");
  t.value = text;
  t.style.cssText = "position:fixed;opacity:0;pointer-events:none";
  document.body.append(t);
  t.select();
  let ok = false;
  try { ok = document.execCommand("copy"); } catch {}
  t.remove();
  if (ok) return toast(msg);
  await ask({ title: "Copy this", text: "Press Ctrl+C to copy it.", value: text, ok: "Done" });
}

// ---------- building blocks ----------
const SOURCE_ICON = { youtube: "i-yt", soundcloud: "i-sc", local: "i-folder", podcast: "i-mic" };

export function coverHTML(urls, { kind, round = false, cls = "" } = {}) {
  const list = (Array.isArray(urls) ? urls : [urls]).filter(Boolean);
  const r = round ? " round" : "";
  if (kind === "liked") return `<div class="cover liked ${cls}"><svg><use href="#i-heart"/></svg></div>`;
  if (kind === "mood") return `<div class="cover mood-cover ${cls}"><svg><use href="#i-compass"/></svg></div>`;
  if (kind === "surprise") return `<div class="cover surprise ${cls}"><svg><use href="#i-dice"/></svg></div>`;
  if (kind === "saved") return `<div class="cover saved ${cls}"><svg><use href="#i-down"/></svg></div>`;
  if (kind === "smart") return `<div class="cover marks ${cls}"><svg><use href="#i-tune"/></svg></div>`;
  if (kind === "marks") return `<div class="cover marks ${cls}"><svg><use href="#i-star"/></svg></div>`;
  if (kind === "podcasts" || kind === "books") return `<div class="cover ${kind} ${cls}"><svg><use href="#${kind === "books" ? "i-book" : "i-mic"}"/></svg></div>`;
  if (kind === "local") return `<div class="cover local ${cls}"><svg><use href="#i-folder"/></svg></div>`;
  if (list.length >= 4) return `<div class="cover mosaic ${cls}">${list.slice(0, 4).map((u) => `<img ${pic(u)} alt="" loading="lazy">`).join("")}</div>`;
  if (list.length) return `<div class="cover${r} ${cls}"><img ${pic(list[0])} alt="" loading="lazy"></div>`;
  return `<div class="cover${r} ${cls}"><svg><use href="#i-pulsar"/></svg></div>`;
}

/** "Dec 19, 2021", or "3 days ago" when it's recent, like Spotify's Date added column. */
export function addedDate(ts) {
  if (!ts) return "";
  const d = new Date(ts * 1000), days = (Date.now() - d) / 864e5;
  if (days < 1 / 24) return "Just now";
  if (days < 1) return `${Math.floor(days * 24)} hour${Math.floor(days * 24) === 1 ? "" : "s"} ago`;
  if (days < 30) return `${Math.floor(days)} day${Math.floor(days) === 1 ? "" : "s"} ago`;
  return d.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
}

/** Five stars, half of one filled when it's 3.5. */
export const starsHTML = (n) => `<span class="stars" style="--n:${n}" role="img" aria-label="${n} of 5 stars">★★★★★</span>`;

/** The little mark before the artist: where the song is from, or that it's downloaded. */
export const srcHTML = (t, saved) => (saved
  ? `<svg class="src dl" aria-label="Downloaded"><use href="#i-down-done"/></svg>`
  : `<svg class="src" aria-label="${esc(t.source)}"><use href="#${SOURCE_ICON[t.source] ?? "i-pulsar"}"/></svg>`);

export function trackRowsHTML(tracks, { currentId, liked, saved, numbered = true, notes = false, draggable = false, added = false, addedBy = null, percents = {} } = {}) {
  // addedBy: null to hide the column, else a function turning a Spotify user id into a name
  const head = `<div class="t-head" aria-hidden="true"><span class="r-num">#</span><span>Title</span><span class="r-album">Album</span>${addedBy ? "<span class=\"r-by\">Added by</span>" : ""}${added ? "<span class=\"r-added\">Date added</span>" : ""}<span></span><span class="r-time">Time</span><span class="r-pct" title="How much you like it">%</span></div>`;
  const rows = tracks.map((t, i) => {
    const thumb = t.cover ? `<img class="thumb" ${pic(t.cover)} alt="" loading="lazy">` : `<div class="thumb blank"><svg><use href="#i-pulsar"/></svg></div>`;
    const src = srcHTML(t, saved?.has(t.id) || t.downloaded);
    const artistLine = t.artist_id ? `<a href="#/artist/${esc(t.artist_id)}" data-stop>${esc(artists(t))}</a>` : esc(artists(t));
    const album = t.album ? (t.album_id ? `<a href="#/album/${esc(t.album_id)}" data-stop>${esc(t.album)}</a>` : esc(t.album)) : "";
    return `<div class="row${t.id === currentId ? " is-current" : ""}${t.blocked ? " is-blocked" : ""}"${t.blocked ? ` title="${esc(t.blocked)}"` : ""} data-i="${i}" tabindex="0"${draggable ? ' draggable="true"' : ""} aria-label="${esc(t.title)} by ${esc(artists(t))}">
      <span class="r-num">${numbered ? `<span class="n">${i + 1}</span>` : ""}<i class="eq" aria-hidden="true"><b></b><b></b><b></b></i><svg class="play-glyph"><use href="#i-play"/></svg></span>
      <div class="r-song">${thumb}<div class="r-main"><div class="r-title">${esc(t.title)}</div><div class="r-sub">${src}${t.explicit ? `<i class="explicit" role="img" aria-label="Explicit" title="Explicit">E</i>` : ""}<span>${artistLine}</span>${t.stars ? starsHTML(t.stars) : ""}${t.resting ? `<span class="r-where r-resting">Resting until ${esc(new Date(t.resting * 1000).toLocaleDateString(undefined, { month: "short", day: "numeric" }))}</span>` : ""}${t.where ? `<span class="r-where">${esc(t.where)}</span>` : ""}</div>${notes && t.note ? `<div class="r-note">${esc(t.note)}</div>` : ""}</div></div>
      <div class="r-album">${album}</div>
      ${addedBy ? `<div class="r-by">${esc(addedBy(t.added_by))}</div>` : ""}${added ? `<div class="r-added">${esc(addedDate(t.added_at))}</div>` : ""}
      <button class="icon-btn like" data-act="like" aria-label="Like" aria-pressed="${liked?.has(t.id) ?? !!t.liked}"><svg><use href="#i-heart"/></svg></button>
      <span class="r-time">${t.duration ? clock(t.duration) : ""}</span>
      <span class="r-pct">${percents[t.id] ?? ""}</span>
      <button class="icon-btn more" data-act="more" aria-label="More options" aria-haspopup="menu"><svg><use href="#i-more"/></svg></button>
    </div>`;
  }).join("");
  return head + rows;
}

export function cardHTML(c, i) {
  // types: song, artist, album, playlist (YouTube), mine (a Pulsar playlist), folder
  const href = { artist: `#/artist/${c.id}`, album: `#/album/${c.id}`, playlist: `#/ytplaylist/${c.id}`, mine: `#/playlist/${c.id}`, mix: `#/mix/${c.id}`, folder: `#/folder/${c.id}` }[c.type] ?? "";
  const art = c.type === "folder" ? `<div class="cover folder"><svg><use href="#i-folder"/></svg></div>` : null;
  const play = c.type !== "artist" && c.type !== "folder" ? `<button class="big-play card-play" data-act="card-play" aria-label="Play ${esc(c.title)}"><svg><use href="#i-play"/></svg></button>` : "";
  return `<div class="card" data-i="${i}"${href ? ` data-href="${esc(href)}"` : ""} tabindex="0" role="link" aria-label="${esc(c.title)}">
    <div class="card-art">${art ?? coverHTML(c.cover ? [c.cover] : c.covers, { round: c.type === "artist" })}${play}</div>
    <div class="card-title">${esc(c.title)}</div>
    <div class="card-sub">${esc(c.subtitle ?? "")}</div>
  </div>`;
}
