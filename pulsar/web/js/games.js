// Games with your own music (#/games): the tournament, higher or lower, and the blurry cover.
// Guess the song has its own file (guess.js).

import { api } from "./api.js";
import * as store from "./store.js";
import * as past from "./past.js";
import { questions } from "./guess.js";
import { readable } from "./tint.js";
import { $, $$, art, artists, coverHTML, esc, plural, toast } from "./ui.js";

let ctx;
export const init = (k) => { ctx = k; };
const KEY = "pulsar.games";
const kept = () => { try { return JSON.parse(localStorage.getItem(KEY) || "{}"); } catch { return {}; } };
const keep = (x) => { try { localStorage.setItem(KEY, JSON.stringify({ ...kept(), ...x })); } catch { /* private window */ } };
const mixed = (a) => { a = [...a]; for (let i = a.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [a[i], a[j]] = [a[j], a[i]]; } return a; };
const head = (title, sub = "") => `<a class="look-back" href="#/games">Games</a><h1 class="page-title">${title}</h1>${sub ? `<p class="page-sub">${sub}</p>` : ""}`;

/** The games as big buttons, without the one you're in. */
export const doors = (but) => `<div class="game-doors">${GAMES.filter(([to]) => to !== but).map(([to, icon, name, says]) => `<a href="#/${to}"><svg aria-hidden="true"><use href="#${icon}"/></svg><b>${name}</b><small>${says}</small></a>`).join("")}</div>`;
export const GAMES = [
  ["guess", "i-note", "Guess the song", "Five seconds and four answers"],
  ["games/tournament", "i-star", "Song tournament", "Your favorites, two at a time, until one wins"],
  ["games/higher", "i-chart", "Higher or lower", "Which one did you play more?"],
  ["games/blur", "i-image", "Blurry cover", "Name it before it's sharp"],
];
const PAGES = { tournament, higher, blur };
export const more = (key, fn) => { PAGES[key] = fn; };
export async function page(main, arg, alive, cleanup) {
  if (PAGES[arg]) return PAGES[arg](main, alive, cleanup);
  main.innerHTML = `<div class="page look"><h1 class="page-title">Games</h1><p class="lede">Most of them use your own music.</p>
    ${doors()}</div>`;
}
/** A game that can't start yet: what it needs, where to get it, and the other games. */
export function needs(main, title, html, but) {
  main.innerHTML = `<div class="page guess">${head(title)}<p class="empty">${html}</p><h2 class="shelf-title">Play something else</h2>${doors(but)}</div>`;
}
const enough = async (main, title, n, alive, but) => {
  const { tracks } = await api("/api/favorites?n=400");
  if (!alive()) return null;
  if (tracks.length >= n) return tracks;
  needs(main, title, `This needs ${n} songs you've played. You have ${tracks.length} so far. <a href="#/import"><b>Importing your history from another app</b></a> counts too.`, but);
  return null;
};

// ---------- the tournament ----------
/** Seeds so the two you play most can only meet at the end. */
export function seeds(n) { let s = [0]; while (s.length < n) s = s.flatMap((x) => [x, s.length * 2 - 1 - x]); return s; }
const ROUND = { 32: "Round of 32", 16: "Round of 16", 8: "Quarterfinals", 4: "Semifinals", 2: "The final" };
async function tournament(main, alive) {
  let game = kept().cup;
  const start = (tracks) => {
    const size = [32, 16, 8].find((n) => tracks.length >= n), pool = tracks.slice(0, size);
    game = { rounds: [seeds(size).map((i) => { const t = pool[i]; return { ...store.clean(t), artists: t.artists, cover: t.cover, plays: t.plays }; })], picks: [] };
    draw();
  };
  const intro = async () => {
    const tracks = await enough(main, "Song tournament", 8, alive, "games/tournament");
    if (!tracks) return;
    const size = [32, 16, 8].find((n) => tracks.length >= n);
    main.innerHTML = `<div class="page guess">${head("Song tournament")}<p class="lede">The ${size} songs you play most, two at a time. Pick one each time until there's a champion. It remembers where you stopped.</p>
      <button class="pill" data-go>Start</button> <button class="ghost" data-any>Surprise me with others</button></div>`;
    $("[data-go]", main).onclick = () => start(tracks);
    $("[data-any]", main).onclick = () => start(mixed(tracks));
  };
  const draw = () => {
    keep({ cup: game });
    const round = game.rounds.at(-1);
    if (round.length === 1) return won();
    const i = game.picks.length * 2, pair = round.slice(i, i + 2);
    main.innerHTML = `<div class="page guess duel-page">${head(ROUND[round.length], `Match ${game.picks.length + 1} of ${round.length / 2}`)}
      <div class="duel">${pair.map((t, k) => `<div class="duel-side"><button class="duel-pick" data-pick="${k}" aria-label="${esc(t.title)} wins">${coverHTML(t.cover)}<b>${esc(t.title)}</b><small>${esc(artists(t))}</small></button><button class="ghost small" data-hear="${k}">Listen</button></div>`).join(`<span class="duel-vs" aria-hidden="true">or</span>`)}</div>
      <button class="ghost small" data-undo${game.picks.length || game.rounds.length > 1 ? "" : " hidden"}>Back one</button></div>`;
    $$("[data-hear]", main).forEach((b) => { b.onclick = () => ctx.play([pair[b.dataset.hear]], 0, { source: null }); });
    $("[data-undo]", main).onclick = () => {
      if (game.picks.length) game.picks.pop();
      else { game.rounds.pop(); game.picks = game.was.pop(); game.picks.pop(); }
      draw();
    };
    $$("[data-pick]", main).forEach((b) => { b.onclick = () => {
      b.classList.add("won");
      $$("[data-pick]", main).forEach((x) => { x.disabled = true; });
      setTimeout(() => {
        game.picks.push(pair[b.dataset.pick]);
        if (game.picks.length === round.length / 2) { (game.was ??= []).push(game.picks.slice()); game.rounds.push(game.picks); game.picks = []; }
        if (alive()) draw();
      }, 380);
    }; });
  };
  const won = () => {
    const t = game.rounds.at(-1)[0], second = game.rounds.at(-2).find((x) => x.id !== t.id);
    main.innerHTML = `<div class="page guess">${head("Your champion")}<div class="guess-cover champion">${coverHTML(t.cover)}</div><h2>${esc(t.title)}</h2><p class="page-sub">${esc(artists(t))}. It beat ${esc(second.title)} in the final.</p>
      <div class="marks-act"><button class="pill" data-play>Play it</button><button class="ghost" data-pic>Save the bracket</button><button class="ghost" data-again>New tournament</button></div></div>`;
    $("[data-play]", main).onclick = () => ctx.play([t], 0, { source: null });
    $("[data-again]", main).onclick = () => { game = null; keep({ cup: null }); intro(); };
    $("[data-pic]", main).onclick = () => bracket(game.rounds);
  };
  game?.rounds ? draw() : intro();
}
const load = (src) => new Promise((done) => { if (!src) return done(null); const i = new Image(); i.onload = () => done(i); i.onerror = () => done(null); i.src = src; });
async function bracket(rounds) {
  const W = 1920, H = 1080, c = Object.assign(document.createElement("canvas"), { width: W, height: H }), g = c.getContext("2d");
  const css = getComputedStyle(document.documentElement), v = (k, or) => css.getPropertyValue(k).trim() || or;
  const body = v("--body", "sans-serif"), display = v("--display", body), beam = v("--beam", "#1ed760"), champ = rounds.at(-1)[0];
  const img = await load(art(readable(champ.cover)));
  g.fillStyle = "#0b0b0f"; g.fillRect(0, 0, W, H);
  if (img) { g.filter = "blur(80px)"; g.globalAlpha = .35; g.drawImage(img, -100, -500, W + 200, W + 200); g.filter = "none"; g.globalAlpha = 1; }
  const text = (s, x, y, max, font, color, align = "left") => { g.font = font; g.fillStyle = color; g.textAlign = align; s = String(s); while (s.length > 1 && g.measureText(s).width > max) s = `${s.replace(/…$/, "").slice(0, -1).trimEnd()}…`; g.fillText(s, x, y); };
  const cols = rounds.length - 1, colW = 700 / cols;  // each half of the bracket
  for (const side of [0, 1]) rounds.slice(0, -1).forEach((r, k) => {
    const half = r.slice(side * r.length / 2, (side + 1) * r.length / 2), x = side ? W - 40 - k * colW : 40 + k * colW;
    half.forEach((t, i) => {
      const y = 130 + (i + .5) * (900 / half.length), on = rounds[k + 1].some((w) => w.id === t.id);
      text(t.title, x, y + 6, colW - 20, `${on ? 700 : 400} ${cols > 4 ? 18 : 22}px ${body}`, on ? "#fff" : "rgba(255,255,255,.45)", side ? "right" : "left");
    });
  });
  text("My favorite song", W / 2, 90, 900, `700 44px ${display}`, "#fff", "center");
  if (img) { const m = Math.min(img.width, img.height); g.save(); g.beginPath(); g.roundRect(W / 2 - 170, 330, 340, 340, 20); g.clip(); g.drawImage(img, (img.width - m) / 2, (img.height - m) / 2, m, m, W / 2 - 170, 330, 340, 340); g.restore(); }
  text(champ.title, W / 2, 740, 440, `800 46px ${display}`, beam, "center");
  text(artists(champ), W / 2, 790, 440, `500 28px ${body}`, "rgba(255,255,255,.8)", "center");
  text("Pulsar", W / 2, 1040, 300, `700 26px ${display}`, beam, "center");
  past.showPicture(c, "My favorite song", `${champ.title} won the tournament`);
}

// ---------- higher or lower ----------
async function higher(main, alive) {
  const tracks = await enough(main, "Higher or lower", 12, alive, "games/higher");
  if (!tracks) return;
  let run = 0, left = null, pool = mixed(tracks);
  const next = (not) => { if (pool.length < 2) pool = mixed(tracks); const i = pool.findIndex((t) => t.id !== not?.id && t.plays !== not?.plays); return i < 0 ? null : pool.splice(i, 1)[0]; };
  const turn = () => {
    left ??= next();
    const right = next(left);
    if (!right) return needs(main, "Higher or lower", "All your songs have the same number of plays. Listen a bit more first.", "games/higher");
    const best = kept().streak ?? 0;
    main.innerHTML = `<div class="page guess duel-page">${head("Which did you play more?", `${plural(run, "right answer")} in a row${best ? `. Your best is ${best}` : ""}`)}
      <div class="duel">${[left, right].map((t, k) => `<div class="duel-side"><button class="duel-pick" data-pick="${k}">${coverHTML(t.cover)}<b>${esc(t.title)}</b><small>${esc(artists(t))}</small></button><strong class="duel-n">${k ? "?" : plural(t.plays, "play")}</strong></div>`).join(`<span class="duel-vs" aria-hidden="true">or</span>`)}</div></div>`;
    $$("[data-pick]", main).forEach((b) => { b.onclick = () => {
      const pick = [left, right][b.dataset.pick], ok = pick.plays >= Math.max(left.plays, right.plays);
      $$("[data-pick]", main).forEach((x) => { x.disabled = true; });
      b.classList.add(ok ? "won" : "lost");
      $$(".duel-n", main)[1].textContent = plural(right.plays, "play");
      if (ok) { run += 1; if (run > best) keep({ streak: run }); setTimeout(() => { left = right; if (alive()) turn(); }, 1200); return; }
      $(".page-title", main).textContent = run ? `${run} in a row` : "Not that one";
      $(".duel", main).insertAdjacentHTML("afterend", `<button class="pill" data-new>Try again</button>`);
      $("[data-new]", main).onclick = () => { run = 0; left = null; turn(); };
    }; });
  };
  turn();
}

// ---------- the blurry cover ----------
const CLEAR = 16;  // seconds until it's sharp
async function blur(main, alive, cleanup) {
  let names = kept().names ?? [], timer;
  cleanup(() => clearInterval(timer));
  const { tracks } = await api("/api/likes");
  if (!alive()) return;
  const own = tracks.filter((t) => t.cover);
  if (own.length < 8) return needs(main, "Blurry cover", `This needs 8 songs with a cover in Liked Songs. You have ${own.length} so far. <a href="#/search"><b>Find songs to like</b></a>, or <a href="#/import"><b>bring your music in</b></a>.`, "games/blur");
  const start = () => {
    main.innerHTML = `<div class="page guess">${head("Blurry cover")}<p class="lede">A cover from your likes slowly comes into focus. ${names.length ? "" : "Alone, quicker is worth more. With others, hit your name first, then answer."}</p>
      <form><div class="field">Who's playing<div class="players">${(names.length ? names : ["You"]).map((n) => `<input name="who" maxlength="20" value="${esc(n)}" aria-label="A player's name">`).join("")}<button type="button" class="ghost small" data-add>Add a player</button></div></div><button class="pill">Start</button></form></div>`;
    $("[data-add]", main).onclick = (e) => { e.target.insertAdjacentHTML("beforebegin", `<input name="who" maxlength="20" placeholder="Name" aria-label="A player's name">`); e.target.previousElementSibling.focus(); };
    $("form", main).onsubmit = (e) => { e.preventDefault(); names = $$("[name=who]", main).map((x) => x.value.trim()).filter(Boolean).slice(0, 8); if (!names.length) names = ["You"]; keep({ names }); play(); };
  };
  const play = () => {
    const byAlbum = new Map(mixed(own).map((t) => [t.album || t.title, t])), rounds = questions([...byAlbum.values()].length >= 8 ? [...byAlbum.values()] : own, 8), scores = Object.fromEntries(names.map((n) => [n, 0])), several = names.length > 1;
    let at = 0;
    const board = () => `<ol class="guess-board">${Object.entries(scores).sort((a, b) => b[1] - a[1]).map(([n, p]) => `<li><b>${esc(n)}</b><span>${p.toLocaleString()}</span></li>`).join("")}</ol>`;
    const turn = () => {
      const q = rounds[at], out = new Set();
      let who = several ? null : names[0], began = performance.now(), over = false, held = 0;
      main.innerHTML = `<div class="page guess">${head("What is it?", `Cover ${at + 1} of ${rounds.length}`)}
        <div class="blur-cover"><img src="${esc(art(q.song.cover))}" alt="A blurry cover"></div>
        ${several ? `<div class="buzz">${names.map((n) => `<button class="pill" data-buzz="${esc(n)}">${esc(n)}</button>`).join("")}</div>` : ""}
        <div class="guess-picks">${q.choices.map((t, i) => `<button data-pick="${i}"${several ? " disabled" : ""}><b>${esc(t.title)}</b><small>${esc(artists(t))}</small></button>`).join("")}</div></div>`;
      const img = $(".blur-cover img", main);
      const gone = () => (performance.now() - began - held) / 1000;
      let stopped = 0;
      const paint = () => { if (!alive()) return clearInterval(timer); if (stopped) return; const left = Math.max(0, 1 - gone() / CLEAR); img.style.filter = `blur(${(left ** 1.6 * 46).toFixed(1)}px) saturate(${1 + left * .6})`; if (!left && !several) clearInterval(timer); };
      clearInterval(timer); timer = setInterval(paint, 90); paint();
      $$("[data-buzz]", main).forEach((b) => { b.onclick = () => { who = b.dataset.buzz; stopped = performance.now(); $$("[data-buzz]", main).forEach((x) => { x.disabled = true; x.classList.toggle("on", x === b); }); $$("[data-pick]", main).forEach((x) => { x.disabled = x.classList.contains("no"); }); }; });
      const finish = (right) => {
        over = true; clearInterval(timer); img.style.filter = "none";
        $$("[data-pick]", main).forEach((x) => { x.disabled = true; x.classList.toggle("yes", q.choices[x.dataset.pick] === q.song); });
        $(".buzz", main)?.remove();
        $(".page-title", main).textContent = right ? (several ? `${who} got it` : "Got it!") : "Nobody got it";
        $(".guess", main).insertAdjacentHTML("beforeend", `${several ? board() : `<p class="guess-total">${scores[names[0]].toLocaleString()} points</p>`}<button class="pill" data-next>${at + 1 < rounds.length ? "Next cover" : "See the scores"}</button>`);
        $("[data-next]", main).onclick = () => { at += 1; at < rounds.length ? turn() : end(); };
      };
      $(".guess-picks", main).onclick = (e) => {
        const b = e.target.closest("[data-pick]");
        if (!b || b.disabled || over) return;
        const spent = stopped ? (stopped - began - held) / 1000 : gone();
        if (q.choices[b.dataset.pick] === q.song) { scores[who] += Math.max(100, Math.round((1 - Math.min(1, spent / CLEAR)) * 90) * 10 + 100); return finish(true); }
        b.classList.add("no"); b.disabled = true;
        if (!several) return finish(false);
        out.add(who); who = null;
        if (out.size === names.length) return finish(false);
        held += performance.now() - stopped; stopped = 0;
        $$("[data-pick]", main).forEach((x) => { x.disabled = true; });
        $$("[data-buzz]", main).forEach((x) => { x.disabled = out.has(x.dataset.buzz); x.classList.remove("on"); });
      };
    };
    const end = () => {
      const top = Object.entries(scores).sort((a, b) => b[1] - a[1]), best = kept().blur ?? 0;
      if (top[0][1] > best) keep({ blur: top[0][1] });
      main.innerHTML = `<div class="page guess">${head(several ? `${esc(top[0][0])} wins!` : `${top[0][1].toLocaleString()} points`, top[0][1] > best ? "That's a new best." : `The best is ${best.toLocaleString()}.`)}${several ? board() : ""}<button class="pill" data-new>Play again</button></div>`;
      $("[data-new]", main).onclick = start;
    };
    if (rounds.length < 4) return toast("That needs at least 4 different covers");
    turn();
  };
  start();
}
