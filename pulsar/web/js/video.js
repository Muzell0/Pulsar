// Music videos in Now playing, like Spotify's video switch: if the song has a video on
// YouTube, it plays muted over the cover and follows the song (play, pause, seek).
// Only runs while Now playing is on screen and you're in this window, and never while a game is on:
// a video is the most work Pulsar ever asks of a computer. The Video button turns it off per device.

import { api } from "./api.js";
import { $ } from "./ui.js";
import { gaming, inFront } from "./pace.js";

const KEY = "pulsar.video";
let wanted = (() => { try { return localStorage.getItem(KEY) !== "off"; } catch { return true; } })();
let trackId = null;
let videoId = null;
let player = null;
let apiReady = null;
let playing = false;
let left = 0;       // when you went to another window (0: you're here)
const STAY = 5000;  // a quick look at another window doesn't stop it
let clock = () => 0;

export const setClock = (fn) => { clock = fn; };

const box = () => $("#np-video");
/** You've been in another window for a while: the cover will do. */
function away() {
  if (inFront()) left = 0;
  else left ||= performance.now();
  return !!left && performance.now() - left > STAY;
}
const visible = () => {
  const np = $(".np");
  if (!np || document.hidden || gaming()) return false;
  const cs = getComputedStyle(np);
  return cs.display !== "none" && cs.visibility !== "hidden";  // on phones it's parked off screen, not removed
};

function loadApi() {
  if (!apiReady) {
    apiReady = new Promise((resolve, reject) => {
      if (window.YT?.Player) return resolve();
      window.onYouTubeIframeAPIReady = resolve;
      const s = document.createElement("script");
      s.src = "https://www.youtube.com/iframe_api";
      s.onerror = reject;
      document.head.append(s);
      setTimeout(reject, 15000);
    }).catch((e) => { apiReady = null; throw e; });
  }
  return apiReady;
}

function teardown() {
  try { player?.destroy?.(); } catch {}
  player = null;
  const b = box();
  if (b) { b.hidden = true; b.innerHTML = '<div id="np-video-player"></div>'; }
}

function drawButton() {
  const btn = $("#np-video-btn");
  if (!btn) return;
  btn.hidden = !videoId;
  btn.setAttribute("aria-pressed", String(wanted));
  btn.textContent = wanted ? "Video" : "Cover";
  btn.title = wanted ? "Showing the music video. Tap to show the cover." : "Tap to show the music video";
}

async function show() {
  if (!videoId || !wanted || !visible() || away() || player) return;
  const vid = videoId;
  try { await loadApi(); } catch { return; } // offline, or YouTube blocked: keep the cover
  if (vid !== videoId || player || !visible()) return;
  box().hidden = false;
  player = new window.YT.Player("np-video-player", {
    host: "https://www.youtube-nocookie.com",
    videoId: vid,
    playerVars: { autoplay: 1, mute: 1, controls: 0, disablekb: 1, fs: 0, iv_load_policy: 3, modestbranding: 1,
      playsinline: 1, rel: 0, start: Math.floor(clock()) },
    events: {
      onReady: (e) => { e.target.mute(); sync(); },
      onError: () => { videoId = null; teardown(); drawButton(); }, // embedding not allowed, removed, etc.
    },
  });
}

function sync() {
  if (!player?.getCurrentTime) return;
  if (away()) { player.pauseVideo(); box().hidden = true; return; }
  const want = clock();
  const len = player.getDuration?.() || 0;
  if (len && want > len - 0.5) { box().hidden = true; return; } // the video is shorter than the song
  box().hidden = false;
  const st = player.getPlayerState?.();
  if (playing && st !== 1 && st !== 3) player.playVideo();
  if (!playing && st === 1) player.pauseVideo();
  if (Math.abs(player.getCurrentTime() - want) > 1.5) player.seekTo(want, true);
}

/** Called with every player state from the server. */
export async function follow(state) {
  playing = !!state.playing;
  const t = state.current;
  if (t?.id === trackId) return sync();
  trackId = t?.id ?? null;
  videoId = null;
  teardown();
  drawButton();
  if (!t || t.source !== "youtube") return;
  const id = trackId;
  const r = await api(`/api/visual/${encodeURIComponent(id)}`).catch(() => null);
  if (id !== trackId) return; // the song changed while we were asking
  videoId = r?.video || null;
  drawButton();
  show();
}

$("#np-video-btn")?.addEventListener("click", () => {
  wanted = !wanted;
  try { localStorage.setItem(KEY, wanted ? "on" : "off"); } catch {}
  drawButton();
  wanted ? show() : teardown();
});

// Start when Now playing comes into view, stop when it goes away (saves battery and data).
setInterval(() => {
  if (!player) { if (videoId && wanted && visible()) show(); return; }
  if (!visible()) return teardown();
  sync();
}, 2000);
addEventListener("focus", () => { left = 0; if (player) sync(); else show(); });
addEventListener("pulsar:gaming", (e) => { if (e.detail) teardown(); });
