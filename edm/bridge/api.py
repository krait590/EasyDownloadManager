"""pywebview 桥接层：把引擎能力暴露给前端 JS（window.pywebview.api.*）。

所有公开方法都返回 dict：成功 {"ok": True, ...}，失败 {"ok": False, "error": "..."}，
绝不向 JS 抛异常。引擎事件通过 window.EDM.emit(name, payload) 推送到前端。
"""
import json
import os
import re
import shutil
import subprocess
import functools
from pathlib import Path
from urllib.parse import urlsplit, unquote
from typing import Any, Callable, List, Optional

import webview

from ..models import DownloadTask, ActionChain
from ..config import DEFAULT_CONFIG
from ..fsutil import sanitize_filename
from .. import actionchain
from ..torrent import MAX_TORRENT_BYTES
from ..updater import UpdateError, UpdateManager


# 过滤用的状态分组
_ACTIVE_STATUS = ("queued", "running", "paused", "mirroring", "scraping")
_DONE_STATUS = ("completed",)
_FAILED_STATUS = ("failed", "cancelled")


def _safe(fn):
    """把方法异常统一包成 {"ok": False, "error": ...}。"""
    @functools.wraps(fn)
    def wrapper(self, *args, **kwargs):
        try:
            return fn(self, *args, **kwargs)
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
    return wrapper


def _jsonable(value: Any) -> Any:
    """去掉无法 JSON 序列化的值（如引擎持有的 vault_sink 等运行时对象）。"""
    try:
        json.dumps(value)
        return value
    except Exception:
        return None


def _public_task(t: dict) -> dict:
    source = dict(t or {})
    extra = dict(source.get("extra") or {})
    headers = extra.pop("request_headers", {}) or extra.pop("browser_request_headers", {}) or {}
    if headers:
        extra["request_header_names"] = sorted(headers.keys())
    extra.pop("cookie", None)
    extra.pop("proxy_pass", None)
    torrent_metadata_present = bool(extra.pop("torrent_data_b64", None))
    torrent_metadata_present = torrent_metadata_present or bool(extra.get("torrent_path"))
    extra.pop("torrent_path", None)
    if torrent_metadata_present:
        extra["torrent_metadata_present"] = True
    result = {k: _jsonable(v) for k, v in source.items()
              if k not in {"cookie", "proxy_pass", "secrets", "vault_sink"}}
    result["cookie"] = ""
    result["proxy_pass"] = ""
    result["cookie_present"] = bool(source.get("cookie"))
    result["proxy_pass_present"] = bool(source.get("proxy_pass"))
    result["extra"] = _jsonable(extra) or {}
    return result


def _guess_filename(url: str) -> str:
    name = unquote(urlsplit(url or "").path.rsplit("/", 1)[-1] if "/" in urlsplit(url or "").path else "")
    return name or "download"


def _filename_from_cd(content_disposition: str) -> str:
    """从 Content-Disposition 解析文件名（优先 RFC 5987 filename*）。"""
    if not content_disposition:
        return ""
    match = re.search(r"filename\*\s*=\s*UTF-8''([^;]+)", content_disposition, re.I)
    if match:
        return unquote(match.group(1).strip().strip('"'))
    match = re.search(r'filename\s*=\s*"?([^";]+)"?', content_disposition, re.I)
    return match.group(1).strip() if match else ""


def _file_type(filename: str, content_type: str = "") -> str:
    """资源类型：优先文件扩展名，其次 MIME 子类型。"""
    suffix = Path(filename or "").suffix.lstrip(".")
    if suffix:
        return suffix.lower()
    ctype = (content_type or "").split(";")[0].strip().lower()
    if "/" in ctype:
        sub = ctype.split("/", 1)[1].strip()
        if sub:
            return sub
    return "文件"


def _expand_metalink(url: str) -> Optional[dict]:
    """若 URL 是 Metalink（.metalink/.meta4），抓取并解析出主地址、镜像与 sha256。"""
    if not urlsplit(url).path.lower().endswith((".metalink", ".meta4")):
        return None
    try:
        from ..httpclient import open_http
        from ..metalink import parse_metalink
        resp = open_http(url, timeout=20, follow_redirects=True)
        try:
            body = resp.read(2 * 1024 * 1024 + 1)
        finally:
            resp.close()
        parsed = parse_metalink(body.decode("utf-8", "replace"))
        if not parsed["urls"]:
            return None
        return {"url": parsed["urls"][0], "mirrors": parsed["urls"][1:], "sha256": parsed["sha256"]}
    except Exception:
        return None


class BridgeAPI:
    """暴露给 JS 的 API 集合。window_getter 为无参函数，返回当前 webview 窗口。"""

    def __init__(self, engine, window_getter: Callable[[], Any]):
        self.engine = engine
        self._window_getter = window_getter
        self.browser_service = None
        self.components = getattr(engine, "components", None)
        self.runtime = None
        self.updater = UpdateManager(engine.config, root=self.engine.data_dir / "updates")

    # ---------- 内部工具 ----------
    def _window(self):
        try:
            return self._window_getter()
        except Exception:
            return None

    def _push(self, name: str, payload: dict):
        """把引擎事件推送到前端（窗口不可用或异常时静默忽略）。"""
        try:
            if name in {"task_added", "task_updated", "task_removed", "task_finished"}:
                task_id = (payload or {}).get("id")
                task = self.engine.tasks.get(task_id)
                if task and (task.get("to_vault") or task.get("stealth")):
                    return
            win = self._window()
            if win is None:
                return
            win.evaluate_js(
                f"window.EDM && window.EDM.emit({json.dumps(name)}, {json.dumps(payload)})")
        except Exception:
            pass

    def _path_of(self, task_id: str) -> Optional[Path]:
        t = self.engine.get_task(task_id)
        if not t:
            return None
        p = t.get("result_path") or ""
        if not p and t.get("save_path") and t.get("filename"):
            p = str(Path(t["save_path"]) / t["filename"])
        return Path(p) if p else None

    # ---------- 任务 ----------
    @_safe
    def list_tasks(self, filter: str = "all") -> dict:
        f = (filter or "all").lower()
        if f == "running":
            wanted = _ACTIVE_STATUS
        elif f == "done":
            wanted = _DONE_STATUS
        elif f == "failed":
            wanted = _FAILED_STATUS
        else:
            wanted = None
        rows = [t for t in self.engine.tasks.values() if not t.get("to_vault")]
        if wanted:
            rows = [t for t in rows if t.get("status") in wanted]
        rows.sort(key=lambda t: float(t.get("created_at") or 0), reverse=True)
        return {"ok": True, "tasks": [_public_task(t) for t in rows]}

    @_safe
    def task_detail(self, task_id: str) -> dict:
        t = self.engine.get_task(task_id)
        if not t or t.get("to_vault"):
            # 隐私空间任务在主空间视角下不存在
            return {"ok": False, "error": "任务不存在"}
        return {"ok": True, "task": _public_task(t)}

    @_safe
    def add_task(self, opts: Optional[dict] = None) -> dict:
        opts = dict(opts or {})
        paused = bool(opts.pop("paused", False))
        urls = opts.pop("urls", None) or []
        if not urls:
            urls = [opts.get("url") or ""]
        created: List[str] = []
        public_created: List[str] = []
        public_names: List[str] = []
        from ..resolvers import resolve_url
        for u in urls:
            u = resolve_url((u or "").strip())
            if not u:
                continue
            metalink = _expand_metalink(u)
            if metalink:
                u = metalink["url"]
            data = dict(opts)
            data["url"] = u
            if metalink:
                extra = dict(data.get("extra") or {})
                if metalink.get("mirrors"):
                    extra["mirrors"] = metalink["mirrors"]
                data["extra"] = extra
                if metalink.get("sha256") and not data.get("expected_hash"):
                    data["expected_hash"] = "sha256:" + metalink["sha256"]
            fields = {k: v for k, v in data.items()
                      if k in DownloadTask.__dataclass_fields__ and k != "id"}
            task = DownloadTask(**fields)
            if task.task_type == "file":
                low = u.lower()
                if low.startswith("magnet:"):
                    from ..torrent import parse_magnet
                    try:
                        task.filename = parse_magnet(u)["name"]
                    except Exception:
                        task.filename = ""
                    task.task_type = "bt"
                else:
                    parsed = urlsplit(u)
                    if (parsed.scheme.lower() in ("http", "https")
                            and parsed.path.lower().endswith(".torrent")):
                        task.task_type = "bt"
            if not task.filename:
                task.filename = _guess_filename(u)
            if not task.save_path:
                task.save_path = self.engine.save_dir_for(task.filename or "")
            task_id = self.engine.add_task(task, paused=paused)
            created.append(task_id)
            row = self.engine.get_task(task_id) or {}
            if not (row.get("to_vault") or row.get("stealth")):
                public_created.append(task_id)
                public_names.append(str(row.get("filename") or task.filename or ""))
        if not created:
            return {"ok": False, "error": "缺少 URL"}
        if public_created:
            self.engine.events.emit("download_started", {
                "id": public_created[0],
                "ids": public_created,
                "count": len(public_created),
                "filename": public_names[0] if public_names else "",
                "source": "manual",
                "paused": paused,
            })
        return {"ok": True, "id": created[0], "ids": created, "count": len(created)}

    @_safe
    def probe_links(self, opts: Optional[dict] = None) -> dict:
        """解析链接元信息：http(s) 直链做 HEAD（失败降级 GET）探测，magnet 返回基本信息。"""
        from concurrent.futures import ThreadPoolExecutor

        opts = dict(opts or {})
        raw_urls = opts.get("urls")
        if raw_urls is None:
            raw_urls = [opts.get("url") or ""]
        # (原始输入, 去引号用于解析)；回传原始输入便于前端行对齐
        pairs = []
        for raw in raw_urls:
            original = str(raw or "").strip()
            cleaned = original.strip('"').strip("'")
            if cleaned:
                pairs.append((original, cleaned))
        if not pairs:
            return {"ok": True, "items": []}

        proxy = str(opts.get("proxy") or "")
        proxy_user = str(opts.get("proxy_user") or "")
        proxy_pass = str(opts.get("proxy_pass") or "")
        referer = str(opts.get("referer") or "")
        cookie = str(opts.get("cookie") or "")
        user_agent = str(opts.get("user_agent") or "")
        try:
            timeout = max(3, min(60, int(opts.get("timeout") or 15)))
        except (TypeError, ValueError):
            timeout = 15

        def probe_one(pair) -> dict:
            from ..httpclient import DownloadError, guess_filename_from_url, probe_url
            from ..resolvers import resolve_url

            original, u = pair
            u = resolve_url(u)
            if u.lower().startswith("magnet:"):
                name = ""
                try:
                    from ..torrent import parse_magnet
                    name = parse_magnet(u).get("name") or ""
                except Exception:
                    name = ""
                return {"url": original, "ok": True, "final_url": u,
                        "filename": name or "磁力任务", "size": None,
                        "type": "bt", "range_supported": False, "status_code": 0}

            scheme = urlsplit(u).scheme.lower()
            if scheme not in ("http", "https"):
                return {"url": original, "ok": False, "error": "请输入 http(s) 或磁力链接"}

            headers = {}
            if user_agent:
                headers["User-Agent"] = user_agent
            if referer:
                headers["Referer"] = referer
            if cookie:
                headers["Cookie"] = cookie
            common = dict(headers=headers or None, timeout=timeout, proxy=proxy,
                          proxy_user=proxy_user, proxy_pass=proxy_pass)
            try:
                try:
                    resp_headers, code, final_url = probe_url(u, method="HEAD", **common)
                except DownloadError:
                    resp_headers, code, final_url = probe_url(u, method="GET", **common)
                if code >= 400:
                    return {"url": original, "ok": False, "status_code": code,
                            "error": f"服务器返回 {code}"}
                total = int(resp_headers.get("content-length") or 0)
                filename = (_filename_from_cd(resp_headers.get("content-disposition", ""))
                            or guess_filename_from_url(final_url) or "download")
                return {"url": original, "ok": True, "final_url": final_url,
                        "filename": filename, "size": total,
                        "type": _file_type(filename, resp_headers.get("content-type", "")),
                        "range_supported": "bytes" in resp_headers.get("accept-ranges", "").lower(),
                        "status_code": code}
            except Exception as exc:
                return {"url": original, "ok": False, "error": str(exc)}

        with ThreadPoolExecutor(max_workers=max(1, min(8, len(pairs)))) as pool:
            items = list(pool.map(probe_one, pairs))
        return {"ok": True, "items": items}

    @_safe
    def disk_usage(self, path: str = "") -> dict:
        """返回指定目录（或其所在盘）的剩余/总空间，供「下载到」显示。"""
        import shutil

        candidates = []
        target = (path or "").strip()
        if target.startswith("\\\\") or target.startswith("//"):
            return {"ok": False, "error": "不支持网络路径"}
        if target:
            p = Path(target)
            candidates.append(p)
            if p.anchor:
                candidates.append(Path(p.anchor))
        candidates.append(Path.home())
        for cand in candidates:
            try:
                usage = shutil.disk_usage(str(cand))
                return {"ok": True, "free": usage.free, "total": usage.total}
            except Exception:
                continue
        return {"ok": False, "error": "无法读取磁盘信息"}

    @_safe
    def pause_task(self, task_id: str) -> dict:
        self.engine.pause(task_id)
        return {"ok": True, "id": task_id}

    @_safe
    def resume_task(self, task_id: str) -> dict:
        self.engine.resume(task_id)
        return {"ok": True, "id": task_id}

    @_safe
    def delete_task(self, task_id: str, to_trash: bool = True) -> dict:
        self.engine.delete(task_id, to_trash=bool(to_trash))
        return {"ok": True, "id": task_id}

    @_safe
    def pause_tasks(self, ids: Optional[list] = None) -> dict:
        n = 0
        for tid in ids or []:
            if tid in self.engine.tasks:
                self.engine.pause(tid)
                n += 1
        return {"ok": True, "count": n}

    @_safe
    def resume_tasks(self, ids: Optional[list] = None) -> dict:
        n = 0
        for tid in ids or []:
            if tid in self.engine.tasks:
                self.engine.resume(tid)
                n += 1
        return {"ok": True, "count": n}

    @_safe
    def delete_tasks(self, ids: Optional[list] = None, to_trash: bool = True) -> dict:
        n = 0
        for tid in ids or []:
            if tid in self.engine.tasks:
                self.engine.delete(tid, to_trash=bool(to_trash))
                n += 1
        return {"ok": True, "count": n}

    @_safe
    def retry_failed(self) -> dict:
        n = 0
        for tid, t in list(self.engine.tasks.items()):
            if t.get("status") == "failed" and not t.get("to_vault"):
                self.engine.resume(tid)
                n += 1
        return {"ok": True, "count": n}

    @_safe
    def vault_tasks(self) -> dict:
        """隐私空间页任务列表：未挂载时返回空（不泄露任务存在性）。"""
        if not self.engine.vault.is_mounted():
            return {"ok": True, "tasks": []}
        rows = [t for t in self.engine.tasks.values() if t.get("to_vault")]
        rows.sort(key=lambda t: float(t.get("created_at") or 0), reverse=True)
        return {"ok": True, "tasks": [_public_task(t) for t in rows]}

    @_safe
    def add_torrent_file(self, name: str, b64: str, save_path: str = "",
                         to_vault: bool = False) -> dict:
        import base64
        from ..torrent import Torrent
        try:
            data = base64.b64decode((b64 or "").split(",")[-1], validate=True)
            if not data or len(data) > MAX_TORRENT_BYTES:
                return {"ok": False, "error": "BT 种子文件为空或过大"}
            fname = Path(name or "task.torrent").name or "task.torrent"
            tor = Torrent(data=data)
        except Exception:
            return {"ok": False, "error": "无法解析种子文件"}
        task = DownloadTask(
            url=name, filename=tor.name,
            save_path=save_path or self.engine.save_dir_for(tor.name),
            to_vault=bool(to_vault), task_type="bt",
            extra={"torrent_file_name": fname,
                   "torrent_data_b64": base64.b64encode(data).decode("ascii")},
        )
        tid = self.engine.add_task(task)
        return {"ok": True, "id": tid, "name": tor.name}

    @_safe
    def import_dropped_task(self, name: str, b64: str) -> dict:
        import base64
        import tempfile
        from .. import collab
        data = base64.b64decode((b64 or "").split(",")[-1])
        fname = Path(name or "task.edmtask").name
        tmpdir = Path(tempfile.mkdtemp(prefix="edm-import-"))
        path = tmpdir / fname
        path.write_bytes(data)
        low = fname.lower()
        if low.endswith(".edmtask"):
            tasks = collab.import_tasks(path)
            n = 0
            for t in tasks:
                self.engine.add_task(t)
                n += 1
            return {"ok": True, "count": n}
        if low.endswith(".edmchain"):
            c = collab.import_chain(path)
            self.engine.db.save_chain({"name": c.name, "trigger": c.trigger,
                                       "conditions": c.conditions, "actions": c.actions})
            return {"ok": True, "name": c.name}
        return {"ok": False, "error": "不支持的文件类型"}

    @_safe
    def redownload(self, snapshot_id: int) -> dict:
        tid = self.engine.redownload(int(snapshot_id))
        return {"ok": True, "id": tid}

    @_safe
    def redownload_task(self, task_id: str, save_path: str = "",
                        overwrite: bool = True) -> dict:
        tid = self.engine.redownload_existing(
            task_id, save_path=save_path or None, overwrite=bool(overwrite))
        return {"ok": True, "id": tid}

    @_safe
    def open_file(self, task_id: str) -> dict:
        p = self._path_of(task_id)
        if not p or not p.exists():
            return {"ok": False, "error": "文件不存在"}
        os.startfile(str(p))
        return {"ok": True, "path": str(p)}

    @_safe
    def open_folder(self, task_id: str) -> dict:
        p = self._path_of(task_id)
        if not p:
            return {"ok": False, "error": "文件不存在"}
        target = p if p.exists() else p.parent
        subprocess.Popen(["explorer", "/select,", str(target)])
        return {"ok": True, "path": str(target)}

    @_safe
    def share_task(self, task_id: str) -> dict:
        p = self._path_of(task_id)
        if not p or not p.exists():
            return {"ok": False, "error": "文件不存在"}
        try:
            os.startfile(str(p), "share")
            return {"ok": True, "path": str(p)}
        except OSError:
            # 部分 Windows 版本没有 Share shell verb，退回复制文件路径仍可粘贴分享。
            import pyperclip
            pyperclip.copy(str(p))
            return {"ok": True, "path": str(p), "copied": True}

    @_safe
    def move_task(self, task_id: str, target_dir: str = "") -> dict:
        t = self.engine.get_task(task_id)
        if not t:
            return {"ok": False, "error": "任务不存在"}
        source = self._path_of(task_id)
        if not source or not source.exists() or not source.is_file():
            return {"ok": False, "error": "文件不存在"}

        target_value = (target_dir or "").strip()
        if not target_value:
            win = self._window()
            if win is None:
                return {"ok": False, "error": "窗口不可用"}
            picked = win.create_file_dialog(webview.FOLDER_DIALOG, allow_multiple=False)
            if not picked:
                return {"ok": True, "cancelled": True}
            target_value = str(picked[0])
        destination_dir = Path(target_value)
        if not destination_dir.is_dir():
            return {"ok": False, "error": "目标目录不存在"}
        if destination_dir.resolve() == source.parent.resolve():
            return {"ok": True, "cancelled": True}
        destination = destination_dir / source.name
        if destination.exists():
            return {"ok": False, "error": "目标目录已存在同名文件"}

        shutil.move(str(source), str(destination))
        t["save_path"] = str(destination_dir)
        t["result_path"] = str(destination)
        self.engine.update_task(task_id)
        self.engine.events.emit("task_updated", task_id)
        return {"ok": True, "path": str(destination)}

    @_safe
    def rename_task(self, task_id: str, new_name: str) -> dict:
        t = self.engine.get_task(task_id)
        if not t:
            return {"ok": False, "error": "任务不存在"}
        requested = (new_name or "").strip()
        if not requested:
            return {"ok": False, "error": "文件名不能为空"}
        cleaned = sanitize_filename(requested)
        if cleaned != requested:
            return {"ok": False, "error": "文件名包含不允许的字符"}
        source = self._path_of(task_id)
        if not source or not source.exists() or not source.is_file():
            return {"ok": False, "error": "文件不存在"}
        if source.name == cleaned:
            return {"ok": True, "path": str(source)}
        destination = source.with_name(cleaned)
        if destination.exists():
            return {"ok": False, "error": "同名文件已存在"}
        source.rename(destination)
        t["filename"] = cleaned
        t["result_path"] = str(destination)
        self.engine.update_task(task_id)
        self.engine.events.emit("task_updated", task_id)
        return {"ok": True, "path": str(destination)}

    @_safe
    def task_properties(self, task_id: str) -> dict:
        t = self.engine.get_task(task_id)
        if not t:
            return {"ok": False, "error": "任务不存在"}
        p = self._path_of(task_id)
        exists = bool(p and p.exists())
        stat = p.stat() if exists else None
        return {
            "ok": True,
            "id": task_id,
            "path": str(p) if p else "",
            "filename": t.get("filename") or "",
            "url": t.get("url") or "",
            "save_path": t.get("save_path") or "",
            "status": t.get("status") or "",
            "engine": t.get("engine") or "auto",
            "downloaded": int(t.get("downloaded") or 0),
            "total_size": int(t.get("total_size") or 0),
            "exists": exists,
            "size": int(stat.st_size) if stat else 0,
            "modified_at": float(stat.st_mtime) if stat else 0.0,
            "created_at": t.get("created_at") or 0.0,
            "started_at": t.get("started_at") or 0.0,
            "finished_at": t.get("finished_at") or 0.0,
        }

    @_safe
    def open_path(self, path: str) -> dict:
        p = Path(path or "")
        if not p.exists():
            return {"ok": False, "error": "路径不存在"}
        if p.is_file():
            return {"ok": False, "error": "请使用“打开文件”打开单个文件"}
        os.startfile(str(p))
        return {"ok": True, "path": str(p)}

    @_safe
    def open_extension_dir(self) -> dict:
        from ..config import ensure_extension_dir
        p = ensure_extension_dir()
        os.startfile(str(p))
        return {"ok": True, "path": str(p)}

    @_safe
    def open_extensions_page(self, browser: str = "edge") -> dict:
        from ..runtime import open_extensions_page as launch
        return launch(str(browser or "edge"))

    @_safe
    def pause_all(self) -> dict:
        n = 0
        for tid, t in list(self.engine.tasks.items()):
            if t.get("status") in ("running", "paused") and not t.get("to_vault"):
                self.engine.pause(tid)
                n += 1
        return {"ok": True, "count": n}

    @_safe
    def resume_all(self) -> dict:
        n = 0
        for tid, t in list(self.engine.tasks.items()):
            if t.get("status") in ("running", "paused") and not t.get("to_vault"):
                self.engine.resume(tid)
                n += 1
        return {"ok": True, "count": n}

    @_safe
    def start_all(self) -> dict:
        n = 0
        for tid, t in list(self.engine.tasks.items()):
            if t.get("status") in ("queued", "failed") and not t.get("to_vault"):
                self.engine.resume(tid)
                n += 1
        return {"ok": True, "count": n}

    # ---------- 全局 ----------
    @_safe
    def stats(self) -> dict:
        self.engine.sample_stats()
        total_speed = 0
        active = 0
        for tid, h in self.engine.handles.items():
            t = self.engine.tasks.get(tid)
            if t and (t.get("to_vault") or t.get("stealth")):
                continue
            total_speed += h.speed
            if h.speed > 0 and not (t and t.get("to_vault")):
                active += 1
        data = {
            "total_speed": total_speed,
            "active": active,
            "active_tasks": len([tid for tid in self.engine.handles
                                 if not (self.engine.tasks.get(tid) or {}).get("to_vault")]),
            "queue": len([tid for tid in self.engine._queue
                          if not (self.engine.tasks.get(tid) or {}).get("to_vault")]),
        }
        return {"ok": True, **data}

    @_safe
    def set_speed_limit(self, kbps: int) -> dict:
        kbps = int(kbps or 0)
        self.engine.config.set("global_speed_limit", kbps)
        self.engine._global_limiter.set_limit(kbps)
        return {"ok": True, "kbps": kbps}

    # ---------- 嗅探 ----------
    @_safe
    def sniff_list(self, kind: Optional[str] = None) -> dict:
        items = [it.to_dict() for it in self.engine.sniffer.list(kind)]
        return {"ok": True, "items": items}

    @_safe
    def sniff_start(self) -> dict:
        self.engine.config.set("sniff_enabled", True)
        ok = bool(self.engine.start_sniffer())
        self.engine.events.emit("sniff_changed")
        return {"ok": ok, "running": ok, "url": self.engine.sniff_url,
                "mode": "browser-extension"}

    @_safe
    def sniff_stop(self) -> dict:
        self.engine.config.set("sniff_enabled", False)
        self.engine.stop_sniffer()
        self.engine.events.emit("sniff_changed")
        return {"ok": True, "running": False, "mode": "browser-extension"}

    @_safe
    def sniff_running(self) -> dict:
        return {"ok": True, "running": bool(self.engine.sniff_running()),
                "url": self.engine.sniff_url, "mode": "browser-extension"}

    @_safe
    def sniff_download(self, item_id: str) -> dict:
        item = self.engine.sniffer.get(item_id)
        if not item:
            return {"ok": False, "error": "资源不存在"}
        task = self.engine.sniff_task(item)
        tid = self.engine.add_task(task)
        return {"ok": True, "id": tid}

    @_safe
    def sniff_batch_download(self, ids: Optional[list] = None) -> dict:
        created: List[str] = []
        for item_id in ids or []:
            item = self.engine.sniffer.get(item_id)
            if item is None:
                continue
            created.append(self.engine.add_task(self.engine.sniff_task(item)))
        if created:
            self.engine.events.emit("sniff_changed")
        return {"ok": True, "ids": created, "count": len(created)}

    @_safe
    def sniff_remove(self, item_id: str) -> dict:
        self.engine.sniffer.remove(item_id)
        return {"ok": True, "id": item_id}

    @_safe
    def sniff_clear(self) -> dict:
        self.engine.sniffer.clear()
        return {"ok": True}

    # ---------- 浏览器集成 ----------
    @_safe
    def browser_status(self) -> dict:
        if self.runtime is not None:
            return {"ok": True, "status": self.runtime.browser_status()}
        return {"ok": False, "error": "浏览器运行时未启动"}

    @_safe
    def browser_pending(self) -> dict:
        if self.browser_service is None:
            return {"ok": True, "pending": []}
        return {"ok": True, "pending": self.browser_service.pending()}

    @_safe
    def browser_decide(self, opts: Optional[dict] = None) -> dict:
        if self.browser_service is None:
            return {"ok": False, "error": "浏览器运行时未启动"}
        return {"ok": True, "result": self.browser_service.decide(dict(opts or {}))}

    @_safe
    def browser_cancel_all(self) -> dict:
        if self.browser_service is None:
            return {"ok": False, "error": "浏览器运行时未启动"}
        return {"ok": True, "result": self.browser_service.cancel_all()}

    @_safe
    def browser_capture(self, opts: Optional[dict] = None) -> dict:
        if self.browser_service is None:
            return {"ok": False, "error": "浏览器运行时未启动"}
        return {"ok": True, "result": self.browser_service.capture(dict(opts or {}))}

    @_safe
    def browser_media_download(self, opts: Optional[dict] = None) -> dict:
        if self.browser_service is None:
            return {"ok": False, "error": "浏览器运行时未启动"}
        return self.browser_service.media_download(dict(opts or {}))

    @_safe
    def browser_rules_get(self) -> dict:
        from ..browser import BrowserRules
        return {"ok": True, "rules": BrowserRules(self.engine.config).public()}

    @_safe
    def browser_rules_set(self, rules: Optional[dict] = None) -> dict:
        from ..browser import BrowserRules
        data = dict(rules or {})
        manager = BrowserRules(self.engine.config)
        default = str(data.get("default") or "").lower()
        if default:
            if default not in {"ask", "edm", "browser"}:
                return {"ok": False, "error": "无效的默认模式"}
            self.engine.config.set("browser_default_mode", default)
        if "min_bytes" in data:
            self.engine.config.set("browser_intercept_min_bytes", max(0, int(data["min_bytes"])))
        if "site_rules" in data:
            from ..runtime import _clean_rules
            self.engine.config.set("browser_site_rules", _clean_rules(data.get("site_rules")))
        if "type_rules" in data:
            from ..runtime import _clean_rules
            self.engine.config.set("browser_type_rules", _clean_rules(data.get("type_rules")))
        if data.get("forget_scope") in {"site", "type"}:
            manager.forget(str(data["forget_scope"]), str(data.get("key") or ""))
        self.engine.events.emit("config_changed")
        return {"ok": True, "rules": manager.public()}

    # ---------- 组件 / aria2 ----------
    @_safe
    def components_status(self) -> dict:
        from .. import aria2
        if self.components is None:
            return {"ok": False, "error": "组件管理器未启动"}
        aria = aria2.health(self.engine.config)
        aria["running"] = bool(self.engine.aria2.proc and self.engine.aria2.proc.poll() is None)
        return {"ok": True, "components": self.components.status(), "aria2": aria}

    @_safe
    def component_install(self, name: str) -> dict:
        if self.components is None:
            return {"ok": False, "error": "组件管理器未启动"}
        def progress(_phase: str, done: int, total: int):
            self._push("component_progress", {"name": name, "done": done, "total": total})
        result = self.components.download(str(name), progress_cb=progress)
        self._push("components_changed", self.components.status())
        return {"ok": True, "component": result}

    @_safe
    def component_import(self, path: str) -> dict:
        if self.components is None:
            return {"ok": False, "error": "组件管理器未启动"}
        result = self.components.import_package(Path(path))
        self._push("components_changed", self.components.status())
        return {"ok": True, "component": result}

    # ---------- signed updates ----------
    @_safe
    def update_status(self) -> dict:
        return {"ok": True, "status": self.updater.status()}

    @_safe
    def update_check(self) -> dict:
        try:
            update = self.updater.check()
        except UpdateError as exc:
            if "downgrade or repeat" in str(exc):
                self.updater.last_error = ""
                return {"ok": True, "update": None, "status": self.updater.status(),
                        "message": "Already up to date"}
            raise
        self._push("update_changed", {"status": self.updater.status(), "update": update})
        return {"ok": True, "update": update, "status": self.updater.status()}

    @_safe
    def update_download(self) -> dict:
        def progress(done: int, total: int):
            self._push("update_progress", {"done": done, "total": total})
        path = self.updater.download(progress_cb=progress)
        self._push("update_changed", {"status": self.updater.status()})
        return {"ok": True, "path": str(path), "status": self.updater.status()}

    @_safe
    def update_import(self, path: str) -> dict:
        installer = self.updater.import_offline(Path(path))
        self._push("update_changed", {"status": self.updater.status()})
        return {"ok": True, "path": str(installer), "status": self.updater.status()}

    @_safe
    def update_install(self) -> dict:
        return {"ok": True, "result": self.updater.install()}

    # ---------- 加密空间 ----------
    @_safe
    def vault_status(self) -> dict:
        v = self.engine.vault
        return {"ok": True, "exists": bool(v.exists()), "mounted": bool(v.is_mounted())}

    @_safe
    def vault_create(self, password: str) -> dict:
        level = self.engine.config.get("vault_level", "aes128")
        self.engine.vault.create(password, level)
        self.engine.on_vault_unlocked()
        self.engine.events.emit("vault_changed")
        return {"ok": True, "exists": True, "mounted": True}

    @_safe
    def vault_mount(self, password: str) -> dict:
        self.engine.vault.mount(password)
        self.engine.on_vault_unlocked()
        self.engine.events.emit("vault_changed")
        return {"ok": True, "mounted": True}

    @_safe
    def vault_lock(self) -> dict:
        self.engine.on_vault_locked()
        self.engine.vault.lock()
        self.engine.events.emit("vault_changed")
        return {"ok": True, "mounted": False}

    @_safe
    def vault_list(self) -> dict:
        return {"ok": True, "entries": self.engine.vault.list_entries()}

    @_safe
    def vault_import(self, paths: Optional[list] = None) -> dict:
        # 逐文件处理并推送进度（vault_progress: {name, done, total}），
        # 单个文件失败不中断，失败项写入 errors
        paths = list(paths or [])
        n = len(paths)
        imported, errors = [], []
        for i, p in enumerate(paths):
            src = Path(p)
            self._push("vault_progress", {"name": src.name, "done": i, "total": n})
            try:
                if not src.exists():
                    raise FileNotFoundError("文件不存在")
                imported.append(self.engine.vault.encrypt_file(src, display_name=src.name))
            except Exception as exc:
                errors.append({"name": src.name, "error": str(exc)})
        self.engine.events.emit("vault_changed")
        return {"ok": True, "imported": imported, "count": n, "errors": errors}

    @_safe
    def vault_extract(self, entry_id: int, dest_dir: str) -> dict:
        out = self.engine.vault.extract(int(entry_id), Path(dest_dir))
        return {"ok": True, "path": str(out)}

    @_safe
    def vault_delete(self, entry_id: int) -> dict:
        self.engine.vault.delete_entry(int(entry_id))
        self.engine.events.emit("vault_changed")
        return {"ok": True, "id": int(entry_id)}

    @_safe
    def vault_rename(self, entry_id: int, new_name: str) -> dict:
        self.engine.vault.rename_entry(int(entry_id), new_name)
        self.engine.events.emit("vault_changed")
        return {"ok": True, "id": int(entry_id), "name": new_name}

    @_safe
    def vault_has_pattern(self) -> dict:
        v = self.engine.vault
        has = bool(v.exists()) and v.has_pattern()
        return {"ok": True, "has": bool(has)}

    @_safe
    def vault_set_pattern(self, seq: str) -> dict:
        self.engine.vault.set_pattern(seq)
        return {"ok": True}

    @_safe
    def vault_clear_pattern(self) -> dict:
        self.engine.vault.clear_pattern()
        return {"ok": True}

    @_safe
    def vault_mount_pattern(self, seq: str) -> dict:
        self.engine.vault.mount_pattern(seq)
        self.engine.on_vault_unlocked()
        self.engine.events.emit("vault_changed")
        return {"ok": True}

    # ---------- 动作链 ----------
    @_safe
    def chain_list(self) -> dict:
        return {"ok": True, "chains": self.engine.db.list_chains()}

    @_safe
    def chain_save(self, chain_dict: dict) -> dict:
        c = dict(chain_dict or {})
        cid = self.engine.db.save_chain({
            "id": c.get("id"),
            "name": c.get("name") or "新动作链",
            "trigger": c.get("trigger") or "download_complete",
            "conditions": c.get("conditions") or [],
            "actions": c.get("actions") or [],
            "enabled": bool(c.get("enabled", True)),
        })
        return {"ok": True, "id": cid}

    @_safe
    def chain_delete(self, name: str) -> dict:
        for c in self.engine.db.list_chains():
            if c["name"] == name:
                self.engine.db.delete_chain(c["id"])
                return {"ok": True, "name": name}
        return {"ok": False, "error": "动作链不存在"}

    @_safe
    def chain_run_test(self, chain_dict: dict, file_path: str) -> dict:
        chain = ActionChain.from_dict(chain_dict or {})
        result = actionchain.apply_chain(chain, Path(file_path), {})
        return {"ok": bool(result.get("ok")), "result": result}

    # ---------- 回收站 ----------
    @_safe
    def trash_list(self) -> dict:
        return {"ok": True, "snapshots": self.engine.db.list_snapshots()}

    @_safe
    def trash_restore(self, snapshot_id: int) -> dict:
        tid = self.engine.redownload(int(snapshot_id))
        return {"ok": True, "id": tid}

    @_safe
    def trash_purge(self) -> dict:
        rows = self.engine.db.list_snapshots("deleted")
        for r in rows:
            self.engine.db.delete_snapshot(r["id"])
        return {"ok": True, "count": len(rows)}

    @_safe
    def trash_purge_one(self, snapshot_id: int) -> dict:
        s = self.engine.db.get_snapshot(int(snapshot_id))
        if not s:
            return {"ok": False, "error": "记录不存在"}
        self.engine.db.delete_snapshot(int(snapshot_id))
        return {"ok": True, "id": int(snapshot_id)}

    @_safe
    def trash_file_exists(self, snapshot_id: int) -> dict:
        # 与快照记录的 save_path/filename 组合路径判断（同 redownload 的取值方式）
        s = self.engine.db.get_snapshot(int(snapshot_id))
        if not s:
            return {"ok": True, "exists": False}
        p = Path(s.get("save_path") or "")
        if p.suffix:  # save_path 本身是完整文件路径
            target = p
        else:
            target = p / (s.get("filename") or "")
        return {"ok": True, "exists": target.exists()}

    # ---------- 设置 ----------
    @_safe
    def config_get(self, key: Optional[str] = None) -> dict:
        if key:
            if key == "proxy_pass":
                return {"ok": True, "value": "", "proxy_pass_set": bool(self.engine.config.get(key))}
            return {"ok": True, "value": self.engine.config.get(key)}
        merged = {k: self.engine.config.get(k) for k in DEFAULT_CONFIG}
        merged["proxy_pass"] = ""
        merged["proxy_pass_set"] = bool(self.engine.config.get("proxy_pass"))
        return {"ok": True, **merged}

    @_safe
    def config_set(self, key: str, value: Any) -> dict:
        self.engine.config.set(key, value)
        self.engine.events.emit("config_changed")
        return {"ok": True, "key": key}

    @_safe
    def config_reset(self, keys: Optional[list] = None) -> dict:
        # keys 为空表示全部恢复默认；逐键写回 DEFAULT_CONFIG
        ks = list(keys) if keys else list(DEFAULT_CONFIG.keys())
        n = 0
        for k in ks:
            if k in DEFAULT_CONFIG:
                self.engine.config.set(k, DEFAULT_CONFIG[k])
                n += 1
        self.engine.events.emit("config_changed")
        return {"ok": True, "count": n}

    # ---------- 对话框 / 剪贴板 ----------
    @_safe
    def pick_directory(self, title: str = "选择目录") -> dict:
        win = self._window()
        if win is None:
            return {"ok": True, "paths": []}
        res = win.create_file_dialog(webview.FOLDER_DIALOG, allow_multiple=True)
        return {"ok": True, "paths": list(res) if res else []}

    @_safe
    def pick_files(self, title: str = "选择文件") -> dict:
        win = self._window()
        if win is None:
            return {"ok": True, "paths": []}
        res = win.create_file_dialog(webview.OPEN_DIALOG, allow_multiple=True)
        return {"ok": True, "paths": list(res) if res else []}

    @_safe
    def clipboard_read(self) -> dict:
        import pyperclip
        return {"ok": True, "text": pyperclip.paste()}

    # ---------- 设备互联（ADM Link） ----------
    def _link(self):
        mgr = getattr(self.engine, "link_manager", None)
        if mgr is None:
            raise RuntimeError("设备互联未启用")
        return mgr

    @_safe
    def link_status(self) -> dict:
        return {"ok": True, **self._link().status()}

    @_safe
    def link_devices(self) -> dict:
        mgr = self._link()
        return {"ok": True, "devices": mgr.devices(), "peers": mgr.peers()}

    @_safe
    def link_set_enabled(self, enabled: bool) -> dict:
        self.engine.config.set("link_enabled", bool(enabled))
        self._link().restart()
        self.engine.events.emit("config_changed")
        return {"ok": True}

    @_safe
    def link_set_name(self, name: str) -> dict:
        self.engine.config.set("link_name", str(name).strip()[:40])
        self._link().restart()
        return {"ok": True}

    @_safe
    def link_pair_start(self, device_id: str) -> dict:
        return self._link().pair_start(device_id)

    @_safe
    def link_pending_pairs(self) -> dict:
        return {"ok": True, "pairs": self._link().pending_pairs()}

    @_safe
    def link_pair_respond(self, req_id: str, allow: bool) -> dict:
        return self._link().respond_pair(req_id, bool(allow))

    @_safe
    def link_set_policy(self, device_id: str, policy: dict) -> dict:
        return self._link().set_policy(device_id, **(policy or {}))

    @_safe
    def link_remove_device(self, device_id: str) -> dict:
        return self._link().remove(device_id)

    @_safe
    def link_send_clipboard(self) -> dict:
        return self._link().send_clipboard_now()

    @_safe
    def link_send_files(self, paths: list, device_id: str = "") -> dict:
        return self._link().send_files(list(paths or []), device_id or None)

    @_safe
    def link_pick_and_send(self, device_id: str = "") -> dict:
        win = self._window()
        if win is None:
            return {"ok": False, "error": "窗口不可用"}
        res = win.create_file_dialog(webview.OPEN_DIALOG, allow_multiple=True)
        if not res:
            return {"ok": True, "cancelled": True}
        return self._link().send_files(list(res), device_id or None)

    @_safe
    def link_pending_offers(self) -> dict:
        return {"ok": True, "offers": self._link().pending_offers()}

    @_safe
    def link_respond_offer(self, transfer_id: str, accept: bool, save_dir: str = "") -> dict:
        return self._link().respond_offer(transfer_id, bool(accept), save_dir or None)

    # ---------- 事件推送 ----------
    def bind_events(self):
        """订阅引擎事件并推送到前端 window.EDM.emit(name, payload)。"""
        bus = self.engine.events
        bus.on("task_added", lambda tid: self._push("task_added", {"id": tid}))
        bus.on("task_updated", lambda tid: self._push("task_updated", {"id": tid}))
        bus.on("task_removed", lambda tid: self._push("task_removed", {"id": tid}))
        bus.on("task_finished",
               lambda tid, status="": self._push("task_finished", {"id": tid, "status": status}))
        bus.on("stats_updated", lambda data: self._push("stats_updated", dict(data or {})))
        bus.on("notification",
               lambda title, msg="": self._push("notification", {"title": title, "message": msg}))
        bus.on("download_started",
               lambda data: self._push("download_started", dict(data or {})))
        bus.on("error_recorded", lambda data: self._push("error_recorded", dict(data or {})))
        bus.on("vault_changed", lambda: self._push("vault_changed", {}))
        bus.on("config_changed", lambda: self._push("config_changed", {}))
        bus.on("sniff_changed", lambda: self._push("sniff_changed", {}))
        bus.on("browser_capture", lambda data: self._push("browser_capture", dict(data or {})))
        bus.on("browser_decision", lambda data: self._push("browser_decision", dict(data or {})))
        bus.on("browser_pending_cleared",
               lambda data: self._push("browser_pending_cleared", dict(data or {})))
        bus.on("browser_rules_changed", lambda data: self._push("browser_rules_changed", dict(data or {})))
        for name in ("link_devices_changed", "link_peers_changed", "link_pairs_changed",
                     "link_offers_changed"):
            bus.on(name, lambda n=name: self._push(n, {}))
        bus.on("link_pair_request", lambda entry: self._push("link_pair_request", dict(entry)))
        bus.on("link_offer", lambda entry: self._push("link_offer", dict(entry)))
        bus.on("link_clipboard_received",
               lambda data: self._push("link_clipboard_received", dict(data)))
        bus.on("link_sendto_request",
               lambda data: self._push("link_sendto_request", dict(data)))
