// Find in a song list, and sort it, like Spotify's "Find in playlist" and Sort by.
// Pure functions (no page), so they run under Node in the tests.

export const SORTS = {
  custom: "Custom order",
  title: "Title",
  artist: "Artist",
  album: "Album",
  added: "Date added",
  duration: "Duration",
  stars: "Stars",
  calm: "Calm to loud",
  tempo: "Tempo",
  key: "Key",
};
export const BY_SOUND = ["calm", "tempo", "key"];  // once Pulsar has listened to the songs (Pulsar's sound.py)

// "Beyoncé" finds "beyonce", case and accents don't matter.
export function fold(s) {
  return String(s ?? "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
}

function haystack(t) {
  return fold([t.title, t.full_title, ...(t.artists ?? []), t.album, ...(t.tags ?? []), t.note].filter(Boolean).join(" "));
}

/** Does song `t` match the words typed in `q`? Every word has to show up somewhere. */
export function matches(t, q) {
  const words = fold(q).split(/\s+/).filter(Boolean);
  if (!words.length) return true;
  const hay = haystack(t);
  return words.every((w) => hay.includes(w));
}

const text = (s) => fold(s).replace(/^the\s+/, ""); // "The Weeknd" sorts under W, like Spotify
const KEYS = {
  title: (t) => text(t.title),
  artist: (t) => text((t.artists ?? [])[0]),
  album: (t) => text(t.album),
  added: (t) => t.added_at ?? 0,
  duration: (t) => t.duration ?? 0,
  stars: (t) => t.stars ?? 0,
  calm: (t) => (t.sound ? t.sound.energy + 0.001 : 0),
  tempo: (t) => t.sound?.bpm ?? 0,
  key: (t) => (t.sound ? t.sound.key + t.sound.bpm / 1000 : 0),  // around the wheel, slow to fast in each key
};

/**
 * Which songs to show, in which order: indexes into `tracks`.
 * sort is a key of SORTS; desc flips it. Ties keep the list's own order.
 * Songs with no album (or no date, or not listened to yet) go last whichever way you sort.
 */
export function view(tracks, { q = "", sort = "custom", desc = false } = {}) {
  let idx = tracks.map((_, i) => i).filter((i) => matches(tracks[i], q));
  const key = KEYS[sort];
  if (key) {
    const empty = (v) => v === "" || v === 0;
    idx = idx.map((i) => [i, key(tracks[i])]).sort((a, b) => {
      if (empty(a[1]) !== empty(b[1])) return empty(a[1]) ? 1 : -1;
      if (a[1] === b[1]) return a[0] - b[0];
      const order = typeof a[1] === "number" ? a[1] - b[1] : a[1].localeCompare(b[1]);
      return desc ? -order : order;
    }).map(([i]) => i);
  } else if (desc) {
    idx.reverse();
  }
  return idx;
}

/** True when the view shows every song in its own order, so dragging to reorder still makes sense. */
export function isPlain(idx, length) {
  return idx.length === length && idx.every((v, i) => v === i);
}
