// Pulsar on a TV's own browser (tv.html): big, and everything works with the arrows and OK on the remote.
// TV browsers are often years old, so this file is one plain script without the newest JavaScript.
(function () {
  "use strict";
  var $ = function (s) { return document.querySelector(s); };
  var get = function (k) { try { return localStorage.getItem(k) || ""; } catch (e) { return ""; } };
  var set = function (k, v) { try { localStorage.setItem(k, v); } catch (e) {} };
  var token = get("pulsar.token"), id = get("pulsar.tv");
  if (!id) { id = "tv-" + Math.random().toString(36).slice(2, 12); set("pulsar.tv", id); }
  var app = $("#app"), audio = $("#audio");
  var state = null, at = 0, loaded = null, lines = [], linesFor = null, lists = [], tab = "now", source = null, digits = "", told = "";

  function call(method, path, body) {
    var head = { "X-Pulsar-Client": id };
    if (token) head["X-Pulsar-Token"] = token;
    if (body) head["Content-Type"] = "application/json";
    return fetch(path, { method: method, headers: head, body: body ? JSON.stringify(body) : undefined }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (d) {
        if (r.status === 401) { token = ""; set("pulsar.token", ""); pairing(); throw new Error("Connect this TV again"); }
        if (!r.ok) throw new Error(typeof d.detail === "string" ? d.detail : "That didn't work");
        return d;
      });
    });
  }
  function say(text) { var m = $("#msg"); m.textContent = text; m.className = "on"; clearTimeout(say.t); say.t = setTimeout(function () { m.className = ""; }, 4000); }
  function run(p) { return p.catch(function (e) { say(e.message || "That didn't work"); }); }
  function mine(url) { return url && url.indexOf("/api/") === 0 && token ? url + (url.indexOf("?") < 0 ? "?" : "&") + "token=" + encodeURIComponent(token) : url || ""; }
  /** make("div.a", {text, html attributes…}, [children]) */
  function make(what, more, kids) {
    var bits = what.split("."), el = document.createElement(bits[0]), k;
    el.className = bits.slice(1).join(" ");
    more = more || {};
    for (k in more) { if (k === "text") el.textContent = more[k]; else if (k === "ok") { el.onclick = more[k]; el.setAttribute("data-f", ""); el.tabIndex = -1; } else el.setAttribute(k, more[k]); }
    (kids || []).forEach(function (c) { if (c) el.appendChild(c); });
    return el;
  }
  function cover(urls, cls) {
    var box = make("div.cover" + (cls || ""));
    (urls === "liked" ? [] : urls && urls.length >= 4 ? urls.slice(0, 4) : (urls || []).slice(0, 1)).forEach(function (u) { if (u) box.appendChild(make("img", { src: mine(u), alt: "" })); });
    if (urls === "liked") { box.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M12 20s-7.5-4.7-7.5-10A4.3 4.3 0 0 1 12 7.2 4.3 4.3 0 0 1 19.5 10c0 5.300-7.500 10-7.500 10z"/></svg>'; return box; }
    if (box.children.length === 4) box.className += " four";
    return box;
  }
  function names(t) { return (t.artists || []).join(", "); }
  function clock(s) { s = Math.max(0, Math.floor(s || 0)); return Math.floor(s / 60) + ":" + ("0" + (s % 60)).slice(-2); }
  function position() { return state ? state.position + (state.playing ? (Date.now() - at) / 1000 * (state.speed || 1) : 0) : 0; }
  function here() { return !!(state && state.output && state.output.id === id && !state.external); }

  // ---- the remote ----
  function spots() { return [].slice.call(document.querySelectorAll("[data-f]")).filter(function (e) { return e.offsetWidth > 0; }); }
  function focus(el) {
    var old = $(".focus");
    if (old) old.classList.remove("focus");
    if (!el) return;
    el.classList.add("focus");
    var row = el.parentNode;
    if (row.classList.contains("shelf")) row.scrollLeft = el.offsetLeft - (row.clientWidth - el.offsetWidth) / 2;
    if (row.classList.contains("list")) row.scrollTop = el.offsetTop - (row.clientHeight - el.offsetHeight) / 2;
    if (row.classList.contains("shelf")) { var page = $(".page"); if (page) page.scrollTop = row.previousSibling.offsetTop; }
  }
  function move(dx, dy) {
    var now = $(".focus"), best = null, least = Infinity;
    if (!now) return focus(spots()[0]);
    var a = now.getBoundingClientRect(), ax = a.left + a.width / 2, ay = a.top + a.height / 2;
    spots().forEach(function (e) {
      if (e === now) return;
      var b = e.getBoundingClientRect(), x = b.left + b.width / 2 - ax, y = b.top + b.height / 2 - ay;
      var along = dx ? x * dx : y * dy, off = dx ? Math.max(0, Math.abs(y) - (a.height + b.height) / 2) : Math.max(0, Math.abs(x) - (a.width + b.width) / 2), side = Math.abs(dx ? y : x);
      if (along < 4 || (dx && off > 0)) return;
      var far = along + off * 3 + side * 0.4;
      if (far < least) { least = far; best = e; }
    });
    if (best) focus(best);
  }
  var KEYS = { 37: [-1, 0], 38: [0, -1], 39: [1, 0], 40: [0, 1] };
  document.addEventListener("keydown", function (e) {
    var k = e.keyCode;
    if (KEYS[k]) { e.preventDefault(); move(KEYS[k][0], KEYS[k][1]); }
    else if (k === 13) { e.preventDefault(); var f = $(".focus"); if (f) f.click(); }
    else if (k === 415 || k === 19 || k === 179 || k === 10252 || k === 32) { e.preventDefault(); control("toggle"); }
    else if (k === 417 || k === 176 || k === 425) control("next");
    else if (k === 412 || k === 177 || k === 424) control("prev");
    else if (k >= 48 && k <= 57 && !token && $(".pad")) digit(String(k - 48));
    else if ((k === 8 || k === 27 || k === 461 || k === 10009) && token && tab !== "now") { e.preventDefault(); show("now"); }
  });
  document.addEventListener("mouseover", function (e) { var f = e.target.closest && e.target.closest("[data-f]"); if (f) focus(f); });

  // ---- connecting, with the 6 numbers from Settings on the PC ----
  function pairing() {
    digits = "";
    app.className = "pair";
    app.innerHTML = "";
    app.appendChild(make("h1", { text: "Connect this TV" }));
    app.appendChild(make("p", { text: "On your PC, open Pulsar, then Settings, and look for the 6 numbers under Your phone and other devices." }));
    app.appendChild(make("div.digits", { "aria-live": "polite" }));
    app.appendChild(make("div.pad", {}, ["1", "2", "3", "4", "5", "6", "7", "8", "9", "Delete", "0"].map(function (n) {
      return make("button" + (n === "Delete" ? ".wide" : ""), { text: n, ok: function () { n === "Delete" ? (digits = digits.slice(0, -1), drawDigits()) : digit(n); } });
    })));
    drawDigits();
    focus($("[data-f]"));
  }
  function drawDigits() { var d = $(".digits"); d.innerHTML = ""; for (var i = 0; i < 6; i++) d.appendChild(make("span", { text: digits[i] || "" })); }
  function digit(n) {
    if (digits.length >= 6) return;
    digits += n;
    drawDigits();
    if (digits.length === 6) call("POST", "api/pair", { code: digits }).then(function (r) { token = r.token; set("pulsar.token", token); start(); }).catch(function (e) { digits = ""; drawDigits(); say(e.message); });
  }

  // ---- the pages ----
  function control(what) { return run(call("POST", "api/player/" + what, {})); }
  function show(t) { tab = t; draw(); }
  function draw() {
    if (!token && !local) return;
    app.className = tab;
    app.innerHTML = "";
    app.appendChild(make("nav", {}, [["now", "Now playing"], ["music", "Your music"], ["queue", "Up next"]].map(function (t) {
      return make("button" + (tab === t[0] ? ".on" : ""), { text: t[1], ok: function () { show(t[0]); } });
    })));
    ({ now: drawNow, music: drawMusic, queue: drawQueue })[tab]();
    focus(tab === "now" ? $(".play") || $("[data-f]") : $(".page [data-f], .list [data-f]") || $("[data-f]"));
  }
  function drawNow() {
    var t = state && state.current;
    if (!t) { app.appendChild(make("div.empty", {}, [make("h1", { text: "Nothing playing" }), make("p", { text: "Pick something from Your music, or start a song on your phone." })])); return; }
    app.appendChild(make("section.song", {}, [cover([t.cover]), make("div.words", {}, [
      make("h1", { text: t.title }), make("h2", { text: names(t) }), make("div.line", { id: "line" }), make("div.bar", {}, [make("i", { id: "bar" })]),
      make("div.times", {}, [make("span", { id: "pos" }), make("span", { text: clock(t.duration) })]),
      make("div.buttons", {}, [make("button.prev", { "aria-label": "Previous", ok: function () { control("prev"); } }), make("button.play", { id: "play", "aria-label": "Play or pause", ok: function () { control("toggle"); } }),
        make("button.next", { "aria-label": "Next", ok: function () { control("next"); } }), make("button.like", { id: "like", text: "Like", ok: like }), make("button.where", { id: "where", ok: take })])])]));
    follow();
    lyrics(t);
  }
  function card(name, small, urls, ok) { return make("div.card", { ok: ok }, [cover(urls), make("b", { text: name }), make("span", { text: small })]); }
  function shelf(page, name, cards) { if (cards.length) { page.appendChild(make("h2", { text: name })); page.appendChild(make("div.shelf", {}, cards)); } }
  function drawMusic() {
    var page = make("div.page");
    app.appendChild(page);
    shelf(page, "Playlists", [card("Liked Songs", "Everything you liked", "liked", function () { play("api/likes"); })].concat(lists.map(function (p) {
      return card(p.name, p.count + (p.count === 1 ? " song" : " songs"), p.image || p.cover ? [p.image || p.cover] : p.covers, function () { play("api/playlists/" + p.id); });
    })));
    if (mixes.length) shelf(page, "Made for you", mixes.map(function (m) { return card(m.title, m.subtitle || "", m.covers, function () { play("api/mixes/" + encodeURIComponent(m.id)); }); }));
  }
  var mixes = [];
  function play(path) {
    say("Starting…");
    run(call("GET", path).then(function (r) {
      var tracks = r.tracks || [];
      if (!tracks.length) throw new Error("There's nothing in there yet");
      return call("POST", "api/player/play", { tracks: tracks.slice(0, 5000), start: 0 });
    }).then(function () { show("now"); }));
  }
  function drawQueue() {
    var list = make("div.list");
    app.appendChild(list);
    if (!state || !state.queue) { list.appendChild(make("p", { text: "Nothing is queued" })); return; }
    state.queue.slice(state.index, state.index + 60).forEach(function (t, i) {
      list.appendChild(make("div.row" + (i ? "" : ".on"), { ok: function () { run(call("POST", "api/player/jump", { index: state.index + i })).then(function () { show("now"); }); } }, [cover([t.cover]), make("div", {}, [make("b", { text: t.title }), make("span", { text: names(t) })]), make("i", { text: clock(t.duration) })]));
    });
  }
  function like() { var t = state.current; run(call(state.current_liked ? "DELETE" : "PUT", "api/likes" + (state.current_liked ? "/" + encodeURIComponent(t.id) : ""), state.current_liked ? null : t)); }
  function take() { if (!here()) run(call("POST", "api/player/output", { client: id })); }

  function lyrics(t) {
    if (linesFor === t.id) return;
    linesFor = t.id;
    lines = [];
    call("POST", "api/lyrics", t).then(function (r) { if (linesFor === t.id && r.status === "synced") lines = r.lines; }).catch(function () {});
  }
  /** What moves while a song plays, and the state of the buttons. */
  function follow() {
    if (!state || tab !== "now" || !$("#bar")) return;
    var t = state.current, p = position(), now = "";
    if (!t) return;
    $("#bar").style.width = (t.duration ? Math.min(100, p / t.duration * 100) : 0) + "%";
    $("#pos").textContent = clock(p);
    for (var i = 0; i < lines.length && lines[i].t <= p + 0.2; i++) now = lines[i].text;
    if ($("#line").textContent !== now) $("#line").textContent = now;
    $("#play").classList.toggle("pause", state.playing);
    $("#like").classList.toggle("on", !!state.current_liked);
    $("#like").textContent = state.current_liked ? "Liked" : "Like";
    $("#where").textContent = here() ? "Playing on this TV" : state.output ? "Playing on " + state.output.name + ". Play here" : "Play on this TV";
  }
  setInterval(follow, 250);

  // ---- the sound, when this TV is the one playing ----
  function sound(seek) {
    var t = state && state.current;
    if (!here() || !t) { if (loaded) { audio.pause(); audio.removeAttribute("src"); loaded = null; } return; }
    audio.volume = state.volume * state.volume;  // like loudness.js
    if (loaded !== t.id) {
      loaded = t.id;
      audio.src = mine("/api/stream/" + encodeURIComponent(t.id));
      var from = position();
      if (from > 1) audio.addEventListener("loadedmetadata", function once() { audio.removeEventListener("loadedmetadata", once); audio.currentTime = from; });
    } else if (seek !== undefined) audio.currentTime = seek;
    if (state.playing && audio.paused) { var p = audio.play(); if (p) p.catch(function () { if (loaded) say("Press OK on Play to start"); }); }
    if (!state.playing && !audio.paused) audio.pause();
  }
  function report() { if (here() && loaded && audio.readyState > 1) call("POST", "api/player/report", { position: audio.currentTime || 0, playing: !audio.paused }).catch(function () {}); }
  setInterval(function () { if (!audio.paused) report(); }, 4000);
  audio.addEventListener("ended", function () { if (here()) { loaded = null; run(call("POST", "api/player/ended", {})); } });
  audio.addEventListener("error", function () { if (loaded && here()) { say("This TV couldn't play that song"); loaded = null; control("next"); } });

  function news(m) {
    var before = state && state.current && state.current.id, queue = state && state.queue;
    if (m.state) {
      state = m.state;
      if (!state.queue) state.queue = queue;
      at = Date.now();
      sound(m.seek);
      var t = state.current, now = t && t.id;
      if (now !== before || told === "") {
        told = "x";
        $("#bg").style.backgroundImage = t && t.cover ? 'url("' + mine(t.cover).replace(/"/g, "%22") + '")' : "none";
        if (tab !== "music") draw();
      }
      follow();
    } else if (m.type === "position" && state) { state.position = m.position; state.playing = m.playing; at = Date.now(); }
    else if (m.type === "speaker") say(m.text);
    else if (m.type === "pad") {  // a phone is the remote
      var code = { left: 37, up: 38, right: 39, down: 40, ok: 13, back: 27, home: 27 }[m.do];
      if (code) { var k = new Event("keydown", { bubbles: true, cancelable: true }); k.keyCode = code; (document.activeElement || document.body).dispatchEvent(k); }
      else if (m.do === "scroll") window.scrollBy(0, m.by);
    }
  }
  var local = false;
  function start() {
    draw();
    call("GET", "api/playlists").then(function (r) { lists = r.playlists || []; if (tab === "music") draw(); }).catch(function () {});
    call("GET", "api/mixes").then(function (r) { mixes = r.mixes || []; if (tab === "music") draw(); }).catch(function () {});
    var es = new EventSource("api/events?client=" + id + "&name=TV" + (token ? "&token=" + encodeURIComponent(token) : ""));
    es.onmessage = function (e) { news(JSON.parse(e.data)); };
  }
  if (token) start();
  else fetch("api/player").then(function (r) { if (r.ok) { local = true; start(); } else pairing(); }).catch(pairing);  // this PC itself needs no code
})();
