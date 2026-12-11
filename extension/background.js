// EasyDownloadManager MV3 browser bridge.
// All high-level decisions live in EDM; this worker only captures context and
// restores a browser download when EDM cannot or does not accept it.

importScripts("download-queue.js");
importScripts("capture-policy.js");
importScripts("window-state.js");

const HOST_NAME = "com.easydownloadmanager.host";
const HEARTBEAT_ALARM = "edm-extension-heartbeat";
const AUTO_SNIFF_PORT = 8765;
const reportedSniff = new Set();
const DEFAULT_MIN_BYTES = 1024 * 1024;
const MAX_RECORDS_PER_TAB = 300;
const REQUEST_TTL_MS = 5 * 60 * 1000;
const NATIVE_TIMEOUT_MS = 20000;
const MEDIA_EXTS = new Set([
  "m3u8", "mpd", "mp4", "m4v", "mkv", "webm", "mov", "avi", "wmv", "flv",
  "mp3", "m4a", "aac", "flac", "ogg", "wav", "opus",
  "vtt", "srt", "ass"
]);
const SEGMENT_EXTS = new Set(["ts", "m4s", "aac", "m4f", "cmfv", "cmfa"]);
const DOWNLOAD_EXTS = new Set([
  ...MEDIA_EXTS, "zip", "7z", "rar", "tar", "gz", "bz2", "xz", "pdf", "doc",
  "docx", "xls", "xlsx", "ppt", "pptx", "epub", "exe", "msi", "apk", "iso",
  "img", "dmg", "bin", "dll", "jar", "torrent", "csv", "json", "txt"
]);
const SUBTITLE_EXTS = new Set(["vtt", "srt", "ass"]);
const TRACKABLE_TYPES = new Set(["media", "xmlhttprequest", "object", "other"]);
const SKIP_HEADERS = new Set([
  "host", "content-length", "connection", "transfer-encoding", "expect",
  "proxy-authorization", "upgrade", "cookie"
]);

const state = {
  resources: {},
  requests: {},
  pending: {},
  fallbacks: {},
  minBytes: DEFAULT_MIN_BYTES,
  status: { connected: false, version: "", error: "" }
};

let storageReady = (async () => {
  try {
    const saved = await chrome.storage.session.get([
      "edmResources", "edmPending", "edmFallbacks", "edmMinBytes"
    ]);
    if (saved.edmResources && typeof saved.edmResources === "object") {
      state.resources = saved.edmResources;
    }
    if (saved.edmPending && typeof saved.edmPending === "object") {
      state.pending = EDMDownloadQueue.reconcilePending(saved.edmPending);
    }
    if (saved.edmFallbacks && typeof saved.edmFallbacks === "object") {
      const claimed = EDMDownloadQueue.claimFallback(saved.edmFallbacks, {});
      state.fallbacks = claimed.fallbacks;
    }
    if (Number.isFinite(saved.edmMinBytes) && saved.edmMinBytes >= 0) {
      state.minBytes = saved.edmMinBytes;
    }
  } catch (error) {
    console.warn("EDM session restore failed", error);
  }
})();

let persistTimer = 0;
function schedulePersist() {
  if (persistTimer) return;
  persistTimer = setTimeout(async () => {
    persistTimer = 0;
    try {
      await chrome.storage.session.set({
        edmResources: state.resources,
        edmPending: state.pending,
        edmFallbacks: state.fallbacks,
        edmMinBytes: state.minBytes
      });
    } catch (error) {
      console.warn("EDM session persist failed", error);
    }
  }, 250);
}

function now() {
  return Date.now();
}

function extensionOf(url) {
  try {
    const parsed = new URL(url);
    const name = parsed.pathname.split("/").pop() || "";
    const dot = name.lastIndexOf(".");
    return dot >= 0 ? name.slice(dot + 1).toLowerCase() : "";
  } catch (_) {
    return "";
  }
}

function filenameOf(url) {
  try {
    const name = decodeURIComponent(new URL(url).pathname.split("/").pop() || "");
    return name.replace(/[\\/:*?"<>|\x00-\x1f]+/g, "_").slice(0, 180);
  } catch (_) {
    return "download";
  }
}

function hostOf(value) {
  try {
    return new URL(value).hostname.toLowerCase().replace(/\.$/, "");
  } catch (_) {
    return "";
  }
}

function isHttp(value) {
  return /^https?:/i.test(String(value || ""));
}

function isSegment(url) {
  return SEGMENT_EXTS.has(extensionOf(url));
}

function kindFor(url, mime) {
  const ext = extensionOf(url);
  const type = String(mime || "").toLowerCase().split(";")[0].trim();
  if (ext === "m3u8" || /mpegurl|vnd\.apple/.test(type)) return "hls";
  if (ext === "mpd" || /dash\+xml/.test(type)) return "dash";
  if (SUBTITLE_EXTS.has(ext) || /^text\/vtt|subrip/.test(type)) return "subtitle";
  if (/^audio\//.test(type) || ["mp3", "m4a", "aac", "flac", "ogg", "wav", "opus"].includes(ext)) return "audio";
  if (/^video\//.test(type) || ["mp4", "m4v", "mkv", "webm", "mov", "avi", "wmv", "flv"].includes(ext)) return "video";
  return "file";
}

function mediaCandidate(url, mime, type) {
  if (!isHttp(url) || isSegment(url)) return false;
  const ext = extensionOf(url);
  if (MEDIA_EXTS.has(ext)) return true;
  if (/^(mpegurl|video\/|audio\/|application\/dash|text\/vtt)/i.test(String(mime || ""))) return true;
  return ["media", "object"].includes(type) && !/^(image|font)/i.test(String(mime || ""));
}

function safeHeaders(raw) {
  const out = {};
  for (const header of Array.from(raw || []).slice(0, 48)) {
    const name = String(header.name || "").trim();
    const value = String(header.value || "").trim();
    if (!name || !value || name.length > 80 || value.length > 8192) continue;
    if (name.startsWith(":") || SKIP_HEADERS.has(name.toLowerCase())) continue;
    if (!/^[A-Za-z0-9!#$%&'*+.^_`|~-]+$/.test(name)) continue;
    out[name] = value;
  }
  return out;
}

function headerValue(raw, name) {
  const lower = name.toLowerCase();
  const found = Array.from(raw || []).find((item) => String(item.name || "").toLowerCase() === lower);
  return found ? String(found.value || "") : "";
}

function tabStore(tabId) {
  const key = String(tabId);
  if (!state.resources[key] || typeof state.resources[key] !== "object") state.resources[key] = {};
  return state.resources[key];
}

function clearTab(tabId) {
  delete state.resources[String(tabId)];
  schedulePersist();
}

function trimTab(store) {
  const entries = Object.entries(store);
  if (entries.length <= MAX_RECORDS_PER_TAB) return;
  entries.sort((a, b) => Number(b[1].updatedAt || 0) - Number(a[1].updatedAt || 0));
  for (const [url] of entries.slice(MAX_RECORDS_PER_TAB)) delete store[url];
}

function upsertResource(tabId, data) {
  if (!Number.isInteger(tabId) || tabId < 0) return;
  const url = String(data.url || "");
  if (!mediaCandidate(url, data.mime, data.type)) return;
  const store = tabStore(tabId);
  const previous = store[url] || {};
  const kind = kindFor(url, data.mime || previous.mime);
  store[url] = {
    url,
    kind,
    mime: String(data.mime || previous.mime || "").slice(0, 200),
    filename: String(data.filename || previous.filename || filenameOf(url)).slice(0, 180),
    pageUrl: String(data.pageUrl || previous.pageUrl || "").slice(0, 8192),
    title: String(data.title || previous.title || "").slice(0, 500),
    size: Math.max(0, Number(data.size || previous.size || 0)),
    resolution: String(data.resolution || previous.resolution || ""),
    headers: { ...(previous.headers || {}), ...(data.headers || {}) },
    discovered: data.discovered || previous.discovered || "network",
    updatedAt: now()
  };
  trimTab(store);
  schedulePersist();
  reportSniffResource(store[url]);
}

function cleanRequests() {
  const cutoff = now() - REQUEST_TTL_MS;
  for (const [id, item] of Object.entries(state.requests)) {
    if (!item || Number(item.timeStamp || 0) < cutoff) delete state.requests[id];
  }
}

function requestForUrl(url) {
  let best = null;
  for (const item of Object.values(state.requests)) {
    if (!item || item.url !== url) continue;
    if (!best || Number(item.timeStamp || 0) > Number(best.timeStamp || 0)) best = item;
  }
  return best;
}

chrome.webRequest.onBeforeRequest.addListener((details) => {
  if (!isHttp(details.url)) return;
  if (TRACKABLE_TYPES.has(details.type) || mediaCandidate(details.url, "", details.type)) {
    cleanRequests();
    state.requests[details.requestId] = {
      requestId: details.requestId,
      url: details.url,
      tabId: Number(details.tabId),
      type: details.type,
      initiator: details.initiator || "",
      timeStamp: Number(details.timeStamp || now())
    };
  }
}, { urls: ["http://*/*", "https://*/*"] });

chrome.webRequest.onBeforeSendHeaders.addListener((details) => {
  const item = state.requests[details.requestId];
  if (!item) return;
  item.headers = safeHeaders(details.requestHeaders);
  item.referer = headerValue(details.requestHeaders, "referer") || item.initiator;
  item.userAgent = headerValue(details.requestHeaders, "user-agent");
}, { urls: ["http://*/*", "https://*/*"] }, ["requestHeaders", "extraHeaders"]);

chrome.webRequest.onHeadersReceived.addListener((details) => {
  const item = state.requests[details.requestId];
  if (!item || !isHttp(details.url)) return;
  const mime = headerValue(details.responseHeaders, "content-type");
  const disposition = headerValue(details.responseHeaders, "content-disposition");
  const length = Number(headerValue(details.responseHeaders, "content-length") || 0);
  let filename = "";
  const star = /filename\*=(?:UTF-8'')?([^;]+)/i.exec(disposition);
  const plain = /filename="?([^";]+)"?/i.exec(disposition);
  if (star || plain) {
    try { filename = decodeURIComponent((star ? star[1] : plain[1]).trim()); } catch (_) {}
  }
  upsertResource(item.tabId, {
    url: details.url,
    mime,
    size: Number.isFinite(length) ? length : 0,
    filename: filename || filenameOf(details.url),
    pageUrl: item.referer || item.initiator,
    headers: item.headers || {},
    type: item.type
  });
}, { urls: ["http://*/*", "https://*/*"] }, ["responseHeaders", "extraHeaders"]);

chrome.webRequest.onCompleted.addListener((details) => {
  delete state.requests[details.requestId];
}, { urls: ["http://*/*", "https://*/*"] });

chrome.webRequest.onErrorOccurred.addListener((details) => {
  delete state.requests[details.requestId];
}, { urls: ["http://*/*", "https://*/*"] });

chrome.tabs.onRemoved.addListener((tabId) => clearTab(tabId));
chrome.tabs.onUpdated.addListener((tabId, changeInfo) => {
  if (changeInfo.status === "loading" || changeInfo.url) clearTab(tabId);
});

function pageScanFunction() {
  const found = [];
  const exts = /\.(m3u8|mpd|mp4|m4v|mkv|webm|mov|avi|wmv|flv|mp3|m4a|aac|flac|ogg|wav|opus|vtt|srt|ass)(?:[?#]|$)/i;
  const add = (url, kind, extra = {}) => {
    try {
      const parsed = new URL(url, location.href);
      if (!/^https?:$/.test(parsed.protocol)) return;
      found.push({ url: parsed.href, kind, ...extra });
    } catch (_) {}
  };
  for (const video of Array.from(document.querySelectorAll("video, audio")).slice(0, 40)) {
    const url = video.currentSrc || video.src;
    if (url) add(url, video.tagName.toLowerCase() === "audio" ? "audio" : "video", {
      resolution: video.videoWidth && video.videoHeight ? `${video.videoWidth}x${video.videoHeight}` : "",
      title: video.title || document.title
    });
    for (const source of Array.from(video.querySelectorAll("source[src]")).slice(0, 20)) {
      add(source.src, video.tagName.toLowerCase() === "audio" ? "audio" : "video", {
        mime: source.type || "", title: document.title
      });
    }
    for (const track of Array.from(video.querySelectorAll("track[src]")).slice(0, 30)) {
      add(track.src, "subtitle", { title: track.label || document.title });
    }
  }
  for (const meta of Array.from(document.querySelectorAll('meta[property="og:video"],meta[property="og:video:url"],meta[property="og:audio"]')).slice(0, 10)) {
    add(meta.content, meta.getAttribute("property") === "og:audio" ? "audio" : "video", { title: document.title });
  }
  for (const anchor of Array.from(document.querySelectorAll("a[href]")).slice(0, 1200)) {
    if (exts.test(anchor.href)) {
      const ext = (anchor.href.split(/[?#]/)[0].split(".").pop() || "").toLowerCase();
      const kind = ["vtt", "srt", "ass"].includes(ext) ? "subtitle" : (["mp3", "m4a", "aac", "flac", "ogg", "wav", "opus"].includes(ext) ? "audio" : "video");
      add(anchor.href, kind, { title: anchor.textContent.trim().slice(0, 160) || document.title });
    }
  }
  try {
    for (const entry of performance.getEntriesByType("resource").slice(-1000)) {
      if (exts.test(entry.name)) {
        const ext = (entry.name.split(/[?#]/)[0].split(".").pop() || "").toLowerCase();
        const kind = ["vtt", "srt", "ass"].includes(ext) ? "subtitle" : "video";
        add(entry.name, kind, { title: document.title });
      }
    }
  } catch (_) {}
  return { pageUrl: location.href, title: document.title, items: found.slice(0, 400) };
}

async function scanTab(tabId) {
  let tab = null;
  try { tab = await chrome.tabs.get(tabId); } catch (_) { return []; }
  let page = null;
  if (isHttp(tab.url)) {
    try {
      const results = await chrome.scripting.executeScript({ target: { tabId }, func: pageScanFunction });
      page = results && results[0] ? results[0].result : null;
    } catch (error) {
      console.debug("EDM page scan skipped", error);
    }
  }
  if (page) {
    for (const item of page.items || []) {
      upsertResource(tabId, {
        ...item,
        pageUrl: page.pageUrl || tab.url,
        title: item.title || page.title || tab.title,
        discovered: "page"
      });
    }
  }
  const store = tabStore(tabId);
  return Object.values(store).sort((a, b) => Number(b.updatedAt || 0) - Number(a.updatedAt || 0));
}

function scoreCandidate(item) {
  const kindScore = { hls: 1000, dash: 980, video: 900, audio: 500, subtitle: 50, file: 0 }[item.kind] || 0;
  let area = 0;
  const match = /^(\d+)x(\d+)$/.exec(String(item.resolution || ""));
  if (match) area = Number(match[1]) * Number(match[2]);
  return kindScore * 1000000 + Math.min(area, 10000000) + Math.min(Number(item.size || 0), 999999);
}

function bestCandidate(items) {
  return items.slice().sort((a, b) => scoreCandidate(b) - scoreCandidate(a))[0] || null;
}

let nativePort = null;
let nativeSequence = 0;
const nativeInflight = new Map();

function rejectInflight(reason) {
  for (const [id, entry] of nativeInflight) {
    clearTimeout(entry.timer);
    try { entry.reject(new Error(reason)); } catch (_) {}
  }
  nativeInflight.clear();
}

async function persistStateNow() {
  try {
    await chrome.storage.session.set({
      edmResources: state.resources,
      edmPending: state.pending,
      edmFallbacks: state.fallbacks,
      edmMinBytes: state.minBytes
    });
  } catch (error) {
    console.warn("EDM state persist failed", error);
  }
}

function nativeDisconnected(reason) {
  nativePort = null;
  state.status.connected = false;
  state.status.error = reason || "EDM 未运行";
  rejectInflight(state.status.error);
}

function handleNativeEvent(message) {
  const event = String(message.event || "");
  const payload = message.payload && typeof message.payload === "object" ? message.payload : {};
  if (event === "host_unavailable") {
    state.status.connected = false;
    state.status.error = String(payload.error || "EDM 已退出");
    restoreAllPending("host_unavailable");
    return;
  }
  if (event === "browser_decision") {
    const id = String(payload.capture_id || "");
    if (id && payload.action === "browser") restorePending(id);
    else if (id) delete state.pending[id];
    updatePendingBadge();
    persistStateNow();
    return;
  }
  if (event === "browser_rules_changed") {
    const minBytes = Number(payload.min_bytes);
    if (Number.isFinite(minBytes) && minBytes >= 0) {
      state.minBytes = minBytes;
      schedulePersist();
    }
    return;
  }
  if (event === "browser_pending_cleared") {
    const ids = Array.from(payload.capture_ids || []).map(String);
    const expiredEntries = payload.reason === "expired"
      ? ids.map((id) => state.pending[id]).filter(Boolean)
      : [];
    state.pending = EDMDownloadQueue.clearPending(state.pending, ids);
    updatePendingBadge();
    persistStateNow();
    if (expiredEntries.length) {
      restoreEntries(expiredEntries).catch((error) => {
        console.warn("EDM expired download restore failed", error);
      });
    }
    return;
  }
  if (event === "browser_capture") {
    updatePendingBadge();
  }
}

function connectNative() {
  if (nativePort) return nativePort;
  const port = chrome.runtime.connectNative(HOST_NAME);
  nativePort = port;
  port.onMessage.addListener((message) => {
    if (!message || typeof message !== "object") return;
    if (message.event) {
      handleNativeEvent(message);
      return;
    }
    const id = String(message.id || "");
    const entry = nativeInflight.get(id);
    if (!entry) return;
    nativeInflight.delete(id);
    clearTimeout(entry.timer);
    if (message.ok) {
      state.status.connected = true;
      state.status.error = "";
      if (message.result && message.result.version) state.status.version = String(message.result.version);
      entry.resolve(message.result);
    } else {
      const error = message.error && message.error.message ? message.error.message : "EDM 请求失败";
      entry.reject(new Error(String(error)));
    }
  });
  port.onDisconnect.addListener(() => {
    const error = chrome.runtime.lastError;
    nativeDisconnected(error && error.message ? error.message : "EDM 连接已断开");
  });
  return port;
}

function hostRequest(type, payload = {}, timeoutMs = NATIVE_TIMEOUT_MS) {
  return storageReady.then(() => new Promise((resolve, reject) => {
    let port;
    try {
      port = connectNative();
    } catch (error) {
      state.status.connected = false;
      state.status.error = String(error && error.message || error);
      reject(error);
      return;
    }
    const id = `ext-${now()}-${++nativeSequence}`;
    const timer = setTimeout(() => {
      nativeInflight.delete(id);
      state.status.error = "EDM 响应超时";
      reject(new Error(state.status.error));
    }, Math.max(500, timeoutMs));
    nativeInflight.set(id, { resolve, reject, timer });
    try {
      port.postMessage({ v: 1, id, type, payload });
    } catch (error) {
      clearTimeout(timer);
      nativeInflight.delete(id);
      reject(error);
    }
  }));
}

async function cookieHeader(url) {
  try {
    const cookies = await chrome.cookies.getAll({ url });
    return cookies
      .filter((cookie) => cookie && cookie.name && cookie.value !== undefined)
      .sort((a, b) => Number(a.path || "").length - Number(b.path || "").length)
      .map((cookie) => `${cookie.name}=${cookie.value}`)
      .join("; ");
  } catch (_) {
    return "";
  }
}

async function reportSniffResource(item) {
  try {
    const mapped = { hls: "stream", dash: "stream", video: "video", audio: "audio" }[item.kind];
    if (!mapped || !item.url || reportedSniff.has(item.url)) return;
    reportedSniff.add(item.url);
    if (reportedSniff.size > 4000) reportedSniff.clear();
    const cookie = await cookieHeader(item.url);
    await fetch(`http://127.0.0.1:${AUTO_SNIFF_PORT}/sniff`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        url: item.url,
        kind: mapped,
        mime: item.mime || "",
        filename: item.filename || "",
        page_url: item.pageUrl || "",
        size: Number(item.size || 0),
        referer: item.pageUrl || "",
        cookie,
        user_agent: navigator.userAgent,
        source: "extension",
        request_headers: item.headers || {}
      })
    });
  } catch (_) {
    // 应用未运行时静默失败，用户仍可在扩展弹窗手动下载
  }
}

function contextForUrl(url) {
  const request = requestForUrl(url);
  return request || {};
}

function updatePendingBadge() {
  const count = Object.keys(state.pending || {}).length;
  try {
    chrome.action.setBadgeBackgroundColor({ color: "#dc2626" });
    chrome.action.setBadgeText({ text: count ? String(count) : "" });
  } catch (_) {}
}

async function cancelBrowserDownload(downloadId) {
  try { await chrome.downloads.cancel(downloadId); } catch (_) { return; }
  try {
    const rows = await chrome.downloads.search({ id: downloadId });
    const item = rows && rows[0];
    if (item && item.state !== "complete" && String(item.filename || "").toLowerCase().endsWith(".crdownload")) {
      await chrome.downloads.removeFile(downloadId);
    }
  } catch (error) {
    console.debug("EDM partial cleanup skipped", error);
  }
}

async function restorePending(captureId) {
  const key = String(captureId || "");
  const entry = state.pending[key];
  if (!entry) return false;
  const restored = await restoreEntry(entry);
  state.pending = EDMDownloadQueue.settlePendingRestore(state.pending, key, restored);
  updatePendingBadge();
  await persistStateNow();
  return restored;
}

async function restoreEntry(entry) {
  if (!entry) return false;
  state.fallbacks = EDMDownloadQueue.markFallback(state.fallbacks, entry.url);
  await persistStateNow();
  updatePendingBadge();
  if (!isHttp(entry.url)) return false;
  try {
    await chrome.downloads.download({ url: entry.url, conflictAction: "uniquify" });
    return true;
  } catch (error) {
    const claimed = EDMDownloadQueue.claimFallback(state.fallbacks, { url: entry.url });
    state.fallbacks = claimed.fallbacks;
    await persistStateNow();
    console.warn("EDM browser fallback failed", error);
    return false;
  }
}

async function restoreEntries(entries) {
  for (const entry of Array.from(entries || [])) {
    await restoreEntry(entry);
  }
}

async function restoreAllPending(reason) {
  await storageReady;
  state.pending = EDMDownloadQueue.reconcilePending(state.pending);
  updatePendingBadge();
  await persistStateNow();
  const ids = Object.keys(state.pending || {});
  if (!ids.length) return;
  if (!(await hasVisibleBrowserWindow())) {
    console.info("EDM deferred browser restore without a visible window", reason, ids.length);
    return;
  }
  for (const id of ids) await restorePending(id);
  console.info("EDM restored browser downloads", reason, ids.length);
}

async function hasVisibleBrowserWindow() {
  try {
    const windows = await chrome.windows.getAll({
      populate: false,
      windowTypes: ["normal"]
    });
    return EDMWindowState.hasVisibleNormalWindow(windows);
  } catch (_) {
    return false;
  }
}

async function captureBrowserDownload(item) {
  await storageReady;
  if (!item || item.id === undefined) return;
  const fallback = EDMDownloadQueue.claimFallback(state.fallbacks, item);
  if (fallback.owned) {
    state.fallbacks = fallback.fallbacks;
    await persistStateNow();
    return;
  }
  state.fallbacks = fallback.fallbacks;
  if (item.byExtensionId && item.byExtensionId === chrome.runtime.id) return;
  if (!EDMCapturePolicy.isFreshDownload(item, now())) return;
  if (!(await hasVisibleBrowserWindow())) return;
  const url = String(item.finalUrl || item.url || "");
  if (!isHttp(url)) return;
  const size = Math.max(0, Number(item.totalBytes || item.fileSize || 0));
  if (size > 0 && size < state.minBytes) return;
  const settings = await captureSettings();
  if (!settings.captureDownloads) return;
  const captureMinBytes = (Number(settings.captureMinSizeMB) || 0) * 1024 * 1024;
  if (captureMinBytes > 0 && size > 0 && size < captureMinBytes) return;
  const request = contextForUrl(url);
  const pageUrl = String(item.referrer || request.referer || request.initiator || "");
  if (captureSiteExcluded(url, pageUrl, settings.captureExcludedSites)) return;
  const filename = String(item.filename || filenameOf(url)).slice(0, 512);
  const cookie = await cookieHeader(url);
  const fallbackId = `dl-${item.id}`;
  let response = null;
  try {
    response = await hostRequest("browser_capture", {
      capture_id: fallbackId,
      browser_download_id: item.id,
      url,
      final_url: url,
      page_url: pageUrl,
      referer: pageUrl,
      filename,
      mime: String(item.mime || "").slice(0, 200),
      size,
      tab_id: Number.isInteger(item.tabId) ? item.tabId : -1,
      cookie,
      user_agent: request.userAgent || navigator.userAgent,
      request_headers: request.headers || {},
      to_vault: Boolean(item.incognito)
    });
  } catch (error) {
    state.status.error = String(error && error.message || error);
    return;
  }
  if (!response || !["confirm", "accepted"].includes(response.action)) return;
  if (response.action === "confirm") {
    const captureId = EDMDownloadQueue.canonicalCaptureId(response, fallbackId);
    const existing = state.pending[captureId];
    const capture = response.capture || {};
    state.pending[captureId] = {
      url: String(capture.url || url),
      filename: String(capture.filename || filename),
      pageUrl: String(capture.page_url || pageUrl || ""),
      createdAt: Number(existing && existing.createdAt || now())
    };
    state.pending = EDMDownloadQueue.reconcilePending(state.pending);
    await persistStateNow();
    updatePendingBadge();
  }
  await cancelBrowserDownload(item.id);
}

chrome.downloads.onCreated.addListener((item) => {
  captureBrowserDownload(item).catch((error) => console.warn("EDM download capture failed", error));
});

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  handleMessage(message, sender)
    .then((result) => sendResponse({ ok: true, ...result }))
    .catch((error) => sendResponse({ ok: false, error: String(error && error.message || error) }));
  return true;
});

// ---------- 浏览器下载接管设置（弹窗开关/体积阈值/站点排除） ----------
// 接管默认开启，仍走下方确认式捕获；关闭后浏览器下载不受影响。
const CAPTURE_DEFAULTS = {
  captureDownloads: true,
  captureMinSizeMB: 0,
  captureExcludedSites: ""
};

async function captureSettings() {
  const data = await chrome.storage.local.get(CAPTURE_DEFAULTS);
  return Object.assign({}, CAPTURE_DEFAULTS, data);
}

function captureSiteExcluded(url, pageUrl, excludedText) {
  const excluded = String(excludedText || "")
    .split(/[\n,]/).map((s) => s.trim().toLowerCase()).filter(Boolean);
  if (!excluded.length) return false;
  const host = hostOf(url).toLowerCase();
  const refHost = hostOf(pageUrl).toLowerCase();
  return excluded.some((s) => host.includes(s) || (refHost && refHost.includes(s)));
}

async function allTabs() {
  const tabs = await chrome.tabs.query({});
  return tabs.filter((tab) => isHttp(tab.url)).map((tab) => ({
    id: tab.id,
    title: String(tab.title || hostOf(tab.url) || "标签页").slice(0, 160),
    url: tab.url,
    active: Boolean(tab.active),
    hasResources: Object.keys(state.resources[String(tab.id)] || {}).length > 0
  }));
}

async function activeTabId() {
  const tabs = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  if (tabs && tabs[0] && isHttp(tabs[0].url)) return tabs[0].id;
  const all = await chrome.tabs.query({ active: true });
  return all && all[0] ? all[0].id : -1;
}

async function pageData(tabId) {
  let tab = null;
  try { tab = tabId >= 0 ? await chrome.tabs.get(tabId) : null; } catch (_) {}
  const items = tabId >= 0 ? await scanTab(tabId) : [];
  return {
    tabId,
    pageUrl: tab ? tab.url : "",
    title: tab ? String(tab.title || "") : "",
    items,
    best: bestCandidate(items.filter((item) => item.kind !== "subtitle"))
  };
}

async function statusData() {
  try {
    const hello = await hostRequest("hello", helloPayload(true));
    return { connected: true, version: String(hello.version || ""), host: String(hello.host || ""), error: "" };
  } catch (error) {
    return { connected: false, version: "", host: HOST_NAME, error: String(error && error.message || error) };
  }
}

function helloPayload(launchIfMissing = true) {
  return {
    extension_version: chrome.runtime.getManifest().version,
    user_agent: navigator.userAgent,
    launch_if_missing: Boolean(launchIfMissing)
  };
}

function ensureHeartbeat() {
  try {
    chrome.alarms.get(HEARTBEAT_ALARM, (alarm) => {
      if (!alarm) {
        chrome.alarms.create(HEARTBEAT_ALARM, { periodInMinutes: 1 });
      }
    });
  } catch (error) {
    console.debug("EDM heartbeat alarm unavailable", error);
  }
}

async function syncPendingFromHost() {
  await storageReady;
  const hello = await hostRequest("hello", helloPayload(false), 8000);
  const serverIds = Array.isArray(hello.pending_capture_ids) ? hello.pending_capture_ids : [];
  const stale = EDMDownloadQueue.stalePendingIds(state.pending, serverIds);
  const entries = stale.map((id) => state.pending[id]).filter(Boolean);
  if (entries.length) {
    state.pending = EDMDownloadQueue.clearPending(state.pending, stale);
    updatePendingBadge();
    await persistStateNow();
    await restoreEntries(entries);
  }
  return hello;
}

async function handleMessage(message, sender) {
  await storageReady;
  const action = String(message && message.action || "");
  const type = String(message && message.type || "");
  if (type === "capture_get") {
    return { settings: await captureSettings() };
  }
  if (type === "capture_set") {
    await chrome.storage.local.set(message.settings || {});
    return {};
  }
  if (action === "get_state") {
    const tabId = await activeTabId();
    const [page, status, tabs] = await Promise.all([pageData(tabId), statusData(), allTabs()]);
    return { page, status, tabs, minBytes: state.minBytes };
  }
  if (action === "get_tab") {
    const tabId = Number(message.tabId);
    if (!Number.isInteger(tabId)) throw new Error("无效标签页");
    return { page: await pageData(tabId) };
  }
  if (action === "rescan") {
    const tabId = Number(message.tabId);
    return { page: await pageData(tabId) };
  }
  if (action === "download") {
    const tabId = Number(message.tabId);
    const item = message.item || {};
    const url = String(item.url || "");
    if (!isHttp(url)) throw new Error("仅支持 HTTP/HTTPS 资源");
    const known = tabStore(tabId)[url] || {};
    const merged = { ...known, ...item, url };
    const cookie = await cookieHeader(url);
    const request = contextForUrl(url);
    const subtitles = Boolean(message.subtitles) && merged.kind !== "subtitle";
    const requestedSubtitles = Array.isArray(message.subtitleUrls)
      ? message.subtitleUrls.filter((url) => isHttp(url))
      : [];
    const subtitleUrls = subtitles
      ? (requestedSubtitles.length ? requestedSubtitles
        : Object.values(tabStore(tabId)).filter((row) => row.kind === "subtitle").map((row) => row.url))
      : [];
    const result = await hostRequest("media_download", {
      url,
      page_url: merged.pageUrl || message.pageUrl || "",
      filename: merged.filename || filenameOf(url),
      mime: merged.mime || "",
      kind: merged.kind || kindFor(url, merged.mime),
      subtitles,
      subtitle_urls: subtitleUrls,
      quality: message.quality || "auto",
      tab_id: tabId,
      explicit_cookie: true,
      cookie,
      user_agent: request.userAgent || navigator.userAgent,
      request_headers: merged.headers || request.headers || {}
    });
    hostRequest("open_app", {}, 5000).catch(() => {});
    return { result };
  }
  if (action === "open_app") {
    return { result: await hostRequest("open_app", {}) };
  }
  if (action === "get_rules") {
    return { rules: await hostRequest("rules_get", {}) };
  }
  if (action === "ignore_site") {
    const tabId = Number(message.tabId);
    let tab = null;
    try { tab = await chrome.tabs.get(tabId); } catch (_) {}
    const host = hostOf(tab && tab.url);
    if (!host) throw new Error("当前页面没有可忽略的站点");
    const rules = await hostRequest("rules_set", {
      remember_scope: "site", mode: "browser", key: host
    });
    const minBytes = Number(rules && rules.min_bytes);
    if (Number.isFinite(minBytes) && minBytes >= 0) state.minBytes = minBytes;
    return { rules };
  }
  throw new Error("未知的扩展操作");
}

async function downloadFromContext(info, tab) {
  const url = String(info.linkUrl || info.srcUrl || "");
  if (!isHttp(url)) return;
  const request = contextForUrl(url);
  const pageUrl = String(tab && tab.url || info.pageUrl || "");
  const cookie = await cookieHeader(url);
  const kind = kindFor(url, request.mime);
  await hostRequest("media_download", {
    url,
    page_url: pageUrl,
    filename: filenameOf(url),
    mime: request.mime || "",
    kind,
    tab_id: tab ? tab.id : -1,
    explicit_cookie: true,
    cookie,
    user_agent: request.userAgent || navigator.userAgent,
    request_headers: request.headers || {}
  });
  await hostRequest("open_app", {}, 5000).catch(() => {});
}

chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.removeAll(() => {
    chrome.contextMenus.create({ id: "edm-download-link", title: "使用 EasyDownloadManager 下载此链接", contexts: ["link", "video", "audio", "image"] });
    chrome.contextMenus.create({ id: "edm-sniff-page", title: "用 EasyDownloadManager 嗅探当前页", contexts: ["page"] });
    chrome.contextMenus.create({ id: "edm-ignore-site", title: "此页不接管下载", contexts: ["page"] });
  });
  ensureHeartbeat();
  syncPendingFromHost().catch((error) => console.debug("EDM initial sync skipped", error));
  updatePendingBadge();
});

chrome.runtime.onStartup.addListener(() => {
  ensureHeartbeat();
  syncPendingFromHost().catch((error) => console.debug("EDM startup sync skipped", error));
});

if (chrome.alarms && chrome.alarms.onAlarm) {
  chrome.alarms.onAlarm.addListener((alarm) => {
    if (alarm && alarm.name === HEARTBEAT_ALARM) {
      syncPendingFromHost().catch((error) => console.debug("EDM heartbeat skipped", error));
    }
  });
}

chrome.contextMenus.onClicked.addListener((info, tab) => {
  const id = String(info.menuItemId || "");
  if (id === "edm-download-link") {
    downloadFromContext(info, tab).catch((error) => console.warn("EDM context download failed", error));
    return;
  }
  if (id === "edm-sniff-page" && tab && tab.id !== undefined) {
    scanTab(tab.id)
      .then(() => chrome.action.openPopup())
      .catch(() => hostRequest("open_app", {}, 5000))
      .catch((error) => console.warn("EDM open sniff failed", error));
    return;
  }
  if (id === "edm-ignore-site" && tab) {
    const host = hostOf(tab.url);
    if (host) {
      hostRequest("rules_set", { remember_scope: "site", mode: "browser", key: host })
        .catch((error) => console.warn("EDM ignore site failed", error));
    }
  }
});

nativePort = null;
updatePendingBadge();
ensureHeartbeat();
storageReady.then(() => {
  syncPendingFromHost().catch((error) => console.debug("EDM worker sync skipped", error));
});
