// This device's own sound settings besides the equalizer: night listening, mono and balance.
// engine.js builds them after the equalizer and listens for "pulsar:sound" changes.

const KEY = "pulsar.sound";
const clamp = (v) => Math.max(-1, Math.min(1, Math.round((Number(v) || 0) * 20) / 20));

/** { night, mono, balance }: balance is -1 (all left) to 1 (all right). */
export function loadSound() {
  let s = {};
  try { s = JSON.parse(localStorage.getItem(KEY) || "{}") || {}; } catch {}
  return { night: !!s.night, mono: !!s.mono, balance: clamp(s.balance) };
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

/** The Web Audio nodes: connect to `input`, and `output` goes on. set(settings) changes them. */
export function buildSound(ctx, settings, smooth = 0.12) {
  const night = ctx.createDynamicsCompressor(), mix = ctx.createGain(), stereo = ctx.createGain();
  const split = ctx.createChannelSplitter(2), left = ctx.createGain(), right = ctx.createGain(), merge = ctx.createChannelMerger(2);
  for (const n of [mix, stereo]) { n.channelCountMode = "explicit"; n.channelInterpretation = "speakers"; n.channelCount = 2; }
  night.connect(mix).connect(stereo).connect(split);
  split.connect(left, 0).connect(merge, 0, 0);
  split.connect(right, 1).connect(merge, 0, 1);
  const set = (s, now = ctx.currentTime) => {
    for (const [k, v] of Object.entries(nightSettings(s.night))) night[k].setTargetAtTime(v, now, smooth);
    mix.channelCount = s.mono ? 1 : 2;  // one channel in the middle, which `stereo` puts on both sides again
    const [l, r] = sides(s.balance);
    left.gain.setTargetAtTime(l, now, smooth);
    right.gain.setTargetAtTime(r, now, smooth);
  };
  set(settings);
  return { input: night, output: merge, set };
}
