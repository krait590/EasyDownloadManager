"""自动分类归档：按扩展名/正则把下载完成的文件移动到分类目录，按日期建子文件夹。"""
import re, shutil, time
from pathlib import Path
from typing import List, Dict, Optional, Tuple


def sanitize(name: str) -> str:
    return re.sub(r'[\\/:*?"<>|]', "_", name).strip() or "未命名"

def match_category(rules: List[Dict], filename: str) -> Optional[str]:
    """根据规则返回分类名（None = 不归档）。规则形如 {"name","extensions","regex"}。"""
    fname = filename.lower()
    for rule in rules:
        if rule.get("regex"):
            try:
                if re.search(rule["regex"], filename, re.I):
                    return rule["name"]
            except re.error:
                pass
        for ext in rule.get("extensions", []):
            if fname.endswith(ext.lower()):
                return rule["name"]
    return None


def category_names(rules: List[Dict]) -> List[str]:
    """分类规则中定义的分类名（保持顺序、去重、忽略空名）。"""
    out: List[str] = []
    for r in rules or []:
        n = (r.get("name") or "").strip()
        if n and n not in out:
            out.append(n)
    return out


def category_of(filename: str, rules: List[Dict]) -> str:
    """按扩展名/正则判断文件所属分类；未命中时归入兜底分类（无扩展名规则）或“其它”。"""
    name = match_category(rules, filename or "")
    if name:
        return name
    for rule in rules or []:
        if not rule.get("extensions") and not rule.get("regex"):
            n = (rule.get("name") or "").strip()
            if n:
                return n
    return "其它"


def default_save_dir(category: str, rules: List[Dict], categories_root: str,
                     save_dirs: Optional[Dict[str, str]] = None) -> str:
    """分类对应的保存目录：优先用户自定义，否则回退到 categories_root/分类名。"""
    custom = (save_dirs or {}).get(category)
    if custom:
        return custom
    root = categories_root or "."
    return str(Path(root) / sanitize(category))

def archive_file(path: Path, rules: List[Dict], root: Path,
                 auto_rename: bool = True) -> Optional[Path]:
    """归档文件，返回新路径；无可匹配规则时返回 None。"""
    path = Path(path)
    if not path.exists():
        return None
    cat = match_category(rules, path.name)
    if cat is None or cat == "其他":
        return None
    date_dir = time.strftime("%Y-%m-%d")
    target_dir = Path(root) / sanitize(cat) / date_dir
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / path.name
    if target.exists():
        stem, suffix = path.stem, path.suffix
        target = target_dir / f"{stem}_{int(time.time())}{suffix}"
    shutil.move(str(path), str(target))
    return target
