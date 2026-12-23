// Opening the words that float (float.html): on the desktop, over the taskbar, and the box for a stream.

import { api, post, getToken } from "./api.js";
import { $, $$, copyText, openDialog, toast } from "./ui.js";

const OPEN = { lyrics: [820, 170], taskbar: [460, 48] };
export async function float(as) {
  if (await post(`/api/pc/float/${as}`).then(() => true, () => false)) return;  // the app opens its own window
  const [width, height] = OPEN[as];
  const w = window.open(`float.html?as=${as}`, `pulsar-${as}`, `popup,width=${width},height=${height}`);
  if (!w) return toast("Your browser blocked the window. Allow popups for Pulsar.");
  toast("See-through and always on top work in the Pulsar app on your PC. A browser gives it a plain window.");
}

const css = (k) => getComputedStyle(document.documentElement).getPropertyValue(k).trim();
/** "#1ed760" from any color a design uses. */
function plain(color) {
  const g = Object.assign(document.createElement("canvas"), { width: 1, height: 1 }).getContext("2d");
  g.fillStyle = color || "#000";
  g.fillRect(0, 0, 1, 1);
  return [...g.getImageData(0, 0, 1, 1).data].slice(0, 3).map((n) => n.toString(16).padStart(2, "0")).join("");
}
export function overlayAddress(origin, o, token = "") {
  const q = new URLSearchParams({ as: "overlay", box: o.box, beam: o.beam, back: o.back, text: o.text, corner: String(o.corner), ...(o.font ? { font: o.font } : {}), ...(o.words ? {} : { words: "0" }), ...(o.paused ? { paused: "1" } : {}), ...(token ? { token } : {}) });
  return `${origin}/float.html?${q}`;
}
const BOXES = [["card", "Card", "600 by 160"], ["bar", "Slim bar", "700 by 90"], ["words", "Only the lyrics", "1200 by 160"]];

/** The box for a stream, with your design's colors in it. */
export async function overlay() {
  const here = ["localhost", "127.0.0.1", "[::1]"].includes(location.hostname);
  const info = here ? null : await api("/api/info").catch(() => null);
  const o = { box: "card", words: true, paused: false, beam: plain(css("--beam")), back: plain(css("--night")), text: plain(css("--star")),
    corner: Math.round(Math.min(28, 14 * (Number(css("--round")) || 1))), font: css("--body").split(",")[0].replace(/["']/g, "").trim().replace(/[^\w ]/g, "") };
  const d = openDialog("overlay-dialog", "overlay-dialog");
  const draw = () => {
    const url = overlayAddress(here ? `http://127.0.0.1${location.port ? `:${location.port}` : ""}` : location.origin, o, here || !info?.auth ? "" : getToken());
    $("iframe", d).src = overlayAddress("", { ...o, paused: true }, getToken());
    $(".copy-field", d).value = url;
    $("[data-size]", d).textContent = BOXES.find((b) => b[0] === o.box)[2];
    $$("[data-box]", d).forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.box === o.box)));
  };
  d.innerHTML = `<h2>Stream overlay</h2><p>A see-through box with what's playing, in the colors of the design you have on now.</p>
    <div class="chips flat">${BOXES.map(([id, name]) => `<button class="chip" data-box="${id}">${name}</button>`).join("")}</div>
    <div class="overlay-show"><iframe title="How it looks"></iframe></div>
    <label class="switch"><input type="checkbox" name="words" checked>Show the lyrics</label>
    <label class="switch"><input type="checkbox" name="paused">Keep it up while the music is paused</label>
    <ol class="how-list"><li>In OBS, press <b>+</b> under Sources and pick <b>Browser</b>.</li><li>Paste this address and set the size to <b data-size></b>.</li><li>Drag it where you want it. It has no background of its own.</li></ol>
    <div class="settings-row"><input class="copy-field" readonly aria-label="The address for OBS"><button class="pill" data-copy>Copy</button></div>
    <p class="setting-sub">${here ? "It works on this PC, where OBS and Pulsar both run." : "This address has your Pulsar key in it, so don't show it on stream. On the PC that runs Pulsar, you get one without it."} Changed your design? Come back for a new address. Some songs can get a stream muted or taken down, and that's up to you.</p>
    <div class="dialog-actions"><button class="ghost" data-close>Done</button></div>`;
  d.onclick = (e) => {
    const b = e.target.closest("[data-box]");
    if (b) { o.box = b.dataset.box; draw(); }
    if (e.target.closest("[data-copy]")) copyText($(".copy-field", d).value);
    if (e.target.closest("[data-close]")) d.close();
  };
  d.onchange = (e) => { if (e.target.name in o) { o[e.target.name] = e.target.checked; draw(); } };
  d.onclose = () => { $("iframe", d).src = "about:blank"; };
  draw();
  d.showModal();
}

/** For the lyrics menu. */
export const floatRows = () => [
  { text: "On the desktop", icon: "i-desktop", run: () => float("lyrics") },
  { text: "Over the taskbar", icon: "i-minus", run: () => float("taskbar") },
  { text: "On a stream (OBS)", icon: "i-share", run: overlay },
];
