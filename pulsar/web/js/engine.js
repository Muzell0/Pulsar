// The output engine: only runs on the device that is currently the speaker.
// It follows the server's state (track, play/pause, seek, volume) and reports
// back where it really is, so every other device stays in sync.

import { post, streamUrl } from "./api.js";

const REPORT_EVERY_MS = 5000;

export class Engine {
  constructor(audio, { onBlocked, onError, onEnergy }) {
    this.audio = audio;
    this.trackId = null;
    this.active = false;
    this.wantPlaying = false;
    this.switching = false;
    this.lastReport = 0;
    this.onBlocked = onBlocked;
    this.onError = onError;
    this.onEnergy = onEnergy;
    this.ctx = null;
    this.analyser = null;
    this.bins = null;

    audio.addEventListener("ended", () => this.active && post("/api/player/ended").catch(() => {}));
    audio.addEventListener("playing", () => { this.switching = false; this.report(true); });
    audio.addEventListener("pause", () => {
      // The browser paused on its own (headphones unplugged, OS media key): tell the server.
      if (this.active && !this.switching && this.wantPlaying && !audio.ended) {
        post("/api/player/pause").catch(() => {});
      }
    });
    audio.addEventListener("timeupdate", () => {
      if (this.active && performance.now() - this.lastReport > REPORT_EVERY_MS) this.report();
    });
    audio.addEventListener("error", () => {
      if (!this.active || !audio.getAttribute("src")) return;
      this.onError?.();
    });

    // Web Audio (for the beam) can only start after a user gesture. On iPhones and iPads,
    // sending audio through Web Audio makes it cut out (tapping around, locking the screen),
    // so the beam just doesn't react to the music there.
    const ios = /iP(hone|ad|od)/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
    if (ios) return;
    const arm = () => { this.setupAnalyser(); window.removeEventListener("pointerdown", arm); window.removeEventListener("keydown", arm); };
    window.addEventListener("pointerdown", arm);
    window.addEventListener("keydown", arm);
  }

  get position() { return this.audio.currentTime || 0; }

  canSeek(t) {
    const r = this.audio.seekable;
    for (let i = 0; i < r.length; i++) if (r.start(i) <= t && t <= r.end(i) + 0.5) return true;
    return false;
  }

  // Called on every state message from the server.
  sync(state, isOutput, seekTo) {
    const a = this.audio;
    this.active = isOutput;
    if (!isOutput || !state.current) {
      this.wantPlaying = false;
      if (a.getAttribute("src")) {
        this.switching = true;
        a.pause();
        a.removeAttribute("src");
        a.load();
      }
      this.trackId = null;
      return;
    }

    if (state.current.id !== this.trackId) {
      this.trackId = state.current.id;
      this.switching = true;
      a.src = streamUrl(this.trackId);
      // Taking over mid-song from another device: pick up where it left off.
      if (state.position > 1) a.addEventListener("loadedmetadata", () => { a.currentTime = state.position; }, { once: true });
    } else if (seekTo !== undefined) {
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

    a.volume = state.volume;
    this.wantPlaying = state.playing;
    if (state.playing && a.paused) this.play();
    else if (!state.playing && !a.paused) a.pause();
  }

  // Instant play/pause from a click on this device (the server's echo then changes nothing).
  setPlaying(want) {
    if (!this.active || !this.audio.getAttribute("src")) return;
    this.wantPlaying = want;
    if (want && this.audio.paused) this.play();
    else if (!want && !this.audio.paused) this.audio.pause();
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

  setupAnalyser() {
    if (this.ctx || !window.AudioContext) return;
    try {
      this.ctx = new AudioContext();
      const src = this.ctx.createMediaElementSource(this.audio);
      this.analyser = this.ctx.createAnalyser();
      this.analyser.fftSize = 256;
      this.analyser.smoothingTimeConstant = 0.7;
      this.bins = new Uint8Array(this.analyser.frequencyBinCount);
      src.connect(this.analyser);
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
