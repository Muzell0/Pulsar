// Other people: who's using Pulsar (profiles and parental controls), your friends and messages,
// and concerts near you. The panel behind your picture (account.js) shows a bit of each.

import { api, post } from "./api.js";
import { $, $$, esc, artists, plural, toast, attempt, ask, confirmBox, copyText, coverHTML, openMenu } from "./ui.js";
import * as store from "./store.js";
import { luminance } from "./theme.js";
import { subHead, share } from "./you.js";
import * as circles from "./circles.js";
import * as together from "./together.js";
import { later, loaded, setup, use } from "./later.js";
import { doorHTML } from "./guests.js";
import { calendarMenu, gigsSection } from "./credits.js";

let ctx;  // from views.js: play, enqueue, current, go
export const init = (c) => {
  ctx = c;
  const mine = { friends: () => friends, avatar, reload: async () => { await loadFriends(); if (open?.alive()) open.draw(); } };
  circles.init(c, mine);
  together.init(c, mine);
  setup("gifts", (m) => m.init(c, mine));
};

export let profiles = { active: "me", has_pin: false, profiles: [{ id: "me", name: "", color: "#1ed760", kid: false, limits: {} }], colors: [] };
export let friends = { on: false, friends: [], unread: 0 };
export let concertsNew = 0;
export const active = () => profiles.profiles.find((p) => p.id === profiles.active) ?? profiles.profiles[0];

const changed = () => window.dispatchEvent(new Event("pulsar:people"));
export async function loadProfiles() { profiles = await api("/api/profiles").catch(() => profiles); changed(); }
export async function loadFriends() { friends = await api("/api/friends").catch(() => friends); changed(); }
export async function load() {
  const c = api("/api/concerts").then((r) => { concertsNew = r.unseen; }).catch(() => {});
  await Promise.all([loadProfiles(), loadFriends(), c]);
  changed();
}

let open = null;  // the page on screen that wants to hear about news: { kind, id, draw }
const onScreen = (kind, id) => open?.kind === kind && (id === undefined || open.id === id) && open.alive();

/** News from the server (main.js). */
export async function onEvent(msg) {
  if (msg.type === "profile") {  // someone switched: this page belongs to somebody else now
    location.hash = "#/home";
    return location.reload();
  }
  if (msg.type === "profiles") { await loadProfiles(); return onScreen("profiles") && open.draw(); }
  if (msg.type === "concerts") {
    concertsNew = msg.unseen;
    changed();
    const f = msg.found[0];
    return toast(msg.count === 1 ? `${f.artist} is playing in ${f.city}` : `${msg.count} new concerts near you`, { action: "Show", run: () => (location.hash = "#/concerts") });
  }
  if (msg.group) msg.chat = `group-${msg.group}`;
  const here = msg.from && onScreen("chat", msg.chat) && !document.hidden;
  if (msg.from && !here) toast(`${msg.from}: ${msg.text.slice(0, 90)}`, { action: "Open", run: () => (location.hash = `#/messages/${msg.chat}`) });
  if (msg.group_new) toast(`${msg.by} added you to ${msg.group_new}`, { action: "Open", run: () => (location.hash = `#/messages/${msg.chat}`) });
  if (msg.group_gone) toast(`${msg.group_gone} is over, or you were taken out of it`);
  if (msg.picked) { toast(`${msg.picked}'s song of the day: ${msg.text}`, { action: "Show", run: () => (location.hash = "#/friends") }); await circles.loadDays(); }
  together.onEvent(msg);
  if (msg.gift) use("gifts", (m) => m.onEvent(msg));
  else loaded("gifts")?.onEvent(msg);
  if (msg.taste) return circles.onTaste(msg.taste);
  if (msg.played) toast(msg.liked ? `${msg.played} liked ${msg.title}, the song you sent` : `${msg.played} played ${msg.title}, the song you sent`);
  if (msg.asked) toast(`${msg.asked} wants to be friends`, { action: "Show", run: () => (location.hash = "#/friends") });
  if (msg.joined) toast(`You and ${msg.joined} are friends now`);
  await loadFriends();
  sameTime();
  if (onScreen("friends") || (open?.kind === "chat" && open.alive())) open.draw();
}

// ---------- small pieces ----------
const hue = (s) => [...s].reduce((n, c) => (n * 31 + c.codePointAt(0)) % 290, 7) + 140;  // past the muddy yellows
const letter = (name) => esc([...(name || "?")][0].toUpperCase());
/** A round picture with someone's first letter. Friends get a color from their id, profiles pick theirs. */
export const avatar = (name, { id = "", color = "" } = {}) => `<span class="avatar" style="--av:${color ? esc(color) : `oklch(.52 .14 ${hue(id)})`}${color && luminance(color) > .5 ? ";color:#000" : ""}" aria-hidden="true">${name ? letter(name) : `<svg><use href="#i-person"/></svg>`}</span>`;
export const profileName = (p, spotifyName = "") => p.name || (p.id === "me" && spotifyName) || (p.id === "me" ? "Your profile" : "Profile");

const DAY = 86400;
export function ago(at) {
  const s = Date.now() / 1000 - at;
  if (s < 60) return "now";
  if (s < 3600) return `${Math.floor(s / 60)} min`;
  if (s < DAY) return `${Math.floor(s / 3600)} hr`;
  return `${Math.floor(s / DAY)} d`;
}
const songLine = (f) => (f.song ? `${f.song.title} • ${artists(f.song)}` : "");

/** Friends as round pictures, for the panel behind your picture. */
export function circlesHTML() {
  if (friends.off_here) return "";
  const list = friends.friends.filter((f) => f.state === "friend").sort((a, b) => (b.live - a.live) || ((b.at ?? 0) - (a.at ?? 0)));
  const asks = friends.friends.filter((f) => f.state === "wants").length;
  return `<section class="account-people" aria-label="Friends">
    <a href="#/friends" class="add"><span class="avatar"><svg aria-hidden="true"><use href="#i-people"/></svg>${asks ? `<i class="new-dot">${asks}</i>` : ""}</span><b>${asks ? "Requests" : friends.on ? "Friends" : "Add friends"}</b></a>
    ${list.slice(0, 12).map((f) => `<a href="#/messages/${esc(f.id)}"><span class="who${f.live ? " live" : ""}">${avatar(f.name, { id: f.id })}${f.song?.cover ? `<img src="${esc(f.song.cover)}" alt="" referrerpolicy="no-referrer">` : ""}</span>
      <b>${esc(f.name)}</b><small>${esc(f.song?.title ?? "")}</small></a>`).join("")}</section>`;
}

/** The newest conversations, under the circles. */
export function chatsHTML(limit = 3) {
  const list = [...friends.friends, ...(friends.groups ?? [])].filter((f) => f.last).sort((a, b) => b.last.at - a.last.at).slice(0, limit);
  if (!list.length) return "";
  return `<section class="account-chats"><h3>Messages</h3>${list.map((f) => friendRow(f)).join("")}</section>`;
}
const chatId = (f) => (f.members ? `group-${f.id}` : f.id);
function friendRow(f) {
  const m = f.last, said = m ? `${m.mine ? "You: " : f.members ? `${m.name}: ` : ""}${m.react && m.track ? `${m.text} ${m.track.title}` : m.text || `Sent ${m.track?.title ?? "a song"}`}` : "";
  return `<a class="friend-row${f.unread ? " unread" : ""}" href="#/messages/${esc(chatId(f))}">${f.members ? circles.groupPic(f) : avatar(f.name, { id: f.id })}
    <span><b>${esc(f.name)}</b><small>${esc(said || (f.members ? circles.names(f) : "Say hi"))}</small></span><small>${m ? ago(m.at) : ""}</small>${f.unread ? `<i class="count">${f.unread > 9 ? "9+" : f.unread}</i>` : ""}</a>`;
}

// ---------- friends ----------
// Playing the same artist as a friend, right now: a small spark on the cover, once for each time.
const sparked = new Set();
export function sameTime(t = ctx?.current()) {
  if (!t || t.spoken || !friends.on) return;
  const mine = (t.artists?.[0] ?? "").toLowerCase();
  for (const f of friends.friends) {
    if (!mine || !f.live || (f.song?.artists?.[0] ?? "").toLowerCase() !== mine || sparked.has(`${f.id}${f.at}`)) continue;
    sparked.add(`${f.id}${f.at}`);
    document.body.classList.add("same-time");
    setTimeout(() => document.body.classList.remove("same-time"), 5200);
    toast(f.song.id === t.id ? `You and ${f.name} are playing the same song right now` : `You and ${f.name} are both playing ${t.artists[0]} right now`, { action: "Say hi", run: () => (location.hash = `#/messages/${f.id}`) });
  }
}

export async function friendsPage(main, _, alive) {
  open = { kind: "friends", alive, draw: () => draw() };
  await Promise.all([loadFriends(), circles.loadDays()]);
  if (!alive()) return;
  let typed = "";
  function draw() {
    const d = friends, typing = document.activeElement?.id;
    typed = $("#friend-code", main)?.value ?? typed;
    if (!d.on) return d.off_here ? off() : intro();
    const asks = d.friends.filter((f) => f.state === "wants"), asked = d.friends.filter((f) => f.state === "asked");
    const list = d.friends.filter((f) => f.state === "friend").sort((a, b) => (b.live - a.live) || ((b.at ?? 0) - (a.at ?? 0)));
    main.innerHTML = `<div class="page friends-page">${subHead("Friends")}<h1 class="page-title">Friends</h1>
      ${d.error ? `<p class="status-line bad"><svg><use href="#i-x"/></svg>${esc(d.error)}</p>` : ""}
      ${asks.map((f) => `<div class="ask-card" data-id="${esc(f.id)}">${avatar(f.name, { id: f.id })}<span><b>${esc(f.name)}</b><small>wants to be friends</small></span>
        <button class="pill" data-accept>Accept</button><button class="ghost" data-remove="no">Not now</button></div>`).join("")}
      ${together.asksHTML(d)}
      ${list.length ? `<div class="friend-list">${list.map((f) => `<div class="friend" data-id="${esc(f.id)}"><a class="friend-row${f.unread ? " unread" : ""}" href="#/messages/${esc(f.id)}">${avatar(f.name, { id: f.id })}
          <span><b>${esc(f.name)}</b><small>${esc(songLine(f) || "Hasn't shared a song yet")}</small></span>
          ${f.live ? `<i class="eq on" role="img" aria-label="Listening now"><b></b><b></b><b></b></i>` : `<small>${f.at ? ago(f.at) : ""}</small>`}${f.unread ? `<i class="count">${f.unread}</i>` : ""}</a>
          ${f.song?.id ? `<button class="icon-btn" data-play aria-label="Play ${esc(f.song.title)}"><svg><use href="#i-play"/></svg></button>` : ""}
          ${f.song?.id ? `<button class="icon-btn react-btn" data-react aria-label="React to ${esc(f.song.title)}" title="React" aria-haspopup="menu">${friends.reactions[0]}</button>` : ""}
          <button class="icon-btn" data-more aria-label="More for ${esc(f.name)}" aria-haspopup="menu"><svg><use href="#i-more"/></svg></button></div>`).join("")}</div>`
        : asks.length ? "" : `<p class="empty">No friends here yet. Send someone your code, and paste theirs below.</p>`}
      ${list.length ? `${circles.daysHTML()}${circles.fivesHTML(d, list)}
      <div class="shelf-head"><h2 class="shelf-title">Groups</h2><button class="ghost small" id="new-group">New group</button></div>
      ${d.groups.map(friendRow).join("") || `<p class="empty">A chat with several friends at once, songs and all.</p>`}
      ${together.sectionHTML(d)}` : ""}
      <div class="gift-box"></div>
      ${doorHTML()}
      ${weekHTML(list)}
      ${d.code ? `<section class="block"><h2>Add a friend</h2>
        <p>They need Pulsar too. Send them your code, or paste the one they sent you. One of you is enough: the other gets a request to accept.</p>
        <form class="inline-form" id="add-friend"><input id="friend-code" autocomplete="off" spellcheck="false" placeholder="Paste a friend's code" aria-label="A friend's code"><button class="pill">Add</button></form>
        <div class="settings-row"><button class="ghost" id="copy-code">Copy my code</button><button class="ghost" id="share-code">Share it</button></div>
        <p class="fine">Whoever has your code can ask to be your friend, nothing else. <button class="linky" id="new-code">Make a new code</button> if the wrong person got it.</p>
        ${asked.map((f) => `<div class="friend" data-id="${esc(f.id)}"><span class="friend-row">${avatar(f.name, { id: f.id })}<span><b>${esc(f.name)}</b><small>Waiting for them to accept</small></span></span><button class="ghost small" data-remove="ask">Cancel</button></div>`).join("")}</section>
      <section class="block"><h2>What friends see</h2>
        <label class="switch"><input type="checkbox" id="share-on"${d.share ? " checked" : ""}> Share what I'm listening to</label>
        <p class="setting-sub">Friends see the song you're on (after 20 seconds, updated every 5 minutes or so) and your minutes, top songs and top artists of the week. Private session hides it for a while.</p>
        <div class="settings-row"><p style="margin:0">You're <b>${esc(d.name)}</b> to them.</p><button class="ghost small" id="rename">Change name</button></div>
        <p class="fine">${PRIVACY} <button class="linky" id="friends-off">Turn off friends</button></p></section>` : ""}</div>`;
    const input = $("#friend-code", main), box = $(".gift-box", main);
    if (box) use("gifts", (m) => m.section(box));
    if (input) { input.value = typed; if (typing === "friend-code") input.focus(); }
  }
  const PRIVACY = "Notes to friends go through ntfy.sh, a free message service. They're locked on this PC first, so ntfy can see that something was sent, when, and from which internet address, but not what it says.";
  const off = () => { main.innerHTML = `<div class="page">${subHead("Friends")}<h1 class="page-title">Friends</h1><p class="empty">Friends and messages are off on this profile.</p></div>`; };
  const intro = () => {
    main.innerHTML = `<div class="page friends-page">${subHead("Friends")}<h1 class="page-title">Friends</h1>
      <section class="block intro"><h2>Listen with your friends</h2>
        <p>See what friends with Pulsar are playing, compare your week in music, and send each other messages and songs.</p>
        <form id="friends-on"><label>Your name, as friends see it<input id="friends-name" maxlength="40" required autocomplete="off" value="${esc(active().name)}"></label>
          <label class="switch"><input type="checkbox" id="share-first" checked> Share what I'm listening to with friends</label>
          <button class="pill">Turn on friends</button></form>
        <p class="fine">${PRIVACY} Nothing is sent until you turn this on.</p></section>${doorHTML()}</div>`;
    $("#friends-on", main).addEventListener("submit", (e) => { e.preventDefault(); me({ name: $("#friends-name", main).value, share: $("#share-first", main).checked }); });
  };
  const me = async (body) => { const r = await attempt(() => api("/api/friends/me", { method: "PUT", body })); if (r) { friends = r; changed(); } if (alive()) draw(); };

  main.onsubmit = async (e) => {
    if (e.target.id !== "add-friend") return;
    e.preventDefault();
    const r = await attempt(() => post("/api/friends", { code: $("#friend-code", main).value }));
    if (!r) return;
    $("#friend-code", main).value = typed = "";
    toast(r.state === "friend" ? `You and ${r.name} are friends now` : `Asked ${r.name}. You'll see them here when they accept.`);
    await loadFriends(); if (alive()) draw();
  };
  main.onchange = (e) => { if (e.target.id === "share-on") me({ share: e.target.checked }); };
  main.onclick = async (e) => {
    const b = e.target.closest("button");
    if (b?.id === "new-group") return circles.newGroup();
    if (b?.id === "pick-five") return circles.pickFive(async () => { await loadFriends(); if (alive()) draw(); });
    if (b?.dataset.five !== undefined) return circles.playFive(b.dataset.five);
    if (b?.id === "pick-day") return circles.pickDay();
    if (b?.dataset.daySong !== undefined) return circles.playDay(b.dataset.id);
    if (b && await together.onClick(b)) return;
    const f = friends.friends.find((x) => x.id === e.target.closest("[data-id]")?.dataset.id);
    if (!b || !alive() || !main.querySelector(".friends-page")) return;
    if (b.id === "copy-code") return copyText(friends.code, "Code copied. Send it to a friend.");
    if (b.id === "share-code") return share(`Add me on Pulsar. Open Friends and paste this code:\n${friends.code}`);
    if (b.id === "new-code" && await confirmBox("Make a new code?", "Your old code stops working. Friends you already have stay.", "New code")) {
      const r = await attempt(() => post("/api/friends/code"));
      if (r) { friends = r; toast("New code made"); draw(); }
    }
    if (b.id === "rename") { const name = await ask({ title: "Your name, as friends see it", value: friends.name }); if (name) me({ name }); }
    if (b.id === "friends-off" && await confirmBox("Turn off friends?", "This deletes your friends list and messages from this PC and makes your code stop working. Friends still have their copy of your messages.", "Turn off")) {
      const r = await attempt(() => api("/api/friends/me", { method: "DELETE" }));
      if (r) { friends = r; changed(); draw(); }
    }
    if (!f) return playWeek(b);
    if (b.dataset.play !== undefined) return ctx.play([f.song], 0, { source: null });
    if (b.dataset.react !== undefined) return circles.reactMenu(b, f);
    if (b.dataset.accept !== undefined) { const r = await attempt(() => post(`/api/friends/${f.id}/accept`)); if (r) toast(`You and ${f.name} are friends now`); }
    else if (b.dataset.remove) await attempt(() => api(`/api/friends/${f.id}`, { method: "DELETE" }));
    else if (b.dataset.more !== undefined) return friendMenu(b, f);
    await loadFriends(); if (alive()) draw();
  };
  draw();
}

function friendMenu(anchor, f) {
  openMenu(anchor, [
    { text: "Message", icon: "i-chat", run: () => (location.hash = `#/messages/${f.id}`) },
    { text: "Compare taste", icon: "i-people", run: () => circles.compare(f) },
    together.blendRow(f),
    ...(loaded("gifts")?.friendRows(f) ?? []),
    { text: "Share a playlist with them", icon: "i-list", run: () => setTimeout(() => together.newMenu(anchor)) },
    ...(f.song?.id ? [{ text: `React to ${f.song.title}`, icon: "i-heart", run: () => setTimeout(() => circles.reactMenu(anchor, f)) }] : []),
    ...(f.song?.id ? [{ text: `Play ${f.song.title}`, icon: "i-play", run: () => ctx.play([f.song], 0, { source: null }) }, { text: "Add their song to the queue", icon: "i-plus", run: () => ctx.enqueue(f.song) }] : []),
    { sep: true },
    { text: "Remove friend", icon: "i-trash", run: async () => {
      if (!await confirmBox(`Remove ${f.name}?`, "You won't see each other anymore, and your messages with them are deleted from this PC. They're out of your groups, and you're out of theirs.", "Remove")) return;
      if (await attempt(() => api(`/api/friends/${f.id}`, { method: "DELETE" }))) { toast(`Removed ${f.name}`); location.hash = "#/friends"; await loadFriends(); if (onScreen("friends")) open.draw(); }
    } },
  ]);
}

// This week's favorites across friends, like Spotify's "with friends" lists.
let weekSongs = [];
function weekHTML(list) {
  const now = new Date(); now.setHours(0, 0, 0, 0); now.setDate(now.getDate() - ((now.getDay() + 6) % 7));
  const monday = now / 1000 - 2 * DAY;  // friends in other time zones start their week a bit earlier or later
  const weeks = list.filter((f) => f.week && f.week.start >= monday);
  if (!weeks.length) return "";
  const songs = new Map();
  for (const f of weeks) for (const s of f.week.songs) {
    const key = s.id ?? `${s.title}|${artists(s)}`, had = songs.get(key) ?? { ...s, plays: 0, who: [] };
    songs.set(key, { ...had, plays: had.plays + s.plays, who: [...had.who, f.name] });
  }
  weekSongs = [...songs.values()].sort((a, b) => b.who.length - a.who.length || b.plays - a.plays).slice(0, 10);
  const most = [...weeks].sort((a, b) => b.week.minutes - a.week.minutes), top = Math.max(1, most[0].week.minutes);
  return `<section class="friends-week"><h2 class="shelf-title">This week with friends</h2>
    <div class="week-bars">${most.map((f) => `<a href="#/messages/${esc(f.id)}"><span>${esc(f.name)}</span><i style="--part:${f.week.minutes / top}"></i><b>${f.week.minutes.toLocaleString()} min</b></a>`).join("")}</div>
    <ol class="big-rows">${weekSongs.map((s, i) => `<li><span class="big-n">${i + 1}</span><button data-play data-week="${i}"${s.id ? "" : " disabled"} aria-label="Play ${esc(s.title)}">${coverHTML(s.cover)}<span><b>${esc(s.title)}</b><small>${esc(artists(s))}</small><small>${esc(s.who.join(", "))} • ${plural(s.plays, "play")}</small></span></button></li>`).join("")}</ol></section>`;
}
function playWeek(b) {
  if (b.dataset.week === undefined) return;
  const list = weekSongs.filter((s) => s.id), s = weekSongs[b.dataset.week];
  ctx.play(list, Math.max(0, list.indexOf(s)), { source: { href: "#/friends", title: "This week with friends", kind: "Friends" } });
}

// ---------- messages ----------
const stamp = (at) => {
  const d = new Date(at * 1000), today = new Date().toDateString() === d.toDateString();
  return d.toLocaleString(undefined, today ? { hour: "numeric", minute: "2-digit" } : { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
};
const STATE = { sending: "Sending", sent: "Sent", delivered: "Delivered", failed: "Not delivered. They haven't opened Pulsar in two weeks.", long: "Not sent, it was too long. Try it in two parts." };

export async function messagesPage(main, id, alive) {
  later("gifts").catch(() => {});  // voice notes, ready before you tap one: a phone only plays what a tap started
  if (!id) return chatList(main, alive);
  const gid = id.match(/^group-([0-9a-f]{32})$/)?.[1];
  if (!gid && !/^[0-9a-f]{64}$/.test(id)) throw new Error("That conversation isn't here anymore.");
  const base = gid ? `/api/groups/${gid}` : `/api/friends/${id}`;
  const who = () => (gid ? friends.groups?.find((g) => g.id === gid) : friends.friends.find((f) => f.id === id));
  let from = 0;  // where in the song a moment starts
  let list = [], more = false, song = null, moment = false, voice = null, drawn = "";
  const read = () => !document.hidden && who()?.unread && post(`${base}/read`).then(loadFriends).catch(() => {});
  const fetchNew = async () => {
    const r = await api(`${base}/messages`);
    const old = list.filter((m) => m.at < (r.messages[0]?.at ?? 0));
    if (!old.length) more = r.more;
    list = [...old, ...r.messages];
  };
  await Promise.all([loadFriends(), fetchNew()]);
  if (!alive()) return;
  if (!who()) throw new Error(gid ? "That group isn't here anymore." : "That friend isn't in your list anymore.");
  main.innerHTML = `<div class="chat">
    <header class="chat-head"></header><div class="chat-log" role="log" aria-label="Messages"></div>
    <form class="chat-form"><div class="chat-song" hidden></div><button type="button" class="round-btn" data-attach aria-label="Send the song that's playing" title="Send the song that's playing"><svg><use href="#i-note"/></svg></button>${gid ? "" : `<button type="button" class="round-btn" data-record aria-label="Record a voice note" title="Record a voice note, up to 10 seconds"><svg><use href="#i-mic"/></svg></button>`}
      <textarea rows="1" maxlength="1000" placeholder="Message" aria-label="Message"></textarea><button class="round-btn send" aria-label="Send"><svg><use href="#i-send"/></svg></button></form></div>`;
  const log = $(".chat-log", main), box = $("textarea", main), extra = $(".chat-song", main);

  function drawLog() {
    const f = who();
    if (!f) return;
    $(".chat-head", main).innerHTML = `<a class="round-btn only-phone" data-back href="#/friends" aria-label="Back"><svg><use href="#i-chev-left"/></svg></a>${gid ? circles.groupPic(f) : avatar(f.name, { id: f.id })}<span><b>${esc(f.name)}</b><small>${gid ? esc(circles.names(f)) : f.song ? `${f.live ? "Listening to" : `${ago(f.at)} ago:`} ${esc(songLine(f))}` : ""}</small></span>
      ${f.song?.id ? `<button class="icon-btn react-btn" data-react aria-label="React to ${esc(f.song.title)}" title="React" aria-haspopup="menu">${friends.reactions[0]}</button>` : ""}
      ${f.song?.id ? `<button class="icon-btn" data-their aria-label="Play ${esc(f.song.title)}"><svg><use href="#i-play"/></svg></button>` : ""}
      <button class="icon-btn" data-menu aria-label="More" aria-haspopup="menu"><svg><use href="#i-more"/></svg></button>`;
    const html = (more ? `<button class="ghost small" data-older>Show older</button>` : "") + (list.map((m, i) => {
      const p = list[i - 1], n = list[i + 1];
      const t = m.track;
      return `${!p || m.at - p.at > 3600 ? `<time>${stamp(m.at)}</time>` : ""}<div class="msg${m.mine ? " mine" : ""}${m.react ? " react" : ""}" data-i="${i}">
        ${gid && !m.mine && p?.who !== m.who ? `<small>${esc(m.name)}</small>` : ""}
        ${m.voice ? `<button class="msg-voice" data-voice><svg aria-hidden="true"><use href="#i-play"/></svg><i aria-hidden="true"></i><span>Voice note, ${circles.clock(Math.round(m.voice))}</span></button>` : ""}
        ${t ? `<button class="msg-song" data-song${t.id ? "" : " disabled"}>${coverHTML(t.cover)}<span><b>${esc(t.title)}</b><small>${m.start ? `From ${circles.clock(m.start)} • ` : ""}${esc(artists(t))}</small></span>${t.id ? `<svg aria-hidden="true"><use href="#i-play"/></svg>` : ""}</button>` : ""}
        ${m.text && !(m.voice && m.text === "Sent a voice note") ? `<p>${esc(m.text)}</p>` : ""}${m.mine && (!n?.mine || m.state === "failed" || m.state === "long") ? `<small>${STATE[m.state] ?? ""}</small>` : ""}${m.mine && m.heard ? `<small class="heard">${m.liked ? `<svg aria-hidden="true"><use href="#i-heart"/></svg>` : ""}${esc(f.name)} ${m.liked ? "liked it" : "played it"} ${esc(ago(m.heard))}</small>` : ""}</div>`;
    }).join("") || `<p class="empty">Say hi to ${esc(f.name)}. You can send songs too: use the note button here, or a song's menu.</p>`);
    if (html === drawn) return;
    const atEnd = !drawn || log.scrollHeight - log.scrollTop - log.clientHeight < 80;
    drawn = html;
    log.innerHTML = html;
    if (atEnd) log.scrollTop = log.scrollHeight;
  }
  const drawSong = () => {
    extra.hidden = !song && !voice;
    extra.innerHTML = (voice ? `<span class="voice-in"><button type="button" class="chip small" data-hear>Your voice, ${circles.clock(Math.round(voice.seconds))}</button><button type="button" class="icon-btn" data-mute aria-label="Don't send your voice"><svg><use href="#i-x"/></svg></button></span>` : "") + (song ? `${coverHTML(song.cover)}<span><b>${esc(song.title)}</b><small>${esc(artists(song))}</small></span>${from > 3 ? `<button type="button" class="chip small" data-from aria-pressed="${moment}">From ${circles.clock(from)}</button>` : ""}<button type="button" class="icon-btn" data-drop aria-label="Don't send this song"><svg><use href="#i-x"/></svg></button>` : "");
  };
  open = { kind: "chat", id, alive, draw: async () => { await fetchNew().catch(() => {}); if (alive()) { drawLog(); read(); } } };
  const send = async () => {
    const text = box.value.trim();
    if (!text && !song && !voice) return;
    const r = await attempt(() => voice ? loaded("gifts").sendVoice(id, voice, text, song, moment ? from : null) : post(`${base}/messages`, { text, track: song && store.clean(song), start: song && moment ? from : null }));
    if (!r) return;
    box.value = ""; song = voice = null; moment = false; drawSong(); grow();
    list.push(r); drawLog(); log.scrollTop = log.scrollHeight;
  };
  const grow = () => { box.style.height = ""; box.style.height = `${Math.min(140, box.scrollHeight)}px`; };
  box.addEventListener("input", grow);
  box.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing && matchMedia("(pointer: fine)").matches) { e.preventDefault(); send(); } });
  $(".chat-form", main).addEventListener("submit", (e) => { e.preventDefault(); send(); });
  $(".chat", main).addEventListener("click", async (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.attach !== undefined) { song = ctx.current(); from = song ? ctx.position() : 0; moment = false; if (!song) toast("Play a song first, then send it from here"); drawSong(); }
    if (b.dataset.record !== undefined) { const v = await use("gifts", (m) => m.record(b)); if (v && alive()) { voice = v; drawSong(); if (!song) toast("Add the song it's about with the note button, or send it as it is"); } return; }
    if (b.dataset.hear !== undefined) { const a = new Audio(URL.createObjectURL(voice.blob)); a.play(); return; }
    if (b.dataset.mute !== undefined) { voice = null; drawSong(); }
    if (b.dataset.voice !== undefined) return void use("gifts", (m) => m.hear(list[b.closest(".msg").dataset.i].id));
    if (b.dataset.from !== undefined) { moment = !moment; drawSong(); }
    if (b.dataset.react !== undefined) return circles.reactMenu(b, who());
    if (b.dataset.drop !== undefined) { song = null; drawSong(); }
    if (b.dataset.their !== undefined) ctx.play([who().song], 0, { source: null });
    if (b.dataset.menu !== undefined) gid ? circles.groupMenu(b, who()) : friendMenu(b, who());
    if (b.dataset.song !== undefined) { const m = list[b.closest(".msg").dataset.i]; if (m.voice) await use("gifts", (g) => g.hear(m.id)); circles.playFrom(m.track, m.start); }
    if (b.dataset.older !== undefined) {
      const r = await attempt(() => api(`${base}/messages?before=${list[0].at}`));
      if (!r || !alive()) return;
      const height = log.scrollHeight;
      list = [...r.messages, ...list]; more = r.more; drawLog(); log.scrollTop = log.scrollHeight - height;
    }
  });
  drawLog(); read();
}

async function chatList(main, alive) {
  open = { kind: "chat", id: null, alive, draw: () => draw() };
  await loadFriends();
  const draw = () => {
    const list = [...friends.friends.filter((f) => f.state === "friend"), ...(friends.groups ?? [])].sort((a, b) => (b.last?.at ?? 0) - (a.last?.at ?? 0));
    main.innerHTML = `<div class="page">${subHead("Messages")}<h1 class="page-title">Messages</h1>
      ${list.map(friendRow).join("") || `<p class="empty">Messages with friends show up here. <a href="#/friends"><b>${friends.on ? "Add a friend" : "Turn on friends"}</b></a></p>`}</div>`;
  };
  if (alive()) draw();
}

/** Friends and groups a message can go to. */
export const friendsToWrite = () => [...friends.friends.filter((f) => f.state === "friend"), ...(friends.groups ?? [])];

/** "Send to a friend" in a song's menu (main.js). Empty when there's nobody to send it to. */
export function sendMenu(t) {
  const list = friends.friends.filter((f) => f.state === "friend");
  const at = ctx.current()?.id === t.id ? ctx.position() : 0;  // it's playing: this exact moment can go along
  const to = (start) => [...list, ...(friends.groups ?? [])].map((f) => ({ text: f.name, run: async () => {
    if (await attempt(() => post(`${f.members ? "/api/groups" : "/api/friends"}/${f.id}/messages`, { track: store.clean(t), start }))) toast(start ? `Sent to ${f.name}, from ${circles.clock(start)}` : `Sent to ${f.name}`, { action: "Open", run: () => (location.hash = `#/messages/${chatId(f)}`) });
  } }));
  return [...to(null), ...(list.length && at > 3 ? [{ sep: true }, { label: `Starting at ${circles.clock(at)}, where you are now` }, ...to(Math.max(1, at - 1))] : []),
    ...(list.length ? [{ sep: true }, { text: "Make it my song of the day", icon: "i-calendar", run: () => circles.pickDay(t) }] : [])];
}

// ---------- concerts ----------
export const showHTML = (c, withArtist = true) => {
  const d = new Date(`${c.day}T12:00`);
  const time = c.time ? new Date(`${c.day}T${c.time}`).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" }) : "";
  const tag = c.url ? ["a", ` href="${esc(c.url)}" target="_blank" rel="noopener"`] : ["div", ""];
  return `<${tag[0]} class="show"${tag[1]}><span class="show-day"><small>${d.toLocaleDateString(undefined, { month: "short" })}</small><b>${d.getDate()}</b></span>
    <span><b>${esc(withArtist ? c.artist : c.city)}</b><small>${esc([d.toLocaleDateString(undefined, { weekday: "short" }), time, c.venue, withArtist && c.city].filter(Boolean).join(" • "))}</small>${c.with?.length ? `<small>With ${esc(c.with.join(", "))}</small>` : ""}</span>
    ${c.seen === false && withArtist ? `<i class="count">New</i>` : ""}${c.url ? `<span class="show-go">Tickets</span>` : ""}</${tag[0]}>`;
};

export async function concertsPage(main, _, alive) {
  let d = await api("/api/concerts");
  if (!alive()) return;
  const kid = active().kid;
  const draw = () => {
    const months = new Map();
    for (const c of d.concerts) {
      const m = new Date(`${c.day}T12:00`).toLocaleDateString(undefined, { month: "long", year: "numeric" });
      months.set(m, [...(months.get(m) ?? []), c]);
    }
    const setup = `<section class="block" id="concert-setup"><h2>${d.ready ? "Where you are" : "Set up concerts"}</h2>
      ${d.has_key ? "" : `<p>Pulsar gets concerts from Ticketmaster, which gives every person their own free key.</p>
        <ol class="steps"><li>Make a free account at <a href="https://developer-acct.ticketmaster.com/user/register" target="_blank" rel="noopener"><b>Ticketmaster for developers</b></a>. For the company or website it asks about, "personal" is fine.</li>
        <li>Open <b>My Apps</b> there and copy the <b>Consumer Key</b>.</li><li>Paste it here with your city.</li></ol>`}
      <form id="concert-form"><label>City<input name="place" autocomplete="off" maxlength="100" required placeholder="Chicago, or Portland, Maine" value="${esc(d.place)}"></label>
        <label>How far<select name="radius">${d.radii.map((r) => `<option value="${r}"${r === d.radius ? " selected" : ""}>${r} miles</option>`).join("")}</select></label>
        <label>Ticketmaster key<input name="key" autocomplete="off" spellcheck="false" maxlength="200"${d.has_key ? "" : " required"} placeholder="${d.has_key ? "Saved. Paste another to replace it" : "Consumer Key"}"></label>
        <button class="pill">${d.ready ? "Save" : "Find concerts"}</button></form>
      <p class="fine">Your city goes to Open-Meteo once to find it on the map. After that, your area and the names of the artists you follow or play most go to Ticketmaster once a day.</p></section>`;
    main.innerHTML = `<div class="page concerts-page">${subHead("Concerts")}<h1 class="page-title">Concerts</h1>
      ${d.error ? `<p class="status-line bad"><svg><use href="#i-x"/></svg>${esc(d.error)}</p>` : ""}
      ${d.ready ? `<p class="page-sub">Artists you follow or play a lot, within ${d.radius} miles of ${esc(d.place)}. <button class="ghost small" id="check-shows">Check now</button></p>` : ""}
      ${[...months].map(([m, list]) => `<h2 class="shelf-title">${esc(m)}</h2><div class="shows">${list.map((c) => `<div class="show-row">${showHTML(c)}<button class="icon-btn show-cal" data-id="${esc(c.id)}" aria-label="Add ${esc(c.artist)} to your calendar" title="Add to your calendar" aria-haspopup="menu"><svg><use href="#i-calendar"/></svg></button></div>`).join("")}</div>`).join("")
        || (d.ready ? `<p class="empty">${d.checked ? "Nothing near you right now. Pulsar looks every day and tells you when something comes up." : "Looking…"}</p>` : "")}
      <section class="been-to"></section>
      ${kid ? "" : setup}</div>`;
    gigsSection($(".been-to", main));
    $$(".show-cal", main).forEach((b) => b.addEventListener("click", () => calendarMenu(b, d.concerts.find((c) => c.id === b.dataset.id))));
    $("#check-shows", main)?.addEventListener("click", check);
    $("#concert-form", main)?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const f = e.target.elements, b = $(".pill", e.target);
      b.disabled = true;
      const r = await attempt(() => api("/api/concerts/setup", { method: "PUT", body: { place: f.place.value, radius: Number(f.radius.value), ...(f.key.value.trim() ? { key: f.key.value } : {}) } }));
      b.disabled = false;
      if (!r || !alive()) return;
      d = { ...r, concerts: [] };
      draw(); check();
    });
  };
  const check = async () => {
    const b = $("#check-shows", main);
    if (b) { b.disabled = true; b.textContent = "Checking…"; }
    const r = await attempt(() => post("/api/concerts/check"));
    if (r && alive()) { d = r; draw(); }
  };
  draw();
  if (d.unseen) { post("/api/concerts/seen").catch(() => {}); concertsNew = 0; changed(); }
}

// ---------- profiles and parental controls ----------
const pinBox = (title, text) => ask({ title, text, ok: "OK", placeholder: "PIN", pin: true });

export async function switchTo(p) {
  if (p.id === profiles.active) return;
  let pin = null;
  if (active().kid && profiles.has_pin) {
    pin = await pinBox("Parent PIN", `Enter the PIN to leave ${active().name}'s profile.`);
    if (!pin) return;
  }
  await attempt(() => post("/api/profiles/switch", { id: p.id, pin }));  // every page starts over when it worked
}

export async function profilesPage(main, arg, alive) {
  open = { kind: "profiles", alive, draw: () => draw() };
  await loadProfiles();
  if (!alive()) return;
  const kid = () => active().kid;
  const call = async (fn) => { const r = await attempt(fn); await loadProfiles(); if (alive()) draw(); return r; };
  const patch = (id, body) => call(() => api(`/api/profiles/${id}`, { method: "PATCH", body }));
  const setPin = async () => {
    const old = profiles.has_pin ? await pinBox("Your PIN now", "Enter the parent PIN you have.") : null;
    if (profiles.has_pin && !old) return false;
    const pin = await pinBox(profiles.has_pin ? "New PIN" : "Pick a parent PIN", "4 to 8 numbers. It's needed to leave a kid profile, so keep it from the kids.");
    if (!pin) return false;
    const r = await call(() => api("/api/profiles/pin", { method: "PUT", body: { new: pin, old } }));
    if (r) toast("PIN saved");
    return !!r;
  };
  const edit = (p) => `<section class="block profile-edit" data-id="${esc(p.id)}"><h2>${avatar(p.name, { color: p.color })} ${esc(profileName(p))}</h2>
    <div class="settings-row"><button class="ghost small" data-name>Change name</button>${p.id === "me" || p.id === profiles.active ? "" : `<button class="ghost small" data-delete>Delete profile</button>`}</div>
    <div class="colors" role="group" aria-label="Color">${profiles.colors.map((c) => `<button data-color="${c}" style="--av:${c}" aria-pressed="${c === p.color}" aria-label="Color ${c}"></button>`).join("")}</div>
    ${p.id === "me" ? "" : `<label class="switch"><input type="checkbox" data-kid${p.kid ? " checked" : ""}> Kid profile</label>
      <p class="setting-sub">Needs the parent PIN to leave, and can't change settings, limits, profiles or friends.</p>`}
    <h3>What ${p.id === "me" && !p.name ? "you" : esc(profileName(p))} can play</h3>
    ${[["explicit", "Explicit songs", "Songs YouTube Music marks with an E."], ["videos", "Videos and SoundCloud", "They have no explicit label, so nobody can check them. Off also leaves out songs saved before Pulsar kept the label: search for them again."], ["friends", "Friends and messages", ""]].map(([k, name, sub]) =>
      `<label class="switch"><input type="checkbox" data-limit="${k}"${p.limits[k] ? " checked" : ""}> ${name}</label>${sub ? `<p class="setting-sub">${sub}</p>` : ""}`).join("")}
    <h3>Blocked artists</h3><div class="chips" style="padding:0">${p.limits.artists.map((a, i) => `<button class="chip" data-unblock="${i}" aria-label="Unblock ${esc(a)}">${esc(a)} <svg width="12" height="12" aria-hidden="true"><use href="#i-x"/></svg></button>`).join("")}<button class="chip" data-block><svg width="12" height="12" aria-hidden="true"><use href="#i-plus"/></svg> Block an artist</button></div></section>`;
  const draw = () => {
    main.innerHTML = `<div class="page profiles-page">${subHead("Profiles", "", "#/settings")}<h1 class="page-title">Who's listening?</h1>
      <div class="who-grid">${profiles.profiles.map((p) => `<button data-switch="${esc(p.id)}"${p.id === profiles.active ? ' aria-current="true"' : ""}>${avatar(p.name, { color: p.color })}<b>${esc(profileName(p))}</b><small>${p.id === profiles.active ? "Listening now" : p.kid ? "Kid" : ""}</small></button>`).join("")}
        ${kid() ? "" : `<button data-new><span class="avatar add"><svg aria-hidden="true"><use href="#i-plus"/></svg></span><b>Add profile</b></button>`}</div>
      <p class="page-sub">Everyone gets their own likes, playlists, Recents, stats, friends and Spotify. Switching changes it on every device, because they all control one player. Downloads and local files are shared.</p>
      ${kid() ? "" : `<h2 class="shelf-title" id="parental">Parental controls</h2>
        <section class="block"><h2>Parent PIN</h2><p>${profiles.has_pin ? "Set. Kid profiles need it to switch to anyone else." : "You need one before you can make a kid profile."}</p>
          <div class="settings-row"><button class="${profiles.has_pin ? "ghost" : "pill"}" data-pin>${profiles.has_pin ? "Change PIN" : "Pick a PIN"}</button>${profiles.has_pin && !profiles.profiles.some((p) => p.kid) ? `<button class="ghost" data-pin-off>Remove PIN</button>` : ""}</div>
          <p class="fine">This stops kids in the app. It won't stop someone who knows their way around the PC's files.</p></section>
        ${profiles.profiles.map(edit).join("")}`}</div>`;
  };
  main.onsubmit = null;
  main.onchange = (e) => {
    const id = e.target.closest("[data-id]")?.dataset.id;
    if (!id || !main.querySelector(".profiles-page")) return;
    if (e.target.dataset.limit) patch(id, { limits: { [e.target.dataset.limit]: e.target.checked } });
    if (e.target.dataset.kid !== undefined) {
      const on = e.target.checked;
      (async () => { if (on && !profiles.has_pin && !(await setPin())) return draw(); patch(id, { kid: on }); })();
    }
  };
  main.onclick = async (e) => {
    const b = e.target.closest("button"), id = e.target.closest("[data-id]")?.dataset.id;
    if (!b || !main.querySelector(".profiles-page")) return;
    const p = profiles.profiles.find((x) => x.id === (b.dataset.switch ?? id));
    if (b.dataset.switch) return switchTo(p);
    if (b.dataset.new !== undefined) { const name = await ask({ title: "Who's this profile for?", placeholder: "Name", ok: "Create" }); if (name) call(() => post("/api/profiles", { name })); return; }
    if (b.dataset.pin !== undefined) return setPin();
    if (b.dataset.pinOff !== undefined) { const old = await pinBox("Your PIN now", "Enter it to remove it."); if (old) call(() => api("/api/profiles/pin", { method: "PUT", body: { new: null, old } })); return; }
    if (!p) return;
    if (b.dataset.name !== undefined) { const name = await ask({ title: "Name", value: p.name }); if (name) patch(id, { name }); }
    if (b.dataset.color) patch(id, { color: b.dataset.color });
    if (b.dataset.unblock !== undefined) patch(id, { limits: { artists: p.limits.artists.filter((_, i) => i !== Number(b.dataset.unblock)) } });
    if (b.dataset.block !== undefined) { const a = await ask({ title: "Block an artist", text: `${profileName(p)} won't be able to play their songs.`, placeholder: "Artist name", ok: "Block" }); if (a) patch(id, { limits: { artists: [...p.limits.artists, a] } }); }
    if (b.dataset.delete !== undefined && await confirmBox(`Delete ${p.name}?`, "Their likes, playlists, history, friends and messages are deleted from this PC. This can't be undone.")) call(() => api(`/api/profiles/${id}`, { method: "DELETE" }));
  };
  draw();
  if (arg === "parental") $("#parental", main)?.scrollIntoView();
}
