// Settings > Customize: theme, colors, fonts, corners, cover shape, size, Spicetify themes
// and importing or sharing a theme. What you pick is for this device; themes you save
// are kept in Pulsar so every device can use them (see theme.js and pulsar/themes.py).

import { api, post } from "./api.js";
import { $, $$, esc, toast, attempt, ask, confirmBox, openMenu } from "./ui.js";
import {
  THEMES, ACCENTS, FONTS, CORNERS, ART, SIZES, COLOR_FIELDS, canResize,
  look, setLook, applyTheme, themeOf, savedThemes, rememberThemes, palette, shareCode,
} from "./theme.js";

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
    ${t.mine ? `<button class="theme-more icon-btn" aria-label="More for ${esc(t.name)}"><svg><use href="#i-more"/></svg></button>` : ""}
  </div>`;
}

const chipsHTML = (key, options, current) => `<div class="chips flat">${options.map((o) =>
  `<button class="chip" data-look="${key}" data-val="${esc(o.id)}" aria-pressed="${current === o.id}">${esc(o.name)}</button>`).join("")}</div>`;

export async function page(main, alive, tabsHTML) {
  const mine = await api("/api/themes").then((r) => r.themes).catch(() => savedThemes());
  if (!alive()) return;
  rememberThemes(mine);
  const l = look();
  main.innerHTML = `<div class="page customize">
    <h1 class="page-title">Settings</h1>
    ${tabsHTML}
    <section class="block">
      <h2>Look like another app</h2>
      <p>Changes the layout, not just the colors. Your phone and PC can each have their own. The paint button at the top right switches between them from any page.</p>
      <div class="themes" id="app-grid"></div>
      <h2>Color themes</h2>
      <p>Themes you make or download show up on every device.</p>
      <div class="themes" id="theme-grid"></div>
      <div class="settings-row">
        <button class="ghost" id="edit-colors">Edit colors</button>
        <button class="ghost" id="share-theme">Share this theme</button>
        <button class="ghost" id="reset-look">Back to the default look</button>
      </div>
      <div id="editor" hidden></div>
    </section>
    <section class="block">
      <h2>Accent color</h2>
      <p>Buttons, the progress bar and anything that's on. Overrides the theme's own.</p>
      <div class="swatches">${ACCENTS.map((a) => `<button class="swatch${a.id ? "" : " auto"}" data-accent="${a.id}" title="${esc(a.name)}" aria-label="${esc(a.name)}" aria-pressed="${l.accent === a.id}" ${a.id ? `style="background:${a.id}"` : ""}></button>`).join("")}
        <label class="swatch pick${l.accent && !ACCENTS.some((a) => a.id === l.accent) ? " on" : ""}" title="Any color" aria-label="Any color"${l.accent ? ` style="background:${l.accent}"` : ""}><input type="color" id="accent-pick" value="${l.accent || "#1ed760"}"></label></div>
    </section>
    <section class="block">
      <h2>Text and shapes</h2>
      <p class="label">Font</p>${chipsHTML("font", FONTS, l.font)}
      <p class="label">Corners</p>${chipsHTML("corners", CORNERS, l.corners)}
      <p class="label">Cover art in Now playing</p>${chipsHTML("art", ART, l.art)}
      ${canResize() ? `<p class="label">Size of everything</p>${chipsHTML("size", SIZES, l.size)}` : ""}
    </section>
    <section class="block">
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

  drawGrid(main);
  wire(main, alive);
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
  $("#reset-look", main).addEventListener("click", () => {
    setLook({ theme: "spotify", accent: "", font: "", corners: "", art: "", size: "" });
    closeEditor(main);
    page(main, alive, $(".seg", main)?.outerHTML ?? "");
  });

  // accent
  const pick = $("#accent-pick", main);
  $$("[data-accent]", main).forEach((b) => b.addEventListener("click", () => {
    setLook({ accent: b.dataset.accent });
    $$("[data-accent]", main).forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    pick.parentElement.classList.remove("on");
  }));
  pick.addEventListener("input", () => {
    setLook({ accent: pick.value });
    pick.parentElement.style.background = pick.value;
    pick.parentElement.classList.add("on");
    $$("[data-accent]", main).forEach((x) => x.setAttribute("aria-pressed", "false"));
  });

  // font, corners, cover art, size
  $$("[data-look]", main).forEach((b) => b.addEventListener("click", () => {
    setLook({ [b.dataset.look]: b.dataset.val });
    $$(`[data-look="${b.dataset.look}"]`, main).forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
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
  const start = fullColors({ ...t.colors, ...(l.accent ? { beam: l.accent } : {}) });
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
