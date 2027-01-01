// Home in your order (Arrange Home): which rows come first, and the ones you don't want to see. Each device has its own.

import { $, $$, esc, openDialog } from "./ui.js";

const KEY = "pulsar.home";
const kept = () => { try { return { order: [], hide: [], ...JSON.parse(localStorage.getItem(KEY) || "{}") }; } catch { return { order: [], hide: [] }; } };
const NAMES = { flow: "Flow", tiles: "Shortcuts", "dj-card": "DJ", goals: "Your goals", line: "A line you love", today: "Album of the day", "made-for-you": "Made for you", unfinished: "Finish the album" };
const FIXED = ".moods, .greeting-row, .home-chips";

/** What a row on Home is called: its id, its class, or its title for the ones YouTube Music makes up. */
export function keyOf(el) {
  if (el.id) return el.id;
  const named = [...el.classList].find((c) => NAMES[c]);
  const h = $(".shelf-title", el);
  return named ?? (h ? (h.firstChild?.textContent ?? h.textContent).trim() : null);
}
/** Your order, with rows you haven't placed staying right after the one they come after. */
export function arranged(keys, order) {
  const out = order.filter((k) => keys.includes(k));
  keys.forEach((k, i) => { if (!out.includes(k)) { const before = keys.slice(0, i).reverse().find((x) => out.includes(x)); out.splice(before ? out.indexOf(before) + 1 : 0, 0, k); } });
  return out;
}
const rows = (page) => [...page.children].filter((el) => !el.matches(FIXED) && keyOf(el));

export function arrange(main) {
  const page = $(".page", main), { order, hide } = kept();
  if (!page) return;
  const all = rows(page), by = new Map(all.map((el) => [keyOf(el), el]));
  if (order.length && all.length) {
    const spot = document.createComment("");
    all[0].before(spot);
    arranged([...by.keys()], order).forEach((k) => spot.before(by.get(k)));
    spot.remove();
  }
  for (const [k, el] of by) el.classList.toggle("home-hidden", hide.includes(k));
}

/** again: draws Home from scratch. */
export function dialog(main, again) {
  const page = $(".page", main), d = openDialog("home-dialog", "sift-dialog"), was = kept();
  let keys = rows(page).map(keyOf), hide = new Set(was.hide), held = null;
  const draw = () => {
    $(".arrange", d).innerHTML = keys.map((k, i) => `<li data-k="${esc(k)}" class="${hide.has(k) ? "off" : ""}"><span class="grip" aria-hidden="true"></span><label><input type="checkbox"${hide.has(k) ? "" : " checked"}>${esc(NAMES[k] ?? k)}</label>
      <button type="button" class="icon-btn" data-by="-1" aria-label="Move ${esc(NAMES[k] ?? k)} up"${i ? "" : " disabled"}><svg><use href="#i-chev-down"/></svg></button><button type="button" class="icon-btn" data-by="1" aria-label="Move ${esc(NAMES[k] ?? k)} down"${i < keys.length - 1 ? "" : " disabled"}><svg><use href="#i-chev-down"/></svg></button></li>`).join("");
  };
  d.innerHTML = `<form method="dialog"><h2>Arrange Home</h2><p class="page-sub">Drag the rows into your order. Untick the ones you never use.</p><ol class="arrange"></ol>
    <div class="dialog-actions"><button type="button" class="ghost" data-reset>Start over</button><button class="pill">Save</button></div></form>`;
  draw();
  d.onclick = (e) => {
    const b = e.target.closest("button"), k = e.target.closest("li")?.dataset.k;
    if (b?.dataset.by) { const i = keys.indexOf(k), j = i + Number(b.dataset.by); [keys[i], keys[j]] = [keys[j], keys[i]]; draw(); $(`li:nth-child(${j + 1}) [data-by="${b.dataset.by}"]`, d)?.focus(); }
    if (b?.dataset.reset !== undefined) { localStorage.removeItem(KEY); d.close(); again(); }
  };
  d.onchange = (e) => { const li = e.target.closest("li"); e.target.checked ? hide.delete(li.dataset.k) : hide.add(li.dataset.k); li.classList.toggle("off", !e.target.checked); };
  const list = $(".arrange", d);
  list.onpointerdown = (e) => {
    const li = e.target.closest("li");
    if (!li || !e.target.closest(".grip")) return;
    e.preventDefault();
    held = li;
    li.classList.add("held");
    list.setPointerCapture(e.pointerId);
  };
  list.onpointermove = (e) => {
    if (!held) return;
    const to = $$("li", list).find((x) => { const r = x.getBoundingClientRect(); return x !== held && e.clientY > r.top && e.clientY < r.bottom; });
    if (!to) return;
    const r = to.getBoundingClientRect(), after = to.compareDocumentPosition(held) & Node.DOCUMENT_POSITION_PRECEDING;
    if (after ? e.clientY > r.top + r.height / 2 : e.clientY < r.top + r.height / 2) after ? to.after(held) : to.before(held);
  };
  list.onpointerup = list.onpointercancel = () => { if (!held) return; held.classList.remove("held"); held = null; keys = $$("li", list).map((x) => x.dataset.k); draw(); };
  $("form", d).onsubmit = () => {
    const gone = was.hide.filter((k) => !keys.includes(k));  // rows that aren't there today keep their place and their tick
    try { localStorage.setItem(KEY, JSON.stringify({ order: arranged([...new Set([...keys, ...was.order])], keys), hide: [...hide, ...gone] })); } catch { /* private window */ }
    arrange(main);
  };
  d.showModal();
}
