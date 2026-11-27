"""轻量链接解析器（decrypter 链）：在探测/下载前把链接改写成更直接的地址。

内置：HuggingFace resolve -> hf-mirror；GitHub blob -> raw。可通过 register() 扩展。
"""
import re
from typing import Callable, List
from urllib.parse import urlsplit, urlunsplit

Resolver = Callable[[str], str]
_resolvers: List[Resolver] = []


def register(fn: Resolver) -> Resolver:
    _resolvers.append(fn)
    return fn


def resolve_url(url: str) -> str:
    """依次应用解析器，任一返回不同地址即采用；异常忽略，保证不影响原下载。"""
    current = (url or "").strip()
    for fn in list(_resolvers):
        try:
            nxt = fn(current)
        except Exception:
            nxt = None
        if nxt and nxt != current:
            current = nxt
    return current


@register
def _huggingface_to_mirror(url: str) -> str:
    parts = urlsplit(url)
    if (parts.hostname or "").lower() in ("huggingface.co", "www.huggingface.co") and "/resolve/" in parts.path:
        return urlunsplit((parts.scheme or "https", "hf-mirror.com", parts.path, parts.query, parts.fragment))
    return url


@register
def _github_blob_to_raw(url: str) -> str:
    m = re.match(r"^https?://(?:www\.)?github\.com/([^/]+)/([^/]+)/blob/([^/]+)/(.+)$", url)
    if m:
        return f"https://raw.githubusercontent.com/{m.group(1)}/{m.group(2)}/{m.group(3)}/{m.group(4)}"
    return url
