// Three more games (#/games/daily, /line and /year): one famous song a day that's the same for everyone, a lyric
// with a word missing, and guessing the year. The questions come from pulsar/quiz.py.

import { api, post, streamUrl } from "./api.js";
import * as store from "./store.js";
import * as people from "./people.js";
import * as you from "./you.js";
import { GAMES, doors, more, needs } from "./games.js";
import { $, $$, artists, attempt, coverHTML, esc, openMenu, plural, toast } from "./ui.js";

let ctx;
export const init = (k) => { ctx = k; };
const KEY = "pulsar.quiz";
const kept = () => { try { return JSON.parse(localStorage.getItem(KEY) || "{}"); } catch { return {}; } };
const keep = (x) => { try { localStorage.setItem(KEY, JSON.stringify({ ...kept(), ...x })); } catch { /* private window */ } };
const back = `<a class="look-back" href="#/games">Games</a>`;
const ring = `<button class="guess-ring" data-hear aria-label="Play it"><svg viewBox="0 0 120 120" aria-hidden="true"><circle cx="60" cy="60" r="54"/><circle class="run" cx="60" cy="60" r="54" pathLength="1"/></svg><svg class="g" aria-hidden="true"><use href="#i-play"/></svg></button>`;
GAMES.unshift(["games/daily", "i-calendar", "Daily song", "One famous song a day, the same for all your friends"]);
GAMES.push(["games/line", "i-mic", "Finish the line", "A lyric with a word missing"], ["games/year", "i-clock", "Name the year", "Slide to when it came out. Closest wins"]);

/** Plays a piece of a song on this device, out of the queue. */
function player(cleanup) {
  const audio = new Audio();
  let timer = null, src = "";
  const stop = () => { clearTimeout(timer); audio.pause(); $$(".guess-ring.on").forEach((r) => r.classList.remove("on")); };
  cleanup(() => { stop(); audio.removeAttribute("src"); audio.load(); });
  return {
    stop,
    /** From `at`, for `length` seconds (null: until stopped). */
    async clip(id, at, length, el) {
      stop(); ctx.pause();
      el?.classList.add("wait");
      const go = () => new Promise((done, no) => {
        audio.onplaying = () => { audio.onplaying = null; done(); };
        audio.onerror = () => no(new Error("That song wouldn't play right now"));
        const from = () => { if (at && audio.seekable.length && audio.seekable.end(0) >= at) audio.currentTime = at; else if (!at) audio.currentTime = 0; audio.play().catch(no); };
        if (src !== id) { src = id; audio.src = streamUrl(id); audio.onloadedmetadata = () => { audio.onloadedmetadata = null; from(); }; audio.load(); } else from();
      });
      try { await go(); } catch (e) { src = ""; toast(e.name === "NotAllowedError" ? "Tap play to hear it" : e.message); return false; } finally { el?.classList.remove("wait"); }
      if (el) { el.style.setProperty("--clip", `${length}s`); void el.offsetWidth; el.classList.add("on"); }
      if (length) timer = setTimeout(stop, length * 1000);
      return true;
    },
  };
}

// ---------- the daily song ----------
const STEPS = [1, 2, 4, 7, 11, 16];
const today = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };
const plain = (s) => s.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/\(.*?\)/g, "").replace(/[^a-z0-9 ]/g, "").replace(/\s+/g, " ").trim();
export const squares = (tries, won) => STEPS.map((_, i) => (i < tries.length ? (won && i === tries.length - 1 ? "🟩" : tries[i] ? "🟥" : "⬛") : "⬜")).join("");
async function daily(main, alive, cleanup) {
  const day = today(), [d, list] = await Promise.all([api(`/api/daily?day=${day}`), fetch("hits.txt").then((r) => r.text())]);
  if (!alive()) return;
  if (!d.track && !(kept().daily ?? {})[day]?.done) {
    main.innerHTML = `<div class="page guess">${back}<h1 class="page-title">Daily song ${d.number}</h1><p class="empty">${esc(d.error)}</p><p class="centered-row"><button class="pill" data-retry>Try again</button></p><h2 class="shelf-title">Play something else</h2>${doors("games/daily")}</div>`;
    $("[data-retry]", main).onclick = async (e) => { const b = e.currentTarget; b.disabled = true; b.textContent = "Looking…"; await attempt(() => daily(main, alive, cleanup)); b.disabled = false; b.textContent = "Try again"; };
    return;
  }
  const songs = list.trim().split("\n").map((l) => { const [, title, artist] = l.split("|"); return { title, artist, find: plain(`${title} ${artist}`) }; }).sort((a, b) => a.title.localeCompare(b.title));
  const all = kept().daily ?? {}, p = player(cleanup);
  let me = all[day] ?? { tries: [], done: false, won: false };
  const save = () => keep({ daily: Object.fromEntries(Object.entries({ ...all, [day]: me }).slice(-400)) });
  const streak = () => { let n = 0; for (let x = new Date(); ; x.setDate(x.getDate() - 1)) { const k = `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, "0")}-${String(x.getDate()).padStart(2, "0")}`, g = k === day ? me : all[k]; if (!g?.won) return n; n += 1; } };
  const tryNow = (guess) => {
    p.stop();
    const right = guess && plain(guess.title) === plain(d.title) && plain(guess.artist) === plain(d.artist);
    me = { ...me, tries: [...me.tries, guess ? `${guess.title}, ${guess.artist}` : ""] };
    if (right || me.tries.length === STEPS.length) me = { ...me, done: true, won: !!right };
    save(); draw(true);
  };
  const draw = (auto) => {
    if (me.done) return end();
    const n = STEPS[me.tries.length], next = STEPS[me.tries.length + 1];
    main.innerHTML = `<div class="page guess">${back}<h1 class="page-title">Daily song ${d.number}</h1><p class="page-sub">${plural(n, "second")} from the start</p>${ring}
      <form class="daily-form"><input name="q" autocomplete="off" placeholder="Which song is it?" aria-label="Your guess" role="combobox" aria-expanded="false" aria-controls="daily-finds"><div id="daily-finds" role="listbox"></div></form>
      <ol class="daily-tries">${me.tries.map((t) => `<li>${t ? esc(t) : "<i>Skipped</i>"}</li>`).join("")}</ol>
      <button class="ghost" data-skip>${next ? `Skip, hear ${next - n} more` : "Give up"}</button></div>`;
    const hear = $("[data-hear]", main), q = $("[name=q]", main), box = $("#daily-finds", main);
    hear.onclick = () => p.clip(d.track.id, 0, n, hear);
    $("[data-skip]", main).onclick = () => tryNow(null);
    let found = [];
    q.oninput = () => { const w = plain(q.value).split(" ").filter(Boolean); found = w.length ? songs.filter((s) => w.every((x) => s.find.includes(x))).slice(0, 7) : []; box.innerHTML = found.map((s, i) => `<button type="button" role="option" data-i="${i}"><b>${esc(s.title)}</b><small>${esc(s.artist)}</small></button>`).join(""); q.setAttribute("aria-expanded", String(!!found.length)); };
    box.onclick = (e) => { const b = e.target.closest("button"); if (b) tryNow(found[b.dataset.i]); };
    $("form", main).onsubmit = (e) => { e.preventDefault(); if (found.length === 1 || (found[0] && plain(found[0].title) === plain(q.value))) tryNow(found[0]); else toast("Pick a song from the list"); };
    if (auto) hear.click();
  };
  const end = () => {
    const n = me.tries.length, score = `Pulsar daily song ${d.number}\n${squares(me.tries, me.won)}`, days = streak();
    main.innerHTML = `<div class="page guess">${back}<h1 class="page-title">${me.won ? (n === 1 ? "In one second!" : `Got it in ${n}`) : "Not today"}</h1>
      <div class="guess-cover">${coverHTML(d.track?.cover)}</div><h2>${esc(d.title)}</h2><p class="page-sub">${esc(d.artist)}, ${d.year}</p><p class="daily-score" aria-label="${me.won ? `Right after ${n}` : "Not guessed"}">${squares(me.tries, me.won)}</p>
      ${days > 1 ? `<p class="page-sub">${days} days in a row</p>` : ""}<div class="marks-act">${d.track ? `<button class="pill" data-play>Play it</button>` : ""}<button class="ghost" data-send>Send my score</button></div><p class="page-sub">A new song tomorrow.</p></div>`;
    if (d.track) $("[data-play]", main).onclick = () => ctx.play(store.absorb([d.track]), 0, { source: null });
    $("[data-send]", main).onclick = (e) => {
      const to = people.friendsToWrite();
      if (!to.length) return you.share(score);
      openMenu(e.currentTarget, [...to.map((f) => ({ text: f.name, run: async () => { if (await attempt(() => post(`${f.members ? "/api/groups" : "/api/friends"}/${f.id}/messages`, { text: score }))) toast(`Sent to ${f.name}`); } })), { sep: true }, { text: "Somewhere else", icon: "i-share", run: () => you.share(score) }]);
    };
  };
  draw();
}

// ---------- finish the line ----------
async function line(main, alive, cleanup) {
  const p = player(cleanup), seen = [];
  let score = 0, asked = 0;
  const turn = async () => {
    p.stop();
    main.innerHTML = `<div class="page guess">${back}<h1 class="page-title">Finish the line</h1><p class="empty"><span class="spinner" aria-hidden="true"></span> Finding a line…</p></div>`;
    const q = await api(`/api/quiz/line?skip=${seen.join(",")}`).catch((e) => ({ error: e.message }));
    if (!alive()) return;
    if (q.error) {
      needs(main, "Finish the line", `${asked ? `You got ${score} of ${asked}. ` : ""}${esc(q.error)}`, "games/line");
      $(".empty", main).insertAdjacentHTML("afterend", `<p class="centered-row"><button class="pill" data-retry>Try again</button></p>`);
      $("[data-retry]", main).onclick = turn;
      return;
    }
    seen.push(q.track.id); asked += 1;
    main.innerHTML = `<div class="page guess">${back}<h1 class="page-title">Finish the line</h1><p class="page-sub">${asked > 1 ? `${score} of ${asked - 1} so far` : "Which word is missing?"}</p>
      <blockquote class="quiz-line"><small>${esc(q.before)}</small><b>${esc(q.line).replace("____", "<i>?</i>")}</b></blockquote><div class="guess-picks">${q.choices.map((c, i) => `<button data-pick="${i}"><b>${esc(c)}</b></button>`).join("")}</div><div class="quiz-after"></div></div>`;
    $(".guess-picks", main).onclick = (e) => {
      const b = e.target.closest("[data-pick]");
      if (!b || b.disabled) return;
      const right = q.choices[b.dataset.pick] === q.answer;
      score += right;
      $$("[data-pick]", main).forEach((x) => { x.disabled = true; x.classList.toggle("yes", q.choices[x.dataset.pick] === q.answer); });
      if (!right) b.classList.add("no");
      $(".quiz-line i", main).outerHTML = `<mark>${esc(q.answer)}</mark>`;
      $(".page-sub", main).textContent = `${score} of ${asked}`;
      $(".quiz-after", main).innerHTML = `<div class="quiz-song">${coverHTML(q.track.cover)}<span><b>${esc(q.track.title)}</b><small>${esc(artists(q.track))}</small></span></div><button class="pill" data-next>Next line</button>`;
      $("[data-next]", main).onclick = turn;
      if (q.start !== null) p.clip(q.track.id, Math.max(0, q.start - 1), 8);
    };
  };
  turn();
}

// ---------- name the year ----------
const ROUNDS = 5;
export const yearPoints = (off) => (off === 0 ? 1000 : Math.max(0, 800 - (off - 1) * 80));
async function year(main, alive, cleanup) {
  const p = player(cleanup), FROM = 1960, TO = new Date().getFullYear();
  let g = null;
  const board = () => `<ol class="guess-board">${[...g.who].sort((a, b) => b.points - a.points).map((w) => `<li><b>${esc(w.name)}</b><span>${w.points.toLocaleString()}</span></li>`).join("")}</ol>`;
  const start = (said = "") => {
    const names = kept().names ?? ["You"];
    main.innerHTML = `<div class="page guess">${back}<h1 class="page-title">Name the year</h1><p class="lede">A song plays. Everyone slides to the year they think it came out. The closer, the more points.</p>${said ? `<p class="empty" role="status">${esc(said)}</p>` : ""}
      <form><label class="field">Songs<select name="from"><option value="">Famous songs</option><option value="yours">My own music</option></select></label>
      <div class="field">Who's playing<div class="players">${names.map((n) => `<input name="who" maxlength="20" value="${esc(n)}" aria-label="A player's name">`).join("")}<button type="button" class="ghost small" data-add>Add a player</button></div></div><button class="pill">Start</button></form></div>`;
    $("[data-add]", main).onclick = (e) => { if ($$("[name=who]", main).length < 8) { e.target.insertAdjacentHTML("beforebegin", `<input name="who" maxlength="20" placeholder="Name" aria-label="A player's name">`); e.target.previousElementSibling.focus(); } };
    $("form", main).onsubmit = (e) => {
      e.preventDefault();
      const names = $$("[name=who]", main).map((i) => i.value.trim()).filter(Boolean);
      if (!names.length) names.push("You");
      keep({ names });
      g = { yours: !!e.target.from.value, round: 0, seen: [], songs: [], who: names.map((name) => ({ name, points: 0 })) };
      round();
    };
  };
  const round = async () => {
    p.stop();
    main.innerHTML = `<div class="page guess">${back}<p class="empty"><span class="spinner" aria-hidden="true"></span> Picking a song…</p></div>`;
    const q = await api(`/api/quiz/year?yours=${g.yours}&skip=${g.seen.join(",")}`).catch((e) => ({ error: e.message }));
    if (!alive()) return;
    if (q.error) return start(q.error);
    g.seen.push(q.track.id); g.songs.push(q.track); g.said = [];
    ask(q, true);
  };
  const ask = (q, first) => {
    const i = g.said.length, who = g.who[i], several = g.who.length > 1;
    main.innerHTML = `<div class="page guess">${back}<p class="page-sub">Song ${g.round + 1} of ${ROUNDS}</p><h1 class="page-title">${several ? esc(who.name) : "What year?"}</h1>${ring}
      <div class="year-pick"><output>${g.at ?? 1995}</output><input type="range" min="${FROM}" max="${TO}" value="${g.at ?? 1995}" aria-label="The year"><div><button class="ghost small" data-by="-1" aria-label="A year earlier">−1</button><button class="pill" data-lock>${several ? "Lock it in" : "That's it"}</button><button class="ghost small" data-by="1" aria-label="A year later">+1</button></div></div></div>`;
    const el = $("[data-hear]", main), s = $("input[type=range]", main), show = () => { $("output", main).textContent = s.value; s.style.setProperty("--at", `${(s.value - FROM) / (TO - FROM) * 100}%`); };
    el.onclick = () => p.clip(q.track.id, Math.min((q.track.duration ?? 0) * 0.3, 60), 20, el);
    s.oninput = show; show();
    $$("[data-by]", main).forEach((b) => { b.onclick = () => { s.value = Number(s.value) + Number(b.dataset.by); show(); }; });
    $("[data-lock]", main).onclick = () => { g.said.push(Number(s.value)); g.at = 1995; g.said.length < g.who.length ? ask(q) : reveal(q); };
    if (first) el.click();
  };
  const reveal = (q) => {
    const off = g.said.map((y) => Math.abs(y - q.year)), best = Math.min(...off);
    g.who.forEach((w, i) => { w.points += yearPoints(off[i]); });
    g.round += 1;
    main.innerHTML = `<div class="page guess">${back}<h1 class="page-title">${q.year}</h1><div class="guess-cover">${coverHTML(q.track.cover)}</div><h2>${esc(q.track.title)}</h2><p class="page-sub">${esc(artists(q.track))}</p>
      <ul class="year-said">${g.who.map((w, i) => `<li${off[i] === best ? ' class="best"' : ""}><b>${esc(w.name)}</b><span>${g.said[i]}</span><small>${off[i] ? `${plural(off[i], "year")} off` : "Spot on"}, ${yearPoints(off[i])}</small></li>`).join("")}</ul>
      ${g.who.length > 1 ? board() : `<p class="guess-total">${g.who[0].points.toLocaleString()} points</p>`}<button class="pill" data-next>${g.round < ROUNDS ? "Next song" : "Finish"}</button></div>`;
    $("[data-next]", main).onclick = () => (g.round < ROUNDS ? round() : end());
  };
  const end = () => {
    p.stop();
    const top = [...g.who].sort((a, b) => b.points - a.points), tie = top[1]?.points === top[0].points, best = kept().bestYear ?? 0;
    if (top[0].points > best) keep({ bestYear: top[0].points });
    main.innerHTML = `<div class="page guess">${back}<h1 class="page-title">${top.length > 1 ? (tie ? "It's a tie!" : `${esc(top[0].name)} wins!`) : `${top[0].points.toLocaleString()} points`}</h1>${top[0].points > best && best ? `<p class="lede">That's a new best.</p>` : ""}${top.length > 1 ? board() : ""}
      <div class="marks-act"><button class="pill" data-new>Play again</button><button class="ghost" data-hear>Hear these songs</button></div></div>`;
    $("[data-new]", main).onclick = () => start();
    $("[data-hear]", main).onclick = () => ctx.play(store.absorb(g.songs), 0, { source: null });
  };
  start();
}
more("daily", daily); more("line", line); more("year", year);
