// More with friends: group chats, reactions, moments, the song of the day, and how alike your taste is
// (pulsar/circles.py). people.js has the friends and messages pages these show up on.

import { api, post } from "./api.js";
import { $, $$, esc, artists, toast, attempt, ask, confirmBox, coverHTML, openMenu, openDialog } from "./ui.js";
import * as store from "./store.js";

let ctx, people;  // people: { friends(), avatar, reload() }
export const init = (c, p) => { ctx = c; people = p; };

export const clock = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
const list = () => people.friends().friends.filter((f) => f.state === "friend");

/** Play a song someone sent, from the second they picked. */
export async function playFrom(t, start = 0) {
  if (await ctx.play([t], 0, { source: null }) && start) ctx.seek(start);
}

// ---------- reactions ----------
export function reactMenu(anchor, f) {
  openMenu(anchor, [{ label: `${f.song.title}, to ${f.name}` }, ...people.friends().reactions.map((e) => ({ text: e, cls: "emoji", run: () => react(f, e) }))]);
}
export async function react(f, emoji) {
  const r = await attempt(() => post(`/api/friends/${f.id}/messages`, { text: emoji, track: store.clean(f.song), react: true }));
  if (r) { toast(`${emoji} sent to ${f.name}`); people.reload(); }
}

// ---------- groups ----------
export const groupPic = (g) => `<span class="avatar group" aria-hidden="true">${g.members.filter((m) => !m.me).slice(0, 2).map((m) => people.avatar(m.name, { id: m.id })).join("") || `<svg><use href="#i-people"/></svg>`}</span>`;
export const names = (g) => g.members.map((m) => m.name).join(", ");

export function pickPeople({ title, ok, text = "", name = null, from = list() }) {
  const d = openDialog("people-dialog", "people-dialog");
  d.innerHTML = `<form method="dialog"><h2>${esc(title)}</h2>${text ? `<p class="page-sub">${esc(text)}</p>` : ""}
    ${name === null ? "" : `<label>Name<input name="name" maxlength="40" required autocomplete="off" placeholder="Gym crew" value="${esc(name)}"></label>`}
    <div class="pick-list">${from.map((f) => `<label class="friend-row">${people.avatar(f.name, { id: f.id })}<span><b>${esc(f.name)}</b></span><input type="checkbox" value="${esc(f.id)}"></label>`).join("")}</div>
    <div class="dialog-actions"><button type="button" class="ghost" data-close>Cancel</button><button class="pill" value="ok">${esc(ok)}</button></div></form>`;
  $("[data-close]", d).onclick = () => d.close();
  d.returnValue = "";
  d.showModal();
  return new Promise((done) => d.addEventListener("close", () => done(d.returnValue === "ok" ? { name: $("[name=name]", d)?.value.trim(), ids: $$(":checked", d).map((x) => x.value) } : null), { once: true }));
}

export async function newGroup() {
  if (!list().length) return toast("Add a friend first, then you can make a group");
  const p = await pickPeople({ title: "New group", ok: "Make it", name: "" });
  if (!p) return;
  const g = await attempt(() => post("/api/groups", { name: p.name, add: p.ids }));
  if (g) { await people.reload(); location.hash = `#/messages/group-${g.id}`; }
}

export function groupMenu(anchor, g) {
  const patch = (body) => attempt(() => api(`/api/groups/${g.id}`, { method: "PATCH", body })).then((r) => r && people.reload());
  const rest = list().filter((f) => !g.members.some((m) => m.id === f.id)), others = g.members.filter((m) => !m.me);
  openMenu(anchor, [
    { label: names(g) },
    ...(g.mine ? [
      { text: "Rename", run: async () => { const name = await ask({ title: "Name of the group", value: g.name }); if (name) patch({ name }); } },
      ...(rest.length ? [{ text: "Add people", icon: "i-plus", run: async () => { const p = await pickPeople({ title: `Add to ${g.name}`, ok: "Add", from: rest }); if (p?.ids.length) patch({ add: p.ids }); } }] : []),
      ...(others.length ? [{ text: "Take someone out", icon: "i-x", sub: () => others.map((m) => ({ text: m.name, run: () => patch({ remove: [m.id] }) })) }] : []),
    ] : []),
    { text: "Playlist battle", icon: "i-star", run: () => (location.hash = `#/battle/${g.id}`) },
    { sep: true },
    { text: g.mine ? "End this group" : "Leave this group", icon: "i-trash", run: async () => {
      if (!await confirmBox(g.mine ? `End ${g.name}?` : `Leave ${g.name}?`, `${g.mine ? "It ends for everyone in it, and its" : "Its"} messages are deleted from this PC.`, g.mine ? "End it" : "Leave")) return;
      if (await attempt(() => api(`/api/groups/${g.id}`, { method: "DELETE" }))) { location.hash = "#/messages"; people.reload(); }
    } },
  ]);
}

// ---------- the song of the day ----------
let days = null;
export async function loadDays() { days = await api("/api/day-songs").catch(() => days); return days; }
const today = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };
const dayName = (d) => new Date(`${d}T12:00`).toLocaleDateString(undefined, { weekday: "long", month: "short", day: "numeric" });

export function daysHTML() {
  if (!days?.on) return "";
  const now = days.days.find((d) => d.day === today()), before = days.days.filter((d) => d !== now);
  const card = (p) => `<button class="day-pick" data-day-song${p.song.id ? "" : " disabled"} data-id="${esc(p.song.id ?? "")}" aria-label="Play ${esc(p.song.title)}, ${esc(p.name)}'s pick">${coverHTML(p.song.cover)}<small>${esc(p.name)}</small><b>${esc(p.song.title)}</b><span>${esc(p.note ? `“${p.note}”` : artists(p.song))}</span></button>`;
  const mine = now?.picks.some((p) => !p.who);
  return `<section class="day-songs"><div class="shelf-head"><h2 class="shelf-title">Song of the day</h2><button class="ghost small" id="pick-day">${mine ? "Change yours" : "Pick yours"}</button></div>
    ${now ? `<div class="day-row">${now.picks.map(card).join("")}</div>` : `<p class="empty">Nobody picked one today yet. Everyone gets one song a day.</p>`}
    ${days.share ? "" : `<p class="fine">You don't share what you're listening to, so friends don't see your pick.</p>`}
    ${before.length ? `<details><summary>Days before</summary>${before.map((d) => `<h3>${esc(dayName(d.day))}</h3><div class="day-row">${d.picks.map(card).join("")}</div>`).join("")}</details>` : ""}</section>`;
}
export async function pickDay(t = ctx.current()) {
  if (!t) return toast("Play the song you want to pick first, or use its ••• menu");
  const note = await ask({ title: `${t.title}: your song of the day`, text: "Say why, if you like. Friends see it with the song.", ok: "Pick it", placeholder: "On repeat since Tuesday" });
  if (note === null) return;
  const r = await attempt(() => api("/api/day-songs", { method: "PUT", body: { track: store.clean(t), note: note.slice(0, 140) } }));
  if (r) { days = r; toast(`${t.title} is your song of the day`); people.reload(); }
}
export function playDay(id) {
  const all = days.days.flatMap((d) => d.picks.map((p) => p.song)).filter((s) => s.id), songs = [...new Map(all.map((s) => [s.id, s])).values()];
  ctx.play(songs, songs.findIndex((s) => s.id === id), { source: { href: "#/friends", title: "Song of the day", kind: "Friends" } });
}

// ---------- taste ----------
let comparing = null;
export async function compare(f) {
  const d = openDialog("taste-dialog", "taste-dialog");
  const draw = (t) => {
    const chips = (title, names) => (names?.length ? `<h3>${esc(title)}</h3><div class="chips flat">${names.map((n) => `<a class="chip small" href="#/search/${encodeURIComponent(n)}">${esc(n)}</a>`).join("")}</div>` : "");
    d.innerHTML = `<h2>You and ${esc(f.name)}</h2>${t.score === null ? `<p>Asked ${esc(f.name)}'s Pulsar for their top artists. The score shows up here as soon as it answers, which it can only do while their PC is on and they share what they listen to.</p>`
      : `<div class="taste-score" style="--part:${t.score / 100}"><b>${t.score}%</b><span>${t.score > 75 ? "Basically the same person" : t.score > 45 ? "A lot in common" : t.score > 15 ? "Some overlap" : "Opposite ends of the record store"}</span></div>
        ${chips("You both love", t.both)}${chips(`Only ${f.name}`, t.theirs)}${chips("Only you", t.mine)}
        <p class="fine">From the artists you each play and like most. Your list of up to 40 artist names went to ${esc(f.name)}, encrypted like messages.</p>`}
      <div class="dialog-actions"><button class="pill" data-close>Done</button></div>`;
    d.onclick = (e) => { if (e.target.closest("[data-close], a")) d.close(); };
  };
  const t = await attempt(() => post(`/api/friends/${f.id}/taste`));
  if (!t) return;
  draw(t);
  comparing = { id: f.id, draw };
  d.showModal();
  d.addEventListener("close", () => { comparing = null; }, { once: true });
}
export async function onTaste(id) {
  if (comparing?.id !== id) return;
  const t = await api(`/api/friends/${id}/taste`).catch(() => null);
  if (t && comparing?.id === id) comparing.draw(t);
}

// ---------- the five songs that sum you up ----------
let fives = {};
export function fivesHTML(d, friends) {
  fives = { me: (d.five ?? []).filter((t) => t.id), ...Object.fromEntries(friends.map((f) => [f.id, (f.five ?? []).filter((t) => t.id)])) };
  const row = (id, name, songs) => `<li><button data-five="${esc(id)}"${fives[id]?.length ? "" : " disabled"}><span class="five-covers">${songs.map((t) => coverHTML(t.cover)).join("")}</span><b>${esc(name)}</b><small>${esc(songs.map((t) => t.title).join(", ") || "Not picked yet")}</small></button></li>`;
  return `<section><div class="shelf-head"><h2 class="shelf-title">Top five</h2><button class="ghost small" id="pick-five">${d.five?.length ? "Change yours" : "Pick yours"}</button></div>
    <p class="page-sub">The songs that sum each of you up.</p><ul class="fives">${row("me", "You", d.five ?? [])}${friends.filter((f) => f.five?.length).map((f) => row(f.id, f.name, f.five)).join("")}</ul></section>`;
}
export const playFive = (id) => fives[id]?.length && ctx.play(fives[id], 0, { source: null, shuffle: false });
export async function pickFive(done) {
  const { tracks } = await api("/api/likes"), liked = tracks.filter((t) => t.id);
  let five = [...(fives.me ?? [])];
  const d = openDialog("five-dialog", "sift-dialog");
  d.innerHTML = `<form method="dialog"><h2>Your top five</h2><p class="page-sub">Friends see these on their Friends page.</p><ol class="five-now"></ol>
    <input type="search" class="copy-field" placeholder="Find in your likes" aria-label="Find in your likes"><ul class="pick-list"></ul>
    <div class="dialog-actions"><button type="button" class="ghost" data-close>Cancel</button><button class="pill">Save</button></div></form>`;
  const draw = () => {
    const q = $("input", d).value.toLowerCase();
    $(".five-now", d).innerHTML = [0, 1, 2, 3, 4].map((i) => (five[i] ? `<li><button type="button" data-out="${i}" aria-label="Take ${esc(five[i].title)} out">${coverHTML(five[i].cover)}<small>${esc(five[i].title)}</small></button></li>` : `<li><span class="cover blank"></span></li>`)).join("");
    $(".pick-list", d).innerHTML = liked.filter((t) => `${t.title} ${artists(t)}`.toLowerCase().includes(q)).slice(0, 60).map((t) => `<li><label><input type="checkbox" value="${esc(t.id)}"${five.some((x) => x.id === t.id) ? " checked" : ""}>${coverHTML(t.cover)}<span>${esc(t.title)}</span><small>${esc(artists(t))}</small></label></li>`).join("");
  };
  $("input", d).oninput = draw;
  d.onchange = (e) => {
    if (e.target.type !== "checkbox") return;
    const t = liked.find((x) => x.id === e.target.value);
    if (!e.target.checked) five = five.filter((x) => x.id !== t.id);
    else if (five.length >= 5) { e.target.checked = false; return toast("Take one out first. Five is five."); }
    else five.push(t);
    draw();
  };
  d.onclick = (e) => { const b = e.target.closest("button"); if (b?.dataset.out) { five.splice(b.dataset.out, 1); draw(); } if (b?.dataset.close !== undefined) d.close(); };
  $("form", d).onsubmit = async (e) => { e.preventDefault(); if (await attempt(() => api("/api/friends/me/five", { method: "PUT", body: { tracks: five.map((t) => ({ source: t.id.startsWith("sc:") ? "soundcloud" : "youtube", ...store.clean(t) })) } }))) { d.close(); done(); } };
  draw();
  d.showModal();
}
