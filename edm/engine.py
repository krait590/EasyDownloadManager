"""下载管理器引擎：任务队列、线程调度、进度分发、后处理（快照/归档/杀毒/动作链）。

引擎运行在独立线程，通过事件总线与 UI 通信。
"""
import os, re, time, json, uuid, threading, shutil, subprocess, platform, queue as queue_mod
from pathlib import Path
from typing import Optional, Dict, List, Callable, Any

from .events import EventBus
from .config import Config, data_dir
from .database import Database
from .models import DownloadTask, TaskStatus, Snapshot, ActionChain
from . import downloader, hls, mirror, scraper, categorizer, actionchain, vault as vault_mod
from . import sniffer as sniffer_mod
from .downloader import DownloadHandle, RateLimiter, compute_hash, verify_hash
from .vault import Vault, _secure_delete
from .httpclient import DownloadError

try:
    from . import antivirus
except Exception:
    antivirus = None


def human_size(n: float) -> str:
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return f"{n:.1f}{unit}" if unit != "B" else f"{int(n)}B"
        n /= 1024
    return f"{n:.1f}PB"


def host_of(url: str) -> str:
    try:
        from urllib.parse import urlsplit
        return urlsplit(url).hostname or ""
    except Exception:
        return ""


def suggest_for(code, err_text) -> str:
    if code in (401, 403):
        return "服务器拒绝访问：可能需要登录、添加 Cookie/Referer，或该文件已禁止下载"
    if code == 404:
        return "资源不存在：链接可能已失效，请检查 URL 是否完整"
    if code == 410:
        return "资源已被永久移除"
    if code == 429:
        return "请求过于频繁：请降低线程数或稍后重试"
    if code == 416:
        return "服务器不支持断点续传：已自动切换为单线程下载"
    if code in (500, 502, 503, 504):
        return "服务器异常：请稍后重试"
    t = (err_text or "").lower()
    if "timed out" in t or "timeout" in t:
        return "连接超时：请检查网络、代理设置，或降低线程数"
    if "connection refused" in t:
        return "连接被拒绝：目标服务器可能不可用，或需要代理"
    if "certificate" in t or "ssl" in t:
        return "SSL 证书问题：可尝试更换下载协议或检查系统时间"
    return "请检查网络连接、URL 是否正确，必要时添加代理"


class DownloadManager:
    def __init__(self, db: Database, config: Config):
        self.events = EventBus()
        self.db = db
        self.config = config
        self.tasks: Dict[str, dict] = {}
        self.handles: Dict[str, DownloadHandle] = {}
        self._lock = threading.RLock()
        self._global_limiter = RateLimiter(config.get("global_speed_limit", 0))
        self._queue: List[str] = []
        self._active: Dict[str, bool] = {}
        self._stop_event = threading.Event()
        self._worker: Optional[threading.Thread] = None
        self._last_emit: Dict[str, float] = {}
        self._power_fired = False
        self.data_dir = data_dir()
        self.vault = Vault(db)
        self.vault.category_rules = config.get("category_rules", []) or []
        self.sniffer = sniffer_mod.Sniffer()
        self._sniff_server: Optional[sniffer_mod.SniffServer] = None
        self._load_tasks()

    def _temp_dir(self) -> Path:
        p = self.data_dir / "temp"
        p.mkdir(parents=True, exist_ok=True)
        return p

    # ---------- 生命周期 ----------
    def start(self):
        self._worker = threading.Thread(target=self._run_worker, daemon=True)
        self._worker.start()
        if self.config.get("sniff_enabled", True):
            self.start_sniffer()

    def start_sniffer(self) -> bool:
        """启动本地嗅探服务（供浏览器扩展对接）。返回是否成功。"""
        if self._sniff_server and self._sniff_server.running:
            return True
        port = int(self.config.get("sniff_port", 8765) or 8765)
        srv = sniffer_mod.SniffServer(self.sniffer, port=port)
        srv.download_handler = self._sniff_download_handler
        srv.sendto_handler = getattr(self, "link_sendto_handler", None)
        if not srv.start():
            self._sniff_server = None
            return False
        self._sniff_server = srv
        return True

    def _sniff_download_handler(self, data: dict) -> dict:
        """扩展 /download 直接入引擎（含浏览器捕获的普通文件）。"""
        try:
            url = (data.get("url") or "").strip()
            if not url.lower().startswith(("http://", "https://")):
                return {"ok": False, "error": "invalid url"}
            filename = data.get("filename") or ""
            task = DownloadTask(
                url=url, filename=filename or None,
                threads=int(self.config.get("default_threads", 8)),
                referer=data.get("referer", "") or data.get("page_url", ""),
                cookie=data.get("cookie", ""),
                user_agent=data.get("user_agent", "") or self.config.get("user_agent", ""),
                extra={"sniffed": True, "sniff_page": data.get("page_url", ""),
                       "sniff_kind": data.get("kind", ""), "source": data.get("source", "")})
            task_id = self.add_task(task)
            return {"ok": True, "taskId": task_id}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def stop_sniffer(self):
        if self._sniff_server:
            self._sniff_server.stop()
        self._sniff_server = None

    @property
    def sniff_url(self) -> str:
        port = int(self.config.get("sniff_port", 8765) or 8765)
        return f"http://127.0.0.1:{port}"

    def sniff_running(self) -> bool:
        return bool(self._sniff_server and self._sniff_server.running)

    def shutdown(self):
        self._stop_event.set()
        self.stop_sniffer()
        for h in self.handles.values():
            h.request_pause()

    def _load_tasks(self):
        for row in self.db.load_tasks():
            if row.get("to_vault"):
                # 隐私任务重启后必处于锁定态：活跃状态统一改为 paused，
                # 不加入 _queue，等用户在隐私空间解锁后手动 resume
                if row["status"] in (TaskStatus.QUEUED.value, TaskStatus.RUNNING.value,
                                     TaskStatus.MIRRORING.value, TaskStatus.SCRAPING.value):
                    row["status"] = TaskStatus.PAUSED.value
                    self.db.save_task(row)
            elif row["status"] in (TaskStatus.RUNNING.value, TaskStatus.QUEUED.value):
                row["status"] = TaskStatus.PAUSED.value
                self.db.save_task(row)
            self.tasks[row["id"]] = row

    # ---------- 任务管理 ----------
    def add_task(self, task: DownloadTask) -> str:
        t = task.to_dict()
        t["id"] = str(uuid.uuid4())
        t["status"] = TaskStatus.QUEUED.value
        stealth = bool(self.config.get("stealth_mode"))
        t["stealth"] = stealth
        if task.to_vault and not self.vault.exists():
            raise RuntimeError("隐私空间尚未创建，请先在设置中创建并挂载")
        if task.to_vault and not self.vault.is_mounted():
            raise RuntimeError("隐私空间未挂载，请先在“隐私空间”页面解锁")
        if not stealth:
            self.db.save_task(t)
        # BT 任务：把 .torrent 复制到应用数据目录，保证暂停/续传时文件仍可用
        if t.get("task_type") == "bt" and (t.get("extra") or {}).get("torrent_path"):
            try:
                srcf = Path(t["extra"]["torrent_path"])
                if srcf.exists():
                    tdir = self.data_dir / "torrents"
                    tdir.mkdir(parents=True, exist_ok=True)
                    dst = tdir / f"{t['id']}.torrent"
                    shutil.copy2(srcf, dst)
                    t["extra"]["torrent_path"] = str(dst)
            except Exception:
                pass
        with self._lock:
            self.tasks[t["id"]] = t
            self._queue.append(t["id"])
        self.events.emit("task_added", t["id"])
        return t["id"]

    def get_task(self, task_id: str) -> Optional[dict]:
        return self.tasks.get(task_id)

    # ---------- 保存目录 / 嗅探资源 ----------
    def save_dir_for(self, filename: str, category: Optional[str] = None) -> str:
        """按分类返回保存目录；category 为空时按扩展名自动判断。"""
        rules = self.config.get("category_rules", [])
        if not category:
            category = categorizer.category_of(filename or "", rules)
        return categorizer.default_save_dir(
            category, rules, self.config.get("categories_root", "."),
            self.config.get("category_save_dirs", {}))

    def sniff_task(self, item: "sniffer_mod.SniffItem", save_path: Optional[str] = None,
                   to_vault: bool = False, threads: Optional[int] = None,
                   category: Optional[str] = None) -> DownloadTask:
        """把一条嗅探资源转换为下载任务（流媒体自动走 HLS→MP4 转封装）。"""
        filename = item.filename or "media"
        if item.is_stream:
            stem = re.sub(r"\.(m3u8|mpd)$", "", filename, flags=re.I) or "stream"
            filename = stem
            # 流媒体最终会转封装为 MP4/MP3，按输出类型归类
            effective = stem + (".mp3" if item.kind == "audio" else ".mp4")
        else:
            effective = filename
        save = save_path or self.save_dir_for(effective, category)
        task = DownloadTask(
            url=item.url, filename=filename, save_path=save,
            threads=int(threads or self.config.get("default_threads", 8)),
            referer=item.referer or item.page_url, cookie=item.cookie,
            user_agent=item.user_agent or self.config.get("user_agent", ""),
            to_vault=to_vault, vault_level=self.config.get("vault_level", "aes128"),
            extra={"sniffed": True, "sniff_page": item.page_url, "sniff_kind": item.kind})
        task.task_type = "hls" if item.is_stream else "file"
        return task

    def update_task(self, task_id: str):
        t = self.tasks.get(task_id)
        if not t: return
        if not t.get("stealth"):
            self.db.save_task(t)

    def pause(self, task_id: str):
        h = self.handles.get(task_id)
        if h:
            h.request_pause()
        t = self.tasks.get(task_id)
        if t and t["status"] in (TaskStatus.RUNNING.value, TaskStatus.QUEUED.value):
            t["status"] = TaskStatus.PAUSED.value
            self.update_task(task_id)
            self.events.emit("task_updated", task_id)

    def resume(self, task_id: str):
        t = self.tasks.get(task_id)
        if not t: return
        h = self.handles.get(task_id)
        if h and t["status"] == TaskStatus.PAUSED.value and t["task_type"] != "mirror":
            h.request_resume()
            t["status"] = TaskStatus.QUEUED.value
        else:
            t["status"] = TaskStatus.QUEUED.value
        with self._lock:
            if task_id not in self._queue:
                self._queue.append(task_id)
        self.update_task(task_id)
        self.events.emit("task_updated", task_id)

    def delete(self, task_id: str, to_trash: bool = True):
        h = self.handles.pop(task_id, None)
        if h:
            h.request_pause()
        t = self.tasks.pop(task_id, None)
        if not t: return
        if to_trash and not t.get("stealth") and self.config.get("snapshot_enabled", True):
            try:
                sid = self._make_snapshot(t, source="deleted")
                t["snapshot_id"] = sid
            except Exception:
                pass
        self.db.delete_task(task_id)
        with self._lock:
            if task_id in self._queue:
                self._queue.remove(task_id)
        self.events.emit("task_removed", task_id)

    def delete_completed_file(self, task_id: str) -> bool:
        """删除已完成任务的本地文件（可选）。"""
        t = self.tasks.get(task_id)
        if not t: return False
        p = Path(t.get("result_path") or "")
        if p.exists():
            _secure_delete(p)
            return True
        return False

    def redownload(self, snapshot_id: int):
        s = self.db.get_snapshot(snapshot_id)
        if not s: return
        task = DownloadTask(
            url=s["url"], filename=s["filename"], save_path=s["save_path"],
            threads=s["threads"] or 8, note=s.get("note") or "",
            extra={"snapshot_source": snapshot_id},
        )
        return self.add_task(task)

    # ---------- 快照 ----------
    def _make_snapshot(self, t: dict, source: str = "completed", path: Optional[Path] = None,
                       duration: float = 0.0) -> int:
        sha = md5 = ""
        p = path or (Path(t.get("result_path")) if t.get("result_path") else None)
        if p and Path(p).exists():
            try:
                sha = compute_hash(Path(p), "sha256")
                md5 = compute_hash(Path(p), "md5")
            except Exception:
                pass
        save_dir = t.get("save_path", "")
        if p and Path(p).exists():
            save_dir = str(Path(p).parent)
        s = Snapshot(
            task_id=t["id"], url=t["url"], filename=t.get("filename", ""),
            save_path=save_dir,
            total_size=t.get("total_size") or 0, downloaded_at=time.time(),
            duration=duration or max(0.0, (t.get("finished_at") or time.time()) - (t.get("started_at") or time.time())),
            response_headers=t.get("response_headers") or {},
            sha256=sha, md5=md5, threads=int(t.get("threads") or 1),
            note=t.get("note", ""), source=source,
            extra={"status_at_snapshot": t.get("status", "")},
        )
        return self.db.add_snapshot(s.to_dict())

    # ---------- 队列工作线程 ----------
    def _run_worker(self):
        while not self._stop_event.is_set():
            try:
                self._pump_queue()
            except Exception:
                pass
            time.sleep(0.4)

    def _pump_queue(self):
        max_conc = max(1, int(self.config.get("max_concurrent", 3)))
        with self._lock:
            if len([k for k in self._active if self._active[k]]) >= max_conc:
                return
        # 定时任务
        now = time.strftime("%Y-%m-%d %H:%M")
        for tid, t in list(self.tasks.items()):
            if t.get("schedule_start") and t["status"] == TaskStatus.QUEUED.value:
                if now >= t["schedule_start"]:
                    self._start_task(tid)
            if t.get("schedule_stop") and t["status"] == TaskStatus.RUNNING.value:
                if now >= t["schedule_stop"]:
                    self.pause(tid)
        # 取下一个任务
        now_dt = time.strftime("%Y-%m-%d %H:%M")
        with self._lock:
            candidate = None
            for tid in self._queue:
                t = self.tasks.get(tid)
                if not (t and t["status"] == TaskStatus.QUEUED.value and not self._active.get(tid)):
                    continue
                if t.get("schedule_start") and now_dt < t["schedule_start"]:
                    continue
                candidate = tid
                break
            if candidate is None:
                return
            self._active[candidate] = True
        threading.Thread(target=self._execute, args=(candidate,), daemon=True).start()

    def _start_task(self, tid: str):
        t = self.tasks.get(tid)
        if not t: return
        t["status"] = TaskStatus.RUNNING.value
        t["started_at"] = time.time()
        self.update_task(tid)
        self.events.emit("task_updated", tid)

    def _execute(self, tid: str):
        t = self.tasks.get(tid)
        if not t:
            with self._lock: self._active.pop(tid, None)
            return
        self._start_task(tid)
        part_dir = self._temp_dir() / tid
        part_dir.mkdir(parents=True, exist_ok=True)
        handle = DownloadHandle(t, progress_cb=lambda: self._on_progress(tid),
                                global_limiter=self._global_limiter)
        handle.request_resume()
        self.handles[tid] = handle
        try:
            ttype = t.get("task_type", "file")
            result = None
            if ttype == "mirror":
                result = self._run_mirror(tid, handle, part_dir)
                if handle.stop.is_set():
                    raise downloader.PauseSignal()
            elif ttype == "scrape":
                result = self._run_scrape(tid)
                if handle.stop.is_set():
                    raise downloader.PauseSignal()
            elif ttype == "ytdlp":
                result = self._run_ytdlp(tid, handle, part_dir)
            elif ttype == "hls":
                result = self._run_hls(tid, handle, part_dir)
            elif ttype == "bt":
                result = self._run_torrent(tid, handle)
                if handle.stop.is_set():
                    raise downloader.PauseSignal()
            else:
                result = self._run_file(tid, handle, part_dir)
            self._on_success(tid, result, handle)
        except downloader.PauseSignal:
            if t.get("to_vault") and t.get("vault_sink"):
                try: t["vault_sink"].abort()
                except Exception: pass
                t.pop("vault_sink", None)
            self._on_pause(tid)
        except PauseHalt:
            self._on_pause(tid)
        except Exception as e:
            self._on_failure(tid, e)
        finally:
            handle.finished.set()
            self.handles.pop(tid, None)
            with self._lock: self._active.pop(tid, None)
            shutil.rmtree(part_dir, ignore_errors=True)
            if t.get("stealth"):
                # 隐身：清理临时痕迹
                try:
                    shutil.rmtree(part_dir, ignore_errors=True)
                except Exception:
                    pass
            self._maybe_power_action()

    # ---------- 各类任务执行 ----------
    def _build_headers(self, t: dict) -> dict:
        h = {}
        if t.get("user_agent"): h["User-Agent"] = t["user_agent"]
        if t.get("referer"): h["Referer"] = t["referer"]
        if t.get("cookie"): h["Cookie"] = t["cookie"]
        return h

    def _run_file(self, tid: str, handle: DownloadHandle, part_dir: Path) -> Path:
        t = self.tasks[tid]
        t["_part_dir"] = str(part_dir)
        if t.get("to_vault") and not t.get("vault_ref"):
            sink = self.vault.EncryptingSink(self.vault, t.get("filename") or "download", t.get("note", ""))
            t["vault_ref"] = sink.enc_path.name
            t["vault_sink"] = sink
        vault_cb = None
        if t.get("to_vault"):
            sink = t.get("vault_sink")
            if sink is None:
                sink = self.vault.EncryptingSink(self.vault, t.get("filename") or "download", t.get("note", ""))
                t["vault_sink"] = sink
            vault_cb = sink.write
        try:
            path = downloader.download_file(t, handle, part_dir, vault_cb=vault_cb)
        except DownloadError as e:
            raise
        if t.get("to_vault") and t.get("vault_sink"):
            entry = t["vault_sink"].finalize()
            t["vault_entry_id"] = entry["id"]
            t["vault_ref"] = entry["enc_name"]
            self.events.emit("vault_changed")
        return path

    def _run_hls(self, tid: str, handle: DownloadHandle, part_dir: Path) -> Path:
        t = self.tasks[tid]
        url = t["url"]
        out = Path(t["save_path"]) / (t.get("filename") or "stream")
        path = hls.download_hls(
            url, out, quality=t.get("media_quality", "auto"),
            headers=self._build_headers(t), timeout=handle.timeout(),
            progress_cb=lambda done, total: self._hls_progress(tid, done, total, handle),
            stop_event=handle.stop, referer=t.get("referer", ""),
            proxy=t.get("proxy", ""))
        t["hls_complete"] = True
        if t.get("to_vault"):
            # 流媒体转封装为 MP4 后直接加密存入隐私空间，删除明文
            entry = self.vault.encrypt_file(Path(path), display_name=Path(path).name,
                                            note=t.get("note", ""))
            _secure_delete(Path(path))
            t["vault_entry_id"] = entry["id"]
            t["vault_ref"] = entry["enc_name"]
            self.events.emit("vault_changed")
            return Path(t["vault_ref"])
        return path

    def _hls_progress(self, tid, done, total, handle: DownloadHandle):
        t = self.tasks[tid]
        t["hls_done"] = done; t["hls_total"] = total
        handle.total = total; handle.downloaded = done
        self._on_progress(tid)

    def _run_ytdlp(self, tid: str, handle: DownloadHandle, part_dir: Path):
        """基于 yt-dlp 的视频嗅探下载（1000+ 站点）。"""
        import shutil as _sh
        exe = _sh.which("yt-dlp") or _sh.which("yt-dlp.exe")
        if not exe:
            raise DownloadError("未找到 yt-dlp：请先安装 (pip install yt-dlp) 或访问 https://github.com/yt-dlp/yt-dlp",
                                permanent=True)
        t = self.tasks[tid]
        out_tpl = str(Path(t["save_path"]) / (t.get("filename") or "%(title)s.%(ext)s"))
        if t.get("media_quality") == "audio":
            cmd = [exe, "--no-playlist", "-f", "bestaudio", "-x", "--audio-format", "mp3", "-o", out_tpl]
        else:
            cmd = [exe, "--no-playlist", "-f", "bestvideo+bestaudio/best",
                   "--merge-output-format", "mp4", "-o", out_tpl]
        if t.get("proxy"): cmd += ["--proxy", t["proxy"]]
        if t.get("cookie"): cmd += ["--add-header", f"Cookie:{t['cookie']}"]
        if t.get("referer"): cmd += ["--add-header", f"Referer:{t['referer']}"]
        if t.get("user_agent"): cmd += ["--add-header", f"User-Agent:{t['user_agent']}"]
        if t.get("speed_limit"): cmd += ["--limit-rate", f"{int(t['speed_limit'])}K"]
        cmd.append(t["url"])
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, errors="replace")
        lines = []
        while True:
            if handle.stop.is_set():
                try: proc.kill()
                except Exception: pass
                raise downloader.PauseSignal()
            line = proc.stdout.readline()
            if not line:
                if proc.poll() is not None:
                    break
                time.sleep(0.2)
                continue
            lines.append(line)
            m = re.search(r"\[download\]\s+([\d.]+)%", line)
            if m:
                pct = float(m.group(1))
                m2 = re.search(r"of\s+~?([\d.]+)([KMG]i?B)", line)
                total = 0
                if m2:
                    mul = {"K": 1024, "M": 1024**2, "G": 1024**3,
                           "KiB": 1024, "MiB": 1024**2, "GiB": 1024**3}.get(m2.group(2), 1024)
                    total = int(float(m2.group(1)) * mul)
                t["hls_total"] = 100; t["hls_done"] = int(pct)
                handle.total = total; handle.downloaded = int(total * pct / 100)
                self._on_progress(tid)
        if proc.returncode != 0:
            tail = "".join(lines[-10:])
            raise DownloadError(f"yt-dlp 下载失败：{tail[-400:]}", permanent=True)
        # 定位输出文件（最新修改的文件）
        saved = Path(t["save_path"])
        cands = sorted([x for x in saved.iterdir() if x.is_file()],
                       key=lambda x: x.stat().st_mtime, reverse=True) if saved.exists() else []
        return cands[0] if cands else saved

    def _run_mirror(self, tid: str, handle: DownloadHandle, part_dir: Path):
        t = self.tasks[tid]
        dest = Path(t["save_path"]) / (t.get("filename") or host_of(t["url"]))
        mt = mirror.MirrorTask(t["url"], dest, depth=int(t.get("mirror_depth") or 2),
                               headers=self._build_headers(t), timeout=handle.timeout(),
                               proxy=t.get("proxy", ""), stop_event=handle.stop,
                               progress_cb=lambda d, tot: self._hls_progress(tid, d, tot, handle))
        t["status"] = TaskStatus.MIRRORING.value
        self.events.emit("task_updated", tid)
        done, errors = mt.run()
        return dest

    def _run_scrape(self, tid: str):
        t = self.tasks[tid]
        res = scraper.scrape_resources(t["url"], headers=self._build_headers(t),
                                       timeout=handle_timeout(t), proxy=t.get("proxy", ""))
        added = []
        for r in res:
            nt = DownloadTask(url=r["url"], save_path=t["save_path"],
                              threads=int(t.get("threads") or 8), note=t.get("note", ""),
                              referer=t.get("referer", ""), cookie=t.get("cookie", ""),
                              user_agent=t.get("user_agent", ""), proxy=t.get("proxy", ""),
                              to_vault=bool(t.get("to_vault")), vault_level=t.get("vault_level", "aes128"))
            if r["ext"] == ".m3u8":
                nt.task_type = "hls"
                nt.media_quality = t.get("media_quality", "auto")
            added.append(self.add_task(nt))
        return {"added": added}

    def _run_torrent(self, tid: str, handle: DownloadHandle) -> Path:
        """执行 BT 任务：.torrent 文件或磁力链接。"""
        from . import torrent as torrent_mod
        t = self.tasks[tid]
        extra = t.get("extra") or {}
        src = extra.get("torrent_path", "")
        if src:
            tor = torrent_mod.Torrent(Path(src))
        else:
            tor = torrent_mod.magnet_to_torrent(t["url"], timeout=int(extra.get("metadata_timeout", 30)))
        t["filename"] = t.get("filename") or tor.name
        t["torrent_name"] = tor.name
        t["total_size"] = tor.total
        handle.total = tor.total
        save_dir = Path(t["save_path"])
        if t.get("filename"):
            save_dir = save_dir / t["filename"]
        if handle.stop.is_set():
            raise downloader.PauseSignal()
        limiter = self._global_limiter
        if int(t.get("speed_limit") or 0) > 0:
            limiter = RateLimiter(int(t["speed_limit"]))
        dl = torrent_mod.TorrentDownloader(
            tor, save_dir, port=int(extra.get("listen_port", 0)) or 6881,
            stop_event=handle.stop,
            progress_cb=lambda done, total, dbytes: self._bt_progress(tid, done, total, dbytes, handle),
            limiter=limiter,
            max_peers=int(extra.get("max_peers", 24)),
            timeout=handle.timeout(),
            idle_timeout=int(extra.get("bt_idle_timeout", 180)))
        ok = dl.run()
        if not ok:
            if handle.stop.is_set():
                raise downloader.PauseSignal()
            raise DownloadError("BT 下载未完成：无可用 peer 或数据校验失败", permanent=True)
        return save_dir

    def _bt_progress(self, tid: str, done: int, total: int, dbytes: float, handle: DownloadHandle):
        t = self.tasks.get(tid)
        if not t:
            return
        t["bt_pieces"] = done
        t["downloaded"] = int(dbytes)
        handle.downloaded = int(dbytes)
        handle.total = t.get("total_size") or handle.total
        now = time.time()
        last = getattr(handle, "_bt_last", None)
        if last and now - last[0] > 0:
            handle.speed = max(0.0, (dbytes - last[1]) / (now - last[0]))
        handle._bt_last = (now, dbytes)
        if handle.speed > 0 and handle.total > 0:
            handle.eta = (handle.total - handle.downloaded) / handle.speed
        self._on_progress(tid)

    # ---------- 进度 / 完成 / 失败 ----------
    def _on_progress(self, tid: str):
        t = self.tasks.get(tid)
        if not t: return
        h = self.handles.get(tid)
        if h:
            t["downloaded"] = h.downloaded
            t["speed"] = h.speed
            t["eta"] = h.eta
            t["total_size"] = h.total
            t["threads_info"] = h.segments
        now = time.time()
        if now - self._last_emit.get(tid, 0) > 0.2:
            self._last_emit[tid] = now
            self.events.emit("task_updated", tid)

    def _on_success(self, tid: str, result, handle: DownloadHandle):
        t = self.tasks.get(tid)
        if not t: return
        path = result
        t["status"] = TaskStatus.COMPLETED.value
        t["finished_at"] = time.time()
        t["response_headers"] = handle.headers
        t["downloaded"] = handle.downloaded or t.get("downloaded", 0)
        t["total_size"] = handle.total or t.get("total_size", 0)
        ttype = t.get("task_type", "file")
        if ttype == "scrape":
            # 站点抓取：返回的是新增任务列表
            t["result_path"] = t.get("url", "")
            t["scrape_added"] = (result or {}).get("added", []) if isinstance(result, dict) else []
            self.update_task(tid)
            self.events.emit("task_updated", tid)
            self.events.emit("task_finished", tid, t["status"])
            self.events.emit("notification", "资源抓取完成", f"共发现 {len(t['scrape_added'])} 个资源并加入队列")
            return
        t["result_path"] = str(path) if path else ""
        # 哈希校验
        if ttype in ("file", "hls") and t.get("expected_hash") and path and not t.get("to_vault"):
            try:
                ok, actual = verify_hash(Path(path), t["expected_hash"])
                t["hash_ok"] = ok
                t["hash_actual"] = actual
                if not ok:
                    t["status"] = TaskStatus.FAILED.value
                    t["error"] = f"哈希校验失败: 期望 {t['expected_hash']}，实际 {actual}"
                    self._record_error(t, "哈希校验失败", 0, "文件内容不完整或被篡改，请重新下载")
            except Exception as e:
                t["error"] = f"哈希校验出错: {e}"
        # 快照
        if (ttype in ("file", "hls", "mirror", "bt") and not t.get("stealth")
                and not t.get("to_vault")
                and self.config.get("snapshot_enabled", True) and t["status"] == TaskStatus.COMPLETED.value):
            try:
                dur = max(0.0, (t.get("finished_at") or time.time()) - (t.get("started_at") or time.time()))
                snap_path = None
                if path and Path(path).is_file():
                    snap_path = Path(path)
                sid = self._make_snapshot(t, source="completed", path=snap_path, duration=dur)
                t["snapshot_id"] = sid
            except Exception:
                pass
        # 记录下载规律
        if not t.get("stealth") and not t.get("to_vault") and self.config.get("predict_enabled", True):
            try:
                ext = Path(t.get("filename") or "").suffix
                self.db.record_pattern(host_of(t["url"]), ext.lower(), t.get("total_size") or 0, t.get("speed") or 0)
            except Exception:
                pass
        # 杀毒扫描
        if ttype in ("file", "hls") and t.get("antivirus") and t["status"] == TaskStatus.COMPLETED.value and path:
            self._scan_file(tid, Path(path))
        # 自动分类归档
        if ttype in ("file", "hls") and not t.get("to_vault") and self.config.get("category_auto_sort", False) and path and t["status"] == TaskStatus.COMPLETED.value:
            try:
                rules = self.config.get("category_rules", [])
                newp = categorizer.archive_file(Path(path), rules, Path(self.config.get("categories_root", ".")))
                if newp:
                    t["result_path"] = str(newp)
                    t["archived_to"] = str(newp)
            except Exception as e:
                t["error"] = t.get("error") or ""
                t["error"] += f" 归档失败: {e}"
        # 动作链
        if ttype in ("file", "hls") and t["status"] == TaskStatus.COMPLETED.value and (path or t.get("to_vault")):
            self._apply_chains(tid, path)
        if t.get("to_vault") and t["status"] == TaskStatus.COMPLETED.value:
            # 隐私空间任务：不写主库/主列表，完成后彻底静默，仅可在隐私空间查看
            self._finish_vault_task(tid)
            return
        self.update_task(tid)
        if t["status"] == TaskStatus.COMPLETED.value:
            self.events.emit("notification", "下载完成", t.get("filename", ""))
        self.events.emit("task_updated", tid)
        self.events.emit("task_finished", tid, t["status"])

    def _finish_vault_task(self, tid: str):
        """隐私空间任务完成后从主空间移除，仅保留隐私空间内的加密文件。"""
        t = self.tasks.pop(tid, None)
        if t is None:
            return
        try:
            self.db.delete_task(tid)
        except Exception:
            pass
        with self._lock:
            if tid in self._queue:
                self._queue.remove(tid)
        self.events.emit("vault_changed")
        self.events.emit("task_removed", tid)

    def _on_pause(self, tid: str):
        t = self.tasks.get(tid)
        if not t: return
        t["status"] = TaskStatus.PAUSED.value
        self.update_task(tid)
        self.events.emit("task_updated", tid)
        self.events.emit("task_finished", tid, TaskStatus.PAUSED.value)

    def _on_failure(self, tid: str, exc: Exception):
        t = self.tasks.get(tid)
        if not t: return
        code = getattr(exc, "status_code", None)
        msg = str(exc) or type(exc).__name__
        t["status"] = TaskStatus.FAILED.value
        t["error"] = msg
        t["finished_at"] = time.time()
        if t.get("to_vault") and t.get("vault_sink"):
            try: t["vault_sink"].abort()
            except Exception: pass
            t.pop("vault_sink", None)
        if not t.get("stealth") and not t.get("to_vault"):
            self._record_error(t, msg, code, suggest_for(code, msg))
        self.update_task(tid)
        self.events.emit("task_updated", tid)
        self.events.emit("task_finished", tid, TaskStatus.FAILED.value)

    def _record_error(self, t: dict, msg: str, code, suggestion: str):
        self.db.add_error(t.get("url", ""), t.get("filename", ""), msg, code, suggestion)
        self.events.emit("error_recorded", {"url": t.get("url", ""), "filename": t.get("filename", ""),
                                  "error": msg, "status_code": code, "suggestion": suggestion})

    # ---------- 后处理 ----------
    def _apply_chains(self, tid: str, path):
        t = self.tasks[tid]
        chains = [ActionChain.from_dict(c) for c in self.db.list_chains() if c["enabled"]]
        for c in chains:
            try:
                actionchain.apply_chain(c, Path(path), t, log_cb=lambda m: self.events.emit("notification", "动作链", m))
            except Exception as e:
                self.events.emit("notification", "动作链失败", str(e))

    def _scan_file(self, tid: str, path: Path):
        try:
            result = antivirus.scan_file(str(path))
            t = self.tasks.get(tid)
            if t:
                t["antivirus_result"] = result
        except Exception:
            pass

    def _maybe_power_action(self):
        if self._power_fired: return
        with self._lock:
            pending = [t for t in list(self.tasks.values()) if t["status"] in (TaskStatus.QUEUED.value, TaskStatus.RUNNING.value)]
        if pending:
            return
        action = self.config.get("after_all_complete", "none")
        if action in ("shutdown", "sleep", "hibernate"):
            self._power_fired = True
            self._do_power_action(action)

    def _do_power_action(self, action: str):
        def run():
            time.sleep(5)
            try:
                if platform.system() == "Windows":
                    if action == "shutdown":
                        subprocess.run(["shutdown", "/s", "/t", "30"], capture_output=True)
                    elif action == "sleep":
                        subprocess.run(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"], capture_output=True)
                    elif action == "hibernate":
                        subprocess.run(["rundll32.exe", "powrprof.dll,SetSuspendState", "1,1,0"], capture_output=True)
                elif platform.system() == "Darwin":
                    subprocess.run(["osascript", "-e", "tell application \"System Events\" to sleep"], capture_output=True)
                else:
                    subprocess.run(["systemctl", action], capture_output=True)
            except Exception:
                pass
        threading.Thread(target=run, daemon=True).start()

    # ---------- 统计 ----------
    def sample_stats(self):
        handles = list(self.handles.values())
        total_speed = sum(h.speed for h in handles)
        # active 排除隐私空间任务（不泄露其活动状态）；total_speed 保留聚合值
        active = 0
        for tid, h in self.handles.items():
            t = self.tasks.get(tid)
            if h.speed > 0 and not (t and t.get("to_vault")):
                active += 1
        self.db.add_stats_point(time.time(), total_speed, active)
        self.events.emit("stats_updated", {"total_speed": total_speed, "active": active,
                                 "active_tasks": len(self.handles),
                                 "queue": len(self._queue)})


class PauseHalt(Exception):
    pass


def handle_timeout(t: dict) -> int:
    extra = t.get("extra") or {}
    return int(extra.get("timeout", 30))
