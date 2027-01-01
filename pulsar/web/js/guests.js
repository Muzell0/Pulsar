// The party (#/party): people in the room scan a code, add songs and vote, with no app (pulsar/guests.py).
// This is the host's side. Their phones show party.html.

import { api, post } from "./api.js";
import * as store from "./store.js";
import { art, artists, attempt, confirmBox, copyText, coverHTML, esc, plural, toast } from "./ui.js";

let redraw = null;
export const doorHTML = () => `<a class="party-door" href="#/party"><svg aria-hidden="true"><use href="#i-people"/></svg><span><b>People over?</b><small>They scan a code, add songs and vote on what's next. No app needed.</small></span><svg aria-hidden="true"><use href="#i-chev-right"/></svg></a>`;

export async function page(main, alive, cleanup) {
  let d = await api("/api/guests"), timer = null;
  if (!alive()) return;
  const song = (t) => `${coverHTML(t.cover)}<span><b>${esc(t.title)}</b><small>${esc(artists(t))}</small></span>`;
  const decks = () => [...(store.summary.liked >= 12 ? [["liked", "Liked Songs"]] : []), ...(store.summary.playlists ?? []).filter((p) => p.count >= 12).map((p) => [p.id, p.name])];
  const draw = () => {
    const r = d.rules, here = d.guests?.filter((g) => g.here) ?? [];
    main.innerHTML = `<div class="page party"><h1 class="page-title">Party</h1>${d.on ? `
      <div class="party-top"><div class="party-code">${d.url ? `<img alt="Code to join the party" src="${esc(art(`/api/guests/code.svg?c=${d.code}`))}">` : `<p>This PC isn't on Wi-Fi or a network right now, so there's no link to share.</p>`}</div>
        <div><h2>Scan to add songs</h2><p>Guests need to be on the same Wi-Fi. They type a name, search, add songs and vote. They can't see or change anything else.</p>
          <div class="settings-row">${d.url ? `<button class="pill" data-copy>Copy the link</button>` : ""}<button class="ghost" data-end>End the party</button></div>
          <p class="fine">It ends by itself after 12 hours. If a phone can't open the link, allow Pulsar in Windows' firewall for private networks.</p></div></div>
      ${d.bingo ? `<section class="block bingo-host"><h2>Bingo is on</h2><p>${d.bingo.played} of ${plural(d.bingo.of, "song")} played. ${d.bingo.won.length ? `Bingo for ${esc(d.bingo.won.join(", "))}.` : "Nobody has a full line yet."} Guests see their card, not the song's name.</p><button class="ghost small" data-bingo-off>End bingo</button></section>`
        : `<section class="block bingo-host"><h2>Music bingo</h2><p>Everyone gets a card of songs on their phone and marks them as they play. It needs 12 songs, and 32 fill a big card.</p>${decks().length ? `<div class="settings-row"><select name="bingo" aria-label="Songs from">${decks().map(([id, name]) => `<option value="${esc(id)}">${esc(name)}</option>`).join("")}</select><button class="ghost small" data-bingo>Deal the cards</button></div>` : `<p class="fine">Like 12 songs or make a playlist with 12 first. <a href="#/search"><b>Find some</b></a></p>`}</section>`}
      ${d.asking.length ? `<h2 class="shelf-title">Asking for</h2>${d.asking.map((a) => `<div class="party-song">${song(a.track)}<em>${esc(a.name)}</em><button class="pill" data-yes="${esc(a.id)}">Add</button><button class="ghost" data-no="${esc(a.id)}">No</button></div>`).join("")}` : ""}
      <h2 class="shelf-title">What's next</h2>${d.next.map((t) => `<div class="party-song">${song(t)}${t.by ? `<em>${esc(t.by)}</em>` : ""}<strong class="${t.votes < 0 ? "down" : ""}" aria-label="${plural(t.votes, "vote")}">${t.votes > 0 ? "+" : ""}${t.votes || ""}</strong><button class="icon-btn" data-veto="${esc(t.id)}" aria-label="Take out ${esc(t.title)}" title="Take it out"><svg><use href="#i-x"/></svg></button></div>`).join("") || `<p class="empty">Nothing yet. Play something, or wait for the first guest.</p>`}
      <h2 class="shelf-title">${d.guests.length ? `${plural(d.guests.length, "guest")}${here.length < d.guests.length ? `, ${here.length} looking now` : ""}` : "Nobody here yet"}</h2>
      <div class="chips flat">${d.guests.map((g) => `<button class="chip small${g.here ? "" : " faded"}" data-guest="${esc(g.id)}" title="Take ${esc(g.name)} out">${esc(g.name)}</button>`).join("")}</div>`
      : `<p class="lede">Everyone in the room picks the music from their own phone. They scan a code, search and add songs, and vote on what plays next. No app and no account.</p>
      ${d.shared ? `<button class="pill" data-start>Start a party</button>` : `<p class="empty">Guests' phones reach this PC over your Wi-Fi, so turn on <a href="#/settings/devices"><b>Use Pulsar on other devices</b></a> first.</p>`}`}
      <section class="block"><h2>Rules</h2>
        <label class="switch"><input type="checkbox" name="ask"${r.ask ? " checked" : ""}> Ask me before a guest's song goes in</label>
        <label class="switch"><input type="checkbox" name="skip"${r.skip ? " checked" : ""}> Guests can vote to skip a song</label>
        <p class="setting-sub">It takes more than half of the room, and at least two people. A song coming up goes the same way when that many vote against it.</p>
        <label class="field">Songs one guest can have waiting<select name="most">${[1, 2, 3, 5, 10, 20].map((n) => `<option${n === r.most ? " selected" : ""}>${n}</option>`).join("")}</select></label></section></div>`;
  };
  const load = async () => { clearTimeout(timer); if (main.contains(document.activeElement?.closest?.("select"))) return; timer = setTimeout(async () => { const r = await api("/api/guests").catch(() => null); if (r && alive()) { d = r; draw(); } }, 150); };
  redraw = load;
  const tick = setInterval(() => { if (d.on && !document.hidden && !main.contains(document.activeElement?.closest?.("select"))) load(); }, 10000);
  cleanup(() => { clearInterval(tick); clearTimeout(timer); redraw = null; });
  const does = async (work) => { const r = await attempt(work); if (r && alive()) { d = r; draw(); } };
  const put = (body) => does(() => api("/api/guests", { method: "PUT", body }));
  main.onchange = (e) => { if (e.target.name === "most") put({ most: Number(e.target.value) }); else if (["ask", "skip"].includes(e.target.name)) put({ [e.target.name]: e.target.checked }); };
  main.onclick = async (e) => {
    const b = e.target.closest("button"), x = b?.dataset;
    if (!b || !main.querySelector(".party")) return;
    if (x.start !== undefined) put({ on: true });
    else if (x.bingo !== undefined) does(() => post("/api/guests/bingo", { playlist: main.querySelector("[name=bingo]").value }));
    else if (x.bingoOff !== undefined) does(() => api("/api/guests/bingo", { method: "DELETE" }));
    else if (x.copy !== undefined) copyText(d.url, "Link copied. It works on your Wi-Fi.");
    else if (x.end !== undefined) { if (await confirmBox("End the party?", "The link stops working. The queue stays as it is.", "End it")) put({ on: false }); }
    else if (x.yes || x.no) does(() => post(`/api/guests/asks/${x.yes ?? x.no}?yes=${!!x.yes}`));
    else if (x.veto) does(() => api(`/api/guests/songs/${encodeURIComponent(x.veto)}`, { method: "DELETE" }));
    else if (x.guest) { const g = d.guests.find((y) => y.id === x.guest); if (g && await confirmBox(`Take ${g.name} out?`, "Songs they already added stay.", "Take them out")) does(() => api(`/api/guests/people/${g.id}`, { method: "DELETE" })); }
  };
  draw();
}

export function onEvent(msg) {
  if (msg.bingo) toast(msg.place === 1 ? `Bingo! ${msg.bingo} has a full line` : `${msg.bingo} has bingo too`);
  if (redraw) return redraw();
  if (msg.bingo) return;
  const go = { action: "Open", run: () => (location.hash = "#/party") };
  if (msg.asks) toast(`${msg.asks} asks for ${msg.title}`, go);
  else if (msg.added) toast(`${msg.added} added ${msg.title}`, go);
  else if (msg.joined) toast(`${msg.joined} joined the party`, go);
}
