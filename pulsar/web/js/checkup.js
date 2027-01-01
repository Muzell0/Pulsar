// Check this device, and the PC Pulsar runs on (checkpc.py): tries everything Pulsar needs here and says what works, with the way to fix the rest.
// The results go to Settings > Debugging, so a report shows what an iPhone or TV can really do.

import { api, post, deviceName, streamUrl, getToken } from "./api.js";
import { $, $$, esc } from "./ui.js";
import { subHead } from "./you.js";
import { checksHTML } from "./debug.js";

const ios = /iP(hone|ad|od)/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
const phone = matchMedia("(pointer: coarse)").matches;
const installed = () => matchMedia("(display-mode: standalone)").matches || !!navigator.standalone;
const nap = (ms) => new Promise((ok) => setTimeout(ok, ms));
const within = (p, ms, no) => Promise.race([p, nap(ms).then(() => { throw new Error(no); })]);

/** A quiet tone as a file, so testing sound needs no song and no internet. */
export function tone(seconds, hz = 440, loud = 0.08) {
  const rate = 8000, n = rate * seconds, b = new DataView(new ArrayBuffer(44 + n * 2));
  const put = (at, s) => [...s].forEach((c, i) => b.setUint8(at + i, c.charCodeAt(0)));
  put(0, "RIFF"); b.setUint32(4, 36 + n * 2, true); put(8, "WAVEfmt "); b.setUint32(16, 16, true); b.setUint16(20, 1, true); b.setUint16(22, 1, true);
  b.setUint32(24, rate, true); b.setUint32(28, rate * 2, true); b.setUint16(32, 2, true); b.setUint16(34, 16, true); put(36, "data"); b.setUint32(40, n * 2, true);
  for (let i = 0; i < n; i++) b.setInt16(44 + i * 2, Math.sin((i / rate) * hz * 6.283) * 32767 * loud * Math.min(1, i / 800, (n - i) / 800), true);
  return URL.createObjectURL(new Blob([b], { type: "audio/wav" }));
}

const ok = (detail = "") => ({ state: "ok", detail }), bad = (detail) => ({ state: "bad", detail }), warn = (detail) => ({ state: "warn", detail }), skip = (detail) => ({ state: "skip", detail });
const TESTS = [
  ["Reaching your PC", async () => {
    const t = [];
    for (let i = 0; i < 4; i++) { const a = performance.now(); await api("/api/info"); t.push(performance.now() - a); }
    const ms = Math.round(Math.min(...t));
    return ms > 700 ? warn(`It answers in ${ms} ms, which is slow. Are you on the same Wi-Fi?`) : ok(`It answers in ${ms} ms`);
  }],
  ["Live updates", async () => {
    const q = new URLSearchParams({ client: `check-${Math.random().toString(36).slice(2)}`, name: "Check-up", watch: "1", ...(getToken() ? { token: getToken() } : {}) });
    const es = new EventSource(`/api/events?${q}`);
    try { await within(new Promise((yes) => { es.onmessage = yes; }), 6000, "Nothing arrived. Something between this device and your PC holds back live updates."); } finally { es.close(); }
    return ok("Changes on your PC show up here right away");
  }],
  ["Playing sound", async (ctx) => {
    const a = ctx.audio;
    await within(a.started, 5000, "The browser didn't start any sound. Check the silent switch and the volume, then tap Check again.");
    const from = a.el.currentTime;
    await nap(700);
    return a.el.currentTime > from ? ok("A short tone played") : bad("Sound started and then stood still");
  }],
  ["A song from your PC", async () => {
    const p = await api("/api/player"), t = p.current ?? (await api("/api/history?limit=1")).tracks?.[0];
    if (!t) return skip("Play a song once, then check again");
    const a = performance.now(), stop = new AbortController();
    const r = await within(fetch(streamUrl(t.id), { headers: { Range: "bytes=0-200000" }, signal: stop.signal }), 20000, "The song didn't arrive within 20 seconds");
    if (!r.ok) return bad(`Pulsar answered ${r.status}`);
    await r.body.getReader().read();
    stop.abort();
    const s = (performance.now() - a) / 1000;
    return s > 6 ? warn(`The first bit took ${s.toFixed(1)} s`) : ok(`The first bit arrived in ${s.toFixed(1)} s`);
  }],
  ["Kinds of audio", async () => {
    const a = new Audio(), can = [["AAC", 'audio/mp4; codecs="mp4a.40.2"'], ["Opus", 'audio/webm; codecs="opus"'], ["FLAC", "audio/flac"], ["MP3", "audio/mpeg"]].filter(([, m]) => a.canPlayType(m)).map(([n]) => n);
    if (!can.includes("AAC")) return bad("It can't play AAC, which is what most songs are");
    return can.includes("Opus") ? ok(can.join(", ")) : warn(`${can.join(", ")}. No Opus, so keep Sound quality on Compatible`);
  }],
  ["Lock screen controls", async () => ("mediaSession" in navigator ? ok("The song and its buttons show on the lock screen") : bad("This browser doesn't have them"))],
  ["Playing with the screen off", async (ctx) => (ctx.lock ? ctx.lock() : skip(phone ? "Not tested" : "For phones"))],
  ["Volume from Pulsar", async () => { const a = new Audio(); a.volume = 0.5; return a.volume === 0.5 ? ok() : warn("iPhones only let their own buttons change the volume. Even out volume and the equalizer don't work here either."); }],
  ["On your home screen", async () => (installed() ? ok("Opens like an app") : phone ? warn(ios ? "In Safari, tap Share, then Add to Home Screen" : "In the browser's menu, tap Install app") : skip("For phones"))],
  ["Secure address", async () => (isSecureContext ? ok() : bad("Offline songs, notifications and the microphone need it. Turn on the secure link in Settings, Apps and devices."))],
  ["Opening without your PC", async () => {
    if (!isSecureContext || !("serviceWorker" in navigator)) return bad("Needs the secure address");
    const reg = await within(navigator.serviceWorker.ready, 4000, "Pulsar isn't kept on this device yet. Reload the page once.").catch((e) => e);
    if (reg instanceof Error) return warn(reg.message);
    return (await caches.match("index.html")) ? ok("Pulsar's pages are kept here") : warn("Pulsar's pages aren't kept here yet. Reload the page once.");
  }],
  ["Room for offline songs", async () => {
    if (!navigator.storage?.estimate) return warn("The browser won't say how much room there is");
    const c = await caches.open("pulsar-check"), url = "/pulsar-check";
    await c.put(url, new Response(new Uint8Array(1e6)));
    const back = await (await c.match(url)).arrayBuffer();
    await caches.delete("pulsar-check");
    const e = await navigator.storage.estimate(), kept = await navigator.storage.persisted?.();
    if (back.byteLength !== 1e6) return bad("A test file didn't come back whole");
    return (kept ? ok : warn)(`${((e.quota - e.usage) / 1e9).toFixed(1)} GB free for Pulsar${kept ? "" : ". The browser may clear it when the device is full"}`);
  }],
  ["Notifications", async () => {
    if (!("Notification" in window) || !("PushManager" in window)) return bad(ios && !installed() ? "Add Pulsar to your home screen first, and open it from there" : "This browser doesn't have them");
    if (Notification.permission === "denied") return bad("They're turned off for Pulsar in this device's settings");
    const sub = await (await navigator.serviceWorker?.getRegistration())?.pushManager.getSubscription();
    return sub ? ok("On") : warn("Not turned on yet. Settings, Apps and devices has the switch.");
  }],
  ["Microphone", async () => (navigator.mediaDevices?.getUserMedia ? ok("Available for naming songs. It asks before listening.") : bad("Needs the secure address"))],
  ["Keeping the screen on", async () => ("wakeLock" in navigator ? ok("For lyrics, car mode and the clock") : warn("The screen may turn off during lyrics and car mode"))],
  ["Sharing", async () => (navigator.share ? ok("Opens this device's own share sheet") : ok("Copies to the clipboard here"))],
];

/** Plays a long quiet tone while you lock the phone, then sees whether it kept going. */
function lockTest(box) {
  return () => new Promise((done) => {
    box.hidden = false;
    box.innerHTML = `<b>Now lock your phone for 10 seconds</b><p>You should keep hearing a quiet tone. Then unlock it and come back here.</p><button class="ghost small">Skip this one</button>`;
    const a = new Audio(tone(60, 330, 0.05));
    let from = 0, at = 0;
    const end = (r) => { a.pause(); document.removeEventListener("visibilitychange", see); box.hidden = true; done(r); };
    const see = () => {
      if (document.hidden) { from = performance.now(); at = a.currentTime; return; }
      if (!from) return;
      const away = (performance.now() - from) / 1000, heard = a.currentTime - at;
      if (away < 5) { box.querySelector("p").textContent = `That was ${Math.round(away)} seconds. Try again, for 10.`; from = 0; return; }
      end(heard > away * 0.8 ? ok(`It played for all ${Math.round(away)} seconds`) : bad(`It played ${Math.round(heard)} of ${Math.round(away)} seconds, then the phone stopped it`));
    };
    a.play().catch(() => end(warn("The tone didn't start")));
    document.addEventListener("visibilitychange", see);
    box.querySelector("button").addEventListener("click", () => end(skip("Skipped")));
    setTimeout(() => !box.hidden && !from && end(skip("Not tested")), 45000);
  });
}

export async function page(main, _, alive) {
  main.innerHTML = `<div class="page checkup">${subHead("Check this device", "", "#/debug")}
    <h1 class="page-title">Check this device</h1>
    <p class="lede">Tries everything Pulsar needs on ${phone ? "this phone" : "this device"} and tells you what works. It takes about ${phone ? "a minute" : "20 seconds"} and plays a short, quiet tone.</p>
    <div class="settings-row"><button class="pill" data-go>Start the check</button></div>
    <div class="lock-test" hidden></div>
    <p class="check-sum" role="status"></p>
    <ul class="check-list">${TESTS.map(([n]) => `<li data-state="wait"><i></i><span><b>${esc(n)}</b><small></small></span></li>`).join("")}</ul>
    <h2 class="shelf-title">Your PC</h2><p data-pc>Whether the PC Pulsar runs on has everything it needs.</p></div>`;
  const rows = $$(".check-list li", main), go = $("[data-go]", main), box = $(".lock-test", main), sum = $(".check-sum", main);
  const pc = $("[data-pc]", main);
  async function checkPC() {
    main.querySelector("[data-pc] ~ .check-list")?.remove();
    pc.textContent = "Looking at your PC…";
    const c = await post("/api/debug/pc").catch(() => null);
    if (!alive()) return null;
    pc.textContent = c ? "Whether the PC Pulsar runs on has everything it needs." : "Your PC didn't answer. Is Pulsar open there?";
    if (c) pc.insertAdjacentHTML("afterend", checksHTML(c));
    return c;
  }
  go.addEventListener("click", async () => {
    go.disabled = true;
    const theirs = checkPC();
    sum.textContent = "";
    const el = new Audio(tone(3));  // has to start inside the tap, or phones refuse
    const started = new Promise((yes, no) => { el.addEventListener("playing", yes, { once: true }); el.play().catch(no); });
    started.catch(() => {});
    const ctx = { audio: { el, started }, lock: phone ? lockTest(box) : null }, results = [];
    rows.forEach((r) => { r.dataset.state = "wait"; $("small", r).textContent = ""; });
    for (const [i, [name, run]] of TESTS.entries()) {
      if (!alive()) return;
      rows[i].dataset.state = "now";
      const r = await run(ctx).catch((e) => bad(e.message || "It didn't work"));
      rows[i].dataset.state = r.state;
      $("small", rows[i]).textContent = r.detail;
      results.push({ name, ...r });
    }
    post("/api/debug/checkup", { name: deviceName, results }).catch(() => {});
    const all = [...results, ...((await theirs)?.results ?? [])], n = (s) => all.filter((r) => r.state === s).length;
    if (!alive()) return;
    sum.textContent = n("bad") ? `${n("ok")} work, ${n("bad")} ${n("bad") === 1 ? "doesn't" : "don't"}. The red ones say what to do.` : n("warn") ? `Everything important works. ${n("warn")} could be better.` : "Everything works.";
    go.disabled = false;
    go.textContent = "Check again";
  });
}
