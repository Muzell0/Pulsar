// The panel behind your picture on a phone: Spotify slides it in from the left, the others
// bring it up from the bottom (js/shell.js says which, and what's in it).

import { api } from "./api.js";
import { $, esc, art, plural } from "./ui.js";
import { menu as designMenu } from "./designs.js";
import * as store from "./store.js";
import * as people from "./people.js";
import { shell, linkHTML } from "./shell.js";

let me = "", asked = false;   // your name on Spotify, once you've connected it
const mine = () => people.profileName(people.active(), me);
const face = () => { const n = people.active().name || me; return n ? esc([...n][0].toUpperCase()) : `<svg aria-hidden="true"><use href="#i-person"/></svg>`; };
const news = () => people.friends.unread + people.concertsNew;
export const buttonHTML = () => `<button class="face only-phone" data-account aria-label="Your profile and settings" aria-haspopup="dialog"><span class="face-in">${face()}</span><i class="new-dot"${news() ? "" : " hidden"}>${news() || ""}</i></button>`;

// Your picture is in a few places: the name, color and dot change in all of them.
function drawFaces() {
  document.querySelectorAll(".face-in").forEach((b) => (b.innerHTML = face()));
  document.documentElement.style.setProperty("--face", people.active().color);
  document.documentElement.toggleAttribute("data-profiles", people.profiles.profiles.length > 1);
  document.querySelectorAll(".face .new-dot").forEach((d) => { d.hidden = !news(); d.textContent = news() > 9 ? "9+" : news() || ""; });
  if (box.open) drawMore();
}
window.addEventListener("pulsar:people", drawFaces);
const drawMore = () => { const el = box.querySelector(".account-more"); if (el) el.innerHTML = people.circlesHTML() + people.chatsHTML(); };

async function whoami() {
  if (asked) return;
  asked = true;
  const s = await api("/api/spotify").catch(() => { asked = false; });
  me = s?.user ?? "";
  if (me) drawFaces();
}

const box = document.createElement("dialog");
box.className = "account";
box.setAttribute("aria-label", "Your profile and settings");
document.body.append(box);
let kit;  // { state, clientId, playOn } from main.js
export const init = (k) => { kit = k; };

// Your devices: who's playing, and tap one to move the music there.
function devicesHTML() {
  const s = kit?.state();
  if (!s?.clients?.length) return "";
  const out = s.output?.id, cover = s.current?.cover;
  return `<section class="account-devices" aria-label="Your devices">${s.clients.map((c) => {
    const on = c.id === out, phone = /iphone|ipad|android|phone/i.test(c.name);
    return `<button data-device="${esc(c.id)}"${on ? ' aria-current="true"' : ""}><span class="dev"><svg aria-hidden="true"><use href="#${phone ? "i-phone" : "i-desktop"}"/></svg>${on && cover ? `<img src="${esc(art(cover))}" alt="">` : ""}</span>
      <b>${esc(c.id === kit.clientId ? "This device" : c.name)}</b><small>${on ? esc(s.current ? `${s.playing ? "" : "Paused • "}${s.current.title}` : "Picked") : "Play here"}</small></button>`;
  }).join("")}</section>`;
}
const close = () => box.open && box.close();

function open() {
  const a = shell().account;
  if (!a) return;
  const wide = matchMedia("(min-width: 721px)").matches;  // on a computer it drops down from the button
  box.dataset.style = wide ? "menu" : a.style;
  if (wide) people.loadFriends();
  const s = store.summary;
  const facts = [s.liked && plural(s.liked, "liked song"), s.playlists?.length && plural(s.playlists.length, "playlist")].filter(Boolean).join(", ");
  box.innerHTML = `<div class="account-head"><span class="face"><span class="face-in">${face()}</span></span>
      <a href="#/stats"><b>${esc(mine())}</b><span>${esc(facts || "Your listening stats")}</span></a>
      <a class="ghost small swap" href="#/profiles">Switch</a>
      <button class="icon-btn" data-close aria-label="Close"><svg><use href="#i-x"/></svg></button></div>
    <nav aria-label="Your profile">${a.links.map((group) => `<div>${group.map((l) => (l === "design"
      ? `<button data-designs aria-haspopup="menu"><svg aria-hidden="true"><use href="#i-paint"/></svg><span>Change the design</span></button>` : linkHTML(l))).join("")}</div>`).join("")}</nav><div class="account-more"></div>${devicesHTML()}`;
  drawMore();
  box.style.transform = "";
  box.showModal();
}

document.addEventListener("click", (e) => { if (e.target.closest("[data-account]")) open(); });
box.addEventListener("click", (e) => {
  const design = e.target.closest("[data-designs]");
  if (design) {  // the design menu can't show on top of an open dialog: close this first
    e.stopPropagation();
    close();
    return designMenu([...document.querySelectorAll(".face, .top-right [data-designs]")].find((b) => b.offsetParent) ?? $(".face"));
  }
  const device = e.target.closest("[data-device]");
  if (device) { close(); return void kit.playOn(device.dataset.device); }
  if (e.target === box || e.target.closest("a, [data-close]")) close();
});
window.addEventListener("hashchange", close);

// push it back where it came from
let from = null, moved = 0;
box.addEventListener("touchstart", (e) => { from = [e.touches[0].clientX, e.touches[0].clientY]; moved = 0; }, { passive: true });
box.addEventListener("touchmove", (e) => {
  if (!from) return;
  const side = box.dataset.style === "drawer";
  const x = e.touches[0].clientX - from[0], y = e.touches[0].clientY - from[1];
  if (side ? Math.abs(y) > Math.abs(x) : box.scrollTop > 0) return;
  moved = side ? Math.min(0, x) : Math.max(0, y);
  if (Math.abs(moved) > 6) box.style.transform = side ? `translateX(${moved}px)` : `translateY(${moved}px)`;
}, { passive: true });
for (const ev of ["touchend", "touchcancel"]) box.addEventListener(ev, () => {
  from = null;
  if (Math.abs(moved) > 80) close();
  box.style.transform = "";
});
whoami();
