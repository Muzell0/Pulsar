// The output engine: only runs on the device that is currently the speaker.
// It follows the server's state (track, play/pause, seek, volume) and reports
// back where it really is, so every other device stays in sync.
//
// It has two audio players. One plays the song; the other quietly loads the song that
// comes next, so that one starts the moment this one ends (gapless), or fades in over its
// last few seconds (crossfade, Settings > Playback). On iPhones and iPads there's only the
// one player: Safari ignores volume changes and won't start a second player by itself.

import { post, streamUrl } from "./api.js";
import { fadeLength, shouldPreload, shouldStartFade, fadeGains, upNext } from "./crossfade.js";

const REPORT_EVERY_MS = 5000;
const FADE_STEP_MS = 50;
const HAVE_CURRENT_DATA = 2, HAVE_FUTURE_DATA = 3;

const isIOS = () => /iP(hone|ad|od)/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);

export class Engine {
  constructor(audio, { onBlocked, onError, onEnergy, onPlaying } = {}) {
    this.audio = audio;      // the player with the song the server says is playing
    this.spare = null;       // the other player: loads the next song (none on iPhone)
    this.spareId = null;     // the song in the spare player
    this.spareFailed = null; // a song that wouldn't load there (not tried there again)
    this.fading = null;      // { el, gain, timer }: the old song while it fades out
    this.next = null;        // the song that plays on its own after this one
    this.crossfade = 0;      // seconds (0 = off)
    this.handoff = null;     // { from, version }: we moved on before the server did
    this.trackId = null;
    this.active = false;
    this.wantPlaying = false;
    this.switching = false;
    this.lastReport = 0;
    this.volume = 1;         // the volume the server asked for
    this.fadeIn = 1;         // how far the new song has faded in (1 = all the way)
    this.state = null;
    this.onBlocked = onBlocked;
    this.onError = onError;
    this.onEnergy = onEnergy;
    this.onPlaying = onPlaying;
    this.ctx = null;
    this.analyser = null;
    this.bins = null;

    const ios = isIOS();
    this.canFade = !ios;
    if (!ios) {
      this.spare = document.createElement("audio");
      this.spare.preload = "auto";
      audio.after(this.spare);
    }
    for (const el of this.players()) this.wire(el);

    // Web Audio (for the beam) can only start after a user gesture. On iPhones and iPads,
    // sending audio through Web Audio makes it cut out (tapping around, locking the screen),
    // so the beam just doesn't react to the music there.
    if (ios) return;
    const arm = () => { this.setupAnalyser(); window.removeEventListener("pointerdown", arm); window.removeEventListener("keydown", arm); };
    window.addEventListener("pointerdown", arm);
    window.addEventListener("keydown", arm);
  }

  players() { return [this.audio, this.spare].filter(Boolean); }

  wire(el) {
    el.addEventListener("ended", () => {
      if (el !== this.audio) { if (this.fading?.el === el) this.stopFade(); return; }
      if (!this.active) return;
      if (this.handOff(0)) return; // gapless: the next song was already loaded
      post("/api/player/ended").catch(() => {});
    });
    el.addEventListener("playing", () => {
      if (el !== this.audio) return;
      this.switching = false;
      this.report(true);
      this.onPlaying?.();
    });
    el.addEventListener("pause", () => {
      // The browser paused on its own (headphones unplugged, OS media key): tell the server.
      if (el !== this.audio) return;
      if (this.active && !this.switching && this.wantPlaying && !el.ended) {
        post("/api/player/pause").catch(() => {});
      }
    });
    el.addEventListener("timeupdate", () => {
      if (el !== this.audio) return;
      if (this.active && performance.now() - this.lastReport > REPORT_EVERY_MS) this.report();
      this.tick();
    });
    el.addEventListener("error", () => {
      if (!el.getAttribute("src")) return;
      if (el !== this.audio) {
        if (this.fading?.el === el) this.stopFade();
        else if (el === this.spare) this.dropSpare(true); // it plays the usual way when its turn comes
        return;
      }
      if (this.active) this.onError?.();
    });
  }

  get position() { return this.audio.currentTime || 0; }
  get hasSource() { return !!this.audio.getAttribute("src"); }

  canSeek(t) {
    const r = this.audio.seekable;
    for (let i = 0; i < r.length; i++) if (r.start(i) <= t && t <= r.end(i) + 0.5) return true;
    return false;
  }

  // Called on every state message from the server.
  sync(state, isOutput, seekTo) {
    this.state = state;
    this.crossfade = Number(state.crossfade) || 0;
    this.next = upNext(state);
    this.active = isOutput;
    if (!isOutput || !state.current) {
      this.wantPlaying = false;
      this.stopFade();
      this.dropSpare();
      this.handoff = null;
      const a = this.audio;
      if (a.getAttribute("src")) {
        this.switching = true;
        a.pause();
        a.removeAttribute("src");
        a.load();
      }
      this.trackId = null;
      return;
    }

    // We already started the next song, and this message is from before the server heard.
    const stale = !!this.handoff && state.version <= this.handoff.version && state.current.id === this.handoff.from;
    if (!stale) this.handoff = null;

    if (!stale && state.current.id !== this.trackId) {
      this.stopFade(); // a song picked by hand cuts a fade short
      this.trackId = state.current.id;
      if (this.spare && this.spareId === this.trackId && this.spare.readyState >= HAVE_CURRENT_DATA) {
        // Skipped to the song that was already loading in the spare player: use it.
        unload(this.swap());
        this.switching = true;
        if (state.position > 1) this.audio.currentTime = state.position;
      } else {
        const a = this.audio;
        this.switching = true;
        a.src = streamUrl(this.trackId);
        // Taking over mid-song from another device: pick up where it left off.
        if (state.position > 1) a.addEventListener("loadedmetadata", () => { a.currentTime = state.position; }, { once: true });
      }
    } else if (!stale && seekTo !== undefined) {
      const a = this.audio;
      if (this.canSeek(seekTo)) {
        a.currentTime = seekTo;
      } else {
        // A song that streamed in while it was downloading can't jump around (setting the time
        // just restarts it). Load the whole file instead and jump once it's there.
        this.switching = true;
        a.src = streamUrl(this.trackId, { whole: true });
        a.addEventListener("loadedmetadata", () => { a.currentTime = seekTo; }, { once: true });
      }
    }

    this.volume = state.volume;
    this.applyVolume();
    if (stale) return;
    this.wantPlaying = state.playing;
    const a = this.audio;
    if (state.playing && a.paused) this.play();
    else if (!state.playing) {
      if (!a.paused) a.pause();
      this.stopFade();
    }
  }

  // Instant play/pause from a click on this device (the server's echo then changes nothing).
  setPlaying(want) {
    if (!this.active || !this.audio.getAttribute("src")) return;
    this.wantPlaying = want;
    if (want && this.audio.paused) this.play();
    else if (!want) {
      if (!this.audio.paused) this.audio.pause();
      this.stopFade();
    }
  }

  // The volume the server (or the sleep timer's fade-out) wants. A crossfade works on top of it.
  setVolume(v) {
    this.volume = v;
    this.applyVolume();
  }

  applyVolume() {
    const v = Math.max(0, Math.min(1, Number(this.volume) || 0));
    this.audio.volume = v * this.fadeIn;
    if (this.fading) this.fading.el.volume = v * this.fading.gain;
  }

  async play() {
    try {
      if (this.ctx?.state === "suspended") await this.ctx.resume();
      await this.audio.play();
    } catch (e) {
      if (e.name === "NotAllowedError") this.onBlocked?.();
      // AbortError just means a newer src replaced this one; ignore it.
    }
  }

  report(force = false) {
    if (!this.active) return;
    if (!force && this.audio.paused) return;
    this.lastReport = performance.now();
    post("/api/player/report", { position: this.audio.currentTime || 0, playing: !this.audio.paused }).catch(() => {});
  }

  // ---------- gapless and crossfade ----------
  // Runs while a song plays: loads the next song when the end gets close, and starts the
  // crossfade when it's time.
  tick() {
    if (!this.spare || !this.active || !this.wantPlaying || this.switching || this.fading) return;
    const a = this.audio;
    if (a.paused || !a.getAttribute("src")) return;
    const next = this.next;
    if (this.spareId && this.spareId !== next?.id) this.dropSpare(); // the queue changed
    if (!next) return;
    const dur = Number.isFinite(a.duration) && a.duration > 0 ? a.duration : this.state?.current?.duration;
    if (!dur) return;
    const remaining = dur - a.currentTime;
    const fade = this.canFade ? fadeLength(this.crossfade, dur, next.duration) : 0;
    if (!this.spareId && next.id !== this.spareFailed && shouldPreload(remaining, fade)) this.preload(next);
    if (shouldStartFade(remaining, fade)) this.handOff(Math.min(fade, remaining));
  }

  preload(t) {
    this.spareId = t.id;
    this.spare.src = streamUrl(t.id);
  }

  dropSpare(failed = false) {
    if (failed) this.spareFailed = this.spareId;
    this.spareId = null;
    if (this.spare && this.fading?.el !== this.spare) unload(this.spare);
  }

  // The two players trade places: the spare one becomes the one playing. Returns the old one.
  swap() {
    const from = this.audio;
    this.audio = this.spare;
    this.spare = from;
    this.spareId = null;
    return from;
  }

  // Start the next song in the spare player. fade 0: right now (the song just ended).
  // Returns false when it can't (nothing loaded yet); the song then changes the usual way.
  handOff(fade) {
    const next = this.next;
    if (!this.spare || !next || this.spareId !== next.id || this.fading || !this.wantPlaying) return false;
    if (this.spare.readyState < (fade > 0 ? HAVE_FUTURE_DATA : HAVE_CURRENT_DATA)) return false;
    this.handoff = { from: this.trackId, version: this.state?.version ?? 0 };
    const from = this.swap();
    this.trackId = next.id;
    if (fade > 0) {
      this.fadeIn = 0;
      this.fading = { el: from, gain: 1, timer: null };
      const started = performance.now();
      const step = () => {
        if (this.fading?.el !== from) return;
        const g = fadeGains((performance.now() - started) / (fade * 1000));
        this.fadeIn = g.in;
        this.fading.gain = g.out;
        this.applyVolume();
        if (g.in >= 1) this.stopFade();
      };
      this.fading.timer = setInterval(step, FADE_STEP_MS);
    } else {
      this.fadeIn = 1;
      unload(from);
    }
    this.applyVolume();
    post("/api/player/ended").catch(() => {}); // the queue moves along on every device
    this.play();
    return true;
  }

  stopFade() {
    const f = this.fading;
    this.fading = null;
    this.fadeIn = 1;
    if (f) {
      clearInterval(f.timer);
      unload(f.el);
    }
    this.applyVolume();
  }

  // ---------- the beam ----------
  setupAnalyser() {
    if (this.ctx || !window.AudioContext) return;
    try {
      this.ctx = new AudioContext();
      this.analyser = this.ctx.createAnalyser();
      this.analyser.fftSize = 256;
      this.analyser.smoothingTimeConstant = 0.7;
      this.bins = new Uint8Array(this.analyser.frequencyBinCount);
      for (const el of this.players()) this.ctx.createMediaElementSource(el).connect(this.analyser);
      this.analyser.connect(this.ctx.destination);
      if (!this.audio.paused) this.ctx.resume();
      this.loop();
    } catch {
      this.ctx = null; // the player still works, just without the beam reacting
    }
  }

  loop() {
    const tick = () => {
      let energy = 0;
      if (this.active && !this.audio.paused && !document.hidden) {
        this.analyser.getByteFrequencyData(this.bins);
        let sum = 0;
        const n = 12; // the low end: kicks and bass drive the pulse
        for (let i = 1; i <= n; i++) sum += this.bins[i];
        energy = Math.min(1, Math.max(0, (sum / n - 90) / 140));
      }
      this.onEnergy?.(energy);
      requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  }
}

function unload(el) {
  if (!el.paused) el.pause();
  if (el.getAttribute("src")) {
    el.removeAttribute("src");
    el.load();
  }
}
