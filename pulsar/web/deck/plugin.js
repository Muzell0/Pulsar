// Pulsar's keys. It asks Pulsar on this PC what's on once a second, and draws only what changed.
const keys = new Map();  // context -> { act, settings, shown }
let deck, state = null, cover = { id: null, image: null }, off = false;
const call = (path, more = "", method = "GET") => fetch(`${PULSAR.at}/api/deck/${path}?key=${encodeURIComponent(PULSAR.key)}${more}`, { method }).then((r) => (r.ok ? r.json() : Promise.reject(new Error(r.status))));
const tell = (event, context, payload) => deck?.readyState === 1 && deck.send(JSON.stringify({ event, context, ...(payload ? { payload } : {}) }));
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const svg = (inside) => `data:image/svg+xml;charset=utf8,${encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 144 144">${inside}</svg>`)}`;
const HEART = "M72 112 30 70c-13-13-13-32 0-43 11-10 29-8 38 4l4 6 4-6c9-12 27-14 38-4 13 11 13 30 0 43z";

function face(k) {
  const s = state?.song;
  if (k.act === "song") {
    const pic = s && cover.id === s.id && cover.image ? `<image href="${cover.image}" width="144" height="144"/>` : `<rect width="144" height="144" fill="#1b1730"/>`;
    return svg(`${pic}${s ? `<rect y="104" width="144" height="40" fill="#000" opacity=".66"/><text x="72" y="131" font-family="Segoe UI, Helvetica, sans-serif" font-size="21" font-weight="600" fill="#fff" text-anchor="middle">${esc(s.title.length > 13 ? `${s.title.slice(0, 12)}…` : s.title)}</text>` : ""}
      ${state?.playing ? "" : `<circle cx="72" cy="56" r="29" fill="#000" opacity=".62"/><path d="M63 41v30l25-15z" fill="#fff"/>`}`);
  }
  if (k.act === "like") return svg(`<rect width="144" height="144" fill="#1b1730"/><path d="${HEART}" fill="${s?.liked ? "#ff6fb5" : "none"}" stroke="${s?.liked ? "#ff6fb5" : "#fff"}" stroke-width="7"/>`);
  if (k.act === "list" && k.image) return svg(`<image href="${k.image}" width="144" height="144"/><rect y="104" width="144" height="40" fill="#000" opacity=".66"/><text x="72" y="131" font-family="Segoe UI, Helvetica, sans-serif" font-size="20" font-weight="600" fill="#fff" text-anchor="middle">${esc((k.settings.name ?? "").slice(0, 13))}</text>`);
  return null;
}
function draw(only) {
  for (const [context, k] of only ? [[only, keys.get(only)]] : keys) {
    const image = k && face(k);
    if (image && image !== k.shown) { k.shown = image; tell("setImage", context, { image, target: 0 }); }
  }
}
async function look() {
  try {
    if (keys.size) {
      state = await call("state");
      if (off) { off = false; for (const k of keys.values()) k.shown = null; }
      const id = state.song?.id ?? null;
      if (id !== cover.id && [...keys.values()].some((k) => k.act === "song")) cover = { id, image: id ? (await call("cover").catch(() => ({}))).image : null };
      draw();
    }
  } catch { off = true; state = null; }
  setTimeout(look, off ? 5000 : 1000);
}
async function picture(context) {
  const k = keys.get(context);
  if (k?.act !== "list" || !k.settings.id) return;
  k.image = (await call("cover", `&id=${encodeURIComponent(k.settings.id)}`).catch(() => ({}))).image;
  k.shown = null;
  if (k.image) draw(context); else tell("setTitle", context, { title: k.settings.name ?? "", target: 0 });
}

function connectElgatoStreamDeckSocket(port, uuid, register) {
  deck = new WebSocket(`ws://127.0.0.1:${port}`);
  deck.onopen = () => { deck.send(JSON.stringify({ event: register, uuid })); look(); };
  deck.onmessage = async (e) => {
    const m = JSON.parse(e.data), act = m.action?.split(".").pop();
    if (m.event === "willAppear") { keys.set(m.context, { act, settings: m.payload.settings ?? {}, shown: null }); draw(m.context); picture(m.context); }
    if (m.event === "willDisappear") keys.delete(m.context);
    if (m.event === "didReceiveSettings" && keys.has(m.context)) { keys.get(m.context).settings = m.payload.settings ?? {}; picture(m.context); }
    if (m.event === "keyDown") {
      const s = m.payload.settings ?? {};
      try {
        const r = await call("do", `&act=${act === "song" ? "toggle" : act}${s.id ? `&id=${encodeURIComponent(s.id)}` : ""}`, "POST");
        if (!r.ok) throw new Error(r.text);
        if (["next", "previous", "list", "air"].includes(act)) tell("showOk", m.context);
        state = await call("state"); draw();
      } catch { tell("showAlert", m.context); }
    }
  };
}
