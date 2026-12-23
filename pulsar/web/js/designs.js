// The quick switch for how Pulsar looks (the paint button at the top right, or on Home on a
// phone): make it look like another music app in one click. Settings > Customize has the rest.

import { openMenu, toast } from "./ui.js";
import { designRows, openLooks } from "./platforms.js";
import { THEMES, look, savedThemes, setLook } from "./theme.js";

export function menu(anchor) {
  if (matchMedia("(max-width: 720px)").matches) return openLooks();
  const now = look().theme;
  const item = (t) => ({ text: t.name, checked: t.id === now, run: () => pick(t) });
  const mine = savedThemes().map((t) => ({ id: `mine:${t.id}`, name: t.name }));
  openMenu(anchor, [
    { label: "Look like" }, ...THEMES.filter((t) => t.app).map(item),
    { sep: true }, ...THEMES.filter((t) => !t.app).map(item),
    ...(mine.length ? [{ text: "Your themes", icon: undefined, sub: () => mine.map(item) }] : []),
    ...designRows(),
    { sep: true }, { text: "Customize", run: () => (location.hash = "#/settings/customize") },
  ]);
}

function pick(t) {
  const before = look();
  if (t.id === before.theme) return;
  setLook({ theme: t.id, accent: "" });  // an accent picked for the old look would clash
  toast(`This device now looks like ${t.name}`, { action: "Undo", run: () => setLook(before) });
}

document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-designs]");
  if (b) menu(b);
});
