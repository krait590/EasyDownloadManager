// 弹窗：列出嗅探到的媒体，一键发送到本机 EDM 下载。
const EDM_BASE = "http://127.0.0.1:8765";

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}

async function ping() {
  const status = document.getElementById("status");
  try {
    const r = await fetch(EDM_BASE + "/ping", { cache: "no-store" });
    const j = await r.json();
    status.textContent = j.ok ? "已连接 EDM" : "EDM 未响应";
    status.style.color = j.ok ? "#3ddc84" : "#ffb454";
  } catch (e) {
    status.textContent = "EDM 未运行";
    status.style.color = "#ff6b6b";
  }
}

function render(items) {
  const list = document.getElementById("list");
  list.innerHTML = "";
  if (!items.length) {
    list.appendChild(el("div", "empty", "暂无嗅探到的媒体资源，请先播放或浏览网页视频/图片。"));
    return;
  }
  items.forEach(function (item) {
    const box = el("div", "item");
    const row = el("div", "row");
    row.appendChild(el("span", "tag", item.kind || "file"));
    row.appendChild(el("span", "name", item.filename || item.url));
    box.appendChild(row);
    box.appendChild(el("div", "url", item.url));
    const btn = el("button", null, "下载");
    btn.addEventListener("click", async function () {
      btn.textContent = "已发送";
      await chrome.runtime.sendMessage({ type: "download", id: item.id });
    });
    box.appendChild(btn);
    list.appendChild(box);
  });
}

async function refresh() {
  const res = await chrome.runtime.sendMessage({ type: "list" });
  render((res && res.items) || []);
}

document.getElementById("dlAll").addEventListener("click", async function () {
  await chrome.runtime.sendMessage({ type: "download_all" });
});
document.getElementById("clear").addEventListener("click", async function () {
  await chrome.runtime.sendMessage({ type: "clear" });
  refresh();
});
document.getElementById("openEdm").addEventListener("click", function () {
  window.open(EDM_BASE + "/", "_blank");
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

loadCapture();
ping();
refresh();
