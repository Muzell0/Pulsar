// What a design is made of beyond its colors: its own menus, words and player.
//
// A design listed in SHELLS gets its own navigation (side, top, and the tabs on a phone)
// and can open a full-page player instead of the panel on the right. One that isn't listed
// keeps Pulsar's standard layout. How each looks is in designs/<id>.css.
//
//   side     links above the playlists in the left sidebar
//   top      links in the top bar
//   tabs     the tabs along the bottom on a phone (Settings and Search move to the top of
//            Home when they aren't here)
//   player   "page": clicking the song opens a full page; leave out for the side panel
//   queue    "popup": the queue button opens a small window; otherwise it opens the player
//   npTabs   the tabs in the full-page player, in order: queue, lyrics, related
//   waves    songs show their waveform
//   words    what things are called: library, search (the search box), home
//   nav      "top": no sidebar, the menu runs along the top
//   full     "stage": the full-page player sits on the cover's own colors, over everything
//   account  the panel behind your picture on a phone: style (drawer or sheet) and its links
//   chips    links along the top of Home on a phone, beside your picture
//   rows     links at the top of Library on a phone
//   flow     Home starts with one big button that keeps playing music for you
//   acts     "words": Play and Shuffle on playlists are buttons with their names on

import { $, $$, esc } from "./ui.js";

const L = {
  home: { href: "#/home", tab: "home", icon: "i-home", text: "Home" },
  search: { href: "#/search", tab: "search", icon: "i-search", text: "Search" },
  library: { href: "#/library", tab: "library", icon: "i-library", text: "Your Library" },
  settings: { href: "#/settings", tab: "settings", icon: "i-gear", text: "Settings" },
  explore: { href: "#/explore", tab: "explore", icon: "i-compass", text: "Explore" },
  feed: { href: "#/feed", tab: "feed", icon: "i-feed", text: "Feed" },
  now: { href: "#/now", tab: "now", icon: "i-np", text: "Now Playing" },
  create: { href: "#/create", tab: "create", icon: "i-plus", text: "Create" },
  fresh: { href: "#/new", tab: "new", icon: "i-bell", text: "What's new" },
  history: { href: "#/history", tab: "history", icon: "i-clock", text: "Recents" },
  stats: { href: "#/stats", tab: "stats", icon: "i-chart", text: "Your stats" },
  liked: { href: "#/liked", tab: "liked", icon: "i-heart", text: "Liked Songs" },
  downloads: { href: "#/downloads", tab: "downloads", icon: "i-down", text: "Downloaded" },
  local: { href: "#/local", tab: "local", icon: "i-folder", text: "Local files" },
  friends: { href: "#/friends", tab: "friends", icon: "i-people", text: "Friends" },
  messages: { href: "#/messages", tab: "messages", icon: "i-chat", text: "Messages" },
  concerts: { href: "#/concerts", tab: "concerts", icon: "i-ticket", text: "Concerts" },
  timeline: { href: "#/timeline", tab: "timeline", icon: "i-calendar", text: "Your timeline" },
  podcasts: { href: "#/podcasts", tab: "podcasts", icon: "i-mic", text: "Podcasts and audiobooks" },
  import: { href: "#/import", tab: "import", icon: "i-import", text: "Import music" },
};
const named = (link, text) => ({ ...link, text });

const STANDARD = {
  side: [], top: [], tabs: [L.home, L.search, L.library, L.settings], npTabs: [],
  words: { library: "Your Library", search: "What do you want to play?" },
};
const LIB = named(L.library, "Library");
const ACCOUNT = { style: "sheet", links: [[L.fresh, named(L.history, "History"), L.stats, L.timeline, L.concerts, L.podcasts], [L.downloads, L.import], ["design", L.settings]] };
STANDARD.account = ACCOUNT;
export const SHELLS = {
  spotify: {
    tabs: [L.home, L.search, L.library, L.create],
    words: { library: "Your Library", search: "What do you want to play?" },
    chips: [named(L.home, "All"), named(L.fresh, "New releases"), named(L.history, "Recents"), named(L.stats, "Your stats")],
    account: { style: "drawer", links: [[named(L.stats, "Listening stats"), L.history, L.timeline, named(L.fresh, "Your Updates"), L.concerts, L.podcasts, L.downloads, "design", named(L.settings, "Settings and privacy")]] },
  },
  ytmusic: {
    side: [L.home, L.explore, LIB], tabs: [L.home, L.explore, LIB],
    player: "page", npTabs: [["queue", "Up next"], ["lyrics", "Lyrics"], ["related", "Related"]],
    words: { library: "Library", search: "Search songs, albums, artists" },
    account: ACCOUNT,
  },
  soundcloud: {
    top: [L.home, L.feed, LIB], tabs: [L.home, L.feed, L.search, LIB],
    player: "page", queue: "popup", npTabs: [["queue", "Next up"], ["related", "Related tracks"], ["lyrics", "Lyrics"]],
    waves: true,
    words: { library: "Library", search: "Search for artists, tracks, playlists" },
    account: ACCOUNT,
  },
  pandora: {
    nav: "top", full: "stage",
    top: [L.now, named(L.library, "My Collection"), named(L.explore, "Browse"), named(L.home, "For You")],
    tabs: [named(L.home, "For You"), named({ ...L.library, icon: "i-heart" }, "My Collection"), named(L.explore, "Browse"), L.search],
    player: "page", npTabs: [["queue", "Up next"], ["lyrics", "Lyrics"], ["related", "Similar songs"]],
    words: { library: "My Collection", search: "Search" },
    rows: [named({ ...L.liked, icon: "i-thumb" }, "My Thumbs Up"), L.downloads],
    account: ACCOUNT,
  },
  applemusic: {
    full: "stage", acts: "words",
    side: [L.home, named({ ...L.explore, icon: "i-grid" }, "New"), named(L.history, "Recently Played")],
    tabs: [L.home, named({ ...L.explore, icon: "i-grid" }, "New"), LIB, L.search],
    player: "page", queue: "popup", npTabs: [["lyrics", "Lyrics"], ["queue", "Playing Next"], ["related", "Similar"]],
    words: { library: "Library", search: "Search" },
    rows: [named({ ...L.liked, icon: "i-note" }, "Favorite Songs"), { chip: "playlists", icon: "i-list", text: "Playlists" }, { chip: "artists", icon: "i-mic", text: "Artists" }, L.downloads, L.local],
    account: { ...ACCOUNT, name: "Account" },
  },
  tidal: {
    full: "stage", acts: "words",
    side: [L.home, L.explore, L.feed, named({ ...L.library, icon: "i-heart" }, "My Collection")],
    tabs: [L.home, L.explore, L.feed, named({ ...L.library, icon: "i-heart" }, "Collection")],
    player: "page", npTabs: [["queue", "Play queue"], ["related", "Suggested tracks"], ["lyrics", "Lyrics"]],
    words: { library: "My Collection", search: "Search" },
    rows: [{ chip: "playlists", icon: "i-list", text: "Playlists" }, { chip: "artists", icon: "i-person", text: "Artists" }, named({ ...L.liked, icon: "i-note" }, "Tracks"), L.downloads, L.history],
    account: ACCOUNT,
  },
  amazon: {
    nav: "top", full: "stage",
    top: [L.home, named({ ...L.explore, icon: "i-search" }, "Find"), LIB],
    tabs: [L.home, named(L.search, "Find"), LIB],
    player: "page", npTabs: [["lyrics", "Lyrics"], ["queue", "Up next"], ["related", "Similar"]],
    words: { library: "Library", search: "Search for music" },
    rows: [named({ ...L.liked, icon: "i-heart" }, "Liked songs"), { chip: "playlists", icon: "i-list", text: "Playlists" }, { chip: "artists", icon: "i-person", text: "Artists" }, L.downloads],
    account: ACCOUNT,
  },
  deezer: {
    full: "stage", flow: true, acts: "words",
    side: [L.home, L.explore, named({ ...L.library, icon: "i-heart" }, "Favorites")],
    tabs: [L.home, L.explore, named({ ...L.library, icon: "i-heart" }, "Favorites"), L.search],
    player: "page", npTabs: [["queue", "Queue"], ["lyrics", "Lyrics"], ["related", "Similar"]],
    words: { library: "Favorites", search: "Search" },
    rows: [named({ ...L.liked, icon: "i-heart" }, "Favorite tracks"), { chip: "playlists", icon: "i-list", text: "Playlists" }, { chip: "artists", icon: "i-person", text: "Artists" }, L.downloads, L.history],
    account: ACCOUNT,
  },
};

const base = () => document.documentElement.dataset.theme || "spotify";
export const shell = () => ({ ...STANDARD, ...SHELLS[base()] });
export const hasTab = (tab) => shell().tabs.some((t) => t.tab === tab);

export const linkHTML = (l) => `<a href="${l.href}" data-tab-link="${l.tab}"><svg aria-hidden="true"><use href="#${l.icon}"/></svg><span>${esc(l.text)}</span></a>`;

/** Marks the page you're on in every menu. */
export function markTab(tab = $(".app").dataset.tab) {
  $$("[data-tab-link]").forEach((a) => (a.dataset.tabLink === tab ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current")));
}

let drawn = null;
function draw() {
  if (drawn === base()) return;
  const first = drawn === null;
  drawn = base();
  const s = shell(), app = $(".app");
  for (const [sel, links] of [["#side-nav", s.side], ["#top-nav", s.top], [".tabs", s.tabs]]) {
    $(sel).innerHTML = links.map(linkHTML).join("");
    $(sel).hidden = !links.length;
  }
  $(".lib-title span").textContent = s.words.library;
  $("#search-input").placeholder = s.words.search;
  app.dataset.player = s.player ?? "panel";
  app.dataset.queue = s.queue ?? "";
  for (const k of ["nav", "full", "acts"]) s[k] ? (app.dataset[k] = s[k]) : delete app.dataset[k];
  app.classList.remove("queue-open");
  $("#np-tabs").innerHTML = s.npTabs.map(([id, text]) => `<button role="tab" data-np-tab="${id}" aria-selected="false">${text}</button>`).join("");
  markTab();
  if (!first) window.dispatchEvent(new Event("pulsar:shell"));  // the page on screen may be laid out differently
}
window.addEventListener("pulsar:look", draw);
draw();
