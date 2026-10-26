"""协作模式：任务导出/导入 .edmtask，动作链模板 .edmchain。"""
import json, time
from pathlib import Path
from typing import List, Dict, Any, Optional

from .models import DownloadTask, ActionChain

EDMTASK_VERSION = "2.0"
EDMCHAIN_VERSION = "2.0"


def export_tasks(tasks: List[dict], path: Path) -> Path:
    """导出任务为 .edmtask 文件。tasks 为 DownloadTask.to_dict() 列表。"""
    payload = {"version": EDMTASK_VERSION, "tasks": []}
    for t in tasks:
        payload["tasks"].append({
            "url": t.get("url", ""),
            "filename": t.get("filename", ""),
            "save_path": t.get("save_path", ""),
            "threads": int(t.get("threads") or 8),
            "referer": t.get("referer", ""),
            "cookie": t.get("cookie", ""),
            "user_agent": t.get("user_agent", ""),
            "note": t.get("note", ""),
            "media_quality": t.get("media_quality", "auto"),
            "mirror_depth": int(t.get("mirror_depth") or 2),
            "to_vault": bool(t.get("to_vault")),
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(float(t.get("created_at") or time.time()))),
        })
    p = Path(path)
    if not p.suffix:
        p = p.with_suffix(".edmtask")
    p.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return p


def import_tasks(path: Path) -> List[DownloadTask]:
    """解析 .edmtask，返回任务列表（未入库，由调用方确认添加）。"""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, list):
        tasks = data
    elif isinstance(data, dict):
        tasks = data.get("tasks", [])
    else:
        raise ValueError("文件格式无效")
    out = []
    for item in tasks:
        url = item.get("url", "")
        if not url.startswith(("http://", "https://", "ftp://", "sftp://")):
            continue
        t = DownloadTask(
            url=url,
            filename=item.get("filename") or "",
            save_path=item.get("save_path") or "",
            threads=int(item.get("threads") or 8),
            referer=item.get("referer", ""),
            cookie=item.get("cookie", ""),
            user_agent=item.get("user_agent", ""),
            note=item.get("note", ""),
            media_quality=item.get("media_quality", "auto"),
            mirror_depth=int(item.get("mirror_depth") or 2),
            to_vault=bool(item.get("to_vault")),
        )
        out.append(t)
    return out


def export_chain(chain: ActionChain, path: Path) -> Path:
    p = Path(path)
    if not p.suffix:
        p = p.with_suffix(".edmchain")
    p.write_text(json.dumps(chain.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    return p


def import_chain(path: Path) -> ActionChain:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return ActionChain.from_dict(data)
