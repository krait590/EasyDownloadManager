"""媒体资源索引。浏览器资源经 Native Messaging/命名管道进入应用。"""
import re, threading, time, uuid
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
