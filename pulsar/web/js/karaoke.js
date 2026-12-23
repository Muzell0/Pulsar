// Karaoke: each word of the line lights up as it's sung. Lyrics made by Whisper (and some others) say when
// every word starts; for the rest it's worked out from how long the line lasts and how long the words are.
// The lyrics page, the player's lyrics and the big screen (wall.js) use it, so nothing is imported here.

const KEY = "pulsar.karaoke";
export const on = () => { try { return localStorage.getItem(KEY) === "1"; } catch { return false; } };
export const set = (v) => { try { localStorage.setItem(KEY, v ? "1" : "0"); } catch {} };

/** Roughly how long a word takes to sing: its syllables, or its letters where one letter is a syllable. */
export function weight(word) {
  const wide = word.match(/[\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7a3]/g)?.length ?? 0;
  const vowels = word.normalize("NFD").match(/[aeiouyаеёиоуыэюя]+/gi)?.length ?? 0;
  return Math.max(1, wide + vowels) + (/[,.!?;:]\s*$/.test(word) ? 0.6 : 0);
}

/** [[start, end, "word "], …] for a line, in seconds. */
export function wordTimes(line, next) {
  const gap = Math.max(0.4, (next?.t ?? line.t + 6) - line.t);
  if (line.words?.length) return line.words.map(([t, w], i, all) => [t, all[i + 1]?.[0] ?? Math.max(t + 0.2, Math.min(t + 1.2, line.t + gap)), w]);
  const parts = /\s/.test(line.text.trim()) ? line.text.split(/(?<=\s)/) : /[\u3040-\u30ff\u4e00-\u9fff]/.test(line.text) ? [...line.text] : [line.text];
  const w = parts.map(weight), total = w.reduce((a, b) => a + b, 0);
  const long = Math.min(gap * 0.92, Math.max(total * 0.42, gap * 0.6 < total * 0.8 ? gap * 0.6 : 0));  // a long gap after it is the band, not the word
  let at = line.t;
  return parts.map((p, i) => { const from = at; at += (w[i] / total) * long; return [from, at, p]; });
}

const now = new WeakMap();
/** Lights up line `p` as far as `pos`. Call it a few times a second. */
export function sing(p, line, next, pos) {
  if (!p || !line?.text) return;
  let words = now.get(p);
  if (!words) {
    const text = [...p.childNodes].find((n) => n.nodeType === 3);
    if (!text) return;
    const box = document.createElement("span");
    box.className = "k-line";
    words = wordTimes(line, next).map(([a, b, w]) => { const el = document.createElement("span"); el.textContent = w; box.append(el); return [a, b, el]; });
    text.replaceWith(box);
    now.set(p, words);
  }
  for (const [a, b, el] of words) el.style.setProperty("--sung", `${Math.round(Math.max(0, Math.min(1, (pos - a) / (b - a))) * 100)}%`);
}
/** The line is over: back to plain words. */
export function stop(p) {
  const box = p && now.has(p) && p.querySelector(".k-line");
  if (!box) return;
  now.delete(p);
  box.replaceWith(document.createTextNode(box.textContent));
}

/** Turning the singing down lives with the other sound settings (sound.js); only loaded when asked for. */
export const voiceRow = () => {
  let s = {};
  try { s = JSON.parse(localStorage.getItem("pulsar.sound") || "{}"); } catch {}
  return { text: "Turn the singing down", checked: !!s.voice, run: async () => { (await import("./sound.js")).saveSound({ voice: !s.voice }); } };
};
