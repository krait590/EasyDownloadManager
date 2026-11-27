"""站点资源抓取：解析网页，提取图片、视频、文档、压缩包等资源链接。"""
import re, urllib.parse
from html.parser import HTMLParser
from typing import List, Dict, Tuple

from .httpclient import open_http, DownloadError

RESOURCE_EXT = {
    "图片": [".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".svg", ".ico"],
    "视频": [".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".webm", ".ts", ".m4v", ".m3u8"],
    "音频": [".mp3", ".wav", ".flac", ".aac", ".ogg", ".m4a", ".wma"],
    "文档": [".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".txt", ".md", ".epub"],
    "压缩包": [".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz"],
    "软件": [".exe", ".msi", ".dmg", ".deb", ".rpm", ".AppImage", ".apk"],
}

class _LinkParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []          # (url, tag, attr)
    def handle_starttag(self, tag, attrs):
        d = dict(attrs)
        for attr in ("href", "src", "data-src", "data-original"):
            if d.get(attr):
                self.links.append((d[attr], tag, attr))

def classify_ext(url: str) -> Tuple[str, str]:
    """返回 (类型, 扩展名)。"""
    path = urllib.parse.urlsplit(url).path.lower()
    for kind, exts in RESOURCE_EXT.items():
        for e in exts:
            if path.endswith(e):
                return kind, e
    return "链接", ""

def is_resource_url(url: str) -> bool:
    kind, _ = classify_ext(url)
    return kind != "链接"

def fetch_html(url: str, headers: dict = None, timeout: int = 30, proxy: str = "") -> Tuple[str, str]:
    """抓取页面 HTML，返回 (html, final_url)。"""
    resp = open_http(url, headers=headers or {}, timeout=timeout, proxy=proxy)
    try:
        if resp.status >= 400:
            raise DownloadError(f"服务器返回 {resp.status}", status_code=resp.status)
        data = resp.read(8 * 1024 * 1024 + 1)
        if len(data) > 8 * 1024 * 1024:
            raise DownloadError("页面过大，已中止抓取")
        return data.decode("utf-8", errors="replace"), url
    finally:
        resp.close()

def scrape_resources(page_url: str, headers: dict = None, timeout: int = 30,
                     proxy: str = "") -> List[Dict[str, str]]:
    """抓取页面并提取资源链接，返回 [{"url","kind","ext","tag"}...]。"""
    html, final = fetch_html(page_url, headers, timeout, proxy)
    parser = _LinkParser()
    parser.feed(html)
    seen = set()
    out = []
    for raw, tag, attr in parser.links:
        if raw.startswith(("javascript:", "mailto:", "#", "data:", "tel:")):
            continue
        url = urllib.parse.urljoin(final, raw)
        if not url.startswith(("http://", "https://", "ftp://")):
            continue
        if url in seen:
            continue
        seen.add(url)
        kind, ext = classify_ext(url)
        if kind != "链接":
            out.append({"url": url, "kind": kind, "ext": ext, "tag": tag})
    # 追加 m3u8 引用（video 标签中的 src）
    for raw, tag, attr in parser.links:
        if attr == "src" and raw.lower().endswith(".m3u8"):
            url = urllib.parse.urljoin(final, raw)
            if url not in seen:
                seen.add(url)
                out.append({"url": url, "kind": "视频", "ext": ".m3u8", "tag": tag})
    return out

def extract_links(html: str, base_url: str) -> List[str]:
    parser = _LinkParser()
    parser.feed(html)
    out = []
    for raw, tag, attr in parser.links:
        url = urllib.parse.urljoin(base_url, raw)
        if url.startswith(("http://", "https://")):
            out.append(url)
    return out
