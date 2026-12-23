// The mini player's window (mini.html): the cover, a line of the lyrics and a few buttons. It watches
// what's playing (?watch) without being one of your devices. panel.html (inside other apps) uses it too.

const $ = (s) => document.querySelector(s);
let token = "";
try {
  token = localStorage.getItem("pulsar.token") || "";
  const look = JSON.parse(localStorage.getItem("pulsar.look.css") || "null");
  for (const k in look?.vars ?? {}) document.documentElement.style.setProperty(k, look.vars[k]);
} catch {}
const given = new URLSearchParams(location.search), panel = document.body.classList.contains("panel");
if (given.get("token")) token = given.get("token");  // inside another app, this page has no memory of its own
for (const [k, v] of [["bg", "--void"], ["accent", "--beam"], ["text", "--star"]]) if (/^[0-9a-f]{6}$/i.test(given.get(k) ?? "")) document.documentElement.style.setProperty(v, `#${given.get(k)}`);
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
  for (const img of [$(".mini-art"), $(".mini-back")].filter(Boolean)) { img.hidden = !t?.cover; if (t?.cover && img.dataset.src !== t.cover) { img.dataset.src = t.cover; img.src = art(t.cover); } }
  if (panel) drawPanel(t);
  if (t?.id !== song) {
    song = t?.id;
    lines = [];
    if (t) call("/api/lyrics", t).then((r) => { if (song === t.id && r?.status === "synced") lines = r.lines; });
  }
}
function drawPanel(t) {
  if (!$("#volume").matches(":active")) $("#volume").value = s?.volume ?? 1;
  const next = s?.queue?.slice(s.index + 1, s.index + 9) ?? [];
  $("#next").replaceChildren(...next.map((n) => {
    const li = document.createElement("li"), words = document.createElement("span"), b = document.createElement("b"), small = document.createElement("small");
    b.textContent = n.title;
    small.textContent = n.artists?.join(", ") ?? "";
    words.append(b, small);
    if (n.cover) li.append(Object.assign(new Image(), { src: art(n.cover), alt: "", loading: "lazy" }));
    li.append(words);
    return li;
  }));
}
if (panel) {
  $("#seek").addEventListener("change", (e) => call("/api/player/seek", { value: +e.target.value }));
  $("#volume").addEventListener("input", (e) => call("/api/player/volume", { value: +e.target.value }));
}
function tick() {
  const pos = position(), dur = s?.current?.duration || 0;
  if (!panel) $("#fill").style.width = dur ? `${Math.min(100, (pos / dur) * 100)}%` : "0";
  else if (!$("#seek").matches(":active")) { $("#seek").max = dur || 1; $("#seek").value = pos; }
  let line = "";
  for (const l of lines) { if (l.t > pos + 0.15) break; line = l.text; }
  if ($("#line").textContent !== line) $("#line").textContent = line;
}
setInterval(tick, 250);

const q = new URLSearchParams({ client: id, name: "Mini player", watch: "1", ...(token ? { token } : {}) });
const events = new EventSource(`/api/events?${q}`);
if (panel) { events.onerror = () => { $("#gone").hidden = false; }; events.onopen = () => { $("#gone").hidden = true; }; }
events.onmessage = (e) => {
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
