// The look gallery (#/looks): whole looks to try on. Trying one changes nothing until you keep it.

import { api, post } from "./api.js";
import { $, $$, attempt, copyText, esc, openDialog, toast } from "./ui.js";
import { BASES, FONTS, THEMES, cleanLook, look, lookCode, lookNumber, readLook, rememberThemes, savedThemes, setLook, themeOf, wear } from "./theme.js";
import { miniHTML } from "./worlds.js";

const HEX = /^#[0-9a-f]{6}$/i;
/** One from the list: { name, by, look, colors, base } or null when it isn't a look. */
export function unpack(x) {
  const got = typeof x.code === "string" ? readLook(x.code) : x.look && typeof x.look === "object" ? cleanLook(x.look) : null;
  if (!got) return null;
  const c = got.mine?.colors, ok = c && ["night", "star", "beam"].every((k) => HEX.test(c[k]));
  const colors = ok ? Object.fromEntries(Object.entries(c).filter(([, v]) => HEX.test(v))) : null;
  const base = colors ? (BASES.includes(got.mine.base) ? got.mine.base : "spotify") : got.look.theme;
  return { name: String(x.name ?? "A look").slice(0, 60), by: String(x.by ?? "").slice(0, 40), look: { ...got.look, theme: base }, colors, base };
}
const drawing = (l) => {
  const t = THEMES.find((x) => x.id === l.base) ?? THEMES[0];
  const colors = { ...t.colors, ...l.colors };
  if (HEX.test(l.look.accent)) colors.beam = l.look.accent;
  return miniHTML(colors, { font: FONTS.find((f) => f.id === l.look.font)?.display, round: lookNumber("round", l.look) });
};

export async function page(main, alive, onLeave) {
  const r = await api("/api/looks");
  if (!alive()) return;
  const all = r.looks.map(unpack).filter(Boolean);
  main.innerHTML = `<div class="page looks-page"><h1 class="page-title">Look gallery</h1><p class="page-sub">Tap one to wear it. Nothing changes for good until you keep it.</p>
    <div class="settings-row"><button class="pill" data-share>Share yours</button><button class="ghost" data-code>I have a code</button><a class="ghost" href="#/settings/customize">Make your own</a></div>
    <div class="looks-grid">${all.map((l, i) => `<button class="look-card" data-i="${i}" aria-pressed="false">${drawing(l)}<b>${esc(l.name)}</b><small>${l.by ? `by ${esc(l.by)}` : ""}</small></button>`).join("")}</div>
    <div class="look-try" hidden><b></b><span></span><button class="ghost small" data-back>Take it off</button><button class="pill small" data-keep>Keep it</button></div></div>`;
  let on = null;
  const bar = $(".look-try", main);
  const off = () => { on = null; wear(null); bar.hidden = true; $$(".look-card", main).forEach((c) => c.setAttribute("aria-pressed", "false")); };
  const tryOn = (l, card) => {
    on = l;
    wear({ look: l.look, colors: l.colors ?? undefined });
    $$(".look-card", main).forEach((c) => c.setAttribute("aria-pressed", String(c === card)));
    $("b", bar).textContent = l.name; bar.hidden = false;
  };
  onLeave(() => on && wear(null));
  main.onclick = async (e) => {
    const card = e.target.closest(".look-card");
    if (card) return all[card.dataset.i] === on ? off() : tryOn(all[card.dataset.i], card);
    if (e.target.closest("[data-back]")) return off();
    if (e.target.closest("[data-keep]")) { const l = on; if (await keep(l)) { on = null; wear(null); off(); } return; }
    if (e.target.closest("[data-share]")) return share();
    if (e.target.closest("[data-code]")) {
      const { ask } = await import("./ui.js");
      const code = await ask({ title: "Try a look", placeholder: "pulsar-look:…", ok: "Try it" }), l = code && unpack({ name: "Your friend's look", code });
      if (code && !l) return toast("That isn't a look code");
      if (l) tryOn(l, null);
    }
  };
}
async function keep(l) {
  const before = look();
  let theme = l.base;
  if (l.colors) {
    const saved = await attempt(() => post("/api/themes", { name: l.name, base: l.base, colors: l.colors, source: "gallery" }));
    if (!saved) return false;
    rememberThemes([...savedThemes(), saved]);
    theme = `mine:${saved.id}`;
  }
  setLook({ ...l.look, theme, size: before.size });
  toast(`${l.name} is yours now`, { action: "Undo", run: () => setLook(before) });
  return true;
}

function share() {
  const code = lookCode(), t = themeOf(), d = openDialog("share-look", "share-look");
  d.innerHTML = `<h2>Share your look</h2><label class="field">Name<input data-name maxlength="60" autocomplete="off"></label>
    <p class="page-sub">The gallery is on GitHub, where anyone can see it. This opens a form there with your look filled in, and you press the button. It needs a GitHub account. A person looks at each one and adds it by hand, so it can take a while, and not every look makes it. Your friends don't have to wait: they can use the code.</p>
    <div class="dialog-actions"><button class="ghost" data-close>Cancel</button><button class="ghost" data-copy>Copy the code</button><button class="pill" data-send>Open the form</button></div>`;
  $("input", d).value = t.mine ? t.name : `My ${t.name}`;
  d.onclick = async (e) => {
    if (e.target === d || e.target.closest("[data-close]")) return d.close();
    if (e.target.closest("[data-copy]")) { d.close(); return copyText(code, "Look copied. A friend can use it under I have a code."); }
    if (!e.target.closest("[data-send]")) return;
    const name = $("input", d).value.trim() || "My look";
    window.open(`https://github.com/Muzell0/Pulsar/issues/new?title=${encodeURIComponent(`Look: ${name}`)}&body=${encodeURIComponent(`A look for the gallery.\n\n${code}`)}`, "_blank", "noopener");
    d.close();
  };
  d.showModal();
}
