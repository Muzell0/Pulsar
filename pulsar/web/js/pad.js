// Your phone as a trackpad (#/pad): swipe to move around Pulsar on the TV or PC, tap to pick (routes/out.py).

import { api, post } from "./api.js";
import { $, esc } from "./ui.js";

const STEP = 46;  // how far a finger goes for one move
export async function page(main, alive, onLeave) {
  let screens = (await api("/api/pad")).screens, to = null;
  if (!alive()) return;
  try { to = localStorage.getItem("pulsar.pad"); } catch {}
  const pick = () => { if (!screens.some((s) => s.name === to)) to = (screens.find((s) => /tv/i.test(s.name)) ?? screens.find((s) => s.sound) ?? screens[0])?.name ?? null; };
  const screen = () => screens.find((s) => s.name === to);
  let queue = Promise.resolve(), waiting = 0;
  const send = (what, more = {}) => {
    const s = screen();
    if (!s || waiting > 4) return;  // a slow connection drops moves instead of replaying them late
    waiting++;
    queue = queue.then(() => post("/api/pad", { to: s.id, do: what, ...more })).catch(() => look()).finally(() => { waiting--; });
    navigator.vibrate?.(what === "ok" ? 14 : 6);
  };
  const look = async () => { screens = (await api("/api/pad").catch(() => ({ screens: [] }))).screens; if (alive()) { const was = to; pick(); if (was !== to || !screen()) draw(); else chips(); } };
  const timer = setInterval(look, 8000);
  onLeave(() => clearInterval(timer));
  const chips = () => { $(".pad-to", main).innerHTML = screens.length > 1 ? screens.map((s) => `<button class="chip" data-to="${esc(s.name)}" aria-pressed="${s.name === to}">${esc(s.name)}</button>`).join("") : `<span class="page-sub">${esc(to ?? "")}</span>`; };
  const icon = (i) => `<svg><use href="#${i}"/></svg>`;
  const draw = () => {
    pick();
    if (!screen()) { main.innerHTML = `<div class="page"><h1 class="page-title">Trackpad</h1><p class="empty">Open Pulsar on your PC or TV and it shows up here.</p></div>`; return; }
    main.innerHTML = `<div class="page pad-page"><h1 class="page-title">Trackpad</h1><div class="chips flat pad-to"></div>
      <div class="pad-area" tabindex="0" role="application" aria-label="Swipe to move, tap to pick. Arrow keys and Enter work too."><p>Swipe to move<br>Tap to pick<br>Two fingers scroll</p><i></i></div>
      <div class="pad-keys"><button class="round-btn" data-do="back" aria-label="Back">${icon("i-chev-left")}</button><button class="round-btn" data-do="home" aria-label="Home">${icon("i-home")}</button><button class="round-btn" data-do="search" aria-label="Search">${icon("i-search")}</button><button class="round-btn" data-do="full" aria-label="Full screen">${icon("i-full")}</button></div>
      <form class="pad-type"><input type="search" placeholder="Type on that screen" aria-label="Type on that screen" autocomplete="off" enterkeyhint="go"></form></div>`;
    chips();
    wire($(".pad-area", main));
    $("form", main).onsubmit = (e) => { e.preventDefault(); send("enter"); $("input", main).blur(); };
    let later;
    $("input", main).oninput = (e) => { clearTimeout(later); later = setTimeout(() => send("text", { text: e.target.value.slice(0, 200) }), 220); };
  };
  main.onclick = (e) => {
    const b = e.target.closest("button");
    if (b?.dataset.do) send(b.dataset.do);
    if (b?.dataset.to) { to = b.dataset.to; try { localStorage.setItem("pulsar.pad", to); } catch {} chips(); }
  };
  function wire(el) {
    const down = new Map(), dot = $("i", el);
    let moved = 0, two = false, from = null, began = 0;
    el.onpointerdown = (e) => {
      e.preventDefault(); el.setPointerCapture(e.pointerId);
      down.set(e.pointerId, { x: e.clientX, y: e.clientY });
      if (down.size === 1) { from = { x: e.clientX, y: e.clientY }; moved = 0; two = false; began = e.timeStamp; } else two = true;
      el.classList.add("on");
    };
    el.onpointermove = (e) => {
      const p = down.get(e.pointerId);
      if (!p) return;
      const r = el.getBoundingClientRect();
      dot.style.translate = `${e.clientX - r.x}px ${e.clientY - r.y}px`;
      if (two) { const by = p.y - e.clientY; if (Math.abs(by) > 16) { send("scroll", { by: Math.round(by * 3) }); p.x = e.clientX; p.y = e.clientY; moved++; } return; }
      const dx = e.clientX - from.x, dy = e.clientY - from.y;
      if (Math.max(Math.abs(dx), Math.abs(dy)) < STEP) return;
      send(Math.abs(dx) > Math.abs(dy) ? (dx > 0 ? "right" : "left") : dy > 0 ? "down" : "up");
      from = { x: e.clientX, y: e.clientY }; moved++;
    };
    el.onpointerup = el.onpointercancel = (e) => {
      if (!down.delete(e.pointerId) || down.size) return;
      el.classList.remove("on");
      if (e.type === "pointerup" && !moved && !two && e.timeStamp - began < 400) send("ok");
    };
    el.onkeydown = (e) => { const k = { ArrowUp: "up", ArrowDown: "down", ArrowLeft: "left", ArrowRight: "right", Enter: "ok", " ": "ok", Backspace: "back" }[e.key]; if (k) { e.preventDefault(); e.stopPropagation(); send(k); } };
  }
  draw();
}
