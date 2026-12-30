// Can you hear the difference? (#/blind): the same seconds of a song twice, one squeezed small. And "Make it sound
// like this" (#/match): the equalizer set so your music has the balance of a song whose sound you love.

import { $$, artists, attempt, coverHTML, esc, plural, toast } from "./ui.js";
import * as store from "./store.js";
import { clip } from "./ears.js";
import { pickSong } from "./flow.js";
import { BANDS, bandLabel, loadEq, saveEq, saveListEq } from "./eq.js";

let ctx;
export const init = (k) => { ctx = k; };

// ---------- the blind test ----------
const SIZES = [[32, "Very small", "An old phone call's worth"], [48, "Data saver", "What Pulsar uses to save data"], [96, "Smaller", "What Smaller downloads use, about"], [128, "Normal", "What most music apps play"]], ROUNDS = 8;
/** How likely this many right is from guessing alone. */
export function chance(right, of) {
  let sum = 0;
  for (let k = right; k <= of; k++) { let c = 1; for (let i = 0; i < k; i++) c = (c * (of - i)) / (i + 1); sum += c; }
  return sum / 2 ** of;
}
export function verdict(right, of) {
  const p = chance(right, of);
  return p < 0.04 ? ["You can hear it", "That's too many to be luck."] : p < 0.15 ? ["Maybe", "Better than guessing, though luck could still do it. Try again."] : ["You can't tell them apart", "About what guessing gives. The smaller one is fine for you here."];
}
export function blind(main, alive, onLeave) {
  let kbps = 48, song = ctx.current(), game = null;
  const end = () => { game?.ac.close(); game = null; };
  onLeave(end);
  const start = () => {
    main.innerHTML = `<div class="page blind-page"><h1 class="page-title">Can you hear the difference?</h1><p class="lede">The same ${12} seconds, twice: once as it is, once squeezed small. You pick the better one, ${ROUNDS} times. No labels, no cheating.</p>
      <button class="pick-row" data-song>${song ? `${coverHTML(song.cover)}<span><b>${esc(song.title)}</b><small>${esc(artists(song))}</small></span>` : "<span><b>Pick a song</b><small>One you know well</small></span>"}<em>${song ? "Change" : "Choose"}</em></button>
      <h3 class="setting-h">Against</h3><div class="blind-sizes">${SIZES.map(([k, n, w]) => `<button data-kbps="${k}" aria-pressed="${k === kbps}"><b>${n}</b><small>${k} kbps. ${w}</small></button>`).join("")}</div>
      <div class="settings-row"><button class="pill big" data-go${song ? "" : " disabled"}>Start</button></div><p class="setting-sub">Good headphones and a quiet room help. A song with cymbals, claps or a lone voice gives the most away.</p></div>`;
  };
  const round = () => {
    const g = game;
    g.better = Math.random() < 0.5 ? 0 : 1;  // which button is the untouched one
    g.on = 0;
    main.innerHTML = `<div class="page blind-page"><p class="page-sub">Round ${g.n + 1} of ${ROUNDS}</p><h1 class="page-title">Which one sounds better?</h1><div class="blind-two">${[0, 1].map((i) => `<button data-hear="${i}" aria-pressed="${i === 0}">${i + 1}</button>`).join("")}</div>
      <p class="page-sub">Switch as often as you like. They play at the same spot.</p><div class="settings-row blind-pick"><button class="pill" data-pick="0">1 is better</button><button class="pill" data-pick="1">2 is better</button></div><div class="ear-dots">${Array.from({ length: ROUNDS }, (_, i) => `<i class="${i < g.n ? "done" : ""}"></i>`).join("")}</div></div>`;
    hear(0);
  };
  const hear = (i) => { const g = game; g.on = i; g.gains.forEach((x, real) => x.gain.setTargetAtTime((i === g.better) === (real === 0) ? 1 : 0, g.ac.currentTime, 0.008)); $$("[data-hear]", main).forEach((b) => b.setAttribute("aria-pressed", String(Number(b.dataset.hear) === i))); };
  const finish = () => {
    const g = game, [title, why] = verdict(g.right, ROUNDS);
    end();
    main.innerHTML = `<div class="page blind-page"><h1 class="page-title">${title}</h1><p class="blind-score"><b>${g.right}</b> of ${ROUNDS} right</p><p class="lede">${why}</p><p class="page-sub">${esc(song.title)}, as it is against ${kbps} kbps.</p><div class="settings-row"><button class="pill" data-again>Try another</button><a class="ghost" href="#/settings/quality">Sound quality settings</a></div></div>`;
  };
  main.onclick = async (e) => {
    const b = e.target.closest("button"), d = b?.dataset;
    if (!b) return;
    if ("song" in d) { const t = await pickSong("Which song?", "One you know well is best."); if (t) { song = t; start(); } }
    if (d.kbps) { kbps = Number(d.kbps); $$("[data-kbps]", main).forEach((x) => x.setAttribute("aria-pressed", String(x === b))); }
    if ("again" in d) start();
    if (d.hear) hear(Number(d.hear));
    if (d.pick && game) { if (Number(d.pick) === game.better) game.right++; if (++game.n >= ROUNDS) finish(); else round(); }
    if ("go" in d) {
      b.disabled = true; b.textContent = "Getting it ready…";
      const ac = new AudioContext(), long = 12;
      const buf = await attempt(() => clip(ac, { track: store.clean(song), at: Math.max(20, (song.duration || 200) * 0.4), long, kbps: [0, kbps] }));
      if (!buf || !alive()) { ac.close(); if (alive()) start(); return; }
      ctx.pause();
      const gains = [0, 1].map((i) => {
        const s = ac.createBufferSource(), g = ac.createGain();
        s.buffer = buf; s.loop = true; s.loopStart = i * long; s.loopEnd = (i + 1) * long;
        s.connect(g).connect(ac.destination);
        s.start(ac.currentTime + 0.1, i * long);
        return g;
      });
      ac.resume();
      game = { ac, gains, n: 0, right: 0 };
      round();
    }
  };
  start();
}

// ---------- make it sound like this ----------
function fft(re, im) {
  const n = re.length;
  for (let i = 1, j = 0; i < n; i++) { let bit = n >> 1; for (; j & bit; bit >>= 1) j ^= bit; j ^= bit; if (i < j) { [re[i], re[j]] = [re[j], re[i]]; [im[i], im[j]] = [im[j], im[i]]; } }
  for (let len = 2; len <= n; len <<= 1) {
    const a = (-2 * Math.PI) / len;
    for (let k = 0; k < len / 2; k++) { const c = Math.cos(a * k), s = Math.sin(a * k); for (let i = k; i < n; i += len) { const j = i + len / 2, x = re[j] * c - im[j] * s, y = re[j] * s + im[j] * c; re[j] = re[i] - x; im[j] = im[i] - y; re[i] += x; im[i] += y; } }
  }
}
/** How strong each of the ten bands is, in dB, with the overall loudness taken out. */
export function balance(samples, rate) {
  const N = 4096, sum = new Float64Array(N / 2), re = new Float64Array(N), im = new Float64Array(N);
  for (let at = 0; at + N <= samples.length; at += N * 2) {
    for (let i = 0; i < N; i++) { re[i] = samples[at + i] * (0.5 - 0.5 * Math.cos((2 * Math.PI * i) / N)); im[i] = 0; }
    fft(re, im);
    for (let i = 1; i < N / 2; i++) sum[i] += re[i] * re[i] + im[i] * im[i];
  }
  const db = BANDS.map((f) => { let e = 1e-12; const a = Math.max(1, Math.floor((f / Math.SQRT2) * N / rate)), b = Math.min(N / 2 - 1, Math.ceil((f * Math.SQRT2) * N / rate)); for (let i = a; i <= b; i++) e += sum[i]; return 10 * Math.log10(e); });
  const mid = db.slice(2, 9).reduce((x, y) => x + y, 0) / 7;
  return db.map((x) => x - mid);
}
/** The slider for each band that takes `mine` most of the way to `like`. */
export const shapeTo = (like, mine, much = 0.7) => like.map((x, i) => Math.round(Math.max(-7, Math.min(7, (x - mine[i]) * much)) * 2) / 2);

export function match(main, alive) {
  let like = ctx.current(), gains = null, busy = false;
  const from = ctx.source(), queue = ctx.queue().filter((t) => !t.spoken);
  const draw = (says = "") => {
    main.innerHTML = `<div class="page blind-page"><h1 class="page-title">Make it sound like this</h1><p class="lede">Pick a song whose sound you love. Pulsar listens to its bass, middle and highs, and sets your equalizer so the rest of your music comes close.</p>
      <button class="pick-row" data-song>${like ? `${coverHTML(like.cover)}<span><b>${esc(like.title)}</b><small>${esc(artists(like))}</small></span>` : "<span><b>Pick a song</b><small>The one with the sound you want</small></span>"}<em>${like ? "Change" : "Choose"}</em></button>
      ${gains ? `<div class="match-bars" role="img" aria-label="${esc(BANDS.map((f, i) => `${bandLabel(f)} hertz ${gains[i]} dB`).join(", "))}">${gains.map((g, i) => `<span><i style="--g:${g / 7}"></i><small>${bandLabel(BANDS[i])}</small></span>`).join("")}</div>
        <div class="settings-row"><button class="pill" data-all>Use it for everything here</button>${from?.href && /^#\/(playlist|liked|smart|album)/.test(from.href) ? `<button class="ghost" data-list>Only for ${esc(from.title)}</button>` : ""}<a class="ghost" href="#/settings/quality">Fine-tune it</a></div>`
      : `<div class="settings-row"><button class="pill big" data-go${like && !busy ? "" : " disabled"}>${busy ? "Listening…" : "Listen and match"}</button></div>`}
      <p class="page-sub" role="status">${says}</p></div>`;
  };
  main.onclick = async (e) => {
    const d = e.target.closest("button")?.dataset;
    if (!d) return;
    if ("song" in d) { const t = await pickSong("Whose sound?", "The song everything should sound like."); if (t) { like = t; gains = null; draw(); } }
    if ("all" in d) { saveEq({ ...loadEq(), on: true, mode: "bands", preset: "custom", gains, headphones: null }); toast(`Your music leans toward ${like.title} now`); }
    if ("list" in d) { saveListEq(from.href, { preset: "custom", gains }); toast(`Songs from ${from.title} lean toward ${like.title} now`); }
    if ("go" in d) {
      const others = queue.filter((t) => t.id !== like.id).sort(() => Math.random() - 0.5).slice(0, 4);
      if (!others.length) return draw("Play a playlist first, so there's something to change.");
      busy = true; draw(`Listening to ${esc(like.title)} and ${plural(others.length, "song")} from what's playing.`);
      const ac = new OfflineAudioContext(1, 1, 44100), hear = async (t) => { const b = await clip(ac, { track: store.clean(t), at: Math.max(20, (t.duration || 200) * 0.35), long: 30 }); return balance(b.getChannelData(0), b.sampleRate); };
      try {
        const a = await hear(like), rest = [];
        for (const t of others) { const x = await hear(t).catch(() => null); if (x) rest.push(x); if (!alive()) return; }
        if (!rest.length) throw new Error("The other songs couldn't be read. Download a few and try again.");
        gains = shapeTo(a, a.map((_, i) => rest.reduce((n, r) => n + r[i], 0) / rest.length));
        busy = false; draw(gains.some(Boolean) ? "" : "They already sound alike. Nothing to change.");
      } catch (err) { busy = false; if (alive()) draw(esc(err.message)); }
    }
  };
  draw();
}
