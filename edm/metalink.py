"""最小 Metalink 解析：提取可用镜像 URL 与 sha-256。"""
import xml.etree.ElementTree as ET


def parse_metalink(text: str) -> dict:
    root = ET.fromstring(text)
    urls = []
    sha256 = ""
    for el in root.iter():
        tag = el.tag.split("}")[-1].lower()
        if tag == "url" and el.text:
            value = el.text.strip()
            if value.startswith(("http://", "https://", "ftp://")):
                urls.append(value)
        elif tag == "hash" and (el.get("type") or "").lower() == "sha-256" and el.text:
            sha256 = el.text.strip().lower()
    seen = set()
    unique = []
    for u in urls:
        if u not in seen:
            seen.add(u)
            unique.append(u)
    return {"urls": unique, "sha256": sha256}
