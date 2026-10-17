// EDM 媒体嗅探扩展：监听网页请求，把命中的媒体资源上报给本机 EasyDownloadManager。
const EDM_BASE = "http://127.0.0.1:8765";
const MAX_ITEMS = 200;

const KIND = {
  stream: ["m3u8", "mpd"],
  video: ["mp4", "mkv", "webm", "mov", "avi", "flv", "wmv", "m4v", "mpg", "mpeg", "ts", "3gp"],
  audio: ["mp3", "m4a", "aac", "flac", "wav", "ogg", "oga", "opus", "wma"],
  image: ["jpg", "jpeg", "png", "gif", "webp", "bmp", "svg", "avif"]
};

function extOf(url) {
  try {
    const m = new URL(url).pathname.toLowerCase().match(/\.([a-z0-9]+)$/);
    return m ? m[1] : "";
  } catch (e) { return ""; }
}

function kindOf(url, mime) {
  const ext = extOf(url);
  for (const k of Object.keys(KIND)) if (KIND[k].includes(ext)) return k;
  const t = (mime || "").split(";")[0].trim().toLowerCase();
  if (t.startsWith("video/")) return "video";
  if (t.startsWith("audio/")) return "audio";
  if (t.startsWith("image/")) return "image";
  return null;
}

function filenameOf(url) {
  try {
    const name = decodeURIComponent(new URL(url).pathname.split("/").pop() || "media");
    return name || "media";
  } catch (e) { return "media"; }
}

async function loadItems() {
  const data = await chrome.storage.local.get("sniffed");
  return data.sniffed || [];
}

async function saveItems(items) {
  await chrome.storage.local.set({ sniffed: items.slice(0, MAX_ITEMS) });
}

function updateBadge(n) {
  try { chrome.action.setBadgeText({ text: n ? String(n) : "" }); } catch (e) {}
}

async function report(item) {
  const items = await loadItems();
  if (!items.some(function (i) { return i.url === item.url; })) {
    items.unshift(item);
    await saveItems(items);
    updateBadge(items.length);
  }
  try {
    await fetch(EDM_BASE + "/sniff", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(item)
    });
  } catch (e) { /* EDM 未运行则忽略 */ }
}

chrome.webRequest.onCompleted.addListener(function (d) {
  if (d.tabId < 0) return;
  let mime = "";
  if (d.responseHeaders) {
    for (const h of d.responseHeaders) {
      if (h.name.toLowerCase() === "content-type") { mime = h.value || ""; break; }
    }
  }
  const kind = kindOf(d.url, mime);
  if (!kind) return;
  report({
    id: (crypto.randomUUID ? crypto.randomUUID() : String(Date.now() + Math.random())).replace(/-/g, "").slice(0, 12),
    url: d.url,
    kind: kind,
    filename: filenameOf(d.url),
    mime: mime,
    page_url: d.initiator || "",
    referer: d.initiator || "",
    size: 0,
    source: "extension"
  });
}, { urls: ["<all_urls>"] }, ["responseHeaders"]);

chrome.runtime.onMessage.addListener(function (msg, sender, sendResponse) {
  (async function () {
    if (msg.type === "list") {
      sendResponse({ ok: true, items: await loadItems() });
    } else if (msg.type === "clear") {
      await saveItems([]);
      updateBadge(0);
      sendResponse({ ok: true });
    } else if (msg.type === "download") {
      const items = await loadItems();
      const item = items.find(function (i) { return i.id === msg.id; });
      if (!item) { sendResponse({ ok: false, error: "未找到资源" }); return; }
      try {
        await fetch(EDM_BASE + "/download", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(item)
        });
        sendResponse({ ok: true });
      } catch (e) { sendResponse({ ok: false, error: "EDM 未运行" }); }
    } else if (msg.type === "download_all") {
      const items = await loadItems();
      try {
        await fetch(EDM_BASE + "/sniff/batch", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ items: items })
        });
        sendResponse({ ok: true, count: items.length });
      } catch (e) { sendResponse({ ok: false, error: "EDM 未运行" }); }
    } else {
      sendResponse({ ok: false, error: "unknown" });
    }
  })();
  return true;
});
