// A guest's phone at the party (party.html). It only knows the party's code from the link: no token, so
// nothing else in Pulsar opens to it. guests.js is the host's side.

const $ = (s) => document.querySelector(s);
const code = new URLSearchParams(location.search).get("c") ?? "", KEY = `pulsar.party.${code}`;
let me = "", d = null, found = null, busy = false, hush = 0;
try { me = localStorage.getItem(KEY) || ""; } catch {}

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const say = (text) => { const el = $("#say"); el.textContent = text; el.classList.add("on"); clearTimeout(hush); hush = setTimeout(() => el.classList.remove("on"), 2800); };
async function call(path = "", body) {
  const r = await fetch(`/api/guest/${encodeURIComponent(code)}${path}`, { method: body ? "POST" : "GET", headers: { "Content-Type": "application/json", ...(me ? { "X-Guest": me } : {}) }, body: body && JSON.stringify(body) });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(typeof j.detail === "string" ? j.detail : "That didn't work. Try again."), { status: r.status });
  return j;
}
const pic = (t) => (t.cover ? `<img src="${esc(t.cover)}" alt="" loading="lazy">` : `<i class="blank" aria-hidden="true">♪</i>`);
const words = (t, more = "") => `<span><b>${esc(t.title)}</b><small>${esc(t.artists.join(", "))}${more}</small></span>`;
const arrow = (way) => `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${way > 0 ? "M12 6l7 9H5z" : "M12 18l7-9H5z"}"/></svg>`;

function show(which) { for (const id of ["join", "room", "over"]) $(`#${id}`).hidden = id !== which; }
function drawFound() {
  const has = new Set(d?.next.map((t) => t.id));
  $("#found").innerHTML = found === null ? "" : found.length ? `${found.map((t) => `<div class="song">${pic(t)}${words(t)}<button class="add" data-add="${esc(t.id)}"${has.has(t.id) ? ` aria-label="Vote for ${esc(t.title)}, it's coming up"` : ` aria-label="Add ${esc(t.title)}"`}>${has.has(t.id) ? "Vote" : "Add"}</button></div>`).join("")}<button class="quiet" data-clear>Close search</button>` : `<p class="none">Nothing found. Try the song and the artist.</p>`;
}
function draw(next) {
  if (next) d = next;
  show("room");
  document.body.classList.toggle("bingo", !!d.bingo);
  const b = d.bingo;
  $("#card").innerHTML = b ? `<h1>Bingo</h1><p>${b.won.length ? `Bingo: ${b.won.map(esc).join(", ")}` : "Tap a song when you hear it. A full line wins."}</p><div class="grid" style="--n:${b.size}">${b.songs.map((s, i) => `<button data-mark="${i}" aria-pressed="${s.on}"><b>${esc(s.title)}</b><small>${esc(s.artist)}</small></button>`).join("")}</div>` : "";
  if (b) { $(".glow img").hidden = true; return; }
  const t = d.now, s = d.skip, glow = $(".glow img");
  glow.hidden = !t?.cover;
  if (t?.cover && glow.src !== t.cover) glow.src = t.cover;
  $("#now").innerHTML = t ? `${pic(t)}<div><p>${d.playing ? "Playing now" : "Paused"}</p><h1>${esc(t.title)}</h1><p>${esc(t.artists.join(", "))}</p>
    ${s.on ? `<button class="quiet" data-skip${s.mine ? " disabled" : ""}>${s.votes ? `Skip, ${s.votes} of ${s.of}` : "Vote to skip"}</button>` : ""}</div>` : `<div><h1>Nothing's on yet</h1><p>Add the first song.</p></div>`;
  $("#next").innerHTML = [...d.asking.map((a) => `<div class="song waiting">${pic(a)}${words(a, " · waiting for the host")}</div>`),
    ...d.next.map((n) => `<div class="song">${pic(n)}${words(n, n.by ? ` · ${esc(n.by)}` : "")}<div class="votes"><button data-vote="1" data-id="${esc(n.id)}" aria-pressed="${n.mine > 0}" aria-label="Vote for ${esc(n.title)}">${arrow(1)}</button><b>${n.votes}</b><button data-vote="-1" data-id="${esc(n.id)}" aria-pressed="${n.mine < 0}" aria-label="Vote against ${esc(n.title)}">${arrow(-1)}</button></div></div>`)].join("") || `<p class="none">Nothing yet. Search for a song above.</p>`;
}
function wrong(e) {
  if (e.message.startsWith("Join the party")) { me = ""; return show("join"); }
  if (/party is over/.test(e.message)) { $("#over").textContent = e.message; return show("over"); }
  if (e.status) say(e.message);
}
let seen = "";
async function look() {
  if (busy || document.hidden) return;
  try { const r = await call(), key = JSON.stringify(r); if (key !== seen) { seen = key; draw(r); if (found) drawFound(); } } catch (e) { if (me || !e.status) wrong(e); else if (/party is over/.test(e.message)) wrong(e); else show("join"); }
}
async function act(path, body, then) {
  if (busy) return;
  busy = true;
  try { const r = await call(path, body); if (r.said) say(r.said); then?.(r); draw(r); if (found) drawFound(); } catch (e) { wrong(e); }
  busy = false;
}
$("#join").onsubmit = async (e) => {
  e.preventDefault();
  try { me = (await call("/join", { name: e.target.name.value })).you; try { localStorage.setItem(KEY, me); } catch {} document.activeElement?.blur(); look(); } catch (x) { wrong(x); }
};
$("#find").onsubmit = async (e) => {
  e.preventDefault();
  const q = e.target.q.value.trim();
  if (!q) return;
  document.activeElement?.blur();
  $("#found").innerHTML = `<p class="none">Searching…</p>`;
  try { found = (await call(`/search?q=${encodeURIComponent(q)}`)).tracks; } catch (x) { found = null; wrong(x); }
  drawFound();
};
document.addEventListener("click", (e) => {
  const b = e.target.closest("button"), x = b?.dataset;
  if (!b) return;
  if (x.mark) { if (b.getAttribute("aria-pressed") !== "true") act("/mark", { at: Number(x.mark) }); }
  else if (x.add) act("/songs", { id: x.add });
  else if (x.vote) act("/vote", { id: x.id, way: b.getAttribute("aria-pressed") === "true" ? 0 : Number(x.vote) });
  else if (x.skip !== undefined) act("/skip", {});
  else if (x.clear !== undefined) { found = null; $("#find").q.value = ""; drawFound(); }
});
document.addEventListener("visibilitychange", look);
setInterval(look, 3000);
look();
