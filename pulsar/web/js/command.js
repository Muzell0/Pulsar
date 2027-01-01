// The command box (Ctrl + K): type what you want and press Enter. "shuffle gym", "sleep 30", "volume 40",
// a page's name, or a playlist's. The server understands the words (say.py), the same ones Siri uses.

import { post } from "./api.js";
import { $, $$, esc, openDialog, toast, coverHTML } from "./ui.js";
import * as store from "./store.js";

const DO = [["surprise me", "Something you used to love"], ["start the dj", "A few songs at a time, and why"], ["sleep 30", "Stop the music in 30 minutes"], ["focus 25", "Music without words, then a break song"],
  ["like this", "Add the song to Liked Songs"], ["volume 40", "Set the volume"], ["speed 1.25", "Play faster or slower"], ["shuffle on", "Mix up the queue"],
  ["repeat this song", "Play it over and over"], ["once more", "This song one more time, then on with the queue"], ["shuffle albums", "Whole albums in a random order"], ["kitchen timer 11", "Songs that end when the time is up"], ["pause", "Stop for now"], ["next", "Skip this song"], ["previous", "Go back a song"], ["what's playing", "Name this song"]];
/** Things that happen on this screen, not on the PC. main.js fills them in. */
export const HERE = [];
const GO = [["Home", "#/home"], ["Search", "#/search"], ["Liked Songs", "#/liked"], ["Lyrics", "#/lyrics"], ["Player page", "#/player"], ["Settings", "#/settings"], ["Debugging", "#/debug"], ["Check this device", "#/checkup"], ["Customize", "#/settings/customize"], ["Your stats", "#/stats"],
  ["Look back", "#/look"], ["Downloads", "#/downloads"], ["Recents", "#/history"], ["What's new", "#/new"], ["Your timeline", "#/timeline"], ["Friends", "#/friends"], ["Concerts", "#/concerts"],
  ["Tidy up", "#/tidy"], ["Cover Flow", "#/coverflow"], ["Running mode", "#/run"], ["Your ears", "#/ears"], ["Your day", "#/day"], ["Words to learn", "#/words"], ["Plugin shop", "#/shop"], ["Can you hear the difference?", "#/blind"], ["Make it sound like this", "#/match"], ["Interval workout", "#/intervals"], ["Cards you can scan", "#/cards"], ["Trackpad", "#/pad"], ["Look gallery", "#/looks"], ["Songs in no playlist", "#/picks/unsorted"], ["More ways to play", "#/ways"], ["Swipe to discover", "#/swipe"], ["Year radio", "#/year"], ["Your genres", "#/mygenres"], ["Spin the globe", "#/globe"], ["Records you own", "#/records"], ["Mixtapes", "#/tapes"], ["Make a mixtape", "#/mixtape"], ["Your weekly chart", "#/chart"], ["Ask about your listening", "#/ask"], ["Two years side by side", "#/versus"], ["River of genres", "#/river"], ["Yearbook", "#/yearbook"], ["Copy a CD", "#/cd"], ["Daily song", "#/games/daily"], ["Name the year", "#/games/year"], ["Finish the line", "#/games/line"], ["Coming soon", "#/coming"], ["Festival planner", "#/festival"], ["Read a picture", "#/picture"], ["Lines you love", "#/lines"], ["Breathing", "#/breathe"], ["What you always skip", "#/picks/skipped"], ["Second chances", "#/picks/second"], ["Resting songs", "#/picks/resting"], ["Time capsules", "#/capsules"], ["Import music", "#/import"], ["Your apps", "#/apps"], ["Labels you follow", "#/labels"], ["Your record shelf", "#/shelf"], ["Games", "#/games"], ["Song tournament", "#/games/tournament"], ["Higher or lower", "#/games/higher"], ["Blurry cover", "#/games/blur"], ["Trophies", "#/trophies"], ["Your world map", "#/world"], ["Guess the song", "#/guess"], ["Party: guests add songs", "#/party"], ["Podcasts", "#/podcasts"], ["Audiobooks", "#/books"], ["Where you were", "#/places"], ["Version history", "#/settings/history"]];

const plain = (s) => s.toLowerCase().normalize("NFKD").replace(/[^\p{L}\p{N} ]/gu, "").trim();
/** What fits what's typed so far: [{ kind, text, hint, run }] */
export function matches(typed, playlists) {
  const q = plain(typed), words = q.split(" ").filter(Boolean);
  const has = (s) => { const p = ` ${plain(s)}`; return words.every((w) => p.includes(` ${w}`)); };
  if (!q) return [...DO.slice(0, 5).map(([t, hint]) => ({ kind: "do", text: t, hint })), ...playlists.slice(0, 3).map((p) => ({ kind: "list", text: `shuffle ${p.name}`, hint: "Playlist", p }))];
  const verb = /^(play|shuffle|queue|add|open|go to)\s+(.*)$/.exec(q), name = verb?.[2];
  const wordsOf = (s) => (name !== undefined ? name.split(" ").every((w) => ` ${plain(s)}`.includes(` ${w}`)) : has(s));
  const lists = playlists.filter((p) => wordsOf(p.name)).slice(0, 5).map((p) => (["open", "go to"].includes(verb?.[1])
    ? { kind: "go", text: p.name, hint: "Open the playlist", href: `#/playlist/${p.id}`, p } : { kind: "list", text: `${verb?.[1] ?? "play"} ${p.name}`, hint: "Playlist", p }));
  const go = GO.filter(([t]) => (["open", "go to"].includes(verb?.[1]) ? wordsOf(t) : has(t))).slice(0, 4).map(([t, href]) => ({ kind: "go", text: t, hint: "Go there", href }));
  const acts = DO.filter(([t]) => has(t) || plain(t).startsWith(q)).slice(0, 4).map(([t, hint]) => ({ kind: "do", text: t, hint }));
  const here = HERE.filter(([t]) => has(t)).slice(0, 4).map(([text, hint, run]) => ({ kind: "here", text, hint, run }));
  return [...here, ...acts, ...go, ...lists, { kind: "do", text: typed.trim(), hint: "Do this", typed: true },
    { kind: "go", text: `Search for "${typed.trim()}"`, hint: "Search", href: `#/search/${encodeURIComponent(typed.trim())}` }];
}

export function open() {
  const d = openDialog("command-box", "command-box");
  if (d.open) return d.close();
  d.innerHTML = `<form method="dialog"><label class="command-line"><svg aria-hidden="true"><use href="#i-search"/></svg><input type="text" placeholder="shuffle gym, sleep 30, open stats" aria-label="What do you want to do?"
    role="combobox" aria-expanded="true" aria-controls="command-list" autocomplete="off" spellcheck="false"></label><ul id="command-list" role="listbox"></ul></form>`;
  const input = $("input", d), list = $("ul", d);
  let found = [], at = 0;
  const draw = () => {
    found = matches(input.value, store.summary.playlists ?? []);
    // a whole sentence ("sleep 45") does what it says; a name goes to the first match
    at = Math.max(0, /^\S+ \S/.test(input.value.trim()) && !found[0].typed && found[0].kind !== "list" && plain(found[0].text) !== plain(input.value) ? found.findIndex((f) => f.typed) : 0);
    list.innerHTML = found.map((f, i) => `<li role="option" id="cmd-${i}" data-i="${i}" aria-selected="${i === at}">${f.p ? coverHTML(f.p.image ? [f.p.image] : f.p.covers) : `<svg aria-hidden="true"><use href="#${f.kind === "go" ? "i-chev-right" : "i-play"}"/></svg>`}
      <b>${esc(f.text)}</b><small>${esc(f.hint)}</small></li>`).join("");
    pick(at);
  };
  const pick = (i) => {
    at = (i + found.length) % found.length;
    $$("li", list).forEach((li, j) => li.setAttribute("aria-selected", String(j === at)));
    input.setAttribute("aria-activedescendant", `cmd-${at}`);
    list.children[at]?.scrollIntoView({ block: "nearest" });
  };
  const run = async (f) => {
    if (!f) return;
    d.close();
    if (f.run) return void f.run();
    if (f.href) return void (location.hash = f.href);
    const r = await post("/api/say", { text: f.text }).catch(() => ({ text: "Couldn't reach Pulsar" }));
    toast(r.text);
  };
  input.oninput = draw;
  d.onkeydown = (e) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); pick(at + (e.key === "ArrowDown" ? 1 : -1)); }
    else if (e.key === "Enter") { e.preventDefault(); run(found[at]); }
    else if ((e.ctrlKey || e.metaKey) && e.key === "k") { e.preventDefault(); e.stopPropagation(); d.close(); }
  };
  list.onclick = (e) => { const li = e.target.closest("li"); if (li) run(found[Number(li.dataset.i)]); };
  d.onclick = (e) => { if (e.target === d) d.close(); };
  draw();
  d.showModal();
  input.focus();
}
