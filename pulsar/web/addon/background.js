// Send to Pulsar. It only looks at a page when you press the button there, and only ever talks to Pulsar on this PC.
if (typeof PULSAR === "undefined") importScripts("config.js");

const WAYS = { queue: "Add to the queue", play: "Play now", next: "Play next", like: "Save to Your Library" };

chrome.runtime.onInstalled.addListener(async () => {
  await chrome.contextMenus.removeAll();
  for (const [id, title] of Object.entries(WAYS)) {
    chrome.contextMenus.create({ id: `link-${id}`, title: `${title} in Pulsar`, contexts: ["link"] });
    chrome.contextMenus.create({ id: `page-${id}`, title, contexts: ["action"] });
  }
});

/** What's playing on the page, as the page itself tells the browser. Runs inside the page. */
function songHere() {
  const m = navigator.mediaSession?.metadata, meta = (n) => document.querySelector(`meta[property="${n}"]`)?.content ?? "";
  return { title: m?.title || meta("og:title") || document.title, artist: m?.title ? m.artist : "" };
}

async function send(tab, how, link) {
  const what = { url: link || tab?.url || "", title: "", artist: "" };
  if (!link && tab?.id) {
    try { Object.assign(what, (await chrome.scripting.executeScript({ target: { tabId: tab.id }, func: songHere, world: "MAIN" }))[0].result); } catch { what.title = tab.title ?? ""; }
  }
  badge(tab, "…", "#666666", "Sending to Pulsar");
  let r;
  try {
    r = await (await fetch(`${PULSAR.at}/api/send`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ...what, do: how }) })).json();
  } catch { r = { ok: false, text: "Pulsar isn't open on this PC" }; }
  badge(tab, r.ok ? "✓" : "!", r.ok ? "#1a9c48" : "#c81e2f", r.text ?? "That didn't work");
  setTimeout(() => badge(tab, "", "#666666", "Add this song to Pulsar's queue"), r.ok ? 4000 : 9000);
}
function badge(tab, text, color, title) {
  const tabId = tab?.id;
  chrome.action.setBadgeText({ tabId, text }).catch(() => {});
  chrome.action.setBadgeBackgroundColor({ tabId, color }).catch(() => {});
  chrome.action.setTitle({ tabId, title }).catch(() => {});
}

chrome.action.onClicked.addListener((tab) => send(tab, "queue"));
chrome.contextMenus.onClicked.addListener((info, tab) => { const [where, how] = String(info.menuItemId).split("-"); send(tab, how, where === "link" ? info.linkUrl : ""); });
