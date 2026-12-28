// This device's own sound settings besides the equalizer: night listening, mono and balance, a room
// around the music, crossfeed for headphones, and the pitch (which comes from the player).
// engine.js builds them after the equalizer and listens for "pulsar:sound" changes.

const KEY = "pulsar.sound";
const clamp = (v) => Math.max(-1, Math.min(1, Math.round((Number(v) || 0) * 20) / 20));

/** Rooms: how long the echo rings (seconds), how loud it is, and what gets through the walls (Hz). */
export const ROOMS = {
  "": { name: "None" },
  room: { name: "Living room", ring: 0.5, wet: 0.35, dry: 0.9 },
  hall: { name: "Concert hall", ring: 2.6, wet: 0.5, dry: 0.8 },
  church: { name: "Cathedral", ring: 5, wet: 0.65, dry: 0.6 },
  next: { name: "Party next door", ring: 0.6, wet: 0.5, dry: 0.7, wall: 320 },
  water: { name: "Underwater", ring: 1.8, wet: 0.6, dry: 0.6, wall: 480, wave: 130 },
  orbit: { name: "8D, around your head", ring: 1.6, wet: 0.28, dry: 0.9, orbit: 0.09 },
};
export const FEEDS = { "": "Off", light: "Light", full: "Like speakers" };
const FEED = { light: 0.2, full: 0.4 };

export const DEEP = { "": "Off", light: "A little", strong: "A lot" };
/** What each ear gets extra (ears.js), or null. */
const earsOf = (e) => { const ok = (l) => Array.isArray(l) && l.length === EAR_HZ.length; return ok(e?.l) && ok(e?.r) ? { l: e.l.map((g) => Math.max(0, Math.min(9, Number(g) || 0))), r: e.r.map((g) => Math.max(0, Math.min(9, Number(g) || 0))) } : null; };
const EAR_HZ = [500, 1000, 2000, 4000, 8000, 12000];

/** { night, mono, balance, room, feed }: balance is -1 (all left) to 1 (all right). */
export function loadSound() {
  let s = {};
  try { s = JSON.parse(localStorage.getItem(KEY) || "{}") || {}; } catch {}
  return { night: !!s.night, speech: s.speech !== false, mono: !!s.mono, voice: !!s.voice, balance: clamp(s.balance), room: ROOMS[s.room] ? s.room : "", feed: FEED[s.feed] ? s.feed : "", deep: DEEP[s.deep] ? s.deep : "", ears: earsOf(s.ears) };
}

export function saveSound(changes) {
  const s = { ...loadSound(), ...changes };
  s.balance = clamp(s.balance);
  try { localStorage.setItem(KEY, JSON.stringify(s)); } catch {}
  try { window.dispatchEvent(new CustomEvent("pulsar:sound", { detail: s })); } catch {}
  return s;
}

/** How loud each side is. The far side gets quieter; nothing gets louder. */
export const sides = (b) => [Math.min(1, 1 - clamp(b)), Math.min(1, 1 + clamp(b))];
/** Night listening squeezes the loud parts down so quiet parts can come up. Off lets everything through. */
export const nightSettings = (on) => (on
  ? { threshold: -36, knee: 24, ratio: 5, attack: 0.01, release: 0.3 }
  : { threshold: 0, knee: 0, ratio: 1, attack: 0.01, release: 0.3 });
export const balanceWords = (b) => (!b ? "Centered" : `${Math.round(Math.abs(b) * 100)}% ${b < 0 ? "left" : "right"}`);

/** An echo made up on the spot: noise that dies away, a little different in each ear. */
function echo(ctx, seconds) {
  const n = Math.round(ctx.sampleRate * seconds), b = ctx.createBuffer(2, n, ctx.sampleRate);
  for (let c = 0; c < 2; c++) {
    const d = b.getChannelData(c);
    let low = 0;
    for (let i = 0; i < n; i++) {
      low += (Math.random() * 2 - 1 - low) * (0.75 - 0.5 * (i / n));  // the tops go first, like in a real room
      d[i] = low * (1 - i / n) ** 3;
    }
  }
  return b;
}

/** Everything in `make`'s nodes only exists while it's on: { input, output, set(key) }. The way through is smooth. */
function patch(ctx, make, smooth) {
  const input = ctx.createGain(), output = ctx.createGain(), plain = ctx.createGain();
  input.connect(plain).connect(output);
  let on = null, key = "";
  const set = (k, ...args) => {
    if (k === key) return;
    key = k;
    if (on) {
      const old = on;
      old.level.gain.setTargetAtTime(0, ctx.currentTime, smooth);
      setTimeout(() => { input.disconnect(old.input); old.stop?.(); old.level.disconnect(); }, smooth * 8000);
      on = null;
    }
    plain.gain.setTargetAtTime(k ? 0 : 1, ctx.currentTime, smooth);
    if (!k) return;
    on = make(k, ...args);
    on.level = ctx.createGain();
    on.level.gain.value = 0;
    input.connect(on.input);
    on.output.connect(on.level).connect(output);
    on.level.gain.setTargetAtTime(1, ctx.currentTime, smooth);
  };
  return { input, output, set };
}

function makeRoom(ctx, key) {
  const r = ROOMS[key], input = ctx.createGain(), output = ctx.createGain(), dry = ctx.createGain(), wet = ctx.createGain(), far = ctx.createConvolver();
  far.buffer = echo(ctx, r.ring);
  dry.gain.value = r.dry;
  wet.gain.value = r.wet;
  const running = [];
  const wobble = (param, hz, depth) => {
    const o = ctx.createOscillator(), g = ctx.createGain();
    o.frequency.value = hz;
    g.gain.value = depth;
    o.connect(g).connect(param);
    o.start();
    running.push(o);
  };
  let from = input;
  if (r.wall) for (let i = 0; i < 2; i++) {
    const wall = ctx.createBiquadFilter();
    wall.type = "lowpass";
    wall.frequency.value = r.wall;
    if (r.wave) wobble(wall.frequency, 0.17 + i * 0.06, r.wave);
    from.connect(wall);
    from = wall;
  }
  if (r.orbit) {
    const pan = ctx.createStereoPanner();
    wobble(pan.pan, r.orbit, 0.92);
    from.connect(pan);
    from = pan;
  }
  from.connect(dry).connect(output);
  from.connect(far).connect(wet).connect(output);
  return { input, output, stop: () => running.forEach((o) => o.stop()) };
}

/** Higher or lower at the same speed: two delays that keep sliding, taking turns so the jumps back are never heard. */
function makePitch(ctx, semitones) {
  const ratio = 2 ** (semitones / 12), W = 0.09, n = Math.round(ctx.sampleRate * W), input = ctx.createGain(), output = ctx.createGain();
  const saw = ctx.createBuffer(1, n, ctx.sampleRate), hill = ctx.createBuffer(1, n, ctx.sampleRate), s = saw.getChannelData(0), h = hill.getChannelData(0);
  for (let i = 0; i < n; i++) { s[i] = i / n; h[i] = Math.sin((Math.PI * i) / n) ** 2; }
  const reach = Math.abs(1 - ratio) * W, at = ctx.currentTime + 0.02, running = [];
  for (const half of [0, 1]) {
    const delay = ctx.createDelay(1), turn = ctx.createGain(), depth = ctx.createGain();
    delay.delayTime.value = ratio > 1 ? reach + 0.001 : 0.001;
    depth.gain.value = ratio > 1 ? -reach : reach;
    turn.gain.value = 0;
    for (const [buffer, to] of [[saw, depth], [hill, turn.gain]]) {
      const b = ctx.createBufferSource();
      b.buffer = buffer;
      b.loop = true;
      b.connect(to);
      b.start(at, half * (W / 2));
      running.push(b);
    }
    depth.connect(delay.delayTime);
    input.connect(delay).connect(turn).connect(output);
  }
  return { input, output, stop: () => running.forEach((b) => b.stop()) };
}

/** Quieter singing: most songs have it in the middle, the same in both ears. Take the middle away between the
    bass and the very top, and the voice sinks while the band stays. Songs mixed another way change less. */
function makeQuietVoice(ctx) {
  const input = ctx.createGain(), output = ctx.createGain(), middle = ctx.createGain(), take = ctx.createGain();
  middle.channelCount = 1;
  middle.channelCountMode = "explicit";
  take.gain.value = -1;
  input.connect(output);
  input.connect(middle).connect(take).connect(output);
  for (const [type, hz] of [["lowpass", 140], ["highpass", 9500]]) {  // the bass and the shine go back in
    const keep = ctx.createBiquadFilter();
    keep.type = type;
    keep.frequency.value = hz;
    keep.Q.value = -3;
    middle.connect(keep).connect(output);
  }
  return { input, output };
}

/** Clear voices, for podcasts and books: no rumble, no mud, the consonants forward, and quiet speakers as loud as loud ones. */
function makeSpeech(ctx) {
  const input = ctx.createGain(), output = ctx.createGain(), even = ctx.createDynamicsCompressor();
  Object.entries({ threshold: -30, knee: 18, ratio: 4, attack: 0.004, release: 0.18 }).forEach(([k, v]) => { even[k].value = v; });
  output.gain.value = 1.15;
  const last = [["highpass", 95, 0.7, 0], ["peaking", 280, 0.9, -3], ["peaking", 3000, 0.8, 4.5], ["highshelf", 7500, 0.7, 1.5]].reduce((from, [type, hz, q, gain]) => {
    const f = ctx.createBiquadFilter();
    f.type = type; f.frequency.value = hz; f.Q.value = q; f.gain.value = gain;
    return from.connect(f);
  }, input);
  last.connect(even).connect(output);
  return { input, output };
}

/** Deeper bass for small speakers. They can't move enough air for the lowest notes, but an ear that hears a note's
    overtones hears the note. So the lowest part is bent into overtones the speaker can play, and mixed in. */
function makeDeep(ctx, much) {
  const input = ctx.createGain(), output = ctx.createGain(), drive = ctx.createGain(), bend = ctx.createWaveShaper(), level = ctx.createGain();
  const curve = new Float32Array(2049);
  for (let i = 0; i < curve.length; i++) { const x = i / 1024 - 1; curve[i] = Math.tanh(2.2 * x) * 0.6 + 0.4 * (2 * Math.abs(x) - 1) * Math.min(1, Math.abs(x) * 6); }
  bend.curve = curve;
  bend.oversample = "2x";
  drive.gain.value = 1.6;
  level.gain.value = much === "strong" ? 0.75 : 0.38;
  const step = (from, type, hz, q = 0.71) => { const f = ctx.createBiquadFilter(); f.type = type; f.frequency.value = hz; f.Q.value = q; return from.connect(f); };
  input.connect(output);
  const low = step(step(input, "lowpass", 110), "lowpass", 110);
  low.connect(drive).connect(bend);
  step(step(step(bend, "highpass", 95), "lowpass", 340), "lowpass", 420).connect(level).connect(output);
  output.gain.value = much === "strong" ? 0.84 : 0.92;  // room for what's added
  return { input, output };
}

/** Each ear its own equalizer, from the test in ears.js. */
function makeEars(ctx, key) {
  const { l, r } = JSON.parse(key), input = ctx.createGain(), output = ctx.createGain(), split = ctx.createChannelSplitter(2), merge = ctx.createChannelMerger(2);
  input.channelCount = 2; input.channelCountMode = "explicit";
  input.connect(split);
  [l, r].forEach((gains, side) => {
    let from = split;
    gains.forEach((g, i) => {
      if (!g) return;
      const f = ctx.createBiquadFilter();
      f.type = i === gains.length - 1 ? "highshelf" : "peaking"; f.frequency.value = i === gains.length - 1 ? 10500 : EAR_HZ[i]; f.Q.value = 1.1; f.gain.value = g;
      from === split ? split.connect(f, side) : from.connect(f);
      from = f;
    });
    from === split ? split.connect(merge, side, side) : from.connect(merge, 0, side);
  });
  output.gain.value = 10 ** (-Math.max(...l, ...r) / 20);  // so what's turned up can't crackle
  merge.connect(output);
  return { input, output };
}

/** The Web Audio nodes: connect to `input`, and `output` goes on. set(settings) changes them, pitch(semitones) too. */
export function buildSound(ctx, settings, smooth = 0.12) {
  const tone = patch(ctx, (k) => makePitch(ctx, Number(k)), smooth), room = patch(ctx, (k) => makeRoom(ctx, k), smooth), voice = patch(ctx, () => makeQuietVoice(ctx), smooth), speech = patch(ctx, () => makeSpeech(ctx), smooth), deep = patch(ctx, (k) => makeDeep(ctx, k), smooth), ears = patch(ctx, (k) => makeEars(ctx, k), smooth);
  let talking = false, now_ = settings;
  const night = ctx.createDynamicsCompressor(), mix = ctx.createGain(), stereo = ctx.createGain();
  const split = ctx.createChannelSplitter(2), left = ctx.createGain(), right = ctx.createGain(), merge = ctx.createChannelMerger(2);
  for (const n of [mix, stereo]) { n.channelCountMode = "explicit"; n.channelInterpretation = "speakers"; n.channelCount = 2; }
  speech.output.connect(voice.input);
  voice.output.connect(tone.input);
  tone.output.connect(room.input);
  room.output.connect(deep.input);
  deep.output.connect(ears.input);
  ears.output.connect(night);
  night.connect(mix).connect(stereo).connect(split);
  split.connect(left, 0).connect(merge, 0, 0);
  split.connect(right, 1).connect(merge, 0, 1);
  // Crossfeed: each ear also gets a little of the other side, later and duller, the way it is with speakers.
  const feeds = [[0, right], [1, left]].map(([from, to]) => {
    const dull = ctx.createBiquadFilter(), late = ctx.createDelay(0.01), level = ctx.createGain();
    dull.type = "lowpass";
    dull.frequency.value = 700;
    late.delayTime.value = 0.0003;
    level.gain.value = 0;
    split.connect(dull, from);
    dull.connect(late).connect(level).connect(to);
    return level;
  });
  const set = (s, now = ctx.currentTime) => {
    now_ = s;
    speech.set(talking && s.speech ? "on" : "");
    for (const [k, v] of Object.entries(nightSettings(s.night))) night[k].setTargetAtTime(v, now, smooth);
    mix.channelCount = s.mono ? 1 : 2;  // one channel in the middle, which `stereo` puts on both sides again
    const [l, r] = sides(s.balance), feed = FEED[s.feed] ?? 0, room_ = 1 / (1 + feed * 0.7);
    left.gain.setTargetAtTime(l * room_, now, smooth);
    right.gain.setTargetAtTime(r * room_, now, smooth);
    for (const f of feeds) f.gain.setTargetAtTime(feed, now, smooth);
    room.set(s.room || "");
    voice.set(s.voice ? "on" : "");
    deep.set(s.deep || "");
    ears.set(s.ears ? JSON.stringify(s.ears) : "");
  };
  set(settings);
  return { input: speech.input, output: merge, set, talk: (on) => { if (on !== talking) { talking = on; speech.set(on && now_.speech ? "on" : ""); } }, pitch: (n) => tone.set(n ? String(n) : "") };
}
