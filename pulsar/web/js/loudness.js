// Even out the volume between songs: the arithmetic, kept apart from the audio (engine.js).
//
// Pulsar measures each song once (pulsar/loudness.py): how loud it sounds overall (LUFS)
// and its loudest instant (true peak). Here that becomes how much to turn the song up or
// down so every song lands on the same level, the way Spotify's Normalize volume works:
// Quiet -19, Normal -14 and Loud -11 LUFS. Songs are turned up only as far as they can go
// without clipping (1 dB below their loudest peak), never squashed with a limiter.

export const LEVELS = { off: null, quiet: -19, normal: -14, loud: -11 };
export const LEVEL_NAMES = { off: "Off", quiet: "Quiet", normal: "Normal", loud: "Loud" };
export const MAX_BOOST = 9;    // dB: a very quiet recording only comes up this far
export const MAX_CUT = -20;    // dB
const HEADROOM = -1;           // dBFS: room left under a song's loudest peak
const SILENT = -60;            // LUFS: basically silence (an intro track, a skit): leave it alone

// How many dB to turn this song up (positive) or down (negative).
export function gainDb(info, level) {
  const target = LEVELS[level];
  const lufs = Number(info?.lufs);
  if (target == null || info?.lufs == null || !Number.isFinite(lufs) || lufs <= SILENT) return 0;
  let g = target - lufs;
  const peak = Number(info.peak);
  if (g > 0 && info.peak != null && Number.isFinite(peak)) g = Math.min(g, Math.max(0, HEADROOM - peak));
  g = Math.min(MAX_BOOST, Math.max(MAX_CUT, g));
  return Math.round(g * 10) / 10;
}

export const dbToGain = (db) => 10 ** ((Number(db) || 0) / 20);

// A measurement that arrives once the song is already playing is used only near its start,
// so the volume never jumps in the middle of a song.
export const LATE_LIMIT = 12;  // seconds
export const lateOk = (currentTime) => !(Number(currentTime) > LATE_LIMIT);
