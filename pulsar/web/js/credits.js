// Who made a song and what else they made, facts about an artist, concerts you've been to, and shows
// for your calendar (pulsar/credits.py, pulsar/gigs.py).

import { api, getToken, post } from "./api.js";
import { setlists } from "./origins.js";
import { ready } from "./day.js";
import { $, esc, art, artists, attempt, confirmBox, openDialog, openMenu, plural, toast } from "./ui.js";

const back = `<button class="icon-btn" data-back-to aria-label="Back"><svg><use href="#i-chev-left"/></svg></button>`;

// ---------- credits ----------
export async function credits(t) {
  const d = openDialog("credits-dialog", "credits-dialog");
  const foot = `<p class="fine">From MusicBrainz, which anyone can fill in.</p><div class="dialog-actions"><button class="pill" data-close>Done</button></div>`;
  const wait = (title) => { d.innerHTML = `<h2>${title}</h2><p class="page-sub">Asking MusicBrainz…</p>${foot}`; };
  let groups = null;
  const song = () => {
    d.innerHTML = `<h2>Credits</h2><p class="page-sub">${esc(t.title)} by ${esc(artists(t))}</p>${groups.length ? groups.map((g) => `<h3>${esc(g.title)}</h3><ul class="credit-rows">${g.people.map((p) =>
      `<li><button data-person="${esc(p.id)}"><b>${esc(p.name)}</b><small>${esc(p.did)}</small><svg aria-hidden="true"><use href="#i-chev-right"/></svg></button></li>`).join("")}</ul>`).join("")
      : `<p>Nobody has written down who made this one yet.</p>`}${foot}`;
  };
  const person = async (id) => {
    wait("Credits");
    const p = await attempt(() => api(`/api/credits/${id}`));
    if (!p) return song();
    d.innerHTML = `<h2 class="with-back">${back}${esc(p.name)}</h2><p class="page-sub">${p.songs.length ? `Worked on ${p.songs.length === 60 ? "60 or more songs" : plural(p.songs.length, "song")}` : "No other songs written down for them"}</p>
      <ul class="credit-rows">${p.songs.map((s) => `<li><a href="#/search/${encodeURIComponent(`${s.title} ${s.artist || p.name}`)}"><b>${esc(s.title)}</b><small>${esc([s.artist, s.did].filter(Boolean).join(" • "))}</small><svg aria-hidden="true"><use href="#i-search"/></svg></a></li>`).join("")}</ul>${foot}`;
    d.scrollTop = 0;
  };
  d.onclick = (e) => {
    const p = e.target.closest("[data-person]");
    if (p) person(p.dataset.person);
    else if (e.target.closest("[data-back-to]")) song();
    else if (e.target.closest("[data-close], a")) d.close();
  };
  wait("Credits");
  d.showModal();
  const r = await attempt(() => post("/api/credits", { ...t }));
  if (!r) return d.close();
  groups = r.groups;
  if (d.open) song();
}

/** One line about an artist: where from, since when, what they play. */
export async function facts(name, el) {
  const f = await api(`/api/artist-facts?name=${encodeURIComponent(name)}`).catch(() => null);
  if (!f || !el?.isConnected) return;
  const said = [f.from && `From ${esc(f.from)}`, f.begin && (f.group ? (f.end ? `Together ${f.begin} to ${f.end}` : `Together since ${f.begin}`) : `Born ${f.begin}${f.end ? `, died ${f.end}` : ""}`), f.tags?.length && esc(f.tags.join(", "))].filter(Boolean);
  if (said.length) el.insertAdjacentHTML("beforebegin", `<p class="artist-facts" title="From MusicBrainz">${said.join(" • ")}</p>`);
}

// ---------- shows for your calendar ----------
export function calendarMenu(anchor, c) {
  const pad = (s) => s.replace(/[-:]/g, ""), day = pad(c.day);
  const next = new Date(`${c.day}T12:00`); next.setDate(next.getDate() + 1);
  const after = `${next.getFullYear()}${String(next.getMonth() + 1).padStart(2, "0")}${String(next.getDate()).padStart(2, "0")}`;
  let dates = `${day}/${after}`;
  if (c.time) {
    const start = new Date(`${c.day}T${c.time}`), end = new Date(start.getTime() + 3 * 36e5), z = (d) => `${d.getFullYear()}${String(d.getMonth() + 1).padStart(2, "0")}${String(d.getDate()).padStart(2, "0")}T${String(d.getHours()).padStart(2, "0")}${String(d.getMinutes()).padStart(2, "0")}00`;
    dates = `${z(start)}/${z(end)}`;
  }
  const q = new URLSearchParams({ action: "TEMPLATE", text: c.artist, dates, location: [c.venue, c.city].filter(Boolean).join(", "), details: c.url ?? "" });
  const token = getToken();
  openMenu(anchor, [
    { text: "I'm going", icon: "i-ticket", run: async () => {
      if (await attempt(() => post("/api/gigs", { artist: c.artist, day: c.day, venue: c.venue ?? "", city: c.city ?? "", note: "" }))) { toast("Two weeks before, you get a playlist of what they'll likely play"); again(); }
    } },
    { label: "Add to your calendar" },
    { text: "Google Calendar", icon: "i-calendar", run: () => window.open(`https://calendar.google.com/calendar/render?${q}`, "_blank", "noopener") },
    { text: "Apple, Outlook or another", icon: "i-down", run: () => {
      const a = Object.assign(document.createElement("a"), { href: `/api/concerts/${encodeURIComponent(c.id)}/calendar.ics${token ? `?token=${encodeURIComponent(token)}` : ""}`, download: `${c.artist}.ics` });
      document.body.append(a); a.click(); a.remove();
    } },
    { text: "I've been to this one", icon: "i-check", run: () => editGig({ artist: c.artist, day: c.day, venue: c.venue, city: c.city }) },
  ]);
}

// ---------- concerts you've been to ----------
const photo = (p) => art(`/api/gig-photo/${p}`);
const nice = (day) => new Date(`${day}T12:00`).toLocaleDateString(undefined, { month: "long", day: "numeric", year: "numeric" });
export const gigHTML = (g) => `<button class="gig" data-gig="${esc(g.id)}">${g.photos.length ? `<img src="${esc(photo(g.photos[0]))}" alt="" loading="lazy">` : `<span class="gig-blank"><svg aria-hidden="true"><use href="#i-ticket"/></svg></span>`}
  <b>${esc(g.artist)}</b><small>${esc(nice(g.day))}</small><small>${esc([g.venue, g.city].filter(Boolean).join(", "))}</small></button>`;

let shown = null;  // the section on the concerts page, drawn again after a change
export async function gigsSection(el) {
  shown = el;
  const { gigs, coming, ready: made } = await api("/api/gigs").catch(() => ({ gigs: [], coming: [], ready: {} }));
  if (!el.isConnected) return;
  const left = (day) => { const n = Math.round((new Date(`${day}T12:00`) - new Date().setHours(12, 0, 0, 0)) / 864e5); return n < 1 ? "Today" : n === 1 ? "Tomorrow" : `In ${n} days`; };
  el.innerHTML = `<div class="shelf-head"><h2 class="shelf-title">Going to</h2><button class="ghost small" data-new-gig="1">Add one</button></div>
    ${coming.length ? `<ul class="going">${coming.map((g) => `<li data-gig="${esc(g.id)}"><button class="going-main" data-open><b>${esc(g.artist)}</b><small>${esc([left(g.day), nice(g.day), g.venue].filter(Boolean).join(" • "))}</small></button>${made[g.id] ? `<a class="pill small" href="#/playlist/${esc(made[g.id])}">Songs to know</a>` : `<button class="ghost small" data-ready>Get ready now</button>`}</li>`).join("")}</ul>`
      : `<p class="empty">Add a show you have tickets for. Two weeks before, its likely setlist becomes a playlist, so you know every word.</p>`}
    <div class="shelf-head"><h2 class="shelf-title">Been to</h2><button class="ghost small" data-new-gig>Add one</button></div>
    ${gigs.length ? `<div class="gigs">${gigs.map(gigHTML).join("")}</div>` : `<p class="empty">Concerts you've been to, with the date and your photos. They show on your <a href="#/timeline"><b>timeline</b></a> too.</p>`}`;
  el.onclick = (e) => {
    const add = e.target.closest("[data-new-gig]"), get = e.target.closest("[data-ready]");
    if (add) return editGig({}, !!add.dataset.newGig);
    if (e.target.closest("a")) return;
    const g = [...gigs, ...coming].find((x) => x.id === e.target.closest("[data-gig]")?.dataset.gig);
    if (get) { get.disabled = true; get.textContent = "Looking…"; ready(g).then((r) => (r ? setTimeout(again, 9000) : again())); return; }
    if (g) showGig(g);
  };
}
const again = () => (shown?.isConnected ? gigsSection(shown) : window.dispatchEvent(new HashChangeEvent("hashchange")));

export function showGig(g) {
  const d = openDialog("gig-dialog", "gig-dialog");
  const draw = () => {
    d.innerHTML = `<h2>${esc(g.artist)}</h2><p class="page-sub">${esc([nice(g.day), g.venue, g.city].filter(Boolean).join(" • "))}</p>
      ${g.note ? `<p class="gig-note">${esc(g.note)}</p>` : ""}
      <div class="gig-photos">${g.photos.map((p) => `<figure><a href="${esc(photo(p))}" target="_blank" rel="noopener"><img src="${esc(photo(p))}" alt="Your photo"></a><button class="icon-btn" data-drop="${esc(p)}" aria-label="Remove this photo"><svg><use href="#i-x"/></svg></button></figure>`).join("")}
        <label class="gig-add"><svg aria-hidden="true"><use href="#i-plus"/></svg>Add photos<input type="file" accept="image/jpeg,image/png,image/webp,image/gif" multiple hidden></label></div>
      <div class="dialog-actions"><button class="ghost" data-delete>Delete</button><button class="ghost" data-played>What they played</button><button class="ghost" data-edit>Edit</button><button class="pill" data-close>Done</button></div>`;
    $("input", d).onchange = async (e) => {
      const files = [...e.target.files];
      for (const [i, f] of files.entries()) {
        toast(files.length > 1 ? `Adding photo ${i + 1} of ${files.length}` : "Adding your photo");
        const form = new FormData();
        form.append("file", await smaller(f), "photo.jpg");
        const r = await attempt(() => api(`/api/gigs/${g.id}/photos`, { method: "POST", form }));
        if (!r) break;
        g = r;
      }
      draw(); again();
    };
  };
  d.onclick = async (e) => {
    const drop = e.target.closest("[data-drop]");
    if (e.target.closest("[data-close]")) d.close();
    else if (e.target.closest("[data-played]")) { d.close(); setlists(g.artist, g.day); }
    else if (e.target.closest("[data-edit]")) { d.close(); editGig(g); }
    else if (drop) { const r = await attempt(() => api(`/api/gigs/${g.id}/photos/${drop.dataset.drop}`, { method: "DELETE" })); if (r) { g = r; draw(); again(); } }
    else if (e.target.closest("[data-delete]")) {
      d.close();
      if (await confirmBox(`Delete ${g.artist}?`, g.photos.length ? "Its photos go too." : "It comes off your timeline.") && await attempt(() => api(`/api/gigs/${g.id}`, { method: "DELETE" }))) { toast("Deleted"); again(); }
    }
  };
  draw();
  if (!d.open) d.showModal();
}
/** A phone photo is several MB and may say where it was taken. A 2000 px copy is plenty, and says nothing. */
async function smaller(file) {
  try {
    const b = await createImageBitmap(file, { imageOrientation: "from-image" }), k = Math.min(1, 2000 / Math.max(b.width, b.height));
    const c = Object.assign(document.createElement("canvas"), { width: Math.round(b.width * k), height: Math.round(b.height * k) });
    c.getContext("2d").drawImage(b, 0, 0, c.width, c.height);
    return await new Promise((done) => c.toBlob((x) => done(x ?? file), "image/jpeg", 0.86));
  } catch { return file; }
}

export function editGig(g, going = !!g.id && g.day > new Date().toISOString().slice(0, 10)) {
  const d = openDialog("gig-edit", "gig-dialog"), now = new Date(), today = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
  const field = (name, label, more = "") => `<label>${label}<input name="${name}" maxlength="200" autocomplete="off" value="${esc(g[name] ?? "")}" ${more}></label>`;
  d.innerHTML = `<form method="dialog"><h2>${g.id ? "Edit this concert" : going ? "A concert you're going to" : "A concert you've been to"}</h2>${field("artist", "Artist", "required")}
    <label>Date<input type="date" name="day" required ${going ? `min="${today}"` : `max="${today > (g.day ?? "") ? today : g.day}"`} value="${esc(g.day ?? "")}"></label>${field("venue", "Place")}${field("city", "City")}
    <label>Note<textarea name="note" rows="3" maxlength="2000" placeholder="Who you went with, what they opened with">${esc(g.note ?? "")}</textarea></label>
    <div class="dialog-actions"><button type="button" class="ghost" data-close>Cancel</button><button class="pill" value="ok">Save</button></div></form>`;
  $("[data-close]", d).onclick = () => d.close();
  d.returnValue = "";
  d.showModal();
  d.addEventListener("close", async () => {
    if (d.returnValue !== "ok") return;
    const body = Object.fromEntries(new FormData($("form", d)));
    const r = await attempt(() => api(g.id ? `/api/gigs/${g.id}` : "/api/gigs", { method: g.id ? "PUT" : "POST", body }));
    if (r) { again(); showGig(r); }
  }, { once: true });
}
