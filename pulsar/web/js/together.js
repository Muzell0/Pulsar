// Blend and shared playlists with friends (pulsar/together.py). people.js and the playlist page show the
// pieces from here.

import { api, post } from "./api.js";
import { attempt, confirmBox, esc, openMenu, plural, toast } from "./ui.js";
import * as store from "./store.js";
import { pickPeople } from "./circles.js";

let ctx, people;  // people: { friends(), avatar, reload() }
export const init = (c, p) => { ctx = c; people = p; };
const pals = () => (people.friends().friends ?? []).filter((f) => f.state === "friend");
const nameOf = (id) => pals().find((f) => f.id === id)?.name ?? "A friend";

// ---------- Blend ----------
export function blendRow(f) {
  const s = people.friends().blends?.[f.id];
  if (s === "on" || s === "waiting") return { text: `Blend with ${f.name}`, icon: "i-repeat", run: () => (s === "on" ? (location.hash = `#/mix/blend-${f.id}`) : toast(`Waiting for ${f.name}'s songs. Their PC has to be on.`)) };
  if (s === "asked") return { text: "Take back the Blend request", icon: "i-repeat", run: () => endBlend(f, true) };
  return { text: s === "wants" ? `Say yes to a Blend` : `Make a Blend with ${f.name}`, icon: "i-repeat", run: () => blend(f) };
}
export async function blend(f) {
  if (people.friends().blends?.[f.id] !== "wants" && !await confirmBox(`Make a Blend with ${f.name}?`, `You both get the same mix of your taste and theirs, new every day. For that, each of you sends the other up to 45 songs and 40 artists you play and like most, encrypted like messages. ${f.name} has to say yes first.`, "Ask them")) return;
  const r = await attempt(() => post(`/api/blends/${f.id}`));
  if (r) toast(r.blend === "asked" ? `Asked ${f.name}. The Blend shows up in Made for you when they say yes.` : `Making your Blend with ${f.name}`);
  people.reload();
}
export async function endBlend(f, quiet = false) {
  if (!quiet && !await confirmBox(`End your Blend with ${f.name}?`, "The mix goes away for both of you, and the songs you sent each other for it are deleted from both PCs.", "End it")) return false;
  await attempt(() => api(`/api/blends/${f.id}`, { method: "DELETE" }));
  people.reload();
  return true;
}
export const whoWords = (who, name) => ({ me: "You", them: name, both: "You both" })[who] ?? "";
export const blendHead = (b) => `<div class="blend-head"><b>${b.score}%</b><span>taste match${b.both.length ? `<small>You both love ${esc(b.both.slice(0, 3).join(", "))}</small>` : ""}</span>
  <button class="ghost small" data-end-blend>End this Blend</button></div>`;

// ---------- on the Friends page ----------
export function asksHTML(d) {
  const blends = Object.entries(d.blends ?? {}).filter(([, s]) => s === "wants").map(([id]) => `<div class="ask-card" data-blend-ask="${esc(id)}">${people.avatar(nameOf(id), { id })}<span><b>${esc(nameOf(id))} wants to make a Blend</b><small>A daily mix of both your tastes. You'd send each other the songs you play most.</small></span>
    <button class="pill" data-yes>Make it</button><button class="ghost" data-no>Not now</button></div>`);
  const lists = (d.shared ?? []).filter((s) => !s.playlist).map((s) => `<div class="ask-card" data-shared-ask="${esc(s.id)}"><span class="avatar"><svg aria-hidden="true"><use href="#i-list"/></svg></span><span><b>${esc(s.by)} shared ${esc(s.name)}</b><small>A playlist you can both add to</small></span>
    <button class="pill" data-yes>Add it</button><button class="ghost" data-no>Not now</button></div>`);
  return [...blends, ...lists].join("");
}
export function sectionHTML(d) {
  const on = Object.entries(d.blends ?? {}).filter(([, s]) => s !== "wants"), lists = (d.shared ?? []).filter((s) => s.playlist);
  const words = { on: "New every day", waiting: "Waiting for their songs", asked: "Waiting for them to say yes" };
  return `<div class="shelf-head"><h2 class="shelf-title">Blends and shared playlists</h2><button class="ghost small" data-new-together aria-haspopup="menu">New</button></div>
    ${on.map(([id, s]) => { const inside = `<span class="blend-pic" aria-hidden="true">${people.avatar("You", { id: "me" })}${people.avatar(nameOf(id), { id })}</span><span><b>You and ${esc(nameOf(id))}</b><small>${words[s]}</small></span>`;
      return s === "on" ? `<a class="friend-row" href="#/mix/blend-${esc(id)}">${inside}</a>` : `<div class="friend-row">${inside}</div>`; }).join("")}
    ${lists.map((s) => `<a class="friend-row" href="#/playlist/${esc(s.playlist)}"><span class="avatar"><svg aria-hidden="true"><use href="#i-list"/></svg></span><span><b>${esc(s.name)}</b><small>${esc(withWho(s))}</small></span></a>`).join("")}
    ${on.length || lists.length ? "" : `<p class="empty">A daily mix of two tastes, or a playlist everyone adds to.</p>`}`;
}
export function newMenu(anchor) {
  const blends = people.friends().blends ?? {}, free = pals().filter((f) => !blends[f.id] || blends[f.id] === "wants");
  openMenu(anchor, [
    { text: "Make a Blend", icon: "i-repeat", sub: () => (free.length ? free.map((f) => ({ text: f.name, run: () => blend(f) })) : [{ label: "You have one with everyone" }]) },
    { text: "Share a playlist", icon: "i-list", sub: () => own().slice(0, 40).map((p) => ({ text: p.name, run: () => shareWith(p) })) },
  ]);
}
const own = () => (store.summary.playlists ?? []).filter((p) => p.origin !== "spotify-sync");
/** The Yes and Not now buttons on the cards above. */
export async function onClick(b) {
  if (b.dataset.newTogether !== undefined) { newMenu(b); return true; }
  const card = b.closest("[data-blend-ask], [data-shared-ask]"), yes = b.dataset.yes !== undefined;
  if (!card) return false;
  if (card.dataset.blendAsk) {
    const f = pals().find((x) => x.id === card.dataset.blendAsk);
    if (f) await (yes ? blend(f) : endBlend(f, true));
  } else {
    const id = card.dataset.sharedAsk, r = await attempt(() => (yes ? post(`/api/shared/${id}/join`) : api(`/api/shared/${id}`, { method: "DELETE" })));
    if (r && yes) { await store.refreshLibrary(); toast(`${r.name} is in your library. The songs come in as soon as ${r.by}'s PC is on.`); location.hash = `#/playlist/${r.playlist}`; }
    people.reload();
  }
  return true;
}

// ---------- shared playlists ----------
export const withWho = (s) => { const n = [...(s.mine ? [] : [s.by]), ...s.people.filter((p) => p.on && p.name !== s.by).map((p) => p.name)]; return n.length ? `With ${n.join(", ")}` : "Nobody has said yes yet"; };
/** Above the songs, when the playlist can't hold more. */
export const fullHTML = (s) => (s?.left_out ? `<p class="status-line">A shared playlist holds ${s.most} songs. ${plural(s.left_out, "song")} here ${s.left_out === 1 ? "is" : "are"} only yours: the others don't get ${s.left_out === 1 ? "it" : "them"} until you take some out.</p>` : "");
export async function shareWith(p, has = []) {
  const from = pals().filter((f) => !has.includes(f.id));
  if (!from.length) return toast(pals().length ? "All your friends are in it" : "Add a friend first (Friends, in the top bar)");
  const got = await pickPeople({ title: `Share ${p.name}`, ok: "Share", from, text: "They get the songs, and the flags you put in long mixes." });
  if (!got?.ids.length) return;
  const r = await attempt(() => post("/api/shared", { playlist: p.id, friends: got.ids }));
  if (r) { toast(`Asked ${plural(got.ids.length, "friend")}. Everyone who says yes can add songs and take them out.`); people.reload(); ctx.go(); }
}
/** Rows for a playlist's ••• menu. */
export function menuRows(p) {
  const s = p.shared;
  if (!people.friends().on && !s) return [];
  if (!s) return [{ text: "Share with friends", icon: "i-people", run: () => shareWith(p) }];
  const stop = async () => {
    if (!await confirmBox(s.mine ? `Stop sharing ${p.name}?` : `Leave ${p.name}?`, "Everyone keeps the songs that are in it now, as a playlist of their own.", s.mine ? "Stop sharing" : "Leave")) return;
    if (await attempt(() => api(`/api/shared/${s.id}`, { method: "DELETE" }))) { people.reload(); ctx.go(); }
  };
  return [
    { label: withWho(s) },
    ...(s.mine ? [{ text: "Add people", icon: "i-plus", run: () => shareWith(p, s.people.map((x) => x.id)) },
      ...(s.people.length ? [{ text: "Take someone out", icon: "i-x", sub: () => s.people.map((x) => ({ text: x.on ? x.name : `${x.name} (asked)`, run: () => attempt(() => api(`/api/shared/${s.id}?friend=${x.id}`, { method: "DELETE" })).then((r) => r && ctx.go()) })) }] : [])] : []),
    { text: s.mine ? "Stop sharing" : "Leave this playlist", icon: "i-people", run: stop },
  ];
}

export function onEvent(msg) {
  const open = (text, href) => toast(text, { action: "Show", run: () => (location.hash = href) });
  if (msg.blend_ask) open(`${msg.blend_ask} wants to make a Blend with you`, "#/friends");
  if (msg.blend_new) open(`Your Blend with ${msg.blend_new} is ready`, `#/mix/blend-${msg.blend}`);
  if (msg.shared_new) open(`${msg.by} shared a playlist with you: ${msg.shared_new}`, "#/friends");
  if (msg.shared_joined) open(`${msg.by} joined ${msg.shared_joined}`, `#/playlist/${msg.playlist}`);
  if (msg.shared_gone) toast(`${msg.shared_gone} isn't shared anymore. You keep the songs.`);
  if (msg.shared_full) toast(`${msg.shared_full} is full. ${plural(msg.left, "song")} you added stay${msg.left === 1 ? "s" : ""} with you, the others don't get ${msg.left === 1 ? "it" : "them"}.`);
  if (msg.shared_added) open(`${msg.by} added ${plural(msg.shared_added, "song")} to ${msg.in}`, `#/playlist/${msg.playlist}`);
  if (msg.playlist) { store.refreshLibrary(); if (location.hash === `#/playlist/${msg.playlist}`) ctx.go(); }
}
