"""整站镜像下载：递归抓取网站并重写链接，离线可浏览。"""
import os, re, time, urllib.parse
from pathlib import Path
from typing import Optional, Callable, Dict, List, Set, Tuple
from html.parser import HTMLParser

from .httpclient import open_http, DownloadError
from .scraper import _LinkParser, classify_ext
from .fsutil import sanitize_relpath

TEXT_EXT = {".html", ".htm", ".css", ".js", ".txt", ".json", ".xml", ".svg"}

class MirrorTask:
    def __init__(self, root_url: str, dest_dir: Path, depth: int = 2,
                 headers: dict = None, timeout: int = 30, proxy: str = "",
                 stop_event=None, progress_cb: Optional[Callable[[int, int], None]] = None):
        self.root = root_url
        self.dest = Path(dest_dir)
        self.depth = max(1, min(5, depth))
        self.headers = headers or {}
        self.timeout = timeout
        self.proxy = proxy
        self.stop_event = stop_event
        self.progress_cb = progress_cb
        u = urllib.parse.urlsplit(root_url)
        self.host = u.hostname or ""
        self.scheme = u.scheme
        self.visited: Set[str] = set()
        self.pending: List[Tuple[str, int]] = [(root_url, 0)]
        self.downloaded = 0
        self.total = 0
        self.errors: List[str] = []

    def _stop(self) -> bool:
        return self.stop_event is not None and self.stop_event.is_set()

    def _fetch(self, url: str) -> Tuple[Optional[bytes], str, Dict[str, str]]:
        resp = open_http(url, headers=self.headers, timeout=self.timeout, proxy=self.proxy)
        try:
            if resp.status >= 400:
                self.errors.append(f"{resp.status} {url}")
                return None, url, {}
            data = resp.read(1024 * 1024 * 1024 + 1)
            if len(data) > 1024 * 1024 * 1024:
                raise DownloadError("镜像文件过大，已中止")
            return data, url, {k.lower(): v for k, v in resp.getheaders()}
        finally:
            resp.close()

    def _local_path(self, url: str) -> Path:
        u = urllib.parse.urlsplit(url)
        path = u.path or "/"
        if path.endswith("/"):
            path += "index.html"
        elif "." not in path.rsplit("/", 1)[-1]:
            path += "/index.html"
        rel = sanitize_relpath([path])
        p = self.dest / rel
        if u.query and not p.suffix:
            p = p.with_name(p.name + "_" + re.sub(r"[^\w]+", "_", u.query)[:40])
        return p

    def run(self):
        from .scraper import extract_links
        while self.pending and not self._stop():
            url, d = self.pending.pop(0)
            if url in self.visited:
                continue
            if urllib.parse.urlsplit(url).hostname != self.host:
                continue
            self.visited.add(url)
            try:
                data, _, hdrs = self._fetch(url)
            except Exception as e:
                self.errors.append(str(e))
                continue
            if data is None:
                continue
            local = self._local_path(url)
            local.parent.mkdir(parents=True, exist_ok=True)
            ext = local.suffix.lower()
            if ext in TEXT_EXT or ext in ("", ".html"):
                try:
                    text = data.decode("utf-8", errors="replace")
                except Exception:
                    text = data.decode("latin-1", errors="replace")
                text = self._rewrite(text, url, d)
                local.write_text(text, encoding="utf-8", errors="replace")
                if d < self.depth:
                    for link in extract_links(text, url):
                        if link not in self.visited and urllib.parse.urlsplit(link).hostname == self.host:
                            self.pending.append((link, d + 1))
            else:
                local.write_bytes(data)
            self.downloaded += 1
            self.total = max(self.total, len(self.visited) + len(self.pending))
            if self.progress_cb:
                self.progress_cb(self.downloaded, self.total)
        return self.downloaded, self.errors

    def _rewrite(self, html: str, base_url: str, depth: int) -> str:
        """把 HTML/CSS/JS 中的绝对链接重写为本地相对路径。"""
        parser = _LinkParser()
        parser.feed(html)
        # 计算当前页面相对根的深度
        u = urllib.parse.urlsplit(base_url)
        path_parts = [p for p in u.path.split("/") if p]
        prefix = "../" * max(0, len(path_parts) - 1)
        replacements = []
        for raw, tag, attr in parser.links:
            if raw.startswith(("javascript:", "mailto:", "#", "data:", "tel:")):
                continue
            abs_url = urllib.parse.urljoin(base_url, raw)
            if not abs_url.startswith(("http://", "https://")):
                continue
            if urllib.parse.urlsplit(abs_url).hostname != self.host:
                continue
            local = self._local_path(abs_url)
            try:
                rel = os.path.relpath(local, self.dest)
            except ValueError:
                continue
            rel = rel.replace("\\", "/")
            replacements.append((raw, prefix + rel))
        for raw, new in replacements:
            html = html.replace(f'"{raw}"', f'"{new}"').replace(f"'{raw}'", f"'{new}'")
        return html
