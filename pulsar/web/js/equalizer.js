// The equalizer's screen (Settings > Media quality) and a playlist's own equalizer. eq.js keeps the numbers.
// Two ways to set it: ten sliders, or a curve with points you drag. Headphone presets are curves too.

import { api } from "./api.js";
import { $, $$, esc, toast, attempt, openMenu } from "./ui.js";
import { BANDS, RANGE, PRESETS, TYPES, F_MIN, F_MAX, loadEq, saveEq, presetGains, matchPreset, bandLabel, listEqs, saveListEq, filterSpecs, curveDb, point } from "./eq.js";

const apple = () => /iP(hone|ad|od)/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
const fmtDb = (g) => (g > 0 ? `+${g}` : String(g));
const hz = (f) => (f >= 1000 ? `${Math.round(f / 100) / 10} kHz` : `${Math.round(f)} Hz`);

export function eqHTML() {
  const eq = loadEq(), curve = eq.mode === "curve";
  return `<section class="block" id="eq-block">
      <h2>Equalizer</h2>
      <p>${apple() ? "iPhones and iPads can't change the sound of music in a web app, so the equalizer only works when a PC or Android phone is the speaker. You can still set it up here for this device." : "Shape the sound for this device. Your PC speakers and your phone's earbuds can each have their own. It changes the music while this device is the speaker."}</p>
      <label class="switch"><input type="checkbox" id="eq-on" ${eq.on ? "checked" : ""}>Equalizer</label>
      <div class="eq-body"${eq.on ? "" : " hidden"}>
        <div class="phones"><label for="eq-phones">Your headphones</label>
          <div class="phones-now" ${eq.headphones ? "" : "hidden"}><b>${esc(eq.headphones ?? "")}</b><button class="ghost small" id="eq-nophones">Take it off</button></div>
          <input type="search" id="eq-phones" placeholder="Sony WH-1000XM4, AirPods Pro…" autocomplete="off" spellcheck="false">
          <ul class="phones-found" hidden></ul>
          <p class="setting-sub">Evens out how your exact pair sounds, from measurements by the <a href="https://github.com/jaakkopasanen/AutoEq" target="_blank" rel="noopener">AutoEq</a> project.</p></div>
        <div class="chips flat eq-mode"><button class="chip" data-eq-mode="bands" aria-pressed="${!curve}">Sliders</button><button class="chip" data-eq-mode="curve" aria-pressed="${curve}">Curve</button></div>
        <div data-eq-part="bands" ${curve ? "hidden" : ""}>
        <div class="chips eq-presets" style="padding:14px 0 6px">
          ${PRESETS.map((p) => `<button class="chip" data-eq-preset="${esc(p.id)}" aria-pressed="${eq.preset === p.id}">${esc(p.name)}</button>`).join("")}
          <button class="chip" data-eq-preset="custom" aria-pressed="${eq.preset === "custom"}" disabled>Custom</button>
        </div>
        <div class="eq-bands">
          ${BANDS.map((f, i) => `<label class="eq-band">
            <span class="eq-db">${fmtDb(eq.gains[i])}</span>
            <input type="range" min="${-RANGE}" max="${RANGE}" step="0.5" value="${eq.gains[i]}" data-band="${i}" aria-label="${bandLabel(f)} hertz">
            <span class="eq-hz">${bandLabel(f)}</span>
          </label>`).join("")}
        </div></div>
        <div data-eq-part="curve" ${curve ? "" : "hidden"}>
          <div class="eq-graph"><svg viewBox="0 0 600 240" preserveAspectRatio="none" aria-hidden="true"></svg></div>
          <p class="setting-sub">${matchMedia("(pointer: coarse)").matches ? "Add a point, then drag it where you want it." : "Double-click the line to add a point, drag it where you want it, and scroll over it to make it wider or narrower."}</p>
          <div class="eq-point"></div>
        </div>
        <div class="settings-row"><button class="ghost small" id="eq-reset">Reset to flat</button></div>
      </div>
    </section>`;
}

/** A playlist's own equalizer on this device: a row for its ••• menu. */
export const eqRow = (href) => ({ text: listEqs()[href] ? "Equalizer: its own" : "Equalizer for this playlist", icon: "i-tune", sub: () => {
  const own = listEqs()[href], usual = loadEq();
  const set = (eq, name) => () => { saveListEq(href, eq); toast(eq ? `Songs from here play with ${name} on this device` : "Songs from here use the usual equalizer again"); };
  return [
    { text: "The usual one", checked: !own, run: set(null) },
    ...PRESETS.map((p) => ({ text: p.name, checked: own?.preset === p.id && own.mode !== "curve", run: set({ preset: p.id, gains: presetGains(p.id) }, p.name) })),
    ...(usual.mode === "curve" ? [{ text: usual.headphones || "My curve as it is now", checked: own?.mode === "curve", run: set(usual, usual.headphones || "your curve") }]
      : usual.preset === "custom" ? [{ text: "What my sliders are at now", checked: own?.preset === "custom", run: set(usual, "your sliders") }] : []),
  ];
} });

const xOf = (f) => (Math.log(f / F_MIN) / Math.log(F_MAX / F_MIN)) * 100, fOf = (x) => F_MIN * (F_MAX / F_MIN) ** (x / 100);
const SPAN = 15;  // dB above and below the middle
const yOf = (db) => 50 - (db / SPAN) * 50, dbOf = (y) => ((50 - y) / 50) * SPAN;

export function wireEq(main) {
  const box = $("#eq-on", main);
  if (!box) return;
  let eq = loadEq(), at = 0;
  const sliders = $$("[data-band]", main), graph = $(".eq-graph", main), panel = $(".eq-point", main);
  const isCurve = () => eq.mode === "curve";
  const keep = (changes) => { eq = saveEq({ ...eq, ...changes }); draw(); };
  const keepCurve = (curve) => keep({ curve, headphones: null });

  function drawCurve() {
    const specs = filterSpecs({ ...eq, on: true, mode: "curve" }), pts = eq.curve ?? [];
    let line = "";
    for (let i = 0; i <= 150; i++) line += `${i ? "L" : "M"}${i * 4} ${(yOf(curveDb(specs, fOf((i / 150) * 100))) * 2.4).toFixed(1)}`;
    $("svg", graph).innerHTML = `${[-10, -5, 0, 5, 10].map((d) => `<line x1="0" x2="600" y1="${yOf(d) * 2.4}" y2="${yOf(d) * 2.4}" class="${d ? "" : "mid"}"/>`).join("")}
      ${[50, 100, 200, 500, 1000, 2000, 5000, 10000].map((f) => `<line y1="0" y2="240" x1="${xOf(f) * 6}" x2="${xOf(f) * 6}"/>`).join("")}
      <path class="under" d="${line}L600 120L0 120Z"/><path class="over" d="${line}"/>`;
    const dots = $$(".eq-dot", graph);
    pts.forEach((p, i) => {
      const b = dots[i] ?? graph.appendChild(Object.assign(document.createElement("button"), { type: "button", className: "eq-dot" }));
      b.dataset.i = i;
      b.textContent = i + 1;
      b.classList.toggle("on", i === at);
      b.setAttribute("aria-label", `Point ${i + 1}: ${fmtDb(p.gain)} dB at ${hz(p.freq)}. Arrow keys move it.`);
      Object.assign(b.style, { left: `${xOf(p.freq)}%`, top: `${yOf(p.gain)}%` });
    });
    dots.slice(pts.length).forEach((d) => d.remove());
    const p = pts[at];
    if (!panel.contains(document.activeElement)) panel.innerHTML = p ? `
      <select data-p="type" aria-label="What it moves">${Object.entries(TYPES).map(([k, n]) => `<option value="${k}" ${p.type === k ? "selected" : ""}>${n}</option>`).join("")}</select>
      <label>At <input type="number" data-p="freq" min="${F_MIN}" max="${F_MAX}" value="${p.freq}"> Hz</label>
      <label><input type="number" data-p="gain" min="${-RANGE}" max="${RANGE}" step="0.5" value="${p.gain}"> dB</label>
      ${p.type === "peaking" ? `<label>Narrow <input type="number" data-p="q" min="0.2" max="10" step="0.1" value="${p.q}"></label>` : ""}
      <button class="ghost small" data-p-off>Remove</button>${pts.length < BANDS.length ? `<button class="ghost small" data-p-add>Add a point</button>` : ""}`
      : `<button class="ghost small" data-p-add>Add a point</button>`;
  }
  const draw = () => {
    sliders.forEach((s, i) => {
      s.value = eq.gains[i];
      s.closest(".eq-band").querySelector(".eq-db").textContent = fmtDb(eq.gains[i]);
      s.style.setProperty("--fill", `${((eq.gains[i] + RANGE) / (2 * RANGE)) * 100}%`);
    });
    $$("[data-eq-preset]", main).forEach((x) => x.setAttribute("aria-pressed", String(x.dataset.eqPreset === eq.preset)));
    $$("[data-eq-mode]", main).forEach((x) => x.setAttribute("aria-pressed", String((x.dataset.eqMode === "curve") === isCurve())));
    $$("[data-eq-part]", main).forEach((x) => { x.hidden = (x.dataset.eqPart === "curve") !== isCurve(); });
    $(".phones-now", main).hidden = !eq.headphones;
    $(".phones-now b", main).textContent = eq.headphones ?? "";
    drawCurve();
  };
  box.addEventListener("change", () => {
    keep({ on: box.checked });
    $(".eq-body", main).hidden = !box.checked;
    toast(box.checked ? "Equalizer on for this device" : "Equalizer off");
  });
  $$("[data-eq-mode]", main).forEach((b) => b.addEventListener("click", () => {
    if (b.dataset.eqMode === "bands") return keep({ mode: "bands" });
    // The first time, the curve starts as what the sliders sound like now.
    keep({ mode: "curve", curve: eq.curve ?? filterSpecs({ ...eq, on: true, mode: "bands" }).filter((f) => f.gain).map((f) => ({ type: f.type, freq: f.freq, gain: f.gain, q: f.Q })) });
  }));
  $$("[data-eq-preset]", main).forEach((b) => b.addEventListener("click", () => {
    if (b.dataset.eqPreset !== "custom") keep({ preset: b.dataset.eqPreset, gains: presetGains(b.dataset.eqPreset) });
  }));
  sliders.forEach((s) => s.addEventListener("input", () => {
    const gains = eq.gains.slice();
    gains[Number(s.dataset.band)] = Number(s.value);
    keep({ gains, preset: matchPreset(gains) });
  }));
  $("#eq-reset", main).addEventListener("click", () => keep(isCurve() ? { curve: [], headphones: null } : { preset: "flat", gains: presetGains("flat") }));

  // ---- the curve ----
  const change = (i, p) => keepCurve((eq.curve ?? []).map((x, k) => (k === i ? point({ ...x, ...p }) : x)));
  const add = (freq = 1000, gain = 3) => {
    if ((eq.curve ?? []).length >= BANDS.length) return toast("Ten points is the most");
    at = (eq.curve ?? []).length;
    keepCurve([...(eq.curve ?? []), point({ freq, gain, q: 1 })]);
  };
  const spot = (e) => { const r = graph.getBoundingClientRect(); return [((e.clientX - r.left) / r.width) * 100, ((e.clientY - r.top) / r.height) * 100]; };
  graph.addEventListener("dblclick", (e) => { if (!e.target.closest(".eq-dot")) { const [x, y] = spot(e); add(fOf(x), dbOf(y)); } });
  graph.addEventListener("pointerdown", (e) => {
    const dot = e.target.closest(".eq-dot");
    if (!dot) return;
    e.preventDefault();
    dot.focus();
    dot.setPointerCapture(e.pointerId);
    at = Number(dot.dataset.i);
    drawCurve();
    const move = (m) => { const [x, y] = spot(m); change(at, { freq: fOf(Math.max(0, Math.min(100, x))), gain: Math.abs(dbOf(y)) < 0.4 ? 0 : dbOf(y) }); };
    dot.addEventListener("pointermove", move);
    const end = () => dot.removeEventListener("pointermove", move);
    dot.addEventListener("pointerup", end, { once: true });
    dot.addEventListener("pointercancel", end, { once: true });
  });
  graph.addEventListener("wheel", (e) => {
    const dot = e.target.closest(".eq-dot");
    if (!dot) return;
    e.preventDefault();
    at = Number(dot.dataset.i);
    change(at, { q: eq.curve[at].q * (e.deltaY > 0 ? 0.88 : 1.14) });
  }, { passive: false });
  graph.addEventListener("keydown", (e) => {
    const dot = e.target.closest(".eq-dot"), p = dot && eq.curve[Number(dot.dataset.i)];
    if (!p) return;
    const by = { ArrowUp: { gain: p.gain + 0.5 }, ArrowDown: { gain: p.gain - 0.5 }, ArrowRight: { freq: p.freq * 1.06 }, ArrowLeft: { freq: p.freq / 1.06 } }[e.key];
    if (!by && e.key !== "Delete") return;
    e.preventDefault();
    e.stopPropagation();
    at = Number(dot.dataset.i);
    by ? change(at, by) : keepCurve(eq.curve.filter((_, i) => i !== at));
  });
  panel.addEventListener("change", (e) => {
    const k = e.target.dataset.p;
    if (!k) return;
    change(at, { [k]: k === "type" ? e.target.value : Number(e.target.value) });
    if (k === "type") { e.target.blur(); drawCurve(); }
  });
  panel.addEventListener("focusout", () => setTimeout(() => panel.isConnected && !panel.contains(document.activeElement) && drawCurve(), 0));
  panel.addEventListener("click", (e) => {
    if (e.target.closest("[data-p-add]")) { document.activeElement?.blur(); add([80, 250, 1000, 3000, 8000][(eq.curve ?? []).length % 5]); }
    if (e.target.closest("[data-p-off]")) { document.activeElement?.blur(); const i = at; at = 0; keepCurve(eq.curve.filter((_, k) => k !== i)); }
  });

  // ---- headphones ----
  const find = $("#eq-phones", main), found = $(".phones-found", main);
  let timer, hits = [];
  find.addEventListener("input", () => {
    clearTimeout(timer);
    if (find.value.trim().length < 2) { found.hidden = true; return; }
    timer = setTimeout(async () => {
      const q = find.value, r = await attempt(() => api(`/api/headphones?q=${encodeURIComponent(q)}`));
      if (!r || find.value !== q || !find.isConnected) return;
      hits = r.found;
      found.hidden = false;
      found.innerHTML = hits.length ? hits.map((h, i) => `<li><button data-h="${i}"><b>${esc(h.name)}</b><small>Measured by ${esc(h.by)}${h.rig ? ` on ${esc(h.rig)}` : ""}</small></button></li>`).join("") : `<li class="empty">Nobody has measured those yet. Try a shorter name.</li>`;
    }, 300);
  });
  found.addEventListener("click", async (e) => {
    const h = hits[e.target.closest("[data-h]")?.dataset.h];
    const r = h && await attempt(() => api(`/api/headphones/preset?path=${encodeURIComponent(h.path)}`));
    if (!r) return;
    find.value = "";
    found.hidden = true;
    at = 0;
    box.checked = true;
    keep({ on: true, mode: "curve", curve: r.bands, headphones: r.name });
    toast(`Tuned for ${r.name}`);
  });
  $("#eq-nophones", main).addEventListener("click", () => keep({ curve: [], headphones: null, mode: "bands" }));
  draw();
}
