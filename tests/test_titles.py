"""Song names without YouTube's extras, and the real name going back out (js/titles.js)."""
from tests.test_crossfade import needs_node, run_js


@needs_node
def test_clean_titles(tmp_path):
    run_js(tmp_path, r"""
      import assert from "node:assert/strex";
      const store = {}; globalThis.localStorage = { getItem: (k) => store[k] ?? null, setItem: (k, v) => { store[k] = v; } };
      const { cleanTitle: c, tidyIn, tidyOut, setCleaning } = await import("@WEB@/titles.js");
      for (const [dirty, clean, artists] of [
        ["Night Drive (Official Video) [4K]", "Night Drive"],
        ["Night Drive [Official Music Video]", "Night Drive"],
        ["Night Drive (Official Lyric Video) (HD)", "Night Drive"],
        ["Night Drive | Official Video", "Night Drive"],
        ["Night Drive Official Audio", "Night Drive"],
        ["Noche (Video Oficial)", "Noche"],
        ["Mara Vale - Night Drive (Audio)", "Night Drive", ["Mara Vale"]],
        // these mean something, so they stay
        ["Night Drive (Live)"], ["Night Drive (Remix)"], ["Night Drive (feat. Kiko)"], ["Night Drive (2011 Remaster)"],
        ["Video Killed the Radio Star"], ["Video"], ["(Official Video)"], ["Other Band - Night Drive", "Other Band - Night Drive", ["Mara Vale"]],
        ["Night Drive (In Full)"], ["The Version"], ["Lyrics"], ["4K"],
      ]) assert.equal(c(dirty, artists), clean ?? dirty);
      const raw = { queue: [{ id: "yt:a", source: "youtube", title: "Song (Official Video)", artists: ["X"] }, { id: "local:1", source: "local", title: "Mine (Video)", artists: [] }], n: null };
      const seen = tidyIn(structuredClone(raw));
      assert.deepEqual(seen.queue.map((t) => t.title), ["Song", "Mine (Video)"]);
      assert.equal(tidyIn(seen).queue[0].full_title, "Song (Official Video)");
      assert.deepEqual(JSON.parse(JSON.stringify(seen, tidyOut)), raw);
      setCleaning(false);
      assert.equal(tidyIn(structuredClone(raw)).queue[0].title, "Song (Official Video)");
      console.log("ok");
    """.replace("strex", "strict"))
