// Even out the volume between songs: the arithmetic, kept apart from the audio (engine.js).
//
// Pulsar measures each song once (pulsar/loudness.py): how loud it sounds overall (LUFS)
// and its loudest instant (true peak). Here that becomes how much to turn the song up or
// down so every song lands on the same level, the way Spotify's Normalize volume works:
// Quiet -19, Normal -14 and Loud -11 LUFS. A quiet song with a few loud
// peaks may go up to PUSH dB past the room it has: the limiter at the end of engine.js catches those peaks.

export const LEVELS = { off: null, quiet: -19, normal: -14, loud: -11 };
export const LEVEL_NAMES = { off: "Off", quiet: "Quiet", normal: "Normal", loud: "Loud" };
export const MAX_BOOST = 9;    // dB: a very quiet recording only comes up this far
export const MAX_CUT = -20;    // dB
const PUSH = 6;                // dB
const HEADROOM = -1;           // dBFS: room left under a song's loudest peak
const SILENT = -60;            // LUFS: basically silence (an intro track, a skit): leave it alone

// How many dB to turn this song up (positive) or down (negative).
export function gainDb(info, level) {
  const target = LEVELS[level];
  const lufs = Number(info?.lufs);
  if (target == null || info?.lufs == null || !Number.isFinite(lufs) || lufs <= SILENT) return 0;
  let g = target - lufs;
  const peak = Number(info.peak);
  if (g > 0 && info.peak != null && Number.isFinite(peak)) g = Math.min(g, Math.max(0, HEADROOM - peak) + PUSH);
  g = Math.min(MAX_BOOST, Math.max(MAX_CUT, g));
  return Math.round(g * 10) / 10;
}

export const dbToGain = (db) => 10 ** ((Number(db) || 0) / 20);

// A song nobody has measured yet starts at the level most released music would need, so it's never the loud one.
// The real number usually comes a few seconds in, and the song glides to it too slowly to notice.
export const GUESS = { lufs: -9.5, peak: 0 };
export const guessFor = (id) => (/^(yt|sc|local):/.test(id ?? "") ? GUESS : null);  // a podcast is far quieter: left alone
export const GLIDE = 1.5;  // seconds: about 5 until it's there

/** Where the slider is (0 to 1) -> how strong the sound is. Ears don't hear in a straight line: without this,
 *  the bottom of the slider was already loud and the top half all sounded alike. */
export const curve = (v) => Math.min(1, Math.max(0, Number(v) || 0)) ** 2;
