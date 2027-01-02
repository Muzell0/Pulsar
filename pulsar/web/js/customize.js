// Settings > Customize: finishes, designs, colors, background, motion, text, layout, lyrics,
// Spicetify themes, and sending a look to someone. What you pick is for this device; themes you save
// are kept in Pulsar so every device can use them (see theme.js and pulsar/themes.py).

import { api, post } from "./api.js";
import * as dress from "./dress.js";
import { $, $$, esc, toast, attempt, ask, confirmBox, openMenu, copyText } from "./ui.js";
import {
  THEMES, ACCENTS, FONTS, ART, COLOR_FIELDS, FINISHES, OPTIONS, SWITCHES, PARTS, SLIDERS, LOOK_CODE, canResize,
  look, setLook, resetLook, useFinish, currentFinish, lookNumber, lookSwitch, lookCode, readLook, applyTheme, themeOf, savedThemes, rememberThemes, palette, shareCode, motion,
} from "./theme.js";
import * as ambient from "./ambient.js";
import * as layout from "./layout.js";
import { fromPicture } from "./worlds.js";
import { bigAfter, idleMinutes, setBig, setIdle, wall } from "./calm.js";

const CONTRAST = SWITCHES.find((s) => s[0] === "contrast"), PERCENT = SWITCHES.find((s) => s[0] === "percent");

const hexOf = (v) => (/^#[0-9a-f]{6}$/i.test(v) ? v.toLowerCase() : null);

/** A theme's colors filled in to the full set the editor shows. */
function fullColors(colors) {
  const v = palette(colors).vars;
  return Object.fromEntries(COLOR_FIELDS.map(([k]) => [k, hexOf(colors[k]) || hexOf(v[`--${k}`]) || "#000000"]));
}

function cardHTML(t, picked, extra = "") {
  const c = fullColors(t.colors);
  return `<div class="theme-card${picked ? " on" : ""}" ${extra}>
    <button class="theme-pick" aria-pressed="${picked}">
      <div class="preview" style="background:${c.night}"><i style="background:${c.deep}"></i><i style="background:${c.beam}"></i><i style="background:${c.star}"></i><i style="background:${c.heart}"></i></div>
      <b>${esc(t.name)}</b>${t.hint ? `<small>${esc(t.hint)}</small>` : ""}</button>
    ${t.app ? `<button class="theme-look only-phone" data-preview aria-label="Preview ${esc(t.name)}">Preview</button>` : ""}
    ${t.mine ? `<button class="theme-more icon-btn" aria-label="More for ${esc(t.name)}"><svg><use href="#i-more"/></svg></button>` : ""}
  </div>`;
}

const chipsHTML = (key, options, current) => `<div class="chips flat">${options.map((o) => (Array.isArray(o) ? o : [o.id, o.name])).map(([id, name]) =>
  `<button class="chip" data-look="${key}" data-val="${esc(id)}" aria-pressed="${current === id}">${esc(name)}</button>`).join("")}</div>`;
const pick = (l, key, label) => `<p class="label">${label}</p>${chipsHTML(key, OPTIONS[key], l[key])}`;

const shown = (key, v) => (SLIDERS[key][4] === "x" ? `${Number(v).toFixed(1)}×` : `${v}%`);
function slideHTML(key, label) {
  const [lo, hi, step, start] = SLIDERS[key], v = lookNumber(key);
  return `<div class="slide" data-slide="${key}"><b id="sl-${key}">${label}</b>
    <input type="range" min="${lo}" max="${hi}" step="${step}" value="${v}" aria-labelledby="sl-${key}">
    <output>${shown(key, v)}</output><button${v === start ? " disabled" : ""}>Reset</button></div>`;
}

const JUMPS = [["finish", "Finishes"], ["apps", "Designs"], ["colors", "Colors"], ["back", "Background"], ["motion", "Motion"], ["text", "Text and shapes"], ["layout", "Layout"], ["auto", "By itself"], ["extras", "Extras"], ["words", "Lyrics"], ["send", "Send a look"], ["more", "More themes"]];

export async function page(main, alive, tabsHTML, head = "") {
  const mine = await api("/api/themes").then((r) => r.themes).catch(() => savedThemes());
  if (!alive()) return;
  rememberThemes(mine);
  const l = look();
  main.innerHTML = `<div class="page customize">${head}
    <h1 class="page-title">Settings</h1>
    ${tabsHTML}
    <nav class="jump" aria-label="Customize">${JUMPS.map(([id, name]) => `<button data-jump="${id}">${name}</button>`).join("")}</nav>
    <section class="block" id="c-finish">
      <h2>Finishes</h2>
      <p>A whole feel in one click, on top of the design you use. Then change anything below. It all happens live and only on this device.</p>
      <div class="finishes">${FINISHES.map((f) => `<button class="finish" data-finish="${f.id}"><span class="swatch-art" data-f="${f.id}"></span><b>${esc(f.name)}</b><small>${esc(f.hint)}</small></button>`).join("")}</div>
      <div class="settings-row" style="margin-top:16px">
        <button class="ghost" id="surprise">Surprise me</button>
        <button class="ghost" id="reset-look">Back to the default look</button>
      </div>
    </section>
    <section class="block" id="c-apps">
      <h2>Look like another app</h2>
      <p>Changes the layout, not just the colors. Your phone and PC can each have their own. Rest the mouse on one to see your own Home in it. The paint button at the top right switches between them from any page.</p>
      <div class="themes" id="app-grid"></div>
    </section>
    <section class="block" id="c-colors">
      <h2>Color themes</h2>
      <p>Themes you make or download show up on every device.</p>
      <div class="themes" id="theme-grid"></div>
      <div class="settings-row">
        <button class="ghost" id="edit-colors">Edit colors</button>
        <button class="ghost" id="from-picture">Design from a picture</button>
        <button class="ghost" id="share-theme">Share this theme</button>
      </div>
      <div id="editor" hidden></div>
      <p class="label">Accent color</p>
      <p>Buttons, the progress bar and anything that's on. With ♪ it follows the cover of the song that's playing.</p>
      <div class="swatches">${ACCENTS.map((a) => `<button class="swatch${a.id === "song" ? " song" : a.id ? "" : " auto"}" data-accent="${a.id}" title="${esc(a.name)}" aria-label="${esc(a.name)}" aria-pressed="${l.accent === a.id}" ${a.id.startsWith("#") ? `style="background:${a.id}"` : ""}></button>`).join("")}
        <label class="swatch pick${l.accent && !ACCENTS.some((a) => a.id === l.accent) ? " on" : ""}" title="Any color" aria-label="Any color"${l.accent.startsWith("#") ? ` style="background:${l.accent}"` : ""}><input type="color" id="accent-pick" value="${l.accent.startsWith("#") ? l.accent : "#1ed760"}"></label></div>
    </section>
    <section class="block" id="c-back">
      <h2>Background and light</h2>
      <p>What's behind the panels. Album cover uses the song that's playing; Aurora drifts in your theme's colors. Your picture is the one you made a design from.</p>
      ${pick(l, "backdrop", "Background")}
      <div id="c-shore">${pick(l, "shore", "Time at the seaside")}<div class="settings-row" style="margin-top: 12px"><button class="ghost" data-sea-sounds>Add sea sounds</button></div></div>
      ${slideHTML("glass", "See-through panels")}
      ${slideHTML("glow", "Glow")}
      ${pick(l, "hero", "Top of playlists and albums")}
    </section>
    <section class="block" id="c-motion">
      <h2>Motion</h2>
      <p>Automatic follows this device's own reduce motion setting. Calm only fades. Off is the lightest on an old PC.</p>
      ${pick(l, "motion", "Animations")}
      ${slideHTML("speed", "Speed")}
      ${pick(l, "heart", "When you like a song")}
      <p class="label">Big cover while a song plays and nobody touches Pulsar</p><div class="chips flat">${[[0, "Off"], [15, "After 15 sec"], [60, "After 1 min"], [300, "After 5 min"]].map(([n, t]) => `<button class="chip" data-big="${n}" aria-pressed="${bigAfter() === n}">${t}</button>`).join("")}</div>
      <p class="setting-sub">Click anywhere to go back. F opens it any time.</p>
      ${slideHTML("dim", "Dim around the big cover")}
      <p class="label">Wall of covers when nobody touches Pulsar</p><div class="chips flat">${[[0, "Off"], [2, "After 2 min"], [5, "After 5 min"], [15, "After 15 min"]].map(([m, t]) => `<button class="chip" data-idle="${m}" aria-pressed="${idleMinutes() === m}">${t}</button>`).join("")}<button class="chip" data-wall>Show it now</button></div>
      ${SWITCHES.filter(([id]) => id !== "contrast" && id !== "percent").map(([id, name, hint]) => `<label class="switch"><input type="checkbox" data-switch="${id}" ${lookSwitch(id, l) ? "checked" : ""}>${name}</label><p class="setting-sub">${hint}</p>`).join("")}
    </section>
    <section class="block" id="c-text">
      <h2>Text and shapes</h2>
      <p class="label">Font</p>${chipsHTML("font", FONTS, l.font)}
      <label class="switch"><input type="checkbox" data-switch="contrast" ${document.documentElement.dataset.contrast ? "checked" : ""}>${CONTRAST[1]}</label><p class="setting-sub">${CONTRAST[2]} Follows your device until you choose.</p>
      ${slideHTML("round", "Round corners")}
      ${canResize() ? slideHTML("size", "Size of everything") : ""}
      ${pick(l, "covers", "Covers")}
      <p class="label">Cover in Now playing</p>${chipsHTML("art", ART, l.art)}
    </section>
    <section class="block" id="c-layout">
      <h2>Layout</h2>
      <div class="settings-row" id="own-layout"><button class="ghost" data-own-layout>Move things around</button><span class="setting-sub">Drag Your Library, Now playing and the player where you want them. Save layouts by name.</span></div>
      ${pick(l, "density", "Lists")}
      ${pick(l, "cards", "Size of cards")}
      ${pick(l, "bar", "Player at the bottom")}
      ${pick(l, "seek", "Progress and volume lines")}
      <p class="label">Show</p>
      <div class="chips flat">${PARTS.map(([id, name]) => `<button class="chip" data-part="${id}" aria-pressed="${!l.hide.includes(id)}">${name}</button>`).join("")}</div>
      <label class="switch"><input type="checkbox" data-switch="percent" ${lookSwitch("percent", l) ? "checked" : ""}>${PERCENT[1]}</label><p class="setting-sub">${PERCENT[2]}</p>
    </section>
    ${dress.settingsHTML()}
    <section class="block" id="c-words">
      <h2>Lyrics</h2>
      <p>Focus blurs every line but the one being sung.</p>
      ${pick(l, "lyrics", "Style")}
      ${slideHTML("words", "Text size")}
    </section>
    <section class="block" id="c-send">
      <h2>Send a look</h2>
      <p>Copy everything you picked on this page as a code. Paste it on your phone, or send it to a friend with Pulsar.</p>
      <div class="settings-row"><a class="pill" href="#/looks">Look gallery</a><button class="ghost" id="copy-look">Copy my look</button><button class="ghost" id="paste-look">Use a code</button></div>
    </section>
    <section class="block" id="c-more">
      <h2>Get themes</h2>
      <p>Color schemes the Spicetify community made for Spotify. Pulsar takes their colors; click one to use it. They come from GitHub (spicetify/spicetify-themes).</p>
      <div id="gallery"><button class="pill" id="gallery-load">Browse themes</button></div>
    </section>
    <section class="block">
      <h2>Import a theme</h2>
      <p>Paste a Spicetify <b>color.ini</b>, a Pulsar share code, or a GitHub link to a color.ini. Or drop the file.</p>
      <textarea id="import-text" spellcheck="false" placeholder="[Ocean]&#10;main = 0f111a&#10;text = ffffff&#10;button = ff4151"></textarea>
      <div class="settings-row">
        <button class="pill" id="import-go">Import</button>
        <label class="ghost">Choose a file<input type="file" id="import-file" accept=".ini,.txt,.json" hidden></label>
      </div>
      <div id="import-result"></div>
    </section>
  </div>`;

  markFinish(main);
  drawGrid(main);
  wire(main, alive);
}

function markFinish(main) {
  const on = currentFinish()?.id;
  $("[data-sea-sounds]", main).onclick = () => ambient.open();
  $$("[data-big]", main).forEach((b) => { b.onclick = () => { setBig(Number(b.dataset.big)); $$("[data-big]", main).forEach((x) => x.setAttribute("aria-pressed", String(x === b))); }; });
  $$("[data-idle]", main).forEach((b) => { b.onclick = () => { setIdle(Number(b.dataset.idle)); $$("[data-idle]", main).forEach((x) => x.setAttribute("aria-pressed", String(x === b))); }; });
  $("[data-wall]", main).onclick = wall;
  $$("[data-finish]", main).forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.finish === on)));
  // see-through panels need something behind them
  const glass = $('[data-slide="glass"]', main);
  if (glass) glass.hidden = !document.documentElement.dataset.backdrop;
  const sea = $("#c-shore", main);
  if (sea) sea.hidden = document.documentElement.dataset.backdrop !== "shore";
}

/** A mix that still goes together: colors from one of the themes, one background, one font. */
function surprise() {
  const any = (list) => list[Math.floor(Math.random() * list.length)];
  const id = (key) => any(OPTIONS[key])[0];
  const num = (key) => { const [lo, hi, step] = SLIDERS[key]; return Number((lo + Math.round(Math.random() * ((hi - lo) / step)) * step).toFixed(1)); };
  setLook({
    accent: any(ACCENTS).id, font: any(FONTS).id, art: any(ART).id, corners: "", round: num("round"), glow: num("glow"), glass: any([25, 40, 55]),
    backdrop: any(["plain", "cover", "cover", "aurora"]), hero: id("hero"), covers: any(["", "", "rounded", "square"]), density: id("density"),
    cards: id("cards"), bar: id("bar"), seek: id("seek"), lyrics: id("lyrics"), beat: Math.random() < 0.5,
  });
}

function drawGrid(main) {
  const current = look().theme;
  const all = [...THEMES.filter((t) => !t.app), ...savedThemes().map((t) => ({ id: `mine:${t.id}`, name: t.name, colors: t.colors, mine: t }))];
  const draw = (list) => list.map((t) => cardHTML(t, t.id === current, `data-id="${esc(t.id)}"`)).join("");
  $("#app-grid", main).innerHTML = draw(THEMES.filter((t) => t.app));
  $("#theme-grid", main).innerHTML = draw(all);
  $("#share-theme", main).disabled = !themeOf().mine;
}

async function refreshThemes(main) {
  const r = await attempt(() => api("/api/themes"));
  if (r) rememberThemes(r.themes);
  drawGrid(main);
}

async function saveAndUse(main, theme, { quiet = false } = {}) {
  const before = look().theme;
  const known = theme.source && savedThemes().find((t) => t.source === theme.source);
  const saved = known || (await attempt(() => post("/api/themes", theme)));
  if (!saved) return null;
  if (!known) rememberThemes([...savedThemes(), saved]);
  setLook({ theme: `mine:${saved.id}`, accent: "" });
  drawGrid(main);
  if (!quiet) toast(`Using ${saved.name}`, {
    action: "Undo",
    run: async () => {
      setLook({ theme: before });
      if (!known) await attempt(() => api(`/api/themes/${saved.id}`, { method: "DELETE" }));
      refreshThemes(main);
    },
  });
  return saved;
}

function wire(main, alive) {
  dress.wireSettings(main, alive, () => {});
  dress.previews($("#app-grid", main));
  dress.previews($("#theme-grid", main));
  // picking a theme
  $$("#app-grid, #theme-grid", main).forEach((grid) => grid.addEventListener("click", (e) => {
    const card = e.target.closest(".theme-card");
    if (!card) return;
    if (e.target.closest(".theme-more")) return themeMenu(main, card, e.target.closest(".theme-more"));
    setLook({ theme: card.dataset.id });
    closeEditor(main);
    drawGrid(main);
  }));
  $("#edit-colors", main).addEventListener("click", () => openEditor(main));
  $("#share-theme", main).addEventListener("click", () => share(themeOf().mine));

  // a whole look at once: draw the page again where you were
  const redraw = async () => {
    const at = main.scrollTop;
    closeEditor(main);
    await page(main, alive, $(".seg", main)?.outerHTML ?? "", $(".sub-head", main)?.outerHTML ?? "");
    main.scrollTop = at;
  };
  const whole = (change, say) => {
    const before = look();
    change();
    redraw();
    toast(say, { action: "Undo", run: () => { setLook(before); if (alive()) redraw(); } });
  };
  $("[data-own-layout]", main).addEventListener("click", layout.start);
  $("#reset-look", main).addEventListener("click", () => whole(resetLook, "Back to the default look"));
  $(".finishes", main).addEventListener("click", (e) => {
    const f = FINISHES.find((x) => x.id === e.target.closest("[data-finish]")?.dataset.finish);
    if (f) whole(() => useFinish(f), `Finish: ${f.name}`);
  });
  $("#surprise", main).addEventListener("click", () => whole(surprise, "A look nobody else has"));
  $("#from-picture", main).addEventListener("click", () => fromPicture(() => refreshThemes(main)));
  $("#copy-look", main).addEventListener("click", () => copyText(lookCode(), "Look copied. Paste it with Use a code on any Pulsar."));
  $("#paste-look", main).addEventListener("click", async () => {
    const code = await ask({ title: "Use a look", text: "Paste the code. Your own look can be put back with Undo.", placeholder: LOOK_CODE + "…", ok: "Use it" });
    if (!code) return;
    const got = code.startsWith(LOOK_CODE) ? readLook(code) : null;
    if (!got) return toast("That isn't a look code");
    if (got.mine) {  // made with someone's own theme: it's saved with yours
      const saved = await attempt(() => post("/api/themes", { name: got.mine.name, base: got.mine.base, colors: got.mine.colors, source: "custom" }));
      if (!saved) return;
      rememberThemes([...savedThemes(), saved]);
      got.look.theme = `mine:${saved.id}`;
    }
    whole(() => setLook({ ...got.look, size: look().size }), "Using that look");
  });
  $(".jump", main).addEventListener("click", (e) => {
    const id = e.target.closest("[data-jump]")?.dataset.jump;
    if (id) $(`#c-${id}`, main).scrollIntoView({ behavior: motion() === "full" ? "smooth" : "auto", block: "start" });
  });

  // accent
  const pick = $("#accent-pick", main);
  $$("[data-accent]", main).forEach((b) => b.addEventListener("click", () => {
    setLook({ accent: b.dataset.accent });
    $$("[data-accent]", main).forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    markFinish(main);
    pick.parentElement.classList.remove("on");
  }));
  pick.addEventListener("input", () => {
    setLook({ accent: pick.value });
    pick.parentElement.style.background = pick.value;
    pick.parentElement.classList.add("on");
    $$("[data-accent]", main).forEach((x) => x.setAttribute("aria-pressed", "false"));
  });

  // sliders: live while you drag, except the size of everything (it would move under the mouse)
  $$(".slide", main).forEach((row) => {
    const key = row.dataset.slide, input = $("input", row), reset = $("button", row);
    const [lo, hi, , start] = SLIDERS[key];
    const draw = () => {
      const v = Number(input.value);
      input.style.setProperty("--fill", `${((v - lo) / (hi - lo)) * 100}%`);
      $("output", row).textContent = shown(key, v);
      reset.disabled = v === start;
    };
    const save = () => {
      const v = Number(input.value);
      setLook(key === "size" ? { size: v === start ? "" : String(v) } : key === "round" ? { round: v === start ? null : v, corners: "" } : { [key]: v === start ? null : v });
      markFinish(main);
    };
    input.addEventListener("input", () => { draw(); if (key !== "size") save(); });
    input.addEventListener("change", save);
    reset.addEventListener("click", () => { input.value = start; draw(); save(); });
    draw();
  });
  $$("[data-switch]", main).forEach((c) => c.addEventListener("change", () => { setLook({ [c.dataset.switch]: c.checked }); markFinish(main); }));
  $$("[data-part]", main).forEach((b) => b.addEventListener("click", () => {
    const hide = new Set(look().hide), id = b.dataset.part;
    hide.has(id) ? hide.delete(id) : hide.add(id);
    setLook({ hide: PARTS.map(([x]) => x).filter((x) => hide.has(x)) });
    b.setAttribute("aria-pressed", String(!hide.has(id)));
    markFinish(main);
  }));

  // everything that's one of a few
  $$("[data-look]", main).forEach((b) => b.addEventListener("click", () => {
    setLook({ [b.dataset.look]: b.dataset.val });
    $$(`[data-look="${b.dataset.look}"]`, main).forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    markFinish(main);
  }));

  // Spicetify's gallery
  $("#gallery-load", main).addEventListener("click", () => loadGallery(main, alive));

  // import
  const go = async (text, url = "") => {
    const out = $("#import-result", main);
    out.innerHTML = `<p>Reading…</p>`;
    const r = await attempt(() => post("/api/themes/import", url ? { url } : { text }));
    if (!alive()) return;
    if (!r) { out.innerHTML = ""; return; }
    if (r.themes.length === 1) {
      out.innerHTML = "";
      await saveAndUse(main, r.themes[0]);
      return;
    }
    out.innerHTML = `<p>${r.themes.length} color schemes in there. Click one to use it.</p>
      <div class="themes">${r.themes.map((t, i) => cardHTML(t, false, `data-i="${i}"`)).join("")}</div>
      <button class="ghost" id="import-all">Save them all</button>`;
    $$(".theme-card", out).forEach((c) => c.addEventListener("click", () => saveAndUse(main, r.themes[Number(c.dataset.i)])));
    $("#import-all", out).addEventListener("click", async () => {
      for (const t of r.themes) await attempt(() => post("/api/themes", t));
      out.innerHTML = "";
      toast(`Saved ${r.themes.length} themes`);
      refreshThemes(main);
    });
  };
  $("#import-go", main).addEventListener("click", () => {
    const text = $("#import-text", main).value.trim();
    if (!text) return toast("Paste a theme first");
    /^https?:\/\//.test(text) && !text.includes("\n") ? go("", text) : go(text);
  });
  const readFile = async (file) => { if (file) go(await file.text()); };
  $("#import-file", main).addEventListener("change", (e) => readFile(e.target.files[0]));
  const area = $("#import-text", main);
  area.addEventListener("dragover", (e) => e.preventDefault());
  area.addEventListener("drop", (e) => { e.preventDefault(); readFile(e.dataTransfer.files[0]); });
}

function themeMenu(main, card, anchor) {
  const t = savedThemes().find((x) => `mine:${x.id}` === card.dataset.id);
  if (!t) return;
  openMenu(anchor, [
    { text: "Edit colors", run: () => { setLook({ theme: card.dataset.id }); drawGrid(main); openEditor(main); } },
    { text: "Rename", run: async () => {
      const name = await ask({ title: "Rename theme", value: t.name });
      if (name && (await attempt(() => post("/api/themes", { ...t, name })))) refreshThemes(main);
    } },
    { text: "Share", run: () => share(t) },
    { sep: true },
    { text: "Delete", run: async () => {
      if (!(await confirmBox(`Delete ${t.name}?`, "Devices using it go back to the Spotify theme."))) return;
      if (!(await attempt(() => api(`/api/themes/${t.id}`, { method: "DELETE" })))) return;
      if (look().theme === card.dataset.id) setLook({ theme: "spotify" });
      refreshThemes(main);
    } },
  ]);
}

async function share(t) {
  if (!t) return toast("Built-in themes are already in every Pulsar. Share one of yours.");
  const code = shareCode(t);
  try { await navigator.clipboard.writeText(code); toast("Share code copied. Paste it into Customize > Import on any Pulsar."); }
  catch { await ask({ title: "Share code", text: "Copy this and paste it into Customize > Import on any Pulsar.", value: code, ok: "Done" }); }
}

// ---- the color editor ---------------------------------------------------------------
function closeEditor(main) {
  const ed = $("#editor", main);
  if (ed && !ed.hidden) { ed.hidden = true; ed.innerHTML = ""; applyTheme(); }
}

function openEditor(main) {
  const ed = $("#editor", main);
  const t = themeOf();
  const l = look();
  const start = fullColors({ ...t.colors, ...(l.accent.startsWith("#") ? { beam: l.accent } : {}) });
  const colors = { ...start };
  ed.hidden = false;
  ed.innerHTML = `<div class="editor">
    <div class="color-grid">${COLOR_FIELDS.map(([k, label]) => `<label><input type="color" data-color="${k}" value="${colors[k]}"><span>${esc(label)}</span></label>`).join("")}</div>
    <div class="settings-row">
      <input id="theme-name" value="${esc(t.mine ? t.name : `My ${t.name}`)}" aria-label="Theme name" maxlength="60">
      <button class="pill" id="editor-save">${t.mine ? "Save" : "Save as a new theme"}</button>
      ${t.mine ? `<button class="ghost" id="editor-copy">Save as new</button>` : ""}
      <button class="ghost" id="editor-cancel">Cancel</button>
    </div></div>`;
  $$("[data-color]", ed).forEach((inp) => inp.addEventListener("input", () => {
    colors[inp.dataset.color] = inp.value;
    applyTheme(colors);  // live preview; nothing is saved yet
  }));
  const save = async (asNew) => {
    const body = { name: $("#theme-name", ed).value.trim() || "My theme", base: t.base || t.id, colors, source: t.mine?.source || "custom" };
    if (t.mine && !asNew) body.id = t.mine.id;
    const saved = await attempt(() => post("/api/themes", body));
    if (!saved) return;
    rememberThemes([...savedThemes().filter((x) => x.id !== saved.id), saved]);
    setLook({ theme: `mine:${saved.id}`, accent: "" });  // the accent is part of the theme now
    ed.hidden = true;
    ed.innerHTML = "";
    drawGrid(main);
    toast(`Saved ${saved.name}`);
  };
  $("#editor-save", ed).addEventListener("click", () => save(false));
  $("#editor-copy", ed)?.addEventListener("click", () => save(true));
  $("#editor-cancel", ed).addEventListener("click", () => closeEditor(main));
  ed.scrollIntoView({ block: "nearest", behavior: "smooth" });
}

// ---- Spicetify's gallery ---------------------------------------------------------------
async function loadGallery(main, alive, refresh = false) {
  const box = $("#gallery", main);
  box.innerHTML = `<p>Getting themes from GitHub…</p>`;
  const r = await attempt(() => api(`/api/themes/gallery${refresh ? "?refresh=1" : ""}`));
  if (!alive()) return;
  if (!r) { box.innerHTML = `<button class="pill" id="gallery-load">Try again</button>`; $("#gallery-load", box).onclick = () => loadGallery(main, alive); return; }
  box.innerHTML = r.themes.map((g, gi) => `<div class="gallery-theme">
      <div class="gallery-head">
        ${g.preview ? `<img src="${esc(g.preview)}" alt="" loading="lazy" referrerpolicy="no-referrer">` : ""}
        <div><b>${esc(g.name)}</b><span>${g.authors.length ? `by ${esc(g.authors.join(", "))} · ` : ""}${g.schemes.length} color scheme${g.schemes.length === 1 ? "" : "s"}</span>
        ${g.description && g.description.toLowerCase() !== g.name.toLowerCase() ? `<p>${esc(g.description)}</p>` : ""}</div>
      </div>
      <div class="themes">${g.schemes.map((s, si) => cardHTML({ name: s.name, colors: s.colors }, false, `data-g="${gi}" data-s="${si}"`)).join("")}</div>
    </div>`).join("") + `<p class="fine">Themes by the Spicetify community, under their own licenses. <a href="https://github.com/spicetify/spicetify-themes" target="_blank" rel="noopener">See them on GitHub</a></p>`;
  box.addEventListener("click", (e) => {
    const card = e.target.closest(".theme-card[data-g]");
    if (!card) return;
    const g = r.themes[Number(card.dataset.g)], s = g.schemes[Number(card.dataset.s)];
    saveAndUse(main, { name: g.schemes.length > 1 ? `${g.name} ${s.name}` : g.name, colors: s.colors, source: `spicetify:${g.folder}/${s.name}` });
  });
}
