// MTG Wallpapers - Follow Scryfall
//
// Watches only the active tab of the focused browser window. When it's a
// Scryfall card page (https://scryfall.com/card/<set>/<number>/...), the
// set code and collector number are sent to the MTG Wallpapers host on
// this computer (127.0.0.1); when you move off Scryfall card pages, it
// says so. Nothing else is sent, and the extension can only see the URLs
// of scryfall.com tabs (its host_permissions) - not any other site.

const HOST = "http://127.0.0.1:8766/scryfall";
const CARD_URL = /^https:\/\/scryfall\.com\/card\/([^/?#]+)\/([^/?#]+)(?:\/([^/?#]+))?/;

let lastSent = null; // "SET/NUMBER", "left", or null

function cardFromUrl(url) {
  const m = CARD_URL.exec(url || "");
  if (!m) return null;
  return {
    set: decodeURIComponent(m[1]).toUpperCase(),
    number: decodeURIComponent(m[2]),
    slug: m[3] ? decodeURIComponent(m[3]) : "",
  };
}

async function send(payload, key) {
  if (key === lastSent) return;
  try {
    // The custom header makes this a "non-simple" request: ordinary web
    // pages can't send it to the host without a CORS preflight, which the
    // host never answers - so only this extension can drive it.
    const res = await fetch(HOST, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-MTG-Wallpapers": "1" },
      body: JSON.stringify(payload),
    });
    if (res.ok) lastSent = key;
  } catch (e) {
    // Host not running, or Follow Scryfall off: try again on the next change.
    lastSent = null;
  }
}

async function check() {
  let tab;
  try {
    [tab] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  } catch (e) {
    return;
  }
  // tab.url is only visible to us for scryfall.com (host permission);
  // for every other site it's undefined, which counts as "not a card".
  const card = tab && cardFromUrl(tab.url);
  if (card) {
    send({ card }, `${card.set}/${card.number}`);
  } else if (lastSent && lastSent !== "left") {
    send({ left: true }, "left");
  }
}

chrome.tabs.onActivated.addListener(check);
chrome.tabs.onUpdated.addListener((tabId, info) => {
  if (info.url || info.status === "complete") check();
});
chrome.windows.onFocusChanged.addListener(check);
chrome.runtime.onStartup.addListener(check);
chrome.runtime.onInstalled.addListener(check);
