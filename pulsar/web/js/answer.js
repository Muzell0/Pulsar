// ---------- apps with no way out: Claude in Chrome reads them ----------
export const READABLE = { applemusic: ["Apple Music", "music.apple.com"], amazon: ["Amazon Music", "music.amazon.com"], pandora: ["Pandora", "www.pandora.com"], tidal: ["TIDAL", "tidal.com"], deezer: ["Deezer", "www.deezer.com"] };
/** What to tell Claude so it comes back with a file Pulsar can open. */
export const claudePrompt = (app) => `Please read my music library on ${READABLE[app][0]} and give it to me in the format below. I'm signed in at https://${READABLE[app][1]} in this browser.

1. Open my library. Read my liked or saved songs, then open every playlist I made or saved, one by one.
2. Scroll each list to the very end. These pages only load songs as you scroll, so compare how many you have with the number the page shows.
3. Only read. Don't play, add, remove, rename, buy or change any setting, and don't open anything outside ${READABLE[app][0]}.
4. Answer with one JSON code block, or a file called pulsar-${app}.json if you can make one. Nothing else in it:

{"platform": "${app}",
 "liked": [{"title": "Song", "artists": ["Artist"], "album": "Album", "duration": 215, "added_at": "2021-05-30"}],
 "playlists": [{"name": "Playlist", "songs": [{"title": "Song", "artists": ["Artist"]}]}]}

duration is in seconds. Leave out album, duration or added_at when the page doesn't show them, and don't guess.
If it's too much for one answer, split it into parts that are each complete JSON like this, and tell me which part it is.
At the end, outside the JSON, tell me how many songs each list has and anything you couldn't read.`;
/** The JSON in an answer, also with words or a code block around it. Several parts become one. */
export function readAnswer(text) {
  const out = { platform: "", liked: [], playlists: [] };
  for (let i = text.indexOf("{"); i >= 0; i = text.indexOf("{", i)) {
    let depth = 0, inside = false, end = -1;
    for (let j = i; j < text.length; j++) {
      const c = text[j];
      if (inside) { if (c === "\\") j++; else if (c === '"') inside = false; continue; }
      if (c === '"') inside = true;
      else if (c === "{") depth++;
      else if (c === "}" && !--depth) { end = j + 1; break; }
    }
    if (end < 0) break;
    let d = null;
    try { d = JSON.parse(text.slice(i, end)); } catch {}
    if (d && (Array.isArray(d.liked) || Array.isArray(d.playlists))) {
      out.platform ||= String(d.platform ?? "");
      out.liked.push(...(d.liked ?? []));
      for (const p of d.playlists ?? []) { const same = out.playlists.find((x) => x.name === p.name); if (same) same.songs.push(...(p.songs ?? [])); else out.playlists.push({ ...p, songs: [...(p.songs ?? [])] }); }
      i = end;
    } else i++;
  }
  return out.liked.length || out.playlists.some((p) => p.songs.length) ? out : null;
}
