// The desktop window's own buttons, and moving the window by Pulsar's top bar. titlebar.py turns this
// on (data-frameless) once it has handed the title bar's place to the page.

const root = document.documentElement;
const win = () => window.pywebview?.api;

document.body.insertAdjacentHTML("beforeend", `<div class="win-strip"></div><div class="win-top"></div>`);
document.getElementById("win-buttons").addEventListener("click", (e) => {
  const b = e.target.closest("[data-win]");
  if (b) { b.blur(); win()?.[b.dataset.win]?.(); }
});

const size = () => root.toggleAttribute("data-maximized", window.outerWidth >= screen.availWidth && window.outerHeight >= screen.availHeight);
window.addEventListener("resize", size);
size();

// Newer WebView2 moves the window itself (app-region in styles.css) and these never see the mouse.
document.addEventListener("mousedown", (e) => {
  if (e.button || !root.hasAttribute("data-frameless")) return;
  if (e.target.closest(".win-top")) return void win()?.resize_top?.();
  const bar = e.target.closest(".top, .win-strip") ?? (root.dataset.theme === "applemusic" ? e.target.closest(".bar") : null);
  if (!bar || e.target.closest("a, button, input, form, label")) return;
  e.preventDefault();
  if (e.detail === 2) win()?.maximize?.();
  else win()?.drag?.();
});

// iPhones without a home button have the home bar across the bottom of a home-screen app. They normally
// report the room it takes (env() in styles.css), but right after opening they sometimes say 0.
const probe = Object.assign(document.createElement("i"), { ariaHidden: "true" });
probe.style.cssText = "position:fixed;visibility:hidden;height:env(safe-area-inset-bottom,0px)";
root.append(probe);
export function homeBar({ told, installed, apple, w, h }) {
  if (told > 0 || !installed || !apple) return 0;
  const long = Math.max(w, h), short = Math.min(w, h);
  if (short > 500 || long / short < 2) return 0;  // an iPad, or an iPhone with a home button
  return h > w ? 34 : 21;
}
function room() {
  const px = homeBar({
    told: probe.getBoundingClientRect().height, installed: navigator.standalone === true, apple: /iPhone/.test(navigator.userAgent),
    w: innerWidth, h: innerHeight,
  });
  px ? root.style.setProperty("--home-bar", `${px}px`) : root.style.removeProperty("--home-bar");
}
room();
["resize", "orientationchange", "pageshow"].forEach((ev) => window.addEventListener(ev, room));
setTimeout(room, 600);

// As a home-screen app, Pulsar keeps its size like any other app (Customize has a size slider). In a
// browser tab, zooming still works.
if (navigator.standalone === true || matchMedia("(display-mode: standalone)").matches) {
  root.dataset.app = "";
  document.querySelector('meta[name="viewport"]').content += ", maximum-scale=1, user-scalable=no";
  const stop = (e) => e.preventDefault();
  ["gesturestart", "gesturechange"].forEach((ev) => document.addEventListener(ev, stop, { passive: false }));
  document.addEventListener("touchmove", (e) => { if (e.touches.length > 1 && e.cancelable) stop(e); }, { passive: false });
}
