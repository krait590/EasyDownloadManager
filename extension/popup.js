const statusNode = document.getElementById("status");
const tabsNode = document.getElementById("tabs");
const pageTitleNode = document.getElementById("page-title");
const resourceCountNode = document.getElementById("resource-count");
const bestCard = document.getElementById("best-card");
const bestKind = document.getElementById("best-kind");
const bestTitle = document.getElementById("best-title");
const bestDetail = document.getElementById("best-detail");
const candidatesNode = document.getElementById("candidates");
const emptyNode = document.getElementById("empty");
const resultHint = document.getElementById("result-hint");
const noticeNode = document.getElementById("notice");
const subtitlesEnabled = document.getElementById("subtitles-enabled");
const subtitleList = document.getElementById("subtitle-list");
const subtitlePanel = document.getElementById("subtitle-panel");
const minBytesNode = document.getElementById("min-bytes");

let tabId = -1;
let page = { items: [], best: null, pageUrl: "", title: "" };
let selectedSubtitles = new Set();

function send(action, payload = {}) {
  return new Promise((resolve, reject) => {
    chrome.runtime.sendMessage({ action, ...payload }, (reply) => {
      const error = chrome.runtime.lastError;
      if (error) return reject(new Error(error.message));
      if (!reply) return reject(new Error("扩展后台未响应"));
      if (!reply.ok) return reject(new Error(reply.error || "操作失败"));
      resolve(reply);
    });
  });
}

function hostOf(value) {
  try { return new URL(value).hostname; } catch (_) { return ""; }
}

function humanSize(value) {
  const size = Number(value || 0);
  if (!size) return "大小未知";
  if (size >= 1024 ** 3) return `${(size / 1024 ** 3).toFixed(1)} GiB`;
  if (size >= 1024 ** 2) return `${(size / 1024 ** 2).toFixed(1)} MiB`;
  if (size >= 1024) return `${(size / 1024).toFixed(0)} KiB`;
  return `${size} B`;
}

function kindLabel(kind) {
  return ({ hls: "HLS", dash: "DASH", video: "视频", audio: "音频", subtitle: "字幕", file: "文件" })[kind] || kind || "资源";
}

function setStatus(status) {
  statusNode.classList.toggle("offline", !status.connected);
  statusNode.textContent = status.connected ? `EDM ${status.version || "已连接"}` : "EDM 离线";
  statusNode.title = status.error || "";
}

function showNotice(text, isError = false) {
  noticeNode.textContent = text;
  noticeNode.classList.toggle("error", isError);
  noticeNode.classList.remove("hidden");
}

function hideNotice() {
  noticeNode.classList.add("hidden");
}

function setBusy(button, busy, text = "") {
  if (!button) return;
  if (busy) {
    button.dataset.label = button.textContent;
    button.textContent = text || "发送中…";
    button.disabled = true;
  } else {
    button.textContent = button.dataset.label || button.textContent;
    button.disabled = false;
  }
}

function subtitleItems() {
  return (page.items || []).filter((item) => item.kind === "subtitle");
}

function renderSubtitles() {
  const subtitles = subtitleItems();
  subtitlePanel.classList.toggle("hidden", subtitles.length === 0);
  subtitleList.replaceChildren();
  if (!subtitles.length) return;
  for (const item of subtitles) {
    if (!selectedSubtitles.has(item.url)) selectedSubtitles.add(item.url);
    const label = document.createElement("label");
    const check = document.createElement("input");
    check.type = "checkbox";
    check.checked = selectedSubtitles.has(item.url);
    check.disabled = !subtitlesEnabled.checked;
    check.addEventListener("change", () => {
      if (check.checked) selectedSubtitles.add(item.url);
      else selectedSubtitles.delete(item.url);
    });
    const text = document.createElement("span");
    text.textContent = item.filename || item.title || item.url;
    label.append(check, text);
    subtitleList.append(label);
  }
}

function detailText(item) {
  const bits = [hostOf(item.url) || item.pageUrl, kindLabel(item.kind), humanSize(item.size)];
  if (item.resolution) bits.splice(1, 0, item.resolution);
  return bits.filter(Boolean).join(" · ");
}

function renderPage(data) {
  page = data || { items: [], best: null };
  tabId = Number(page.tabId ?? tabId);
  pageTitleNode.textContent = page.title || page.pageUrl || "当前标签页";
  pageTitleNode.title = page.pageUrl || "";
  const items = (page.items || []).filter((item) => item.kind !== "subtitle");
  resourceCountNode.textContent = `${items.length} 个资源`;
  resultHint.textContent = items.length ? "按发现时间" : "";
  bestCard.classList.toggle("hidden", !page.best);
  if (page.best) {
    bestKind.textContent = kindLabel(page.best.kind);
    bestTitle.textContent = page.best.filename || page.best.title || "媒体资源";
    bestTitle.title = page.best.url;
    bestDetail.textContent = detailText(page.best);
  }
  candidatesNode.replaceChildren();
  emptyNode.classList.toggle("hidden", items.length > 0);
  for (const item of items.slice(0, 40)) {
    const row = document.createElement("div");
    row.className = "candidate";
    const info = document.createElement("div");
    const name = document.createElement("div");
    name.className = "name";
    name.textContent = item.filename || item.title || "媒体资源";
    name.title = item.url;
    const meta = document.createElement("div");
    meta.className = "meta";
    meta.textContent = detailText(item);
    meta.title = item.url;
    info.append(name, meta);
    const button = document.createElement("button");
    button.className = "secondary";
    button.textContent = "下载";
    button.addEventListener("click", () => downloadItem(item, button));
    row.append(info, button);
    candidatesNode.append(row);
  }
  renderSubtitles();
}

function renderTabs(tabs, activeId) {
  tabsNode.replaceChildren();
  for (const tab of tabs || []) {
    const option = document.createElement("option");
    option.value = String(tab.id);
    option.textContent = `${tab.hasResources ? "● " : ""}${tab.title || hostOf(tab.url)}`;
    option.title = tab.url;
    option.selected = Number(tab.id) === Number(activeId);
    tabsNode.append(option);
  }
  if (!tabsNode.options.length) {
    const option = document.createElement("option");
    option.textContent = "没有可用的网页标签";
    tabsNode.append(option);
  }
}

async function downloadItem(item, button) {
  if (!item || !item.url) return;
  hideNotice();
  setBusy(button, true);
  try {
    const subtitles = subtitlesEnabled.checked && item.kind !== "subtitle";
    await send("download", {
      tabId,
      item,
      pageUrl: page.pageUrl,
      quality: "auto",
      subtitles,
      subtitleUrls: subtitles ? Array.from(selectedSubtitles) : []
    });
    showNotice("已交给 EDM。主程序会显示下载进度。");
  } catch (error) {
    showNotice(String(error.message || error), true);
  } finally {
    setBusy(button, false);
  }
}

async function loadTab(nextId) {
  hideNotice();
  const reply = await send("get_tab", { tabId: nextId });
  renderPage(reply.page);
}

async function boot() {
  try {
    const reply = await send("get_state");
    setStatus(reply.status || {});
    const activeId = reply.page ? reply.page.tabId : -1;
    tabId = activeId;
    renderTabs(reply.tabs, activeId);
    renderPage(reply.page);
    const minBytes = Number(reply.minBytes || 0);
    minBytesNode.textContent = minBytes ? humanSize(minBytes) : "所有下载";
  } catch (error) {
    setStatus({ connected: false, error: String(error.message || error) });
    showNotice(`无法连接主程序：${error.message || error}`, true);
    renderTabs([], -1);
    renderPage({ items: [], best: null });
  }
}

tabsNode.addEventListener("change", () => {
  const nextId = Number(tabsNode.value);
  if (Number.isInteger(nextId)) loadTab(nextId).catch((error) => showNotice(error.message, true));
});

document.getElementById("rescan").addEventListener("click", async (event) => {
  const button = event.currentTarget;
  setBusy(button, true, "…");
  try {
    const reply = await send("rescan", { tabId });
    renderPage(reply.page);
    showNotice("已合并网络请求、页面标签和资源记录。");
  } catch (error) {
    showNotice(error.message, true);
  } finally {
    setBusy(button, false);
  }
});

document.getElementById("download-best").addEventListener("click", (event) => {
  downloadItem(page.best, event.currentTarget);
});

document.getElementById("open-app").addEventListener("click", async (event) => {
  const button = event.currentTarget;
  setBusy(button, true);
  try {
    await send("open_app");
    showNotice("已请求打开主程序。");
    setStatus({ connected: true, version: "已连接" });
  } catch (error) {
    showNotice(`主程序未安装或未注册宿主：${error.message}`, true);
  } finally {
    setBusy(button, false);
  }
});

document.getElementById("ignore-site").addEventListener("click", async (event) => {
  const button = event.currentTarget;
  setBusy(button, true);
  try {
    await send("ignore_site", { tabId });
    showNotice("已将当前站点设为不接管下载。");
  } catch (error) {
    showNotice(error.message, true);
  } finally {
    setBusy(button, false);
  }
});

subtitlesEnabled.addEventListener("change", () => {
  for (const check of subtitleList.querySelectorAll("input[type=checkbox]")) {
    check.disabled = !subtitlesEnabled.checked;
  }
});

// 下载接管开关
const captureToggle = document.getElementById("captureToggle");
const captureMin = document.getElementById("captureMin");

async function loadCapture() {
  const res = await chrome.runtime.sendMessage({ type: "capture_get" });
  if (res && res.ok) {
    captureToggle.checked = !!res.settings.captureDownloads;
    captureMin.value = Number(res.settings.captureMinSizeMB) || 0;
  }
}

async function saveCapture() {
  await chrome.runtime.sendMessage({
    type: "capture_set",
    settings: {
      captureDownloads: captureToggle.checked,
      captureMinSizeMB: Math.max(0, Number(captureMin.value) || 0)
    }
  });
}

captureToggle.addEventListener("change", saveCapture);
captureMin.addEventListener("change", saveCapture);

loadCapture().catch(() => {});
boot();
