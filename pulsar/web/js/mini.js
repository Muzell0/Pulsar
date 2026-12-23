// The mini player's window (mini.html): the cover, a line of the lyrics and a few buttons. It watches
// what's playing (?watch) without being one of your devices.

const $ = (s) => document.querySelector(s);
let token = "";
try {
  token = localStorage.getItem("pulsar.token") || "";
  const look = JSON.parse(localStorage.getItem("pulsar.look.css") || "null");
  for (const k in look?.vars ?? {}) document.documentElement.style.setProperty(k, look.vars[k]);
} catch {}
const id = crypto.randomUUID?.() ?? String(Math.random());
const call = (path, body) => fetch(path, { method: "POST", headers: { "Content-Type": "application/json", ...(token ? { "X-Pulsar-Token": token } : {}) }, body: JSON.stringify(body ?? {}) }).then((r) => r.json()).catch(() => null);
const art = (url) => (/^\/api\//.test(url) ? url + (token ? `${url.includes("?") ? "&" : "?"}token=${encodeURIComponent(token)}` : "") : url);

let s = null, at = 0, lines = [], song = null;
const position = () => (s ? s.position + (s.playing ? ((performance.now() - at) / 1000) * (s.speed ?? 1) : 0) : 0);

function draw() {
  const t = s?.current;
  $("#title").textContent = t?.title ?? "Nothing playing";
  $("#artist").textContent = t?.artists?.join(", ") ?? "";
  document.title = t ? `${t.title} by ${t.artists?.join(", ")}` : "Pulsar mini player";
  document.body.classList.toggle("playing", !!s?.playing);
  $('[data-do="toggle"]').setAttribute("aria-label", s?.playing ? "Pause" : "Play");
  $('[data-do="like"]').classList.toggle("on", !!s?.current_liked);
  for (const img of [$(".mini-art"), $(".mini-back")]) { img.hidden = !t?.cover; if (t?.cover && img.dataset.src !== t.cover) { img.dataset.src = t.cover; img.src = art(t.cover); } }
  if (t?.id !== song) {
    song = t?.id;
    lines = [];
    if (t) call("/api/lyrics", t).then((r) => { if (song === t.id && r?.status === "synced") lines = r.lines; });
  }
}
function tick() {
  const pos = position(), dur = s?.current?.duration || 0;
  $("#fill").style.width = dur ? `${Math.min(100, (pos / dur) * 100)}%` : "0";
  let line = "";
  for (const l of lines) { if (l.t > pos + 0.15) break; line = l.text; }
  if ($("#line").textContent !== line) $("#line").textContent = line;
}
setInterval(tick, 250);

const q = new URLSearchParams({ client: id, name: "Mini player", watch: "1", ...(token ? { token } : {}) });
new EventSource(`/api/events?${q}`).onmessage = (e) => {
  const m = JSON.parse(e.data);
  if (m.state) { s = m.state; at = performance.now(); draw(); }
  else if (m.type === "position" && s) { s.position = m.position; s.playing = m.playing; at = performance.now(); draw(); }
};
document.addEventListener("click", (e) => {
  const what = e.target.closest("[data-do]")?.dataset.do;
  if (what === "close") { fetch("/api/pc/mini", { method: "POST", headers: token ? { "X-Pulsar-Token": token } : {} }).then((r) => { if (!r.ok) window.close(); }, () => window.close()); }
  else if (what === "like") call("/api/say", { text: "like" });
  else if (what) call(`/api/player/${what}`);
});
