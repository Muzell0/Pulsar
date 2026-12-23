// Your own layout (Customize > Layout): drag Your Library, Now playing and the player where you want them, hide
// what you don't use, and keep layouts by name. For the designs with three panels, on a wide window. Each device
// has its own.

import { $, $$, ask, confirmBox, esc, openMenu, toast } from "./ui.js";

const KEY = "pulsar.layout", app = $(".app");
export const PLAIN = { lib: "left", np: "right", bar: "bottom" };
const NAMES = { lib: "Your Library", np: "Now playing", bar: "Player" };
export const READY = [["Pulsar's own", PLAIN], ["Mirrored", { lib: "right", np: "left", bar: "bottom" }], ["Everything on the left", { lib: "left", np: "left", bar: "bottom" }],
  ["Player on top", { lib: "left", np: "right", bar: "top" }], ["Just the page", { lib: "off", np: "off", bar: "bottom" }]];
const wide = matchMedia("(min-width: 1061px)");
const read = () => { try { return { now: PLAIN, saved: [], ...JSON.parse(localStorage.getItem(KEY) || "{}") }; } catch { return { now: PLAIN, saved: [] }; } };
const write = (x) => { try { localStorage.setItem(KEY, JSON.stringify({ ...read(), ...x })); } catch {} };
export const now = () => ({ ...PLAIN, ...read().now });
export const fits = () => app.dataset.player !== "page" && !app.dataset.nav;
const same = (a, b) => ["lib", "np", "bar"].every((k) => a[k] === b[k]);

/** The page as a grid: { columns, rows, areas } for a layout. Two panels on one side share it, one over the other. */
export function grid(l, npOff = false) {
  const at = (side) => ["lib", "np"].filter((p) => l[p] === side && !(p === "np" && npOff));
  const left = at("left"), right = at("right"), stack = Math.max(left.length, right.length) > 1;
  const width = (p) => `var(--${p}-w, var(--${p}-d))`;
  const mid = (i) => [left[i] ?? left[0], "main", right[i] ?? right[0]].filter(Boolean).join(" ");
  const n = 1 + !!left.length + !!right.length, line = (x) => Array(n).fill(x).join(" ");
  const middle = stack ? [mid(0), mid(1)] : [mid(0)];
  const rows = [["var(--top-h)", line("top")], ...(l.bar === "top" ? [["var(--bar-h)", line("bar")]] : []), ...middle.map((m) => ["minmax(0, 1fr)", m]), ...(l.bar === "top" ? [] : [["var(--bar-h)", line("bar")]])];
  return { columns: [left[0] && width(left[0]), "minmax(0, 1fr)", right[0] && width(right[0])].filter(Boolean).join(" "), rows: rows.map((r) => r[0]).join(" "), areas: rows.map((r) => `"${r[1]}"`).join(" ") };
}

export function apply() {
  const l = now(), own = fits() && wide.matches && !same(l, PLAIN);
  app.toggleAttribute("data-own", own);
  for (const p of ["lib", "np", "bar"]) own ? (app.dataset[`${p}At`] = l[p]) : delete app.dataset[`${p}At`];
  if (!own) return ["--own-cols", "--own-rows", "--own-areas"].forEach((v) => app.style.removeProperty(v));
  const g = grid(l, app.classList.contains("np-off"));
  app.toggleAttribute("data-stacked", l.lib === l.np && l.lib !== "off" && !app.classList.contains("np-off"));
  app.style.setProperty("--own-cols", g.columns); app.style.setProperty("--own-rows", g.rows); app.style.setProperty("--own-areas", g.areas);
}
const set = (patch) => { write({ now: { ...now(), ...patch } }); apply(); paint(); };

// ---------- moving things around ----------
let bar = null;
const place = (p) => (p === "bar" ? [["top", "On top"], ["bottom", "At the bottom"]] : [["left", "On the left"], ["right", "On the right"], ["off", "Hide it"]]);
function paint() {
  if (!bar) return;
  $$(".move-me").forEach((x) => x.remove());
  const l = now();
  for (const [p, el] of [["lib", $(".lib")], ["np", $(".np")], ["bar", $(".bar")]]) {
    if (l[p] === "off") continue;
    const b = Object.assign(document.createElement("button"), { className: "move-me", innerHTML: `<b>${NAMES[p]}</b><small>Drag me, or press for choices</small>` });
    b.dataset.move = p;
    b.setAttribute("aria-haspopup", "menu");
    el.append(b);
  }
  const { saved } = read(), hidden = ["lib", "np"].filter((p) => l[p] === "off");
  bar.innerHTML = `<b>Move things around</b><div class="chips flat">${[...READY.map(([n, x]) => [n, x]), ...saved.map((s) => [s.name, s.layout])].map(([n, x], i) => `<button class="chip" data-use="${i}" aria-pressed="${same(l, x)}">${esc(n)}</button>`).join("")}</div>
    ${hidden.map((p) => `<button class="ghost small" data-back="${p}">Bring back ${NAMES[p]}</button>`).join("")}
    ${saved.some((s) => same(s.layout, l)) ? `<button class="ghost small" data-forget>Delete this layout</button>` : READY.some((r) => same(r[1], l)) ? "" : `<button class="ghost small" data-save>Save this layout</button>`}<button class="pill" data-done>Done</button>`;
}
export function start() {
  if (!wide.matches) return toast("Make the window wider first");
  if (!fits()) return toast("This design has its own layout. Pick Spotify or one of Pulsar's designs first.");
  if (bar) return;
  if (app.classList.contains("np-off")) $("#btn-np").click();  // so there's something to move
  bar = Object.assign(document.createElement("div"), { className: "move-bar" });
  bar.setAttribute("role", "region"); bar.setAttribute("aria-label", "Move things around");
  document.body.append(bar);
  document.body.classList.add("moving");
  paint();
  $("[data-done]", bar).focus();
  bar.onclick = async (e) => {
    const b = e.target.closest("button"), { saved } = read();
    if (!b) return;
    if (b.dataset.use) return set([...READY.map((r) => r[1]), ...saved.map((s) => s.layout)][b.dataset.use]);
    if (b.dataset.back) return set({ [b.dataset.back]: PLAIN[b.dataset.back] });
    if (b.dataset.done !== undefined) return stop();
    if (b.dataset.save !== undefined) { const name = (await ask({ title: "Name this layout", placeholder: "Big screen" }))?.trim(); if (name) { write({ saved: [...saved.filter((s) => s.name !== name), { name: name.slice(0, 40), layout: now() }] }); paint(); } }
    if (b.dataset.forget !== undefined && await confirmBox("Delete this layout?", "Things stay where they are now.", "Delete")) { write({ saved: saved.filter((s) => !same(s.layout, now())) }); paint(); }
  };
}
export function stop() { bar?.remove(); bar = null; document.body.classList.remove("moving"); $$(".move-me").forEach((x) => x.remove()); }

/** Where a drag would land: the outer third of the window for a panel, the nearer half for the player. */
export const spot = (p, x, y, w, h) => (p === "bar" ? (y < h / 2 ? "top" : "bottom") : x < w / 3 ? "left" : x > (w * 2) / 3 ? "right" : null);
document.addEventListener?.("pointerdown", (e) => {
  const b = e.target.closest?.(".move-me");
  if (!b || e.button) return;
  e.preventDefault();
  const p = b.dataset.move, x0 = e.clientX, y0 = e.clientY, zone = Object.assign(document.createElement("i"), { className: "drop-zone" });
  let to = null, moved = false;
  b.setPointerCapture(e.pointerId);
  const move = (ev) => {
    if (!moved && Math.hypot(ev.clientX - x0, ev.clientY - y0) < 6) return;
    if (!moved) { moved = true; document.body.append(zone); b.classList.add("held"); }
    b.style.translate = `${ev.clientX - x0}px ${ev.clientY - y0}px`;
    to = spot(p, ev.clientX, ev.clientY, innerWidth, innerHeight);
    zone.dataset.at = to ?? "";
  };
  const up = (ev) => {
    b.removeEventListener("pointermove", move);
    zone.remove(); b.classList.remove("held"); b.style.translate = "";
    if (ev.type === "pointercancel") return;
    if (moved) return void (to && set({ [p]: to }));
    menu(b);
  };
  b.addEventListener("pointermove", move);
  b.addEventListener("pointerup", up, { once: true });
  b.addEventListener("pointercancel", up, { once: true });
});
const menu = (b) => openMenu(b, [{ label: NAMES[b.dataset.move] }, ...place(b.dataset.move).map(([k, text]) => ({ text, checked: now()[b.dataset.move] === k, run: () => set({ [b.dataset.move]: k }) }))]);
document.addEventListener?.("keydown", (e) => {
  if (e.key === "Escape" && bar && !document.querySelector("dialog[open]")) return stop();
  const b = e.target.closest?.(".move-me");
  if (b && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); menu(b); }
});
globalThis.addEventListener?.("hashchange", () => stop());
wide.addEventListener?.("change", () => { stop(); apply(); });
new MutationObserver((all) => { if (all.some((m) => m.attributeName === "data-player" || m.oldValue?.includes("np-off") !== app.classList.contains("np-off"))) apply(); })
  .observe(app, { attributes: true, attributeOldValue: true, attributeFilter: ["class", "data-player", "data-nav"] });
apply();
