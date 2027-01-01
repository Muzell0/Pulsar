// Plugins (pulsar/plugins.py): their tabs in Search, their pages, and the list in Settings.

import { api, post, getToken } from "./api.js";
import { $, $$, esc, toast, attempt, confirmBox } from "./ui.js";
import * as store from "./store.js";

let kit, list = [], loaded = null;
const load = () => (loaded = api("/api/plugins").then((r) => { list = r.plugins; return r; }).catch(() => null));
const live = () => list.filter((p) => p.search);

export const ready = () => loaded ?? load();
export const chipsHTML = () => live().map((p) => `<button class="chip" data-kind="plug:${esc(p.id)}">${esc(p.search)}</button>`).join("");
export const nameOf = (kind) => live().find((p) => `plug:${p.id}` === kind)?.search ?? "";

const TRUST = "A plugin is a program. It can do anything Pulsar can on this PC, so only turn on ones from people you trust.";
/** Turns one on, once you said yes. True when it's on. */
async function turnOn(p) {
  if (!await confirmBox(`Turn on ${p.name}?`, TRUST, "Turn on")) return false;
  const r = await attempt(() => api(`/api/plugins/${p.id}`, { method: "PUT", body: { on: true } }));
  if (!r) return false;
  list = r.plugins;
  const now = list.find((x) => x.id === p.id);
  if (now?.wrong) { toast(`It ran into a problem. ${now.wrong}`); return false; }
  return true;
}

/** #/shop: plugins to add from inside Pulsar (pulsar/shop.py). */
export async function shop(main, _, alive) {
  const [r] = await Promise.all([api("/api/shop"), load()]);
  if (!alive()) return;
  const act = (x) => {
    const mine = list.find((p) => p.id === x.id);
    if (!r.here) return mine ? `<span class="fine">${mine.on ? "On" : "Added"}</span>${mine.page ? `<a class="ghost small" href="#/plugin/${esc(x.id)}">Open</a>` : ""}` : "";
    if (!mine) return `<button class="pill small" data-add="${esc(x.id)}">Add</button>`;
    return `${mine.version !== x.version ? `<button class="pill small" data-add="${esc(x.id)}">Update</button>` : ""}${mine.on ? (mine.page ? `<a class="ghost small" href="#/plugin/${esc(x.id)}">Open</a>` : `<span class="fine">On</span>`) : `<button class="ghost small" data-on="${esc(x.id)}">Turn on</button>`}`;
  };
  main.innerHTML = `<div class="page"><h1 class="page-title">Plugin shop</h1><p class="page-sub">Small add-ons for Pulsar, all free. ${r.here ? "A new one does nothing until you turn it on." : "Add them in Pulsar on your PC."}</p>
    <ul class="shop-list">${r.shop.map((x) => `<li><i aria-hidden="true" style="--h:${[...x.id].reduce((n, c) => n * 31 + c.charCodeAt(0) >>> 0, 7) % 360}">${esc(x.name[0])}</i><div><b>${esc(x.name)}</b><p>${esc(x.about)}</p><small>${esc([x.by && `By ${x.by}`, x.version && `version ${x.version}`].filter(Boolean).join(", "))}</small></div><span class="shop-acts">${act(x)}</span></li>`).join("")}</ul>
    <p class="fine">You can turn them off or remove them in <a href="#/settings/devices">Settings</a>. Made one? <a href="https://github.com/Muzell0/Pulsar/tree/main/examples/plugins" target="_blank" rel="noopener">How to write a plugin and get it in here</a>.</p></div>`;
  main.onclick = async (e) => {
    const b = e.target.closest("[data-add], [data-on]");
    if (!b) return;
    const x = r.shop.find((s) => s.id === (b.dataset.add ?? b.dataset.on));
    b.disabled = true;
    if (b.dataset.add) {
      const done = await attempt(() => post(`/api/shop/${x.id}`));
      if (!done) { b.disabled = false; return; }
      list = done.plugins;
    }
    if (await turnOn(x)) toast(`${x.name} is on`);
    if (alive()) shop(main, _, alive);
  };
}

/** A plugin's own page: its page.js draws it. */
export async function page(main, id, alive) {
  await (loaded ?? load());
  const p = list.find((x) => x.id === id);
  if (!p?.page) { main.innerHTML = `<div class="page"><h1 class="page-title">Plugin</h1><p class="empty">That plugin is off, or has no page. <a href="#/shop"><b>See what there is</b></a></p></div>`; return; }
  main.innerHTML = `<div class="page"><h1 class="page-title">${esc(p.name)}</h1><div class="plugin-page"></div></div>`;
  const box = $(".plugin-page", main);
  try {
    const m = await import(`/plugin/${id}/page.js?v=${encodeURIComponent(p.version)}`);
    if (alive()) await m.default(box, { ask: async (name, body = {}) => (await post(`/api/plugins/${id}/ask/${encodeURIComponent(name)}`, body)).answer, play: (songs) => kit.play(store.absorb(songs)), toast, esc, alive });
  } catch (e) {
    if (alive()) box.innerHTML = `<p class="empty">This plugin's page didn't open: ${esc(e.message)}</p>`;
  }
}

export const settingsHTML = () => `<section class="block" id="plugins-block"><h2>Plugins</h2><div id="plugins-body"></div></section>`;
async function draw(alive) {
  const r = await load(), el = $("#plugins-body");
  if (!el || !r || !alive()) return;
  el.innerHTML = `<p>Small add-ons people write: a new place to search for songs, or a new page.</p>
    ${r.plugins.map((p) => `<div class="light-row plugin-row"><label class="switch"><input type="checkbox" data-plug="${esc(p.id)}" ${p.on ? "checked" : ""}${r.here ? "" : " disabled"}><span>${esc(p.name)} <small>${esc([p.about, p.by && `By ${p.by}`].filter(Boolean).join(" "))}</small>${p.wrong ? `<small role="alert">It ran into a problem. ${esc(p.wrong)}</small>` : ""}</span></label>
      <span class="plugin-tools">${p.page ? `<a class="ghost small" href="#/plugin/${esc(p.id)}">Open</a>` : ""}${r.here ? `<button class="ghost small" data-gone="${esc(p.id)}">Remove</button>` : ""}</span></div>`).join("")}
    ${r.here ? `<div class="settings-row"><a class="pill" href="#/shop">Plugin shop</a><button class="ghost" id="plugin-add">Add a plugin (.zip)</button><input type="file" id="plugin-file" accept=".zip" hidden></div>
      <p class="setting-sub">Or put its folder in <code>${esc(r.folder)}</code>. <a href="https://github.com/Muzell0/Pulsar/tree/main/examples/plugins" target="_blank" rel="noopener">How to write your own</a>.</p>` : `<p class="setting-sub">Add or change plugins in Pulsar on your PC.</p>`}`;
  $$("[data-plug]", el).forEach((i) => i.addEventListener("change", async () => {
    const p = r.plugins.find((x) => x.id === i.dataset.plug);
    if (i.checked) await turnOn(p); else await attempt(() => api(`/api/plugins/${p.id}`, { method: "PUT", body: { on: false } }));
    draw(alive);
  }));
  $$("[data-gone]", el).forEach((b) => b.addEventListener("click", async () => {
    const p = r.plugins.find((x) => x.id === b.dataset.gone);
    if (!await confirmBox(`Remove ${p.name}?`, "Its folder goes, with anything it saved in there. Songs from it stop playing unless they're downloaded.", "Remove")) return;
    if (await attempt(() => api(`/api/plugins/${p.id}`, { method: "DELETE" }))) toast("Removed");
    draw(alive);
  }));
  $("#plugin-add", el)?.addEventListener("click", () => $("#plugin-file", el).click());
  $("#plugin-file", el)?.addEventListener("change", async (e) => {
    const f = e.target.files[0];
    if (!f) return;
    const done = await attempt(async () => {
      const res = await fetch(`/api/plugins?name=${encodeURIComponent(f.name)}`, { method: "POST", body: f, headers: getToken() ? { "X-Pulsar-Token": getToken() } : {} }), j = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(j.detail || "That didn't work");
      return j;
    });
    if (done) toast("Added. It's off until you turn it on.");
    draw(alive);
  });
}
export const wireSettings = (alive) => draw(alive);
export function init(k) { kit = k; load(); }
