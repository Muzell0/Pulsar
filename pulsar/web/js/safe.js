// Settings: backups copied somewhere else, moving to a new PC, what takes up space, and going back a version.

import { api, post, clientId, getToken } from "./api.js";
import { $, $$, esc, toast, attempt, ask, confirmBox, openDialog } from "./ui.js";

const size = (n) => (n >= 1e9 ? `${(n / 1e9).toFixed(1)} GB` : n >= 1e6 ? `${Math.round(n / 1e6)} MB` : n ? `${Math.max(1, Math.round(n / 1e3))} KB` : "Nothing");
const local = ["127.0.0.1", "localhost", "[::1]"].includes(location.hostname);

/** A password for a file. Asked twice when it's a new one: nobody can get it back. */
function password(title, text, twice) {
  const d = openDialog("safe-dialog", "overlay-dialog");
  d.innerHTML = `<form method="dialog"><h2>${esc(title)}</h2><p>${esc(text)}</p>
    <input type="password" name="one" aria-label="Password" placeholder="Password" minlength="6" required autocomplete="${twice ? "new-password" : "off"}">
    ${twice ? `<input type="password" name="two" aria-label="The same password again" placeholder="The same again" required autocomplete="new-password"><p class="setting-sub" role="alert"></p>` : ""}
    <div class="settings-row"><button class="pill">${twice ? "Use this password" : "Open"}</button><button type="button" class="ghost" data-no>Cancel</button></div></form>`;
  const f = $("form", d);
  return new Promise((done) => {
    let got = null;
    f.addEventListener("submit", (e) => {
      if (twice && f.one.value !== f.two.value) { e.preventDefault(); $("[role=alert]", f).textContent = "Those two aren't the same."; return; }
      got = f.one.value;
    });
    $("[data-no]", f).addEventListener("click", () => d.close());
    d.addEventListener("close", () => { d.innerHTML = ""; done(got); }, { once: true });
    d.showModal();
    f.one.focus();
  });
}
const pick = () => new Promise((done) => {
  const i = Object.assign(document.createElement("input"), { type: "file", accept: ".pulsar" });
  i.addEventListener("change", () => done(i.files[0] ?? null));
  i.addEventListener("cancel", () => done(null));
  i.click();
});
async function sendLocked(path, title, text) {
  const file = await pick();
  if (!file) return null;
  const pass = await password(title, text, false);
  if (!pass) return null;
  const form = new FormData();
  form.append("password", pass);
  form.append("file", file);
  return attempt(() => api(path, { method: "POST", form }));
}

/** What a restored backup did, in one line. */
export const cameBack = (r) => `Your library is back to how it was then${r.profiles.length ? `, and so ${r.profiles.length > 1 ? "are these profiles" : "is the profile"}: ${r.profiles.map((n) => n || "the first one").join(", ")}` : ""}`;

// ---------- backups somewhere else ----------
export async function drawCopies(r) {
  const box = $("#copies-body");
  r ??= box && await api("/api/copies").catch(() => null);
  if (!r || !box) return;
  box.innerHTML = `<h3>A copy somewhere else</h3>
    ${r.on ? `<p>Each night's backup also goes to <code>${esc(r.folder)}</code>, locked with your password.${r.last ? ` Last one ${new Date(r.last * 1000).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })}.` : ""}</p>${r.error ? `<p role="alert"><b>${esc(r.error)}</b></p>` : ""}`
      : `<p>If this PC breaks, a backup on it breaks too. Pick a cloud folder or a USB stick and each night's backup goes there as well, locked with a password only you know.</p>`}
    <div class="settings-row">${r.on ? `<button class="ghost small" data-off>Stop copying</button>` : r.places.map((p, i) => `<button class="ghost small" data-place="${i}">${esc(p.name)}</button>`).join("") + `<button class="ghost small" data-place="-1">Another folder</button>`}
    <button class="ghost small" data-open>Put back a locked copy</button></div>`;
  box.onclick = async (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.off !== undefined) return drawCopies(await attempt(() => api("/api/copies", { method: "DELETE" })));
    if (b.dataset.open !== undefined) {
      const got = await sendLocked("/api/copies/restore", "Open the backup", "The password you picked when you turned copies on. Your library goes back to how it was in that backup. Pulsar copies how things are now first.");
      if (got) { toast(cameBack(got)); setTimeout(() => location.reload(), got.profiles.length ? 3500 : 1200); }
      return;
    }
    const at = r.places[b.dataset.place]?.path ?? await ask({ title: "Which folder?", text: "The whole path, like D:\\Backups", placeholder: "D:\\Backups", ok: "Next" });
    if (!at) return;
    const pass = await password("Pick a password", "It locks every copy. Write it down somewhere: without it nobody can open them, Pulsar included.", true);
    if (!pass) return;
    const now = await attempt(() => api("/api/copies", { method: "PUT", body: { folder: at, password: pass } }));
    if (now) { toast(now.error ? now.error : "Copied. Every night from now on."); drawCopies(now); }
  };
}

// ---------- a new PC, and the space things take ----------
export const settingsHTML = (st) => `${st.editable ? `<section class="block" id="move-block"><h2>Move to a new PC</h2>
    <p>One file with your library, playlists, plays, settings, designs, plugins and sign-ins, for every profile. Only a Claude key stays here: type it again on the new PC. Lock it with a password, open it in Pulsar on the new PC, and you're home. Your phone stays connected if the new PC has the same address. Songs aren't in it: downloads come back by themselves. For music in your own folders, copy those to the new PC and point Pulsar at them: it knows your files again wherever they are. After that, stop using Pulsar on the old PC, or your friends see two of you.</p>
    <div class="settings-row"><button class="pill" id="move-pack">Make the file</button><button class="ghost" id="move-open">Open a file from my old PC</button></div></section>` : ""}
  <section class="block" id="space-block"><h2>Space</h2><div id="space-body"><p>Adding it up…</p></div></section>`;

// What cleaning does when it isn't simply all of it
const CLEAN = { backups: ["Keep the newest 3", "The older backups are deleted. This can't be undone."], pictures: ["Delete unused covers", "Covers you picked once that no playlist or song shows anymore, also not in the trash. Concert photos stay. This can't be undone."] };
export async function drawSpace(r, editable) {
  r ??= await api("/api/space").catch(() => null);
  const box = $("#space-body");
  if (!r || !box) return;
  const all = r.parts.reduce((n, p) => n + p.size, 0);
  box.innerHTML = `<p>Pulsar uses <b>${size(all)}</b> on this PC.</p>
    <div class="space-bar" aria-hidden="true">${r.parts.filter((p) => p.size > all / 100).map((p, i) => `<i style="flex:${p.size};opacity:${Math.max(.2, 1 - i * .17)}"></i>`).join("")}</div>
    <ul class="backup-list space-list">${r.parts.filter((p) => p.size).map((p) => `<li><div><b>${esc(p.name)}</b><small>${esc(p.what)}</small></div><span>${size(p.size)}</span>
      ${p.key === "downloads" ? `<a class="ghost small" href="#/downloads">See them</a>` : p.clean && editable ? `<button class="ghost small" data-clean="${p.key}">${esc(CLEAN[p.key]?.[0] ?? "Clean")}</button>` : "<i></i>"}</li>`).join("")}</ul>`;
  $$("[data-clean]", box).forEach((b) => b.addEventListener("click", async () => {
    const p = r.parts.find((x) => x.key === b.dataset.clean);
    if (CLEAN[p.key] ? !await confirmBox(`${CLEAN[p.key][0]}?`, CLEAN[p.key][1], "Delete") : ["moved", "versions", "models"].includes(p.key) && !await confirmBox(`Clean ${p.name.toLowerCase()}?`, `${p.what} This can't be undone.`, "Clean")) return;
    b.disabled = true;
    const now = await attempt(() => api(`/api/space/${p.key}`, { method: "DELETE" }));
    if (!now) return void (b.disabled = false);
    toast(`Freed ${size(Math.max(0, p.size - (now.parts.find((x) => x.key === p.key)?.size ?? 0)))}`);
    drawSpace(now, editable);
  }));
}

// What this window keeps is part of the move: its design, colors and layout. Not who it is.
const MINE = ["pulsar.token", "pulsar.client", "pulsar.deviceName"];
const looks = () => Object.fromEntries(Object.entries(localStorage).filter(([k]) => k.startsWith("pulsar.") && !MINE.includes(k)));

export function wireSettings(main) {
  const editable = !!$("#move-block", main);
  drawSpace(null, editable);
  $("#move-pack")?.addEventListener("click", async (e) => {
    const pass = await password("Lock the file", "It holds your sign-ins, so it's locked. You need this password on the new PC, and nobody can get it back for you.", true);
    if (!pass) return;
    const sp = await api("/api/space").catch(() => null), own = sp?.parts.find((p) => p.key === "dropped")?.size ?? 0;
    const added = own > 0 && own <= sp.most_added && await confirmBox("Take the songs you added along?", `Songs you dropped into Pulsar and albums you bought take ${size(own)}. Cancel leaves them out and makes the file without them.`, "Take them");
    const b = e.target;
    b.disabled = true; b.textContent = "Packing…";
    await attempt(async () => {
      const r = await fetch("/api/move/pack", { method: "POST", headers: { "Content-Type": "application/json", "X-Pulsar-Client": clientId, "X-Pulsar-Token": getToken() }, body: JSON.stringify({ password: pass, looks: looks(), added }) });
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail ?? "Pulsar couldn't make the file");
      const url = URL.createObjectURL(await r.blob());
      Object.assign(document.createElement("a"), { href: url, download: `My Pulsar ${new Date().toLocaleDateString("en-CA")}.pulsar` }).click();
      setTimeout(() => URL.revokeObjectURL(url), 60000);
      toast(own > (sp?.most_added ?? 0) ? "Your file is ready. The songs you added are too big for it: copy the folder \u201cdropped\u201d in Pulsar's data folder yourself." : "Your file is ready. Take it to the new PC.");
    });
    b.disabled = false; b.textContent = "Make the file";
  });
  $("#move-open")?.addEventListener("click", async () => {
    if (!await confirmBox("Bring in your old PC?", "The library and settings on this PC make room for the ones in the file. What's here now is kept in a folder, in case you want it back.", "Pick the file")) return;
    const r = await sendLocked("/api/move/unpack", "Open your file", "The password you picked on the old PC.");
    if (!r) return;
    const what = `${r.liked.toLocaleString()} liked songs and ${r.playlists.toLocaleString()} playlists are ready.${r.plugins_off ? " Your plugins come along turned off: turn on the ones you trust in Settings." : ""}`;
    if (!r.can_restart) return toast(`${what} Close Pulsar and open it again to finish.`);
    if (await confirmBox("Ready to move in", `${what} Pulsar restarts to finish.`, "Restart")) attempt(() => post("/api/restart"));
    else toast("It moves in the next time Pulsar starts");
  });
}

/** After a move, this window takes over the old one's look. True: reload to show it. */
export async function moveIn() {
  if (!local) return false;
  const r = await api("/api/move/looks").catch(() => null), all = Object.entries(r?.looks ?? {}).filter(([k]) => k.startsWith("pulsar.") && !MINE.includes(k));
  for (const [k, v] of all) try { localStorage.setItem(k, v); } catch { /* full: the rest of the look still works */ }
  return all.length > 0;
}

// ---------- versions ----------
export function versions(body, u, redraw) {
  const exe = u.mode === "exe";
  body.insertAdjacentHTML("beforeend", `${exe ? `<label class="switch" style="margin-top:14px"><input type="checkbox" data-early ${u.early ? "checked" : ""}>Get test builds: changes that aren't out yet, for trying them first</label>` : ""}
    ${u.held ? `<p class="setting-sub">You went back from this update, so it won't install by itself.</p>` : ""}
    ${u.back ? `<div class="settings-row" style="margin-top:14px"><button class="ghost small" data-goback>Go back to ${esc(u.back)}</button></div>` : ""}`);
  $("[data-early]", body)?.addEventListener("change", async (e) => {
    const on = e.target.checked;
    if (await attempt(() => api("/api/update/early", { method: "PUT", body: { on } }))) toast(on ? "Test builds show up here when there is one" : "Only finished updates from now on");
    redraw();
  });
  $("[data-goback]", body)?.addEventListener("click", async () => {
    if (!await confirmBox(`Go back to ${u.back}?`, "Pulsar closes and opens the version from before. Your library and settings stay. Things that came with the newer version wait until you update again.", "Go back")) return;
    const r = await attempt(() => post("/api/update/back"));
    if (r) toast(r.will_restart ? `Going back to ${r.version}. Pulsar opens again in a moment.` : "Close Pulsar and open it again to finish");
  });
}
