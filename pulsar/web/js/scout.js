// Music you don't have yet: a festival's lineup (#/festival), the songs in a picture (#/picture), the globe (#/globe)
// and albums that are coming (#/coming).

import { api, post } from "./api.js";
import * as store from "./store.js";
import * as sift from "./sift.js";
import { motion } from "./theme.js";
import { $, $$, attempt, coverHTML, esc, plural, toast, undoToast } from "./ui.js";

let ctx;
export const init = (k) => { ctx = { ...ctx, ...k }; };
const icon = (id) => `<svg aria-hidden="true"><use href="#${id}"/></svg>`;

// ---------- festivals ----------
export async function festival(main, id, alive) {
  if (!id) {
    const { festivals } = await api("/api/festivals");
    if (!alive()) return;
    main.innerHTML = `<div class="page"><h1 class="page-title">Festival planner</h1><p class="lede">Paste a lineup. Pulsar marks who you already like, plays you the rest, and makes a playlist for each day.</p>
      ${festivals.length ? `<div class="game-doors">${festivals.map((f) => `<a href="#/festival/${esc(f.id)}">${icon("i-ticket")}<b>${esc(f.name)}</b><small>${plural(f.acts, "act")}</small></a>`).join("")}</div>` : ""}
      <form class="lineup-form"><label class="field">Which one<input name="name" maxlength="100" placeholder="Summer Fields 2027" autocomplete="off"></label>
      <label class="field">The lineup<textarea name="text" rows="9" required placeholder="Friday&#10;Mara Vale, The Low Tides, Kiko Sun&#10;Saturday&#10;Orchid Club, Novak"></textarea></label>
      <div class="lineup-acts"><button class="pill">Plan it</button><a class="ghost" href="#/picture">Read it from a picture</a></div></form></div>`;
    const f = $("form", main), kept = take("lineup");
    if (kept) f.text.value = kept;
    f.onsubmit = async (e) => { e.preventDefault(); const r = await attempt(() => post("/api/festivals", { name: f.name.value, text: f.text.value })); if (r) location.hash = `#/festival/${r.id}`; };
    return;
  }
  const f = await api(`/api/festivals/${encodeURIComponent(id)}`);
  if (!alive()) return;
  const acts = f.days.flatMap((d) => d.acts), known = acts.filter((a) => a.songs || a.plays);
  main.innerHTML = `<div class="page"><a class="look-back" href="#/festival">Festivals</a><h1 class="page-title">${esc(f.name)}</h1>
    <p class="lede">${plural(acts.length, "act")}. ${known.length ? `You know ${known.length} of them.` : "All of them are new to you."}</p>
    <p class="lineup-acts"><button class="pill" data-new${known.length === acts.length ? " hidden" : ""}>Play the ones I don't know</button><button class="ghost" data-lists>Make a playlist${f.days.length > 1 ? " for each day" : ""}</button><button class="ghost" data-drop>Remove</button></p>
    ${f.days.map((d) => `${d.name || f.days.length > 1 ? `<h2 class="shelf-title">${esc(d.name || "The lineup")}</h2>` : ""}<ul class="acts">${d.acts.map((a) => `<li${a.songs || a.plays ? ' class="known"' : ""}><button data-act="${esc(a.name)}">${coverHTML(a.cover, { round: true })}<span><b>${esc(a.name)}</b><small>${a.plays ? `You played them ${plural(a.plays, "time")}` : a.songs ? `${plural(a.songs, "song")} of yours` : "New to you"}</small></span>${icon("i-play")}</button></li>`).join("")}</ul>`).join("")}</div>`;
  const songsOf = async (names, count, say) => {
    const out = [];
    let done = 0, broke = null;
    const next = [...names.entries()];
    const work = async () => { for (let x; (x = next.shift());) { const r = await post("/api/festival-act", { name: x[1], count }).catch((e) => { broke = e; return { tracks: [] }; }); out[x[0]] = r.tracks; say(++done, names.length); } };
    await Promise.all([work(), work(), work()]);
    if (!out.some((x) => x.length) && broke) throw broke;
    return out.flat();
  };
  main.onclick = async (e) => {
    const b = e.target.closest("button");
    if (!b || b.disabled) return;
    const words = b.textContent, busy = (n, all) => { b.textContent = `${n} of ${all}…`; };
    if (b.dataset.act) { const r = await attempt(() => post("/api/festival-act", { name: b.dataset.act, count: 5 })); if (r?.tracks.length) ctx.play(store.absorb(r.tracks), 0, { shuffle: false, source: { href: `#/festival/${id}`, title: b.dataset.act, kind: "Festival" } }); else if (r) toast(`Couldn't find ${b.dataset.act} on YouTube Music`); }
    if (b.dataset.drop !== undefined) { const r = await attempt(() => api(`/api/festivals/${id}`, { method: "DELETE" })); if (r) { location.hash = "#/festival"; undoToast(`${f.name} is gone`, r.undo, () => (location.hash = `#/festival/${id}`)); } }
    if (b.dataset.new !== undefined) {
      b.disabled = true;
      const songs = await attempt(() => songsOf(acts.filter((a) => !known.includes(a)).map((a) => a.name), 2, busy));
      b.disabled = false; b.textContent = words;
      if (songs?.length) ctx.play(store.absorb(songs), 0, { shuffle: false, source: { href: `#/festival/${id}`, title: f.name, kind: "Festival" } });
    }
    if (b.dataset.lists !== undefined) {
      b.disabled = true;
      let made = 0;
      for (const d of f.days) {
        const songs = await attempt(() => songsOf(d.acts.map((a) => a.name), 3, (n, all) => { b.textContent = `${d.name || f.name}: ${n} of ${all}…`; }));
        if (songs?.length && await attempt(() => post("/api/playlists", { name: d.name ? `${f.name}, ${d.name}` : f.name, tracks: songs.map(store.clean) }))) made += 1;
      }
      b.disabled = false; b.textContent = words;
      if (made) { await store.refreshLibrary(); toast(`${plural(made, "playlist")} in Your Library`); }
    }
  };
}

// ---------- a picture ----------
const handed = {};
const take = (k) => { const v = handed[k]; delete handed[k]; return v; };
export function picture(main) {
  main.innerHTML = `<div class="page"><h1 class="page-title">Read a picture</h1><p class="lede">A screenshot of someone's playlist, or a festival poster. Your PC reads the words itself, so the picture goes nowhere else.</p>
    <label class="drop-pic" tabindex="0">${icon("i-image")}<b>Drop a picture here</b><small>or pick one, or paste it</small><input type="file" accept="image/*" hidden></label><div class="pic-out" aria-live="polite"></div></div>`;
  const zone = $(".drop-pic", main), out = $(".pic-out", main);
  const draw = (r) => {
    const text = r.songs.map((s) => (s.artist ? `${s.title} - ${s.artist}` : s.title)).join("\n");
    out.innerHTML = `<form class="lineup-form"><h2 class="shelf-title">${r.lines.length ? "Here's what it says" : "Type or paste the songs"}</h2><p class="page-sub">One song a line, title first, then the artist. Fix what it got wrong.</p>
      <label class="field">Playlist name<input name="name" maxlength="120" value="From a picture" autocomplete="off"></label><textarea name="text" rows="12" aria-label="The songs" required placeholder="Midnight City - M83">${esc(text)}</textarea>
      <div class="lineup-acts"><button class="pill">Find these songs</button><button type="button" class="ghost" data-lineup>It's a lineup</button></div></form>`;
    const f = $("form", out);
    f.onsubmit = async (e) => { e.preventDefault(); const j = await attempt(() => post("/api/read-songs", { name: f.name.value, text: f.text.value })); if (j) { toast(`Looking up ${plural(j.job.total, "song")}`, { action: "See how it goes", run: () => (location.hash = "#/import") }); sift.watch(j.job.id); } };
    $("[data-lineup]", out).onclick = () => { handed.lineup = r.lines.length ? r.lines.join("\n") : f.text.value; location.hash = "#/festival"; };
  };
  const read = async (file) => {
    if (!file) return;
    out.innerHTML = `<p class="empty"><span class="spinner" aria-hidden="true"></span> Reading it…</p>`;
    const form = new FormData();
    form.append("file", file, file.name || "picture.png");
    const r = await attempt(() => api("/api/read-picture", { method: "POST", form }));
    if (r && !r.lines.length) toast("No words found in that picture");
    draw(r ?? { lines: [], songs: [] });
  };
  $("input", zone).onchange = (e) => read(e.target.files[0]);
  zone.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); $("input", zone).click(); } };
  zone.ondragover = (e) => { e.preventDefault(); zone.classList.add("over"); };
  zone.ondragleave = () => zone.classList.remove("over");
  zone.ondrop = (e) => { e.preventDefault(); e.stopPropagation(); zone.classList.remove("over"); read(e.dataTransfer.files[0]); };
  const paste = (e) => { const f = [...(e.clipboardData?.files ?? [])].find((x) => x.type.startsWith("image/")); if (!main.contains(zone)) return document.removeEventListener("paste", paste); if (f) { e.preventDefault(); read(f); } };
  document.addEventListener("paste", paste);
}

// ---------- the globe ----------
// world.json is a flat map (Natural Earth's shape, 1000 wide). These two turn a spot on it into a place on Earth and back.
const R = 177, RAD = Math.PI / 180;
const wide = (p) => { const q = p * p, r = q * q; return 0.8707 - 0.131979 * q + r * (-0.013791 + r * (0.003971 * q - 0.001529 * r)); };
const tall = (p) => { const q = p * p, r = q * q; return p * (1.007226 + q * (0.015085 + r * (-0.044475 + 0.028874 * q - 0.005916 * r))); };
export const toFlat = (lon, lat) => [500 + R * lon * wide(lat), 250 - R * tall(lat)];
export function toEarth(x, y) {
  const want = (250 - y) / R;
  let lat = want;
  for (let i = 0; i < 12; i++) lat -= (tall(lat) - want) / ((tall(lat + 1e-4) - tall(lat - 1e-4)) / 2e-4);
  return [(x - 500) / R / wide(lat), lat];
}
const landName = (c) => { try { return new Intl.DisplayNames(undefined, { type: "region" }).of(c); } catch { return c; } };
let earth = null;
async function loadEarth() {
  if (earth) return earth;
  const map = await fetch("world.json").then((r) => r.json());
  earth = Object.entries(map).map(([code, d]) => {
    if (typeof d !== "string") return { code, dot: toEarth(...d), flat: d, mid: toEarth(...d) };
    const rings = d.split("M").filter(Boolean).map((s) => s.replace(/Z/g, "").split("L").map((p) => p.trim().split(/[ ,]+/).map(Number)));
    const big = rings.reduce((a, b) => (b.length > a.length ? b : a)), n = big.length;
    return { code, path: new Path2D(d), rings: rings.map((r) => r.map(([x, y]) => toEarth(x, y))), mid: toEarth(big.reduce((s, p) => s + p[0], 0) / n, big.reduce((s, p) => s + p[1], 0) / n) };
  });
  return earth;
}
export async function globe(main, _, alive, cleanup) {
  main.innerHTML = `<div class="page globe-page"><h1 class="page-title">Spin the globe</h1><p class="lede">Turn it, tap a country, and hear what people there listen to.</p>
    <div class="globe-row"><div class="globe"><canvas aria-label="A globe. Drag it to turn it." tabindex="0"></canvas><button class="pill" data-spin>${icon("i-dice")}Surprise me</button></div><div class="globe-out" aria-live="polite"></div></div>
    <label class="field globe-find">Or pick one<select><option value="">Countries</option></select></label></div>`;
  const lands = await loadEarth();
  if (!alive()) return;
  const canvas = $("canvas", main), g = canvas.getContext("2d"), out = $(".globe-out", main), pickList = $("select", main);
  pickList.innerHTML += lands.map((l) => [l.code, landName(l.code)]).sort((a, b) => a[1].localeCompare(b[1])).map(([c, n]) => `<option value="${c}">${esc(n)}</option>`).join("");
  let lon = -20 * RAD, lat = 25 * RAD, picked = null, speed = 0, frame = null, from = null, size = 0, target = null;
  cleanup(() => { cancelAnimationFrame(frame); removeEventListener("resize", fit); });
  const color = (k) => getComputedStyle(document.documentElement).getPropertyValue(k).trim();
  const spot = (lo, la) => { const c = Math.cos(la), d = lo - lon; return [c * Math.sin(d), Math.cos(lat) * Math.sin(la) - Math.sin(lat) * c * Math.cos(d), Math.sin(lat) * Math.sin(la) + Math.cos(lat) * c * Math.cos(d)]; };
  const draw = () => {
    if (!size) return;
    const r = size / 2 - 6, star = color("--star"), beam = color("--beam"), mix = (a) => `color-mix(in srgb, ${star} ${a}%, transparent)`;
    g.setTransform(devicePixelRatio, 0, 0, devicePixelRatio, 0, 0);
    g.clearRect(0, 0, size, size);
    g.save(); g.translate(size / 2, size / 2);
    const sea = g.createRadialGradient(-r * 0.4, -r * 0.45, r * 0.1, 0, 0, r);
    sea.addColorStop(0, mix(16)); sea.addColorStop(1, mix(4));
    g.beginPath(); g.arc(0, 0, r, 0, 7); g.fillStyle = sea; g.fill(); g.strokeStyle = mix(22); g.stroke();
    for (const l of lands) {
      g.fillStyle = l.code === picked ? beam : mix(38);
      if (l.dot) { const [x, y, z] = spot(...l.dot); if (z > 0.05) { g.beginPath(); g.arc(x * r, -y * r, l.code === picked ? 5 : 2, 0, 7); g.fill(); } continue; }
      g.beginPath();
      for (const ring of l.rings) {
        const pts = ring.map((p) => spot(...p));
        if (!pts.some((p) => p[2] > 0)) continue;
        pts.forEach(([x, y, z], i) => { if (z < 0) { const n = Math.hypot(x, y) || 1; x /= n; y /= n; } i ? g.lineTo(x * r, -y * r) : g.moveTo(x * r, -y * r); });  // what's behind lies along the edge
        g.closePath();
      }
      g.fill(); g.strokeStyle = color("--night") || "#000"; g.lineWidth = 0.5; g.stroke();
    }
    g.restore();
  };
  const step = () => {
    frame = null;
    if (target) {
      const d = Math.atan2(Math.sin(target[0] - lon), Math.cos(target[0] - lon)), e = target[1] - lat;
      lon += d * 0.12; lat += e * 0.12;
      if (Math.abs(d) + Math.abs(e) < 0.004) target = null;
    } else if (from === null) { lon -= speed; speed *= 0.95; if (Math.abs(speed) < 0.0004) speed = 0; }
    draw();
    if (target || speed) go();
  };
  const go = () => { frame ??= requestAnimationFrame(step); };
  const turnTo = (at) => { speed = 0; const la = Math.max(-1.2, Math.min(1.2, at[1])); if (motion() === "full") target = [at[0], la]; else [lon, lat] = [at[0], la]; go(); };
  const fit = () => { size = canvas.clientWidth; canvas.width = canvas.height = size * devicePixelRatio; draw(); };
  const pick = async (code) => {
    const l = lands.find((x) => x.code === code), name = landName(code);
    picked = code; pickList.value = code; turnTo(l.mid);
    out.innerHTML = `<h2>${esc(name)}</h2><p class="page-sub"><span class="spinner" aria-hidden="true"></span> Listening in…</p>`;
    const r = await api(`/api/charts/${code}?name=${encodeURIComponent(name)}`).catch((e) => ({ tracks: [], artists: [], error: e.message }));
    if (!alive() || picked !== code) return;
    out.innerHTML = `<h2>${esc(name)}</h2>${r.tracks.length ? `<p class="page-sub">${esc(r.about)}</p><p><button class="pill" data-play>Play it</button></p><div data-list></div>` : `<p class="page-sub">${esc(r.error ?? "YouTube Music has nothing about this one. Try a neighbor.")}</p>`}
      ${r.artists.length ? `<h3 class="shelf-title">Big there</h3><div class="globe-artists">${r.artists.slice(0, 6).map((a) => `<a href="#/artist/${esc(a.id)}">${coverHTML(a.cover, { round: true })}<small>${esc(a.title)}</small></a>`).join("")}</div>` : ""}`;
    if (out.getBoundingClientRect().top > innerHeight * 0.55) out.scrollIntoView({ block: "center", behavior: motion() === "full" ? "smooth" : "auto" });
    if (!r.tracks.length) return;
    store.absorb(r.tracks);
    const play = () => ctx.play(r.tracks, 0, { shuffle: false, source: { href: "#/globe", title: name, kind: "Globe" } });
    $("[data-play]", out).onclick = play;
    new ctx.TrackList($("[data-list]", out), r.tracks.slice(0, 25), {});
  };
  canvas.onpointerdown = (e) => { from = { x: e.clientX, y: e.clientY, far: 0 }; target = null; speed = 0; canvas.setPointerCapture(e.pointerId); };
  canvas.onpointermove = (e) => { if (!from) return; const k = 2 / size, dx = e.clientX - from.x, dy = e.clientY - from.y; lon -= dx * k; lat = Math.max(-1.4, Math.min(1.4, lat + dy * k)); speed = dx * k; from = { x: e.clientX, y: e.clientY, far: from.far + Math.abs(dx) + Math.abs(dy) }; go(); };
  canvas.onpointerup = (e) => {
    const tap = from && from.far < 6;
    from = null;
    if (!tap) { if (motion() !== "full") speed = 0; return go(); }
    const b = canvas.getBoundingClientRect(), r = size / 2 - 6, x = (e.clientX - b.left - size / 2) / r, y = -(e.clientY - b.top - size / 2) / r, d = x * x + y * y;
    if (d > 1) return;
    const z = Math.sqrt(1 - d), la = Math.asin(z * Math.sin(lat) + y * Math.cos(lat)), lo = lon + Math.atan2(x, z * Math.cos(lat) - y * Math.sin(lat));
    const [fx, fy] = toFlat(Math.atan2(Math.sin(lo), Math.cos(lo)), la), near = lands.filter((l) => l.dot).map((l) => [Math.hypot(l.flat[0] - fx, l.flat[1] - fy), l]).sort((a, c) => a[0] - c[0])[0];
    g.setTransform(1, 0, 0, 1, 0, 0);
    const hit = lands.find((l) => l.path && g.isPointInPath(l.path, fx, fy)) ?? (near[0] < 6 ? near[1] : null);
    draw();
    if (hit) pick(hit.code);
  };
  canvas.onpointercancel = () => { from = null; };
  canvas.onkeydown = (e) => { const k = { ArrowLeft: [-0.15, 0], ArrowRight: [0.15, 0], ArrowUp: [0, 0.15], ArrowDown: [0, -0.15] }[e.key]; if (!k) return; e.preventDefault(); e.stopPropagation(); lon += k[0]; lat = Math.max(-1.4, Math.min(1.4, lat + k[1])); go(); };
  pickList.onchange = () => pickList.value && pick(pickList.value);
  $("[data-spin]", main).onclick = () => { const some = lands.filter((l) => l.path); pick(some[Math.floor(Math.random() * some.length)].code); };
  addEventListener("resize", fit);
  fit();
}

// ---------- coming soon ----------
const daysTo = (d) => Math.round((new Date(`${d}T00:00`) - new Date().setHours(0, 0, 0, 0)) / 864e5);
const inWords = (n) => (n === 0 ? "Today" : n === 1 ? "Tomorrow" : `${n} days`);
export async function coming(main, _, alive) {
  const show = async (force) => {
    const r = await api(`/api/coming${force ? "?force=true" : ""}`);
    if (!alive()) return;
    main.innerHTML = `<div class="page"><h1 class="page-title">Coming soon</h1><p class="lede">Announced music by artists you follow or play a lot. Press the bell and it plays the morning it's out, if Pulsar is open.</p>
      ${r.albums.length ? `<ul class="coming">${r.albums.map((a) => `<li><strong>${inWords(daysTo(a.date))}</strong><span><b>${esc(a.title)}</b><small>${esc(a.artist)}, ${new Date(`${a.date}T00:00`).toLocaleDateString(undefined, { month: "long", day: "numeric", year: "numeric" })}${a.kind === "Album" ? "" : `, ${esc(a.kind)}`}</small></span><button class="icon-btn" data-bell="${esc(a.id)}" aria-pressed="${a.play}" aria-label="Play ${esc(a.title)} the morning it's out" title="Play it the morning it's out">${icon("i-bell")}</button></li>`).join("")}</ul>`
        : r.failed && !r.looking ? "" : `<p class="empty">${r.looking ? `<span class="spinner" aria-hidden="true"></span> Asking MusicBrainz about your artists…` : "Nobody you play has announced anything. Pulsar looks again every day."}</p>`}
      ${r.failed && !r.looking ? `<p class="${r.albums.length ? "page-sub" : "empty"}">MusicBrainz didn't answer${r.albums.length ? ", so something may be missing" : ", so Pulsar doesn't know yet"}. It tries again in an hour.</p>` : ""}
      ${r.looking ? "" : `<p><button class="ghost small" data-look>Look again now</button></p>`}</div>`;
    $("[data-look]", main)?.addEventListener("click", () => attempt(() => show(true)));
    $$("[data-bell]", main).forEach((b) => { b.onclick = async () => { const on = b.getAttribute("aria-pressed") !== "true"; if (await attempt(() => api(`/api/coming/${encodeURIComponent(b.dataset.bell)}`, { method: "PUT", body: { on } }))) { b.setAttribute("aria-pressed", String(on)); toast(on ? "It plays from 8 in the morning that day" : "It won't play by itself"); } }; });
    if (r.looking) setTimeout(() => alive() && show().catch(() => {}), 3000);
  };
  await show();
}
export const outNow = (m) => toast(m.next ? `${m.title} by ${m.artist} is out. It plays next.` : `${m.title} by ${m.artist} is out today`, { action: "Open it", run: () => (location.hash = `#/album/${m.album}`) });
