// Share to Pulsar: a link from another app lands here (Android's share sheet through the manifest, iPhones through
// Apple's Shortcuts), and you pick where it goes. pulsar/send.py finds the songs.

import { post, getToken } from "./api.js";
import { $, copyText, esc, openDialog, toast, attempt } from "./ui.js";

/** What another app shared, from this page's address, or null. */
export function shared(search) {
  const q = new URLSearchParams(search), title = q.get("title") ?? "", text = q.get("text") ?? "", url = q.get("url") ?? "";
  if (!title && !text && !url) return null;
  const link = /https?:\/\/[^\s<>"]+/.exec(`${url} ${text} ${title}`)?.[0] ?? "";
  // Spotify's text is "Listen to X by Y on Spotify <link>"; the link says it better
  return { url: link, title: (link ? title || text.replace(link, "") : text || title).trim().slice(0, 300) };
}
export function arrive() {
  const got = shared(location.search);
  if (!got) return;
  const u = new URL(location.href);
  ["title", "text", "url"].forEach((k) => u.searchParams.delete(k));
  history.replaceState(null, "", u);
  const d = openDialog("share-in", "share-in"), row = (how, icon, text) => `<button type="button" data-how="${how}"><svg><use href="#${icon}"/></svg>${text}</button>`;
  d.innerHTML = `<h2>Send to Pulsar</h2><p>${esc(got.title || got.url)}</p><div class="share-ways">${row("play", "i-play", "Play now")}${row("next", "i-next", "Play next")}${row("queue", "i-list", "Add to the queue")}${row("like", "i-heart", "Save to Your Library")}</div><div class="dialog-actions"><button class="ghost" data-close>Cancel</button></div>`;
  d.onclick = async (e) => {
    if (e.target === d || e.target.closest("[data-close]")) return d.close();
    const b = e.target.closest("[data-how]");
    if (!b) return;
    d.classList.add("busy");
    const r = await attempt(() => post("/api/send", { ...got, do: b.dataset.how }));
    d.classList.remove("busy");
    if (r) { toast(r.text); if (r.ok) d.close(); }
  };
  d.showModal();
}

export const settingsHTML = () => `<section class="block" id="sharein-block"><h2>Share to Pulsar</h2><div id="sharein-body"></div></section>`;
export function draw(st) {
  const el = $("#sharein-body");
  if (!el) return;
  const from = st.pair_url ? new URL(st.pair_url) : getToken() ? new URL(`${location.origin}/?token=${getToken()}`) : null, link = from && `${from.origin}/api/send${from.search}`;
  el.innerHTML = `<p>Found a song in YouTube, Spotify or a browser on your phone? Share it straight to Pulsar.</p>
    <h3>Android</h3><p>Add Pulsar to your home screen from the secure link. It's in every app's Share menu from then on.</p>
    <h3>iPhone</h3>${link ? `<ol class="how-list"><li>In Apple's <b>Shortcuts</b> app, make a new shortcut named <b>Pulsar queue</b>. Tap the <b>i</b> at the bottom and turn on <b>Show in Share Sheet</b>.</li>
      <li>Add <b>Get Contents of URL</b> and paste the address below. Tap the arrow, set Method to <b>POST</b> and Request Body to <b>JSON</b>. Add a Text field named <b>title</b> with <b>Shortcut Input</b> as its value.</li>
      <li>Add <b>Get Dictionary Value</b> for the key <b>text</b>, then <b>Show Notification</b>.</li></ol>
    <p>It adds to the queue. For one that plays right away, add another Text field named <b>do</b> with the value <b>play</b> (or <b>next</b>, or <b>like</b>).</p>
    <div class="settings-row"><input class="copy-field" readonly aria-label="The address for Shortcuts" value="${esc(link)}"><button class="pill" data-copy>Copy</button></div><p class="setting-sub">The address has your Pulsar key in it. Don't share a shortcut that uses it.</p>` : `<p>Turn on <b>Use Pulsar on other devices</b> first.</p>`}`;
  const b = $("[data-copy]", el);
  if (b) b.onclick = () => copyText(link);
}
