"""文件系统安全工具：文件名/相对路径净化，防止目录穿越与 Windows 非法名。"""
import re
from pathlib import Path
from typing import Iterable, List

_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1, 10)} | {f"LPT{i}" for i in range(1, 10)}


def sanitize_filename(name: str, fallback: str = "download") -> str:
    """把任意字符串变成安全的单层文件名（去掉路径、非法字符、保留名、尾点空格）。"""
    text = (name or "").replace("\\", "/").rsplit("/", 1)[-1]
    text = _ILLEGAL.sub("_", text).strip().strip(". ")
    if not text or text in (".", ".."):
        return fallback
    if text.split(".", 1)[0].upper() in _RESERVED:
        text = "_" + text
    if len(text) > 200:
        root, dot, ext = text.rpartition(".")
        if dot and 0 < len(ext) <= 16:
            text = root[: 200 - len(ext) - 1] + "." + ext
        else:
            text = text[:200]
    return text or fallback


def sanitize_relpath(parts: Iterable[str], fallback: str = "download") -> str:
    """净化相对路径的分量序列：丢弃 . .. 空段，替换非法字符，返回以 / 连接的安全路径。"""
    cleaned: List[str] = []
    for part in parts:
        for seg in str(part or "").replace("\\", "/").split("/"):
            seg = _ILLEGAL.sub("_", seg).strip().strip(". ")
            seg = seg.replace("..", "_")
            if seg and seg not in (".", ".."):
                cleaned.append(seg)
    return "/".join(cleaned) or fallback


def is_path_within(path: Path, root: Path) -> bool:
    """解析两端后再判断包含关系，避免 Windows 8.3 短路径与长路径误判。"""
    try:
        Path(path).resolve().relative_to(Path(root).resolve())
    except (OSError, RuntimeError, ValueError):
        return False
    return True
