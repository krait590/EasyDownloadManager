"""媒体资源索引与本地嗅探服务。

浏览器资源经 Native Messaging/命名管道进入应用；本模块同时保留 127.0.0.1
HTTP 服务（默认端口 8765），供设备互联 /send-to 与扩展 HTTP 通道对接。
"""
import json, re, threading, time, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import urlparse

# 媒体扩展名 -> 资源种类
MEDIA_EXT: Dict[str, List[str]] = {
    "video": [".mp4", ".mkv", ".webm", ".mov", ".avi", ".flv", ".wmv", ".m4v",
              ".mpg", ".mpeg", ".ts", ".3gp", ".rmvb"],
    "audio": [".mp3", ".m4a", ".aac", ".flac", ".wav", ".ogg", ".oga", ".opus",
              ".wma", ".ape"],
    "image": [".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".svg", ".avif",
              ".tif", ".tiff", ".ico"],
    "stream": [".m3u8", ".mpd"],
}

# 资源种类 -> 文件类型中文名（用于 UI）
KIND_LABELS = {"video": "视频", "audio": "音频", "image": "图片",
               "stream": "流媒体", "file": "文件"}

MIME_KIND = {"video": "video", "audio": "audio", "image": "image"}

_STREAM_RE = re.compile(r"\.(m3u8|mpd)(?:[?#]|$)", re.I)


def kind_from_url(url: str, mime: str = "") -> Optional[str]:
    """根据 URL 扩展名与 MIME 推断资源种类，非媒体返回 None。"""
    if not url:
        return None
    path = urlparse(url).path.lower()
    for kind, exts in MEDIA_EXT.items():
        for ext in exts:
            if path.endswith(ext):
                return kind
    if _STREAM_RE.search(url):
        return "stream"
    m = (mime or "").split(";")[0].strip().lower()
    for prefix, kind in MIME_KIND.items():
        if m.startswith(prefix + "/"):
            return kind
    return None


def is_media_url(url: str, mime: str = "") -> bool:
    return kind_from_url(url, mime) is not None


def filename_from_url(url: str) -> str:
    path = urlparse(url).path
    name = path.rsplit("/", 1)[-1] if "/" in path else path
    return name or "media"


class SniffItem:
    """一条被嗅探到的媒体资源。"""

    def __init__(self, url: str, kind: Optional[str] = None, filename: str = "",
                 page_url: str = "", mime: str = "", size: int = 0,
                 referer: str = "", cookie: str = "", user_agent: str = "",
                 item_id: Optional[str] = None, ts: Optional[float] = None,
                 source: str = "extension"):
        self.id = item_id or uuid.uuid4().hex[:12]
        self.url = url
        self.kind = kind or kind_from_url(url, mime) or "file"
        self.filename = filename or filename_from_url(url)
        self.page_url = page_url
        self.mime = mime
        self.size = int(size or 0)
        self.referer = referer or page_url
        self.cookie = cookie
        self.user_agent = user_agent
        self.source = source
        self.ts = float(ts or time.time())

    @property
    def is_stream(self) -> bool:
        return self.kind == "stream" or _STREAM_RE.search(self.url) is not None

    def to_dict(self) -> Dict[str, Any]:
        return {"id": self.id, "url": self.url, "kind": self.kind,
                "kind_label": KIND_LABELS.get(self.kind, "文件"),
                "filename": self.filename, "page_url": self.page_url,
                "mime": self.mime, "size": self.size, "referer": self.referer,
                "ts": self.ts, "is_stream": self.is_stream, "source": self.source}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "SniffItem":
        return cls(url=d.get("url", ""), kind=d.get("kind"), filename=d.get("filename", ""),
                   page_url=d.get("page_url", ""), mime=d.get("mime", ""),
                   size=d.get("size", 0), referer=d.get("referer", ""),
                   cookie=d.get("cookie", ""), user_agent=d.get("user_agent", ""),
                   item_id=d.get("id"), ts=d.get("ts"), source=d.get("source", "extension"))


class Sniffer:
    """嗅探结果汇总器：去重、查询、下载请求排队。线程安全。"""

    def __init__(self, max_items: int = 500):
        self._items: Dict[str, SniffItem] = {}
        self._order: List[str] = []
        self._lock = threading.RLock()
        self._pending: List[SniffItem] = []
        self._seq = 0
        self.max_items = max_items
        self.on_change: Optional[Callable[[], None]] = None

    def add(self, item: SniffItem) -> SniffItem:
        """加入资源（按 URL 去重）。返回最终条目。"""
        with self._lock:
            for existing in self._items.values():
                if existing.url == item.url:
                    existing.ts = item.ts
                    if item.size:
                        existing.size = item.size
                    return existing
            self._items[item.id] = item
            self._order.append(item.id)
            self._seq += 1
            while len(self._order) > self.max_items:
                old = self._order.pop(0)
                self._items.pop(old, None)
        cb = self.on_change
        if cb:
            try:
                cb()
            except Exception:
                pass
        return item

    def add_many(self, items: List[SniffItem]) -> List[SniffItem]:
        return [self.add(it) for it in items]

    def list(self, kind: Optional[str] = None) -> List[SniffItem]:
        with self._lock:
            items = [self._items[i] for i in self._order if i in self._items]
        if kind:
            items = [it for it in items if it.kind == kind]
        return list(reversed(items))

    def get(self, item_id: str) -> Optional[SniffItem]:
        with self._lock:
            return self._items.get(item_id)

    def remove(self, item_id: str) -> bool:
        with self._lock:
            if item_id in self._items:
                self._items.pop(item_id, None)
                if item_id in self._order:
                    self._order.remove(item_id)
                return True
        return False

    def clear(self):
        with self._lock:
            self._items.clear()
            self._order.clear()

    @property
    def seq(self) -> int:
        """自增序号：GUI 通过比较它判断是否有新资源。"""
        with self._lock:
            return self._seq

    # ---------- 下载请求（由扩展触发，GUI 轮询消费） ----------
    def request_download(self, item: SniffItem):
        with self._lock:
            self._pending.append(item)

    def take_pending(self) -> List[SniffItem]:
        with self._lock:
            out = self._pending
            self._pending = []
        return out

    def export(self) -> List[Dict[str, Any]]:
        """完整导出（含 cookie/user_agent），用于持久化到磁盘。"""
        with self._lock:
            items = [self._items[i] for i in self._order if i in self._items]
        return [{"id": it.id, "url": it.url, "kind": it.kind, "filename": it.filename,
                 "page_url": it.page_url, "mime": it.mime, "size": it.size,
                 "referer": it.referer, "cookie": it.cookie, "user_agent": it.user_agent,
                 "source": it.source, "ts": it.ts} for it in items]


class _Handler(BaseHTTPRequestHandler):
    server_version = "EDMSniffer/2.0"

    # 静默日志，避免污染控制台
    def log_message(self, *args):
        pass

    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Max-Age", "600")

    def _json(self, obj: Any, code: int = 200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._cors()
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> Dict[str, Any]:
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if n <= 0:
            return {}
        raw = self.rfile.read(n)
        try:
            return json.loads(raw.decode("utf-8", errors="replace")) or {}
        except Exception:
            return {}

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        path = urlparse(self.path).path
        sniffer: Sniffer = self.server.sniffer  # type: ignore[attr-defined]
        if path in ("/ping", "/health"):
            self._json({"ok": True, "app": "EasyDownloadManager", "version": "2.0"})
        elif path == "/items":
            self._json({"ok": True, "items": [it.to_dict() for it in sniffer.list()]})
        elif path == "/":
            self._json({"ok": True, "name": "EDM Sniffer",
                        "endpoints": ["/ping", "/items", "/sniff", "/sniff/batch",
                                      "/download", "/clear"]})
        else:
            self._json({"ok": False, "error": "not found"}, 404)

    def do_POST(self):
        path = urlparse(self.path).path
        sniffer: Sniffer = self.server.sniffer  # type: ignore[attr-defined]
        data = self._read_json()
        if path == "/sniff":
            item = self._make_item(data)
            if item is None:
                self._json({"ok": False, "error": "不是有效的媒体资源"}, 400)
                return
            saved = sniffer.add(item)
            self._json({"ok": True, "item": saved.to_dict()})
        elif path == "/sniff/batch":
            raw = data.get("items") or []
            added = []
            for d in raw:
                item = self._make_item(d)
                if item is not None:
                    added.append(sniffer.add(item).to_dict())
            self._json({"ok": True, "count": len(added), "items": added})
        elif path == "/download":
            item = None
            if data.get("id"):
                item = sniffer.get(data["id"])
            if item is None:
                item = self._make_item(data)
            if item is None:
                # 浏览器捕获的普通文件（非媒体）也允许直接下载
                url = (data.get("url") or "").strip()
                handler = getattr(self.server, "download_handler", None)
                if handler and url.lower().startswith(("http://", "https://")):
                    result = handler(data)
                    self._json(result if isinstance(result, dict) else {"ok": True})
                    return
                self._json({"ok": False, "error": "未找到资源"}, 404)
                return
            saved = sniffer.add(item)
            handler = getattr(self.server, "download_handler", None)
            if handler:
                handler(saved.to_dict())
            else:
                sniffer.request_download(saved)
            self._json({"ok": True, "item": saved.to_dict()})
        elif path == "/send-to":
            handler = getattr(self.server, "sendto_handler", None)
            paths = [p for p in (data.get("paths") or []) if isinstance(p, str)]
            if handler is None:
                self._json({"ok": False, "error": "send-to unavailable"}, 503)
                return
            result = handler(paths)
            self._json(result if isinstance(result, dict) else {"ok": True})
        elif path == "/clear":
            sniffer.clear()
            self._json({"ok": True})
        else:
            self._json({"ok": False, "error": "not found"}, 404)

    @staticmethod
    def _make_item(data: Dict[str, Any]) -> Optional[SniffItem]:
        url = (data.get("url") or "").strip()
        if not url or not url.lower().startswith(("http://", "https://")):
            return None
        kind = data.get("kind") or kind_from_url(url, data.get("mime", ""))
        if not kind:
            return None
        return SniffItem(
            url=url, kind=kind, filename=data.get("filename", ""),
            page_url=data.get("page_url", ""), mime=data.get("mime", ""),
            size=data.get("size", 0), referer=data.get("referer", ""),
            cookie=data.get("cookie", ""), user_agent=data.get("user_agent", ""),
            item_id=data.get("id"), source=data.get("source", "extension"))


class SniffServer:
    """在 127.0.0.1 上运行的嗅探 HTTP 服务（后台线程）。"""

    def __init__(self, sniffer: Sniffer, port: int = 8765, host: str = "127.0.0.1"):
        self.sniffer = sniffer
        self.host = host
        self.port = int(port)
        self._httpd: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        # 注入回调：download_handler(item_dict) 直接入引擎；sendto_handler(paths) 处理右键发送
        self.download_handler = None
        self.sendto_handler = None

    @property
    def running(self) -> bool:
        return self._httpd is not None

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.bound_port}"

    @property
    def bound_port(self) -> int:
        """实际监听端口（传入 0 时由系统分配）。"""
        if self._httpd is not None:
            return int(self._httpd.server_address[1])
        return int(self.port)

    def start(self) -> bool:
        if self._httpd is not None:
            return True
        try:
            httpd = ThreadingHTTPServer((self.host, self.port), _Handler)
        except OSError:
            return False
        httpd.daemon_threads = True
        httpd.sniffer = self.sniffer  # type: ignore[attr-defined]
        httpd.download_handler = self.download_handler  # type: ignore[attr-defined]
        httpd.sendto_handler = self.sendto_handler  # type: ignore[attr-defined]
        self._httpd = httpd
        self._thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        self._thread.start()
        return True

    def stop(self):
        if self._httpd is not None:
            try:
                self._httpd.shutdown()
                self._httpd.server_close()
            except Exception:
                pass
            self._httpd = None
        self._thread = None
