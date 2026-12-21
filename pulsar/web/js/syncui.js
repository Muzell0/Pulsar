// Settings > Your other PCs: pair with the main PC, keep the library in sync, or use the
// main PC's Pulsar in this window. The server side is pulsar/sync.py.
import { api, post } from "./api.js";
import { $, esc, plural, toast, attempt, confirmBox } from "./ui.js";

export const sectionHTML = () => `<section class="block" id="sync-block">
  <h2>Your other PCs</h2>
  <div id="sync-body"><p>Loading…</p></div>
</section>`;

function ago(ts) {
  if (!ts) return "never";
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return new Date(ts * 1000).toLocaleDateString();
}

function changesText(c) {
  const h = c?.here || {};
  const bits = [];
  if (h.likes) bits.push(plural(h.likes, "liked song"));
  if (h.playlists) bits.push(plural(h.playlists, "playlist"));
  if (h.folders) bits.push(plural(h.folders, "folder"));
  if (h.themes) bits.push(plural(h.themes, "theme"));
  return bits.length ? `Last sync brought in ${bits.join(", ")}.` : "";
}

function render(el, s) {
  if (!s.paired) {
    el.innerHTML = `<p>Already use Pulsar on another PC? Pair this one with it and your liked songs, playlists, folders and themes come over, then stay in sync both ways.</p>
      <ol>
        <li>On your <b>main PC</b>, open <b>Settings</b>, then <b>Your phone and other devices</b>, and turn on <b>Use Pulsar on other devices</b>.</li>
        <li>Copy the link it shows (the one after "Or open"), and paste it here. Or type its address and the 6-digit code.</li>
      </ol>
      ${s.editable ? `<form class="inline-form sync-form" id="sync-form">
        <input id="sync-link" required placeholder="http://192.168.1.20:8765/?token=..." aria-label="Main PC's link or address" autocomplete="off" spellcheck="false">
        <input id="sync-code" inputmode="numeric" maxlength="7" placeholder="Code" aria-label="6-digit code (only with an address)" autocomplete="off">
        <button class="pill">Pair</button>
      </form>` : `<p class="fine">Pairing is set up on the PC itself.</p>`}`;
    return;
  }
  const status = s.running ? "Syncing now…"
    : s.last_error ? `<span class="bad">${esc(s.last_error)}</span>`
    : `Synced ${ago(s.last_sync)}. ${esc(changesText(s.last_changes))}`;
  el.innerHTML = `<p>This PC is synced with ${s.url ? `<b>${esc(s.url)}</b>` : "your main PC"}: liked songs, playlists, folders and themes, both ways, every 5 minutes while both are on. Downloads, history and settings stay on each PC.</p>
    <p class="status-line">${status}</p>
    <div class="settings-row">
      <button class="pill" id="sync-now"${s.running ? " disabled" : ""}>Sync now</button>
      ${s.editable ? `<button class="ghost small" id="sync-off">Stop syncing</button>` : ""}
    </div>
    ${s.editable ? `<h3 style="margin:22px 0 6px">Use the main PC's Pulsar here</h3>
    <p>Instead of this PC's own copy, open the main PC's Pulsar in this window, like your phone does: one queue, and music can move between the PCs. It needs the main PC on. To come back, use <b>Back to this PC's Pulsar</b> in Settings there, or the tray icon.</p>
    <label class="switch"><input type="checkbox" id="sync-remote" ${s.remote ? "checked" : ""}>Open the main PC's Pulsar when this PC's starts</label>
    <div class="settings-row"><button class="ghost small" id="sync-open">Open it now</button></div>` : ""}`;
}

export async function wire(alive) {
  const el = $("#sync-body");
  if (!el) return;
  const load = async () => {
    const s = await api("/api/sync/peer").catch(() => null);
    if (!alive() || !s) return;
    render(el, s);
    $("#sync-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = e.submitter;
      if (btn) btn.disabled = true;
      toast("Pairing with your main PC…");
      const r = await attempt(() => post("/api/sync/peer", { link: $("#sync-link").value.trim(), code: $("#sync-code").value.trim() || null }));
      if (btn) btn.disabled = false;
      if (r) {
        toast(r.last_error ? `Paired, but the first sync failed: ${r.last_error}` : "Paired. Your library is coming over.");
        load();
      }
    });
    $("#sync-now")?.addEventListener("click", async () => {
      toast("Syncing…");
      const r = await attempt(() => post("/api/sync/now"));
      if (r) { toast(changesText(r.last_changes) || "Synced. Nothing new."); load(); }
    });
    $("#sync-off")?.addEventListener("click", async () => {
      if (!await confirmBox("Stop syncing?", "Everything already here stays. New changes stop going between the PCs.", "Stop syncing")) return;
      if (await attempt(() => api("/api/sync/peer", { method: "DELETE" }))) { toast("Stopped syncing."); load(); }
    });
    $("#sync-remote")?.addEventListener("change", async (e) => {
      const r = await attempt(() => api("/api/sync/remote", { method: "PUT", body: { on: e.target.checked } }));
      if (r) toast(r.remote ? "Next time Pulsar starts on this PC, it opens the main PC's." : "Pulsar opens this PC's own copy again.");
    });
    $("#sync-open")?.addEventListener("click", () => { if (s.open_url) location.href = s.open_url; });
  };
  load();
}

// On the main PC's Pulsar opened from another PC: a way back to that PC's own copy.
// Only a Pulsar on the same computer (127.0.0.1) counts, so the link can't send you elsewhere.
const BACK_KEY = "pulsar.back";
export function rememberBack() {
  const p = new URLSearchParams(location.search);
  const back = p.get("back");
  if (back && /^http:\/\/(127\.0\.0\.1|localhost):\d{2,5}$/.test(back)) sessionStorage.setItem(BACK_KEY, back);
  if (p.get("remote") === "off") {  // came back: start on this PC's own copy from now on
    api("/api/sync/remote", { method: "PUT", body: { on: false } }).catch(() => {});
  }
  if (p.get("mainoff")) setTimeout(() => toast("Your main PC's Pulsar isn't reachable, so this is this PC's own copy."), 800);
}
export const backHTML = () => {
  const back = sessionStorage.getItem(BACK_KEY);
  return back ? `<section class="block"><h2>This is your main PC's Pulsar</h2>
    <p>You opened it from another PC. Go back to that PC's own copy any time.</p>
    <a class="pill" href="${esc(back)}/?remote=off#/settings">Back to this PC's Pulsar</a></section>` : "";
};
