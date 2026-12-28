// Things on a real shelf: records you own (#/records, with a barcode reader) and copying a CD (#/cd). pulsar/routes/quiz.py.

import { api, post } from "./api.js";
import * as store from "./store.js";
import { $, $$, attempt, coverHTML, esc, openMenu, plural, toast, undoToast } from "./ui.js";

const icon = (id) => `<svg aria-hidden="true"><use href="#${id}"/></svg>`;
let ctx;
export const init = (k) => { ctx = k; };

// ---------- barcodes ----------
const L = ["0001101", "0011001", "0010011", "0111101", "0100011", "0110001", "0101111", "0111011", "0110111", "0001011"];
const flip = (s) => [...s].map((c) => (c === "1" ? "0" : "1")).join(""), R = L.map(flip), G = R.map((s) => [...s].reverse().join(""));
const FIRST = ["LLLLLL", "LLGLGG", "LLGGLG", "LLGGGL", "LGLLGG", "LGGLLG", "LGGGLL", "LGLGLG", "LGLGGL", "LGGLGL"];
/** The 13 digits in one row of brightness values, or null. Every record and CD has an EAN-13 (a 12 digit UPC is one that starts with 0). */
export function readRow(row) {
  const n = row.length, near = Math.max(8, Math.round(n / 24)), sums = [0];
  for (const v of row) sums.push(sums.at(-1) + v);
  const dark = Array.from(row, (v, i) => { const a = Math.max(0, i - near), b = Math.min(n, i + near + 1); return v < (sums[b] - sums[a]) / (b - a) - 4; });
  const runs = [];  // [dark, from, length]
  for (let i = 0, at = 0; i <= n; i++) if (i === n || dark[i] !== dark[at]) { runs.push([dark[at], at, i - at]); at = i; }
  const tryAt = (list, k) => {
    // 59 runs: 3 edge, 24 left, 5 middle, 24 right, 3 edge
    const part = list.slice(k, k + 59);
    if (part.length < 59) return null;
    const wide = part.reduce((s, r) => s + r[2], 0) / 95;
    if ([0, 1, 2, 56, 57, 58].some((i) => part[i][2] > wide * 2.2)) return null;
    const digit = (i) => {
      const four = part.slice(i, i + 4).map((r) => r[2]), all = four.reduce((a, b) => a + b, 0);
      let best = null;
      for (const [set, name] of [[L, "L"], [G, "G"], [R, "R"]]) set.forEach((bits, v) => {
        const lengths = bits.match(/0+|1+/g).map((x) => x.length), far = lengths.reduce((s, x, j) => s + Math.abs(x - four[j] / all * 7), 0);
        if ((name === "R") === i > 27 && (!best || far < best.far)) best = { v, name, far };
      });
      return best.far < 1.4 ? best : null;
    };
    const got = [];
    for (let d = 0; d < 12; d++) { const x = digit(d < 6 ? 3 + d * 4 : 32 + (d - 6) * 4); if (!x) return null; got.push(x); }
    const first = FIRST.indexOf(got.slice(0, 6).map((x) => x.name).join(""));
    if (first < 0) return null;
    const code = [first, ...got.map((x) => x.v)], sum = code.slice(0, 12).reduce((s, v, i) => s + v * (i % 2 ? 3 : 1), 0);
    return (10 - sum % 10) % 10 === code[12] ? code.join("") : null;
  };
  for (const list of [runs, [...runs].reverse()]) for (let k = 0; k + 59 <= list.length; k++) if (list[k][0]) { const c = tryAt(list, k); if (c) return c; }
  return null;
}
/** A barcode anywhere in a picture: rows and columns, so it can lie on its side. */
export function readPicture(img, w, h) {
  const k = Math.min(1, 1100 / Math.max(w, h)), c = Object.assign(document.createElement("canvas"), { width: Math.round(w * k), height: Math.round(h * k) }), g = c.getContext("2d", { willReadFrequently: true });
  g.drawImage(img, 0, 0, c.width, c.height);
  const d = g.getImageData(0, 0, c.width, c.height).data, at = (x, y) => { const i = (y * c.width + x) * 4; return d[i] * 0.3 + d[i + 1] * 0.59 + d[i + 2] * 0.11; };
  const votes = {}, saw = (row) => { const r = readRow(row); if (r) votes[r] = (votes[r] ?? 0) + 1; return r && votes[r] > 1; };
  for (let i = 0; i < 90; i++) {
    const part = 0.5 + (i % 2 ? 1 : -1) * Math.ceil(i / 2) / 100, y = Math.floor(part * c.height), x = Math.floor(part * c.width);
    if (saw(Array.from({ length: c.width }, (_, j) => (at(j, y) + at(j, Math.min(c.height - 1, y + 1))) / 2)) || saw(Array.from({ length: c.height }, (_, j) => (at(x, j) + at(Math.min(c.width - 1, x + 1), j)) / 2))) break;
  }
  const [code, n] = Object.entries(votes).sort((a, b) => b[1] - a[1])[0] ?? [];
  return n > 1 ? code : null;  // one line alone can be a misread
}

// ---------- the shelf ----------
export async function page(main, _, alive, cleanup) {
  let list = (await api("/api/records")).records, stream = null, timer = null;
  if (!alive()) return;
  const off = () => { clearInterval(timer); stream?.getTracks().forEach((t) => t.stop()); stream = null; };
  cleanup(off);
  const live = isSecureContext && navigator.mediaDevices?.getUserMedia;
  main.innerHTML = `<div class="page"><h1 class="page-title">Records you own</h1><p class="lede">Scan the barcode on a record, CD or tape. Albums you own say so when you open them here.</p>
    <div class="scan-row">${live ? `<button class="pill" data-live>${icon("i-image")}Scan with the camera</button>` : `<label class="pill">${icon("i-image")}Take a picture of the barcode<input type="file" accept="image/*" capture="environment" hidden></label>`}
      <form><input name="code" inputmode="numeric" pattern="[0-9 ]{8,18}" placeholder="Or type the number" aria-label="The barcode's number" autocomplete="off"><button class="ghost small">Find it</button></form><a class="ghost small" href="#/cd">Copy a CD</a></div>
    <div class="scan-view" hidden><video playsinline muted></video><i aria-hidden="true"></i><button class="ghost small" data-off>Stop</button></div><div class="scan-found" aria-live="polite"></div><div class="record-shelf"></div></div>`;
  const found = $(".scan-found", main), view = $(".scan-view", main);
  const draw = () => {
    $(".record-shelf", main).innerHTML = list.length ? `<h2 class="shelf-title">${plural(list.length, "record")}</h2><div class="records">${list.map((r) => `<button data-id="${esc(r.id)}" class="rec-${esc(r.format.toLowerCase())}"><span>${coverHTML(r.cover)}</span><b>${esc(r.title)}</b><small>${esc([r.artist, r.format, r.year].filter(Boolean).join(", "))}</small></button>`).join("")}</div>` : `<p class="empty">Nothing on the shelf yet. You can also press <b>I own this</b> on any album's page.</p>`;
  };
  const add = async (r) => { const x = await attempt(() => post("/api/records", r)); if (x) { list = [x, ...list]; found.innerHTML = ""; draw(); toast(`${x.title} is on your shelf`); } };
  const look = async (code) => {
    code = code.replace(/\D/g, "");
    found.innerHTML = `<p class="page-sub"><span class="spinner" aria-hidden="true"></span> Looking up ${esc(code)}…</p>`;
    const r = await attempt(() => api(`/api/records/scan/${code}`));
    if (!alive()) return;
    if (!r) { found.innerHTML = ""; return; }
    found.innerHTML = r.found.length ? `<p class="page-sub">${r.found.length > 1 ? "Which one is it?" : "Is this it?"}</p>${r.found.map((x, i) => `<button class="scan-hit" data-add="${i}">${coverHTML(x.cover)}<span><b>${esc(x.title)}</b><small>${esc([x.artist, x.format, x.year].filter(Boolean).join(", "))}</small></span><em>Add</em></button>`).join("")}`
      : `<form class="scan-own"><p class="page-sub">MusicBrainz doesn't know ${esc(code)}. Add it by name:</p><input name="title" required placeholder="Album" aria-label="Album"><input name="artist" required placeholder="Artist" aria-label="Artist"><select name="format" aria-label="Kind"><option>Vinyl</option><option>CD</option><option>Cassette</option></select><button class="pill">Add it</button></form>`;
    found.onclick = (e) => { const b = e.target.closest("[data-add]"); if (b) add(r.found[b.dataset.add]); };
    found.onsubmit = (e) => { e.preventDefault(); const f = e.target; add({ title: f.title.value, artist: f.elements.artist.value, format: f.format.value, barcode: code }); };
  };
  $("form", main).onsubmit = (e) => { e.preventDefault(); if (e.target.code.value) look(e.target.code.value); };
  $("input[type=file]", main)?.addEventListener("change", async (e) => {
    const f = e.target.files[0];
    if (!f) return;
    const img = await createImageBitmap(f).catch(() => null), code = img && readPicture(img, img.width, img.height);
    e.target.value = "";
    code ? look(code) : toast("Couldn't read a barcode in that. Get closer, hold it straight, or type the number.");
  });
  $("[data-live]", main)?.addEventListener("click", async () => {
    try { stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment", width: { ideal: 1280 } } }); } catch { return toast("Pulsar can't use the camera. Type the number instead."); }
    if (!alive()) return off();
    const v = $("video", view);
    view.hidden = false; v.srcObject = stream; await v.play().catch(() => {});
    clearInterval(timer);
    timer = setInterval(() => { const code = v.videoWidth && readPicture(v, v.videoWidth, v.videoHeight); if (code) { off(); view.hidden = true; navigator.vibrate?.(40); look(code); } }, 250);
  });
  $("[data-off]", main).onclick = () => { off(); view.hidden = true; };
  $(".record-shelf", main).onclick = (e) => {
    const b = e.target.closest("[data-id]"), r = b && list.find((x) => x.id === b.dataset.id);
    if (!r) return;
    const open = async (then) => { const a = await attempt(() => api(`/api/records/${r.id}/album`)); if (a) then(a.id); };
    openMenu(b, [
      { text: "Play it here", icon: "i-play", run: () => open(async (id) => { const a = await attempt(() => api(`/api/album/${encodeURIComponent(id)}`)); if (a) ctx.play(store.absorb(a.tracks), 0, { shuffle: false, source: { href: `#/album/${id}`, title: a.name, kind: "Album" } }); }) },
      { text: "Open the album", icon: "i-disc", run: () => open((id) => { location.hash = `#/album/${id}`; }) }, { sep: true },
      { text: "Take it off the shelf", icon: "i-trash", run: async () => { const x = await attempt(() => api(`/api/records/${r.id}`, { method: "DELETE" })); if (x) { list = list.filter((y) => y !== r); draw(); undoToast(`${r.title} is off the shelf`, x.undo, async () => { list = (await api("/api/records")).records; if (alive()) draw(); }); } } },
    ]);
  };
  draw();
}
const same = (a, b) => a.toLowerCase().replace(/\s*[([].*$/, "").trim() === b.toLowerCase().replace(/\s*[([].*$/, "").trim();
/** The button on an album's page. */
export async function mark(button, a) {
  const { records } = await api("/api/records").catch(() => ({ records: [] }));
  const own = records.filter((r) => r.album_id === a.id || (same(r.title, a.name) && a.artists.some((x) => r.artist.toLowerCase().includes(x.toLowerCase()))));
  const say = (f) => { button.innerHTML = `${icon("i-disc")}You own the ${f === "CD" ? "CD" : f.toLowerCase()}`; button.classList.add("owned"); button.onclick = () => { location.hash = "#/records"; }; };
  if (own.length) return say(own[0].format);
  button.onclick = () => openMenu(button, ["Vinyl", "CD", "Cassette"].map((f) => ({ text: f, icon: "i-disc", run: async () => { if (await attempt(() => post("/api/records", { title: a.name, artist: a.artists.join(", "), year: String(a.year ?? ""), format: f, cover: a.cover, album_id: a.id }))) { say(f); toast(`${a.name} is on your shelf`); } } })));
}

// ---------- copying a CD ----------
export async function cd(main, _, alive, cleanup) {
  let timer = null;
  cleanup(() => clearInterval(timer));
  const s = await api("/api/disc");
  if (!alive()) return;
  const frame = (inside) => { main.innerHTML = `<div class="page"><a class="look-back" href="#/records">Records you own</a><h1 class="page-title">Copy a CD</h1>${inside}</div>`; };
  const says = (t) => frame(`<p class="empty">${t}</p>`);
  if (!s.can) return says("Copying a CD works on Windows for now.");
  if (!s.here) return says("Put the disc in the computer running Pulsar and open this page there.");
  if (!s.drives.length) return says("This PC has no CD drive. A USB one works too: plug it in and open this page again.");
  const progress = (j) => {
    if (j.status !== "running") {
      clearInterval(timer);
      frame(`<p class="lede">${j.status === "done" ? `${esc(j.title)} is in Your Library${j.skipped ? `. The disc has a scratch: ${plural(j.skipped, "tiny piece")} couldn't be read and ${j.skipped === 1 ? "is" : "are"} silent` : ""}.` : esc(j.error ?? "It stopped.")}</p><button class="pill" data-again>${j.status === "done" ? "Copy another" : "Try again"}</button>`);
      $("[data-again]", main).onclick = pick;
      store.refreshLibrary();
      return;
    }
    if (!$("progress", main)) { frame(`<p class="lede">Copying <b>${esc(j.title)}</b>. Leave the disc in.</p><progress max="1"></progress><p class="page-sub" data-how></p><button class="ghost" data-stop>Stop</button>`); $("[data-stop]", main).onclick = () => attempt(() => api("/api/disc", { method: "DELETE" })); }
    $("progress", main).value = j.part; $("[data-how]", main).textContent = `Song ${j.track} of ${j.of}`;
  };
  const watch = () => { clearInterval(timer); timer = setInterval(async () => { const r = await api("/api/disc").catch(() => null); if (r?.job && alive()) progress(r.job); }, 1000); };
  const look = async (letter) => {
    frame(`<p class="empty"><span class="spinner" aria-hidden="true"></span> Reading the disc in ${esc(letter)}:</p>`);
    const d = await api(`/api/disc/${letter}`).catch((e) => ({ error: e.message }));
    if (!alive()) return;
    if (d.error) { says(esc(d.error)); main.querySelector(".page").insertAdjacentHTML("beforeend", `<button class="pill">Look again</button>`); $(".page > .pill", main).onclick = () => look(letter); return; }
    frame(`<p class="lede">${d.known ? "Is this right? Fix anything before you copy it." : `${esc(d.said || "Nobody has told MusicBrainz about this disc yet.")} Type the names yourself.`}</p>
      <form class="cd-form"><div class="cd-top">${coverHTML(d.id ? `https://coverartarchive.org/release/${d.id}/front-250` : null)}<div><label class="field">Album<input name="title" required maxlength="200" value="${esc(d.title)}"></label><label class="field">Artist<input name="artist" required maxlength="200" value="${esc(d.artist)}"></label><label class="field">Year<input name="year" maxlength="4" inputmode="numeric" value="${esc(d.year)}"></label></div></div>
      <ol>${d.tracks.map((t, i) => `<li><input name="t" required maxlength="200" value="${esc(t.title)}" aria-label="Song ${i + 1}"><small>${Math.floor(d.lengths[i] / 60)}:${String(d.lengths[i] % 60).padStart(2, "0")}</small></li>`).join("")}</ol>
      <button class="pill">Copy it</button><p class="fine">Full quality FLAC files, saved in ${esc(s.folder)}. Only copy discs you own.</p></form>`);
    $("form", main).onsubmit = async (e) => {
      e.preventDefault();
      const f = e.target, names = $$("[name=t]", f).map((x, i) => ({ title: x.value, artist: d.tracks[i].artist === d.artist ? f.elements.artist.value : d.tracks[i].artist }));
      const r = await attempt(() => post(`/api/disc/${letter}`, { title: f.elements.title.value, artist: f.elements.artist.value, year: f.year.value, id: d.id, disc: d.disc, discs: d.discs, tracks: names }));
      if (r) { progress(r.job); watch(); }
    };
  };
  const pick = () => {
    if (s.drives.length === 1) return look(s.drives[0]);
    frame(`<p class="lede">Which drive is the disc in?</p><p class="lineup-acts">${s.drives.map((l) => `<button class="pill" data-l="${l}">${l}:</button>`).join("")}</p>`);
    $$("[data-l]", main).forEach((b) => { b.onclick = () => look(b.dataset.l); });
  };
  if (s.job?.status === "running") { progress(s.job); watch(); } else pick();
}
export const onEvent = (m) => { if (location.hash !== "#/cd") toast(m.status === "done" ? `${m.title} is copied. It's in Your Library.` : `Copying ${m.title} stopped`); if (m.songs) store.refreshLibrary(); };
