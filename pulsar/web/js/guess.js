// Guess the song (#/guess): five seconds of one of your songs, four answers, and a scoreboard for whoever is
// in the room. Players take turns on this device. The clips play here, not in your queue.

import { api, streamUrl } from "./api.js";
import * as store from "./store.js";
import { $, $$, artists, attempt, coverHTML, esc, plural, toast } from "./ui.js";

const KEY = "pulsar.guess", CLIP = 5, ROUNDS = 5;
let ctx, audio = null;
export const init = (k) => { ctx = k; };
const saved = () => { try { return { names: ["You"], best: 0, ...JSON.parse(localStorage.getItem(KEY) || "{}") }; } catch { return { names: ["You"], best: 0 }; } };
const save = (x) => { try { localStorage.setItem(KEY, JSON.stringify({ ...saved(), ...x })); } catch {} };
const isYou = (n) => /^(you|me)$/i.test(n);
const shuffled = (list, r = Math.random) => { const a = [...list]; for (let i = a.length - 1; i > 0; i--) { const j = Math.floor(r() * (i + 1)); [a[i], a[j]] = [a[j], a[i]]; } return a; };

/** One question a turn: a song and three wrong ones that could be right (the same artist first). */
export function questions(tracks, count, r = Math.random) {
  const seen = new Set(), all = shuffled(tracks.filter((t) => { const k = `${t.title}|${t.artists?.[0]}`.toLowerCase(); return !seen.has(k) && seen.add(k); }), r);
  return all.slice(0, count).map((t) => {
    const used = new Set([t.title.toLowerCase()]), take = (x) => !used.has(x.title.toLowerCase()) && used.add(x.title.toLowerCase());
    const others = shuffled(all, r).sort((x, y) => (y.artists?.[0] === t.artists?.[0]) - (x.artists?.[0] === t.artists?.[0]));
    const near = others.filter((x) => x.artists?.[0] === t.artists?.[0]).filter(take).slice(0, 1);
    used.clear(); [t, ...near].forEach(take);
    const wrong = [...near, ...shuffled(others.filter((x) => x.artists?.[0] !== t.artists?.[0] || !near.length), r).filter(take)].slice(0, 3);
    return { song: t, choices: shuffled([t, ...wrong], r) };
  });
}
/** 100 to 1000: quicker is more. */
export const points = (seconds) => Math.max(100, Math.round((1000 - seconds * 60) / 10) * 10);

export async function page(main, alive, cleanup) {
  let timer = null, game = null;
  const hush = () => { clearTimeout(timer); audio?.pause(); };
  cleanup(hush);
  const [liked, them] = await Promise.all([store.summary.liked || api("/api/likes").then((r) => r.tracks.length), api("/api/friends").catch(() => ({}))]);
  if (!alive()) return;
  const lists = (store.summary.playlists ?? []).filter((p) => p.count >= 8), pals = (them.friends ?? []).filter((f) => them.blends?.[f.id] === "on");
  const option = (at, name) => `<option value="${esc(at)}">${esc(name)}</option>`, from = [...(liked >= 4 ? [option("likes", "Liked Songs")] : []), ...lists.map((p) => option(`playlists/${p.id}`, p.name)),
    ...(pals.length ? [`<optgroup label="A friend's songs">${pals.map((f) => option(`blends/${f.id}/songs`, f.name)).join("")}</optgroup>`] : [])];
  if (!from.length) {
    main.innerHTML = `<div class="page guess"><a class="look-back" href="#/games">Games</a><h1 class="page-title">Guess the song</h1><p class="empty">This needs at least 4 liked songs, or a playlist with 8. <a href="#/search"><b>Find songs to like</b></a>, or <a href="#/import"><b>bring your music in</b></a>.</p></div>`;
    return;
  }
  const start = (said = "") => {
    hush();
    const s = saved();
    main.innerHTML = `<div class="page guess"><h1 class="page-title">Guess the song</h1><p class="lede">Five seconds of your own music${pals.length ? ", or a friend's," : ""} and four answers. Quicker is worth more. ${s.best ? `Your best is <b>${s.best.toLocaleString()}</b>.` : ""}</p>${said ? `<p class="empty" role="status">${esc(said)}</p>` : ""}
      <form><label class="field">Songs from<select name="from">${from.join("")}</select></label>
      <div class="field">Who's playing<div class="players">${s.names.map((n) => `<input name="who" maxlength="20" value="${esc(n)}" aria-label="A player's name">`).join("")}<button type="button" class="ghost small" data-add>Add a player</button></div></div>
      <button class="pill">Start</button></form></div>`;
    $("[data-add]", main).onclick = (e) => {
      if ($$("[name=who]", main).length >= 8) return toast("Eight is the most");
      e.target.insertAdjacentHTML("beforebegin", `<input name="who" maxlength="20" placeholder="Name" aria-label="A player's name">`);
      e.target.previousElementSibling.focus();
    };
    $("form", main).onsubmit = async (e) => {
      e.preventDefault();
      audio ??= new Audio();
      audio.play().catch(() => {});  // from this tap on, the phone lets it play
      const names = $$("[name=who]", main).map((i) => i.value.trim()).filter(Boolean);
      if (!names.length) names.push("You");
      const r = await attempt(() => api(`/api/${e.target.from.value}`));
      if (!r || !alive()) return;
      const rounds = questions(r.tracks.filter((t) => t.id && !t.blocked), ROUNDS * names.length);
      if (rounds.length < 4) return toast("That needs at least 4 different songs");
      save({ names });
      ctx.pause();
      game = { rounds, at: 0, scores: names.map((name) => ({ name, points: 0, right: 0 })) };
      turn();
    };
  };
  const board = () => `<ol class="guess-board">${[...game.scores].sort((a, b) => b.points - a.points).map((p) => `<li><b>${esc(p.name)}</b><span>${p.points.toLocaleString()}</span></li>`).join("")}</ol>`;
  const turn = () => {
    const q = game.rounds[game.at], who = game.scores[game.at % game.scores.length], several = game.scores.length > 1;
    main.innerHTML = `<div class="page guess"><p class="page-sub">Song ${game.at + 1} of ${game.rounds.length}</p><h1 class="page-title">${several ? (isYou(who.name) ? "Your turn" : `${esc(who.name)}'s turn`) : "What's this?"}</h1>
      <button class="guess-ring" data-again aria-label="Play it"><svg viewBox="0 0 120 120" aria-hidden="true"><circle cx="60" cy="60" r="54"/><circle class="run" cx="60" cy="60" r="54" pathLength="1"/></svg><svg class="g"><use href="#i-play"/></svg></button>
      <div class="guess-picks">${q.choices.map((t, i) => `<button data-pick="${i}" disabled><b>${esc(t.title)}</b><small>${esc(artists(t))}</small></button>`).join("")}</div>${several ? board() : ""}</div>`;
    let began = 0, heard = 0;
    const clip = async () => {
      const at = q.song.duration ? Math.min(q.song.duration * 0.35, 75) : 0, ring = $(".guess-ring", main);
      ring.classList.add("wait");
      audio.src = streamUrl(q.song.id);
      audio.onloadedmetadata = () => { if (at && audio.seekable.length && audio.seekable.end(0) >= at) audio.currentTime = at; };
      audio.onplaying = () => {
        if (!alive() || !ring.isConnected) return audio.pause();
        audio.onplaying = null;
        ring.classList.remove("wait");
        ring.classList.remove("on"); void ring.offsetWidth; ring.classList.add("on");
        began ||= performance.now();
        heard += 1;
        $$("[data-pick]", main).forEach((b) => (b.disabled = false));
        clearTimeout(timer);
        timer = setTimeout(() => { audio.pause(); ring.classList.remove("on"); }, CLIP * 1000);
      };
      audio.onerror = () => { if (alive()) { toast("That song wouldn't play. Here's another."); skip(); } };
      await audio.play().catch(() => ring.classList.remove("wait"));
    };
    const skip = () => { game.rounds.splice(game.at, 1); game.at < game.rounds.length ? turn() : end(); };
    $("[data-again]", main).onclick = clip;
    $(".guess-picks", main).onclick = (e) => {
      const b = e.target.closest("[data-pick]");
      if (!b || b.disabled) return;
      hush();
      audio.onerror = null;
      const right = q.choices[b.dataset.pick] === q.song, got = right ? Math.max(100, points((performance.now() - began) / 1000) - (heard - 1) * 150) : 0;
      who.points += got; who.right += right;
      $$("[data-pick]", main).forEach((x) => { x.disabled = true; x.classList.toggle("yes", q.choices[x.dataset.pick] === q.song); });
      if (!right) b.classList.add("no");
      $(".page-title", main).textContent = right ? `Yes! ${got} points` : "Not this time";
      $(".guess-ring", main).outerHTML = `<div class="guess-cover">${coverHTML(q.song.cover)}</div>`;
      $(".guess-board", main)?.remove();
      $(".guess", main).insertAdjacentHTML("beforeend", `${several ? board() : `<p class="guess-total">${who.points.toLocaleString()} points</p>`}<button class="pill" data-next>${game.at + 1 < game.rounds.length ? "Next song" : "See the scores"}</button>`);
      $("[data-next]", main).onclick = () => { game.at += 1; game.at < game.rounds.length ? turn() : end(); };
      $("[data-next]", main).focus({ preventScroll: true });
    };
    clip();
  };
  const end = () => {
    hush();
    if (!game.rounds.length) return start("None of those songs would play. Check your internet, or pick other songs.");
    const top = [...game.scores].sort((a, b) => b.points - a.points), best = saved().best, record = top[0].points > best;
    if (record) save({ best: top[0].points });
    main.innerHTML = `<div class="page guess"><h1 class="page-title">${game.scores.length > 1 ? (top[0].points === top[1].points ? "It's a tie!" : isYou(top[0].name) ? "You win!" : `${esc(top[0].name)} wins!`) : `${top[0].points.toLocaleString()} points`}</h1>
      <p class="lede">${plural(top[0].right, "song")} right${record ? ". That's a new best." : ""}</p>${game.scores.length > 1 ? board() : ""}<div class="marks-act"><button class="pill" data-new>Play again</button><button class="ghost" data-save>Hear these songs in full</button></div></div>`;
    $("[data-new]", main).onclick = () => start();
    $("[data-save]", main).onclick = () => ctx.play(store.absorb(game.rounds.map((q) => q.song)), 0, { source: null });
  };
  start();
}
