// Crossfade and gapless playback: the arithmetic, kept apart from the audio elements
// (engine.js) so it can be checked on its own.
//
// Gapless: while a song plays, the next one loads in a second, silent player. When the
// song ends, the second player starts straight away instead of asking Pulsar first.
// Crossfade: the same, but the next song starts a few seconds early and the two fade
// into each other.

export const CROSSFADE_MAX = 12;  // seconds (the server says the same)
export const PRELOAD_LEAD = 30;   // start loading the next song this long before it's needed
const SHORTEST_FADE = 0.5;        // anything shorter just sounds like a glitch

// How long the fade between these two songs should really be. A setting of 0 means off.
// Short songs get a shorter fade, so a 20-second clip isn't mostly fading.
export function fadeLength(setting, curDuration, nextDuration) {
  const s = Number(setting);
  if (!(s > 0)) return 0;
  let len = Math.min(s, CROSSFADE_MAX);
  for (const d of [curDuration, nextDuration]) {
    if (Number.isFinite(d) && d > 0) len = Math.min(len, d / 3);
  }
  return len >= SHORTEST_FADE ? len : 0;
}

// Time to get the next song loading?
export const shouldPreload = (remaining, fade) => Number.isFinite(remaining) && remaining <= fade + PRELOAD_LEAD;

// Time to start fading into the next song?
export const shouldStartFade = (remaining, fade) => fade > 0 && Number.isFinite(remaining) && remaining > 0 && remaining <= fade;

// Equal-power fade: the two songs together stay about as loud as one, with no dip in the middle.
export function fadeGains(progress) {
  const p = Math.min(1, Math.max(0, Number(progress) || 0));
  return { out: Math.cos((p * Math.PI) / 2), in: Math.sin((p * Math.PI) / 2) };
}

// The song that plays on its own after this one, if Pulsar itself plays it (not the Spotify app).
export function upNext(state) {
  const n = state?.auto_next;
  if (!n || n.external) return null;
  const t = state.queue?.[n.index];
  return t && t.id === n.id ? t : null;
}

// Words for the setting.
export const crossfadeWords = (s) => (Number(s) > 0 ? `${Number(s)} second${Number(s) === 1 ? "" : "s"}` : "Off");

/** Fade for half a second when you pause and play (Settings > Playback, this device). */
export const softPause = () => { try { return localStorage.getItem("pulsar.softpause") !== "off"; } catch { return true; } };
