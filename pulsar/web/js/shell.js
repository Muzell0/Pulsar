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

import { $, $$, esc } from "./ui.js";

const L = {
  home: { href: "#/home", tab: "home", icon: "i-home", text: "Home" },
  search: { href: "#/search", tab: "search", icon: "i-search", text: "Search" },
  library: { href: "#/library", tab: "library", icon: "i-library", text: "Your Library" },
  settings: { href: "#/settings", tab: "settings", icon: "i-gear", text: "Settings" },
  explore: { href: "#/explore", tab: "explore", icon: "i-compass", text: "Explore" },
  feed: { href: "#/feed", tab: "feed", icon: "i-feed", text: "Feed" },
};
const named = (link, text) => ({ ...link, text });

const STANDARD = {
  side: [], top: [], tabs: [L.home, L.search, L.library, L.settings], npTabs: [],
  words: { library: "Your Library", search: "What do you want to play?" },
};
const LIB = named(L.library, "Library");
export const SHELLS = {
  ytmusic: {
    side: [L.home, L.explore, LIB], tabs: [L.home, L.explore, LIB],
    player: "page", npTabs: [["queue", "Up next"], ["lyrics", "Lyrics"], ["related", "Related"]],
    words: { library: "Library", search: "Search songs, albums, artists" },
  },
  soundcloud: {
    top: [L.home, L.feed, LIB], tabs: [L.home, L.feed, L.search, LIB],
    player: "page", queue: "popup", npTabs: [["queue", "Next up"], ["related", "Related tracks"], ["lyrics", "Lyrics"]],
    waves: true,
    words: { library: "Library", search: "Search for artists, tracks, playlists" },
  },
};

const base = () => document.documentElement.dataset.theme || "spotify";
export const shell = () => ({ ...STANDARD, ...SHELLS[base()] });
export const hasTab = (tab) => shell().tabs.some((t) => t.tab === tab);

const linkHTML = (l) => `<a href="${l.href}" data-tab-link="${l.tab}"><svg aria-hidden="true"><use href="#${l.icon}"/></svg><span>${esc(l.text)}</span></a>`;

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
  app.classList.remove("queue-open");
  $("#np-tabs").innerHTML = s.npTabs.map(([id, text]) => `<button role="tab" data-np-tab="${id}" aria-selected="false">${text}</button>`).join("");
  markTab();
  if (!first) window.dispatchEvent(new Event("pulsar:shell"));  // the page on screen may be laid out differently
}
window.addEventListener("pulsar:look", draw);
draw();
