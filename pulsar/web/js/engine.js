// The output engine: only runs on the device that is currently the speaker.
// It follows the server's state (track, play/pause, seek, volume) and reports
// back where it really is, so every other device stays in sync.
//
// It has two audio players. One plays the song; the other quietly loads the song that
// comes next, so that one starts the moment this one ends (gapless), or fades in over its
// last few seconds (crossfade, Settings > Playback). On iPhones and iPads there's only the
// one player: Safari ignores volume changes and won't start a second player by itself.
//
// Sound: each player goes through its own volume leveller (Settings > Playback > Even out
// volume, see loudness.js), then this device's equalizer (eq.js), then the beam's analyser.
// That needs Web Audio, which starts at the first click or key press. Until then a song that's
// too loud is turned down with the player's own volume. iPhones and iPads get neither: Safari
// cuts the music out when it goes through Web Audio, and won't change a player's volume.

import { frames } from "./pace.js";
import { api, post, streamUrl } from "./api.js";
import { PRELOAD_LEAD, fadeLength, shouldPreload, shouldStartFade, fadeGains, softPause, upNext } from "./crossfade.js";
import { gainDb, dbToGain, guessFor, curve, GLIDE } from "./loudness.js";
import { eqFor, filterSpecs, preampDb } from "./eq.js";
import { buildSound, loadSound } from "./sound.js";

const REPORT_EVERY_MS = 5000;
const FADE_STEP_MS = 50;
const HAVE_CURRENT_DATA = 2, HAVE_FUTURE_DATA = 3;
const LOUDNESS_RETRY_MS = 3000, LOUDNESS_TRIES = 40;  // while a song is still being measured
const SOFT_MS = 450;     // pausing and playing fade this long
const EDGE_WATCH = 0.6;  // seconds before a set end or loop point: from here a timer catches it exactly
const EASE_STEPS = 40;   // quarters of a second a beat-matched song takes to find its own tempo again
const MISSED_MIX = 6;    // you jumped past the spot where the beats would have lined up: fade like this instead
const SMOOTH = 0.12;  // seconds: gain changes glide instead of clicking
const SNAP = 0;       // right away: nothing is playing yet
const QUIET = 10 ** (-45 / 20), QUIET_MS = 500;  // softer than -45 dB for this long is a pause in the talking
const HURRY = 2.5, LOOK_MS = 50;                 // how much faster a pause goes, and how often we listen for its end
const REST_MS = 10000;  // this long after the music stops, Web Audio sleeps too

export const isIOS = () => /iP(hone|ad|od)/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);

export class Engine {
  constructor(audio, { onBlocked, onError, onEnergy, wantsEnergy, onPlaying, onNoEffects } = {}) {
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
    this.gate = 1;           // fades to 0 on pause and back on play
    this.dusk = 1;           // the sleep timer's last seconds: fades to 0, and stays there until the music has stopped
    this.held = false;       // waiting while you listen to something else for a moment
    this.switching = false;
    this.lastReport = 0;
    this.volume = 1;         // the volume the server asked for
    this.fadeIn = 1;         // how far the new song has faded in (1 = all the way)
    this.state = null;
    this.onBlocked = onBlocked;
    this.onError = onError;
    this.onNoEffects = onNoEffects;
    this.onEnergy = onEnergy;
    this.wantsEnergy = wantsEnergy;
    this.onPlaying = onPlaying;
    this.ctx = null;
    this.analyser = null;
    this.bins = null;
    this.normalize = "normal";  // Settings > Playback > Even out volume (the server's setting)
    this.levels = new Map();    // song id -> its measured loudness (null: can't be measured)
    this.gains = new Map();     // player -> its Web Audio volume leveller
    this.source = null;         // what the song plays from: a playlist can have its own equalizer
    this.eq = eqFor(null);      // this device's equalizer
    this.effects = null;        // night listening, mono and balance (sound.js)
    this.section = null;           // { start, end }: one section over and over
    this.trim = null;           // { start, end }: where this song starts and ends, when it isn't the whole song
    this.rate = 1;
    this.follows = false;       // like a record: a faster song is a higher one
    this.pitch = 0;             // semitones, when it doesn't
    this.gliding = null;        // a timer: a song that came in at another tempo easing back to its own
    this.filters = [];
    this.preamp = null;

    const ios = isIOS();
    this.canFade = !ios;
    if (!ios) {
      this.spare = document.createElement("audio");
      this.spare.preload = "auto";
      audio.after(this.spare);
    }
    for (const el of this.players()) this.wire(el);
    window.addEventListener("pulsar:eq", () => this.setEq());
    window.addEventListener("pulsar:sound", (e) => this.effects?.set(e.detail || loadSound()));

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
      if (this.section) { el.currentTime = this.section.start; this.play(); return; }
      if (this.handOff(0)) return; // gapless: the next song was already loaded
      post("/api/player/ended").catch(() => {});
    });
    el.addEventListener("playing", () => {
      if (el !== this.audio) return;
      this.switching = false;
      this.report(true);
      this.onPlaying?.();
    });
    el.addEventListener("pause", () => this.restSoon());
    el.addEventListener("pause", () => {
      // The browser paused on its own (headphones unplugged, OS media key): tell the server.
      if (el !== this.audio) return;
      if (this.active && !this.switching && !this.held && this.wantPlaying && !el.ended) {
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

  canSeek(t, a = this.audio) {
    const r = a.seekable;
    for (let i = 0; i < r.length; i++) if (r.start(i) <= t && t <= r.end(i) + 0.5) return true;
    return false;
  }

  // Called on every state message from the server.
  sync(state, isOutput, seekTo) {
    this.state = state;
    this.crossfade = Number(state.crossfade) || 0;
    if (state.normalize && state.normalize !== this.normalize) {
      this.normalize = state.normalize;
      for (const el of this.players()) this.level(el);
    }
    this.next = upNext(state);
    this.active = isOutput;
    this.watchPauses(isOutput && state.skip_silence && state.current?.spoken);
    this.effects?.talk(!!state.current?.spoken);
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
    if (!stale) {
      this.handoff = null;
      this.section = state.loop || null;
      this.trim = state.trim || null;
      const from = state.source?.href ?? null;
      if (from !== this.source) { this.source = from; this.setEq(); }
    }

    if (!stale && state.current.id !== this.trackId) {
      this.stopFade(); // a song picked by hand cuts a fade short
      clearInterval(this.gliding);
      this.gliding = null;
      this.trackId = state.current.id;
      if (this.spare && this.spareId === this.trackId && this.spare.readyState >= HAVE_CURRENT_DATA) {
        // Skipped to the song that was already loading in the spare player: use it.
        unload(this.swap());
        this.switching = true;
        if (this.startAt(state) > 0 && Math.abs(this.audio.currentTime - this.startAt(state)) > 1) this.audio.currentTime = this.startAt(state);
      } else {
        const a = this.audio;
        this.switching = true;
        a.src = streamUrl(this.trackId);
        this.loaded(a, this.trackId);
        // Taking over mid-song from another device: pick up where it left off.
        this.jumpWhenLoaded(a, this.trackId, this.startAt(state));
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
        const id = this.trackId;  // you may have skipped on before the file is here
        a.addEventListener("loadedmetadata", () => { if (a.pulsarTrack === id) a.currentTime = seekTo; }, { once: true });
      }
    }

    if (!stale && (state.current.id !== this.gated || seekTo !== undefined)) { this.gated = state.current.id; if (state.playing) this.openGate(); }
    this.volume = state.volume;
    if (state.playing && (!state.sleep || state.sleep.end_of_song)) this.dusk = 1;
    this.applyVolume();
    if (!stale) {
      this.setPitch(state.pitch, state.pitch_follows);
      if (!this.gliding) this.setRate(state.speed);
    }
    if (stale) return;
    this.wantPlaying = state.playing;
    const a = this.audio;
    if (state.playing) this.start(a);
    else this.softStop(a);
  }

  // ---------- fading on pause ----------
  openGate() { clearInterval(this.gateTimer); this.gateTimer = null; this.gate = 1; }
  slide(to, done) {
    clearInterval(this.gateTimer);
    const from = this.gate, t0 = performance.now(), ms = SOFT_MS * Math.abs(to - from);
    this.gateTo = to;
    this.gateTimer = setInterval(() => {
      const k = ms ? Math.min(1, (performance.now() - t0) / ms) : 1;
      this.gate = from + (to - from) * k;
      this.applyVolume();
      if (k < 1) return;
      clearInterval(this.gateTimer);
      this.gateTimer = null;
      done?.();
    }, 16);
  }
  start(a) {
    if (this.held) return;
    if (a.paused) {
      if (this.canFade && softPause() && a.currentTime > 1 && this.gate === 0) this.slide(1); else this.openGate();
      this.applyVolume();
      this.play();
    } else if (this.gateTimer && this.gateTo === 0) this.slide(1);  // you changed your mind halfway
  }
  softStop(a) {
    const stop = () => { if (!a.paused) a.pause(); this.dusk = 1; this.stopFade(); };
    if (this.gateTimer && this.gateTo === 0) return;
    if (a.paused || this.fading || !this.canFade || !softPause() || document.hidden) { stop(); return; }
    const at = a.currentTime;
    this.slide(0, () => { if (this.wantPlaying || a !== this.audio) return this.openGate(); stop(); if (this.canSeek(at, a)) a.currentTime = at; });
  }

  // Where to start a song: where it already is, or where it was set to begin.
  startAt(state) { return state.position > 1 ? state.position : state.trim?.start || 0; }

  // Go to a spot as soon as the song's loaded. One that's still being downloaded can't jump:
  // when the spot matters (more than a little silence), get the whole song first.
  jumpWhenLoaded(a, id, at) {
    if (!(at > 0)) return;
    a.addEventListener("loadedmetadata", () => {
      if (a.pulsarTrack !== id) return;
      if (this.canSeek(at, a)) { a.currentTime = at; return; }
      if (at < 3) return;
      if (a === this.audio) this.switching = true;
      a.src = streamUrl(id, { whole: true });
      a.addEventListener("loadedmetadata", () => { if (a.pulsarTrack === id) a.currentTime = at; }, { once: true });
      if (a === this.audio && this.wantPlaying) this.play();
    }, { once: true });
  }

  setPitch(semitones, follows) {
    this.follows = !!follows;
    for (const el of this.players()) el.preservesPitch = !this.follows;
    if ((Number(semitones) || 0) === this.pitch) return;
    this.pitch = Number(semitones) || 0;
    this.effects?.pitch(this.pitch);
  }

  // Playback speed. The browser keeps the pitch where it is, unless it follows the speed.
  setRate(r, el = this.audio) {
    r = Number(r) || 1;
    if (el === this.audio) this.rate = r;
    el.defaultPlaybackRate = r;  // a new song in this player starts at it too
    if (el === this.audio && this.hurrying) return;  // it's a pause in the talking: hurry() goes back to this rate
    if (el.playbackRate !== r) el.playbackRate = r;
  }

  // ---------- skip silence, in podcasts and books ----------
  // A song's silence is at its ends, and known beforehand (trim). Here it's the pauses in the talking: they go by faster.
  watchPauses(on) {
    if (!!on === !!this.pauseTimer) return;
    clearInterval(this.pauseTimer);
    this.pauseTimer = on && this.canFade ? setInterval(() => this.hearPause(), LOOK_MS) : null;
    if (!on) this.hurry(false);
  }

  hearPause() {
    const a = this.audio, now = performance.now(), late = now - (this.looked ?? now) > LOOK_MS * 4;
    this.looked = now;
    // Seldom looked (a window in the back can be slowed down): words would fly by before we notice.
    if (late || !this.ear || a.paused || this.switching || a.volume < 0.01) { this.quietAt = null; return this.hurry(false); }
    this.ear.getFloatTimeDomainData(this.heard);
    let sum = 0;
    for (const x of this.heard) sum += x * x;
    if (Math.sqrt(sum / this.heard.length) / a.volume >= QUIET) { this.quietAt = null; return this.hurry(false); }
    this.quietAt ??= now;
    this.hurry(now - this.quietAt >= QUIET_MS);
  }

  hurry(on) {
    if (on === !!this.hurrying) return;
    this.hurrying = on;
    this.audio.playbackRate = on ? Math.min(4, this.rate * HURRY) : this.rate;
  }

  // Instant play/pause from a click on this device (the server's echo then changes nothing).
  setPlaying(want) {
    if (!this.active || !this.audio.getAttribute("src")) return;
    this.wantPlaying = want;
    if (want) this.start(this.audio);
    else this.softStop(this.audio);
  }

  // The volume the server (or the sleep timer's fade-out) wants. A crossfade works on top of it.
  setVolume(v) {
    this.volume = v;
    this.applyVolume();
  }

  /** The sleep timer's fade-out, from 1 to 0. */
  setDusk(k) {
    if (k === this.dusk) return;
    this.dusk = k;
    this.applyVolume();
  }

  /** Waits while you listen to something else for a moment, for iPhones: their volume can't be turned down. */
  hold(on) {
    if (on === this.held) return;
    this.held = on;
    if (on) this.audio.pause();
    else if (this.active && this.wantPlaying) this.start(this.audio);
  }

  /** Softer for a while (a call), under whatever the volume is. */
  setQuiet(q) {
    this.quiet = q;
    this.applyVolume();
  }

  /** Never louder than this on this device, whatever the volume says. */
  setCap(c) {
    this.cap = c;
    this.applyVolume();
  }

  /** Which speaker this device plays on: an id from the browser, or "" for its own choice. */
  async useSpeaker(id) {
    this.speaker = id;
    if (this.ctx?.setSinkId && this.ctx.sinkId !== id) await this.ctx.setSinkId(id);
  }

  applyVolume() {
    const v = Math.min(curve(this.volume) * (this.quiet ?? 1) * this.gate * this.dusk, curve(this.cap ?? 1));  // "never louder than" (ears.js)
    this.audio.volume = v * this.fadeIn * this.fallbackLevel(this.audio);
    if (this.fading) this.fading.el.volume = v * this.fading.gain * this.fallbackLevel(this.fading.el);
  }

  // ---------- evening out the volume ----------
  // A song went into a player: look up how loud it is, and level it once that's known.
  loaded(el, id) {
    el.pulsarTrack = id;
    el.pulsarDb = 0;
    if (!this.levels.has(id)) this.measure(el, id, 0);
    this.level(el, SNAP);
  }

  async measure(el, id, tries) {
    let info = null;
    try { info = await api(`/api/loudness/${encodeURIComponent(id)}`); } catch { return; }
    if (info?.pending && tries < LOUDNESS_TRIES) {
      setTimeout(() => { if (el.pulsarTrack === id) this.measure(el, id, tries + 1); }, LOUDNESS_RETRY_MS);
      return;
    }
    if (info?.pending) return;  // try again the next time it plays
    this.levels.set(id, info && info.lufs != null ? { lufs: info.lufs, peak: info.peak } : null);
    if (el.pulsarTrack === id) this.level(el, el === this.audio && el.currentTime > 1 ? GLIDE : SMOOTH);
  }

  // Set a player's leveller for its song, at the current Even out volume setting.
  level(el, over = SMOOTH) {
    const id = el.pulsarTrack;
    if (!id) return;
    el.pulsarDb = gainDb(this.levels.get(id) ?? guessFor(id), this.normalize);
    this.applyGain(el, over);
  }

  applyGain(el, over = SMOOTH) {
    const node = this.gains.get(el);
    if (node && this.ctx) {
      const g = dbToGain(el.pulsarDb || 0);
      if (over === SNAP) node.gain.setValueAtTime(g, this.ctx.currentTime);
      else node.gain.setTargetAtTime(g, this.ctx.currentTime, over);
    }
    this.applyVolume();
  }

  // Before Web Audio starts (and if it can't), a song that's too loud can still be turned down
  // with the player's own volume. Turning a quiet song up needs Web Audio.
  fallbackLevel(el) {
    if (this.ctx && this.gains.has(el)) return 1;
    return Math.min(1, dbToGain(el.pulsarDb || 0));
  }

  // ---------- the equalizer ----------
  setEq() {
    this.eq = eqFor(this.source);
    if (!this.ctx || !this.filters.length) return;
    const now = this.ctx.currentTime;
    filterSpecs(this.eq).forEach((f, i) => {
      const n = this.filters[i];
      if (n.type !== f.type) n.type = f.type;
      n.frequency.setTargetAtTime(f.freq, now, SMOOTH);
      n.Q.setTargetAtTime(f.Q, now, SMOOTH);
      n.gain.setTargetAtTime(f.gain, now, SMOOTH);
    });
    this.preamp.gain.setTargetAtTime(dbToGain(preampDb(this.eq)), now, SMOOTH);
  }

  // With nothing playing, Web Audio goes on working out silence, which costs as much as music.
  restSoon() {
    clearTimeout(this.resting);
    this.resting = setTimeout(() => {
      if (!this.ctx || this.players().some((el) => !el.paused)) return;
      this.asleep = true;
      this.ctx.suspend();
    }, REST_MS);
  }

  async play() {
    if (this.held) return;
    try {
      clearTimeout(this.resting);
      // awake before the song starts, so none of it is lost (asleep: it may still say "running")
      if (this.ctx && (this.asleep || this.ctx.state === "suspended")) { this.asleep = false; await this.ctx.resume(); }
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
    // Fading out on a pause still makes sound, but it counts as paused.
    post("/api/player/report", { position: this.audio.currentTime || 0, playing: !this.audio.paused && this.wantPlaying, version: this.state?.version }).catch(() => {});
  }

  // ---------- gapless and crossfade ----------
  // Runs while a song plays: loads the next song when the end gets close, and starts the
  // crossfade when it's time.
  tick() {
    if (this.active && !this.audio.paused && !this.switching) this.edge();
    if (this.section) { if (this.spareId) this.dropSpare(); return; }  // this song isn't going to end
    if (!this.spare || !this.active || !this.wantPlaying || this.switching || this.fading) return;
    const a = this.audio;
    if (a.paused || !a.getAttribute("src")) return;
    const next = this.next;
    if (this.spareId && this.spareId !== next?.id) this.dropSpare(); // the queue changed
    if (!next) return;
    const dur = Number.isFinite(a.duration) && a.duration > 0 ? a.duration : this.state?.current?.duration;
    if (!dur) return;
    const remaining = (Math.min(dur, this.trim?.end || dur) - a.currentTime) / this.rate;  // real seconds, at this speed
    const auto = this.state?.auto_next?.id === next.id ? this.state.auto_next : {};
    const spoken = this.state?.current?.spoken || next.spoken;  // words never overlap
    const mix = this.canFade && !spoken && auto.mix ? auto.mix : null;
    const until = mix ? (mix.at - a.currentTime) / this.rate : null;  // beats lined up: when the next song comes in
    if (mix && until > -1) {
      if (!this.spareId && next.id !== this.spareFailed && until < PRELOAD_LEAD) this.preload(next, mix);
      if (until < EDGE_WATCH && !this.mixTimer) {
        this.mixTimer = setTimeout(() => {
          this.mixTimer = null;
          if (this.active && a === this.audio && !a.paused && this.spareId === next.id) this.handOff(mix.fade / this.rate, true);
        }, Math.max(0, until * 1000));
      }
      return;
    }
    const fade = this.canFade && !spoken ? fadeLength(mix ? MISSED_MIX : auto.fade ?? this.crossfade, dur, next.duration) : 0;
    if (!this.spareId && next.id !== this.spareFailed && shouldPreload(remaining, fade)) this.preload(next);
    if (shouldStartFade(remaining, fade)) this.handOff(Math.min(fade, remaining));
  }

  // The end of a looping section, or the end you set for a song. timeupdate only comes four
  // times a second, so the last bit is timed.
  edge() {
    const a = this.audio, end = this.section?.end ?? this.trim?.end;
    if (!end || this.fading) return;
    const left = (end - a.currentTime) / this.rate;
    if (left > EDGE_WATCH) return;
    if (left > 0.02) {
      if (!this.edgeTimer) this.edgeTimer = setTimeout(() => { this.edgeTimer = null; if (this.active && !a.paused && a === this.audio) this.edge(); }, left * 1000);
      return;
    }
    if (this.section) { a.currentTime = this.section.start; this.report(true); return; }
    if (a.currentTime > end + 2) return;  // you jumped past it on purpose
    this.trim = null;
    if (this.handOff(0)) return;
    this.switching = true;
    a.pause();
    post("/api/player/ended").catch(() => {});
  }

  preload(t, mix = null) {
    const [song, long] = this.state?.speeds || [1, 1];
    this.spareId = t.id;
    this.spare.src = streamUrl(t.id);
    this.setRate((t.spoken || t.duration >= 1200 ? long : song) * (mix?.rate ?? 1), this.spare);
    this.spare.preservesPitch = !this.follows;
    this.loaded(this.spare, t.id);
    this.jumpWhenLoaded(this.spare, t.id, mix?.from ?? this.state?.auto_next?.trim?.start ?? 0);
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
  handOff(fade, mixed = false) {
    const next = this.next;
    if (!this.spare || !next || this.spareId !== next.id || this.fading || !this.wantPlaying) return false;
    if (this.spare.readyState < (fade > 0 ? HAVE_FUTURE_DATA : HAVE_CURRENT_DATA)) return false;
    this.handoff = { from: this.trackId, version: this.state?.version ?? 0 };
    const from = this.swap();
    this.trackId = next.id;
    this.trim = this.state?.auto_next?.trim || null;
    this.section = null;
    this.rate = this.audio.playbackRate || 1;
    clearInterval(this.gliding);
    this.gliding = null;
    if (mixed) this.easeBack(fade, next);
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

  // Once the old song is gone, the new one goes back to its own tempo, too slowly to notice.
  easeBack(after, t) {
    const el = this.audio, [song, long] = this.state?.speeds || [1, 1], want = t.spoken || t.duration >= 1200 ? long : song, from = this.rate;
    let left = Math.round(after * 4), step = 0;
    this.gliding = setInterval(() => {
      if (el !== this.audio || step >= EASE_STEPS) { clearInterval(this.gliding); this.gliding = null; return; }
      if (left-- > 0) return;
      step += 1;
      this.setRate(from + (want - from) * (step / EASE_STEPS), el);
    }, 250);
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
      if (this.speaker) this.useSpeaker(this.speaker).catch(() => {});
      this.analyser = this.ctx.createAnalyser();
      this.analyser.fftSize = 256;
      this.analyser.smoothingTimeConstant = 0.7;
      this.bins = new Uint8Array(this.analyser.frequencyBinCount);
      // each player -> its leveller -> preamp -> 10 equalizer bands -> pitch, room, night, mono, balance -> analyser -> speakers
      this.preamp = this.ctx.createGain();
      this.filters = filterSpecs(this.eq).map((f) => {
        const b = this.ctx.createBiquadFilter();
        b.type = f.type;
        b.frequency.value = f.freq;
        b.Q.value = f.Q;
        b.gain.value = f.gain;
        return b;
      });
      this.preamp.gain.value = dbToGain(preampDb(this.eq));
      [this.preamp, ...this.filters].reduce((a, b) => (a.connect(b), b));
      this.effects = buildSound(this.ctx, loadSound());
      if (this.pitch) this.effects.pitch(this.pitch);
      this.effects.talk(!!this.state?.current?.spoken);
      this.filters.at(-1).connect(this.effects.input);
      // the last stop: only peaks that would clip are held back, everything else goes through untouched
      this.limiter = this.ctx.createDynamicsCompressor();
      for (const [k, v] of Object.entries({ threshold: 0, knee: 0, ratio: 20, attack: 0.001, release: 0.1 })) this.limiter[k].value = v;
      this.effects.output.connect(this.limiter);
      this.limiter.connect(this.analyser);
      this.ear = this.ctx.createAnalyser();  // hears the talking itself, before the equalizer and the rest (hearPause)
      this.heard = new Float32Array(this.ear.fftSize);
      for (const el of this.players()) {
        const g = this.ctx.createGain();
        g.gain.value = dbToGain(el.pulsarDb || 0);
        this.ctx.createMediaElementSource(el).connect(g);
        g.connect(this.preamp);
        g.connect(this.ear);
        this.gains.set(el, g);
      }
      this.analyser.connect(this.ctx.destination);
      this.applyVolume();  // the levellers take over from the players' own volume
      if (!this.audio.paused) this.ctx.resume();
      this.loop();
      this.restSoon();  // you may only be clicking around
    } catch (e) {
      this.onNoEffects?.(e);
      this.ctx = null; // the player still works, just without the beam reacting (or the equalizer)
      this.gains.clear();
      this.filters = [];
    }
  }

  /** The sound right now, low to high, or null when this device isn't making any (or can't tell). */
  spectrum() {
    if (!this.active || this.audio.paused || !this.analyser) return null;
    const now = performance.now();
    if (now - (this.heardAt ?? 0) > 8) { this.heardAt = now; this.analyser.getByteFrequencyData(this.bins); }  // once a picture, however many ask
    return this.bins;
  }

  loop() {
    // only listened to while something on screen moves with it
    const on = () => this.wantsEnergy?.() && this.active && !this.audio.paused && !document.hidden;
    frames(() => {
      let energy = 0;
      if (on() && this.spectrum()) {
        let sum = 0;
        const n = 12; // the low end: kicks and bass drive the pulse
        for (let i = 1; i <= n; i++) sum += this.bins[i];
        energy = Math.min(1, Math.max(0, (sum / n - 90) / 140));
      }
      this.onEnergy?.(energy);
    }, () => (on() ? 30 : 3), { away: 15, game: 1 });
  }
}

function unload(el) {
  if (!el.paused) el.pause();
  if (el.getAttribute("src")) {
    el.removeAttribute("src");
    el.load();
  }
}
