// Settings > Apps and devices: saving what you play to Last.fm and ListenBrainz (pulsar/scrobble.py).

import { api, post } from "./api.js";
import { $, attempt, esc, plural, toast } from "./ui.js";

export async function scrobbleBlock() {
  const body = $("#scrobble-body"), r = await api("/api/scrobble").catch(() => null);
  if (!r || !body) return;
  const [last, brainz] = ["lastfm", "listenbrainz"].map((id) => r.sites.find((s) => s.id === id));
  const on = (s) => `<div class="settings-row"><b>${s.name}</b><span>Saving as ${esc(s.user)}${s.waiting ? `, ${plural(s.waiting, "play")} waiting` : ""}</span><button class="ghost small" data-off="${esc(s.id)}">Stop</button></div>${s.error ? `<p class="status-line bad"><svg><use href="#i-x"/></svg>${esc(s.error)}</p>` : ""}`;
  body.innerHTML = `<p>Every song you hear half of is saved to your profile there. Private sessions aren't. Plays wait here while you're offline.</p>
    ${last.on ? on(last) : `<h3>Last.fm</h3>${last.has_key ? `<p>Press <b>Yes, allow access</b> on the page that opened, then come back.</p><div class="settings-row"><button class="pill" data-done>I allowed it</button><button class="ghost" data-off="lastfm">Start over</button></div>`
      : `<p class="setting-sub">Make a free key at <a href="https://www.last.fm/api/account/create" target="_blank" rel="noopener"><b>last.fm/api/account/create</b></a>. Any name works, and the rest can stay empty.</p>
      <form class="inline-form" data-last><input name="key" required placeholder="API key" aria-label="Last.fm API key" autocomplete="off" spellcheck="false"><input name="secret" required placeholder="Shared secret" aria-label="Last.fm shared secret" autocomplete="off" spellcheck="false"><button class="pill">Connect</button></form>`}`}
    ${brainz.on ? on(brainz) : `<h3>ListenBrainz</h3><p class="setting-sub">Open source and free. Copy the user token from <a href="https://listenbrainz.org/settings/" target="_blank" rel="noopener"><b>listenbrainz.org/settings</b></a>.</p>
      <form class="inline-form" data-brainz><input name="token" required placeholder="User token" aria-label="ListenBrainz user token" autocomplete="off" spellcheck="false"><button class="pill">Connect</button></form>`}`;
  $("[data-last]", body)?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const tab = window.open("", "_blank");  // opened now, or the browser blocks it
    const x = await attempt(() => post("/api/scrobble/lastfm", { key: e.target.key.value, secret: e.target.secret.value }));
    if (!x) return tab?.close();
    if (tab) tab.location = x.url; else location.href = x.url;
    scrobbleBlock();
  });
  $("[data-done]", body)?.addEventListener("click", async () => { if (await attempt(() => post("/api/scrobble/lastfm/done"))) toast("Last.fm is connected"); scrobbleBlock(); });
  $("[data-brainz]", body)?.addEventListener("submit", async (e) => { e.preventDefault(); if (await attempt(() => post("/api/scrobble/listenbrainz", { token: e.target.token.value }))) { toast("ListenBrainz is connected"); scrobbleBlock(); } });
  body.onclick = async (e) => { const b = e.target.closest("[data-off]"); if (b && await attempt(() => api(`/api/scrobble/${b.dataset.off}`, { method: "DELETE" }))) scrobbleBlock(); };
}
