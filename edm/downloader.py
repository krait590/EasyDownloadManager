"""多线程分段下载引擎。

特性：
- 1~32 线程分段下载（服务端支持 Range 时）
- 断点续传（基于 .part 分片文件，重启/暂停后自动续传）
- 每任务限速 + 全局限速（令牌桶）
- HTTP/HTTPS 代理与 SOCKS5
- 下载完成后 SHA256/MD5 校验
- 直接加密写入隐私空间（流式，不明文落盘）
- FTP 下载（含 REST 续传）、SFTP（可选 paramiko）
"""
import os, io, time, threading, hashlib, shutil, re, json, urllib.parse, socket
from typing import Optional, Callable, Dict, List, Tuple, BinaryIO, Any
from pathlib import Path

from . import httpclient
from .httpclient import DownloadError, open_http, probe_download, guess_filename_from_url
from .fsutil import sanitize_filename

CHUNK = 64 * 1024
# 分段 worker 对非永久错误的最大重试次数，超过即判定任务失败，避免无限重试卡死
MAX_SEGMENT_RETRIES = 8
# 每主机并发连接上限，避免对同一服务器开过多连接
MAX_CONNECTIONS_PER_HOST = int(os.environ.get("EDM_MAX_CONN_PER_HOST", "6") or 6)
_HOST_SEMAPHORES: Dict[str, threading.BoundedSemaphore] = {}
_HOST_SEM_LOCK = threading.Lock()


def _host_semaphore(url: str) -> threading.BoundedSemaphore:
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    with _HOST_SEM_LOCK:
        sem = _HOST_SEMAPHORES.get(host)
        if sem is None:
            sem = threading.BoundedSemaphore(max(1, MAX_CONNECTIONS_PER_HOST))
            _HOST_SEMAPHORES[host] = sem
        return sem

class RateLimiter:
    """令牌桶限速器（线程安全）。limit 单位 KB/s，0 表示不限速。"""
    def __init__(self, limit_kbps: float = 0):
        self.limit_kbps = float(limit_kbps or 0)
        self._tokens = 0.0
        self._last = time.monotonic()
        self._lock = threading.Lock()

    def set_limit(self, limit_kbps: float):
        with self._lock:
            self.limit_kbps = float(limit_kbps or 0)

    def acquire(self, nbytes: int):
        if self.limit_kbps <= 0:
            return
        limit = self.limit_kbps * 1024.0
        with self._lock:
            now = time.monotonic()
            self._tokens += (now - self._last) * limit
            self._last = now
            if self._tokens > limit:
                self._tokens = limit
            if self._tokens >= nbytes:
                self._tokens -= nbytes
                return
            deficit = nbytes - self._tokens
            self._tokens = 0.0
            wait = deficit / limit
        if wait > 0:
            time.sleep(wait)

class _Writer:
    """下载数据写入目标：分片文件或隐私空间。"""
    def __init__(self, part_dir: Path, to_vault: bool = False, vault_cb: Optional[Callable] = None):
        self.part_dir = Path(part_dir)
        self.part_dir.mkdir(parents=True, exist_ok=True)
        self.to_vault = to_vault
        self.vault_cb = vault_cb
        self._lock = threading.Lock()

    def part_path(self, index: int) -> Path:
        return self.part_dir / f"part.{index}"

    def existing(self, index: int) -> int:
        p = self.part_path(index)
        return p.stat().st_size if p.exists() else 0

    def total_existing(self) -> int:
        return sum(self.existing(i) for p in self.part_dir.glob("part.*") for i in [int(p.name.split('.')[1])])

    def write(self, index: int, chunk: bytes):
        with self._lock:
            if self.to_vault and self.vault_cb:
                self.vault_cb(chunk)
            else:
                with open(self.part_path(index), "ab") as f:
                    f.write(chunk)

    def cleanup(self):
        if not self.to_vault:
            for p in self.part_dir.glob("part.*"):
                try: p.unlink()
                except OSError: pass

class DownloadHandle:
    """一次下载会话的状态与回调集合。"""
    def __init__(self, task: dict, progress_cb: Optional[Callable] = None,
                 done_cb: Optional[Callable] = None,
                 global_limiter: Optional[RateLimiter] = None):
        self.task = task
        self.progress_cb = progress_cb
        self.done_cb = done_cb
        self.global_limiter = global_limiter
        self.stop = threading.Event()
        self.finished = threading.Event()
        self.segments: List[Dict] = []
        self.total = 0
        self.downloaded = 0
        self.speed = 0.0
        self.eta = 0.0
        self.headers: Dict[str, str] = {}
        self.final_url = ""
        self.status_code = 0
        self.error = ""
        self.result_path: Optional[Path] = None
        self._lock = threading.Lock()
        self._samples: List[Tuple[float, int]] = []
        self._last_progress_emit = 0.0

    def request_pause(self):
        self.stop.set()

    def request_resume(self):
        self.stop.clear()
        self.finished.clear()

    def _bump(self, nbytes: int):
        emit = False
        with self._lock:
            self.downloaded += nbytes
            now = time.time()
            self._samples.append((now, self.downloaded))
            while self._samples and now - self._samples[0][0] > 3.0:
                self._samples.pop(0)
            if len(self._samples) >= 2:
                dt = self._samples[-1][0] - self._samples[0][0]
                self.speed = (self._samples[-1][1] - self._samples[0][1]) / dt if dt > 0 else 0.0
            if self.speed > 0 and self.total > 0:
                self.eta = (self.total - self.downloaded) / self.speed
            # 通知引擎刷新任务进度：GUI 与跨进程 status 都依赖这次回调。
            # 节流到 0.2s，避免每个数据块都触发事件/数据库写入。
            if self.progress_cb and now - self._last_progress_emit >= 0.2:
                self._last_progress_emit = now
                emit = True
        if emit:
            self.progress_cb()

    def make_headers(self) -> Dict[str, str]:
        t = self.task
        h = {}
        if t.get("user_agent"): h["User-Agent"] = t["user_agent"]
        if t.get("referer"): h["Referer"] = t["referer"]
        if t.get("cookie"): h["Cookie"] = t["cookie"]
        extra_headers = (t.get("extra") or {}).get("headers") or {}
        for k, v in extra_headers.items():
            h[str(k)] = str(v)
        return h

    def proxy_args(self) -> dict:
        t = self.task
        return {"proxy": t.get("proxy", ""), "proxy_user": t.get("proxy_user", ""),
                "proxy_pass": t.get("proxy_pass", "")}

    def timeout(self) -> int:
        extra = self.task.get("extra") or {}
        return int(extra.get("timeout", 30))

class RangeNotSupported(DownloadError):
    pass

class PauseSignal(Exception):
    pass

def _parse_hash(expected: str) -> Optional[Tuple[str, str]]:
    if not expected: return None
    s = expected.strip()
    if ":" in s:
        algo, val = s.split(":", 1)
        return algo.lower(), val.lower()
    if re.fullmatch(r"[0-9a-fA-F]{64}", s): return "sha256", s.lower()
    if re.fullmatch(r"[0-9a-fA-F]{32}", s): return "md5", s.lower()
    return None

def compute_hash(path: Path, algo: str) -> str:
    h = hashlib.new(algo)
    with open(path, "rb") as f:
        while True:
            b = f.read(1024 * 1024)
            if not b: break
            h.update(b)
    return h.hexdigest()

def _filename_from_content_disposition(cd: str, fallback: str) -> str:
    if not cd: return fallback
    m = re.search(r"filename\*?=(?:UTF-8''|\")?([^\";]+)", cd, re.I)
    if m:
        name = m.group(1).strip().strip('"')
        if name.startswith("UTF-8''"):
            name = name[7:]
        try:
            name = urllib.parse.unquote(name)
        except Exception:
            pass
        if name: return name
    return fallback

def _unique_path(path: Path) -> Path:
    """为被占用的目标文件找一个不冲突的兄弟路径。"""
    suffix = path.suffix
    stem = path.name[:-len(suffix)] if suffix else path.name
    for index in range(1, 10000):
        candidate = path.with_name(f"{stem} ({index}){suffix}")
        if not candidate.exists():
            return candidate
    raise OSError(f"无法为目标文件生成可用名称: {path}")


def _merge_parts(parts: List[Path], dest: Path) -> Path:
    """按顺序合并分片并原子替换；目标被占用时另存为新文件名。"""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".edmmerging")
    try:
        with open(tmp, "wb") as out:
            for p in parts:
                with open(p, "rb") as f:
                    shutil.copyfileobj(f, out, 1024 * 1024)
        try:
            os.replace(tmp, dest)
            return dest
        except PermissionError:
            alternate = _unique_path(dest)
            os.replace(tmp, alternate)
            return alternate
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def _validators(headers: Dict[str, str]) -> Dict[str, Any]:
    return {"total": int(headers.get("content-length") or 0),
            "etag": headers.get("etag", "") or "",
            "last_modified": headers.get("last-modified", "") or ""}


def _resume_matches(part_dir: Path, meta: Dict[str, Any]) -> bool:
    """判断已有分片是否与当前远端一致；无记录/大小或校验值变化则视为不可续传。"""
    path = part_dir / "resume.json"
    if not path.exists():
        return False
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return False
    if int(old.get("total") or 0) != int(meta.get("total") or 0):
        return False
    for key in ("etag", "last_modified"):
        a, b = str(old.get(key) or ""), str(meta.get(key) or "")
        if a and b and a != b:
            return False
    return True


def _write_resume_meta(part_dir: Path, meta: Dict[str, Any]) -> None:
    try:
        part_dir.mkdir(parents=True, exist_ok=True)
        (part_dir / "resume.json").write_text(json.dumps(meta), encoding="utf-8")
    except OSError:
        pass


def _free_bytes(path: Path) -> int:
    p = path
    while not p.exists() and p.parent != p:
        p = p.parent
    try:
        return shutil.disk_usage(str(p)).free
    except Exception:
        return -1

def download_file(task: dict, handle: DownloadHandle, part_dir: Path,
                  vault_cb: Optional[Callable] = None,
                  sink: Optional[BinaryIO] = None,
                  single_stream: bool = False) -> Path:
    """执行下载，返回最终文件路径（隐私空间时返回 vault_ref）。"""
    url = task["url"]
    headers = handle.make_headers()
    proxy_args = handle.proxy_args()
    timeout = handle.timeout()

    scheme = urllib.parse.urlsplit(url).scheme.lower()
    if scheme == "ftp":
        return _download_ftp(task, handle, part_dir)
    if scheme == "sftp":
        return _download_sftp(task, handle, part_dir)

    # ---- 探测 ----
    # HEAD 信息不足时（部分 CDN 只返回 200 且没有 Content-Length/Accept-Ranges），
    # probe_download 会用 1 字节 Range 请求补探真实大小与续传能力。
    resp_headers, code, final_url = probe_download(url, headers=headers, timeout=timeout,
                                                   **proxy_args)
    handle.status_code = code
    handle.final_url = final_url
    handle.headers = resp_headers
    if code >= 400:
        raise DownloadError(f"服务器返回 {code}", status_code=code, permanent=code in (401, 403, 404, 410))

    total = int(resp_headers.get("content-length") or 0)
    accept_ranges = resp_headers.get("accept-ranges", "").lower()
    cd = resp_headers.get("content-disposition", "")
    raw_name = task.get("filename") or _filename_from_content_disposition(cd, guess_filename_from_url(final_url))
    filename = sanitize_filename(raw_name)
    handle.total = total

    to_vault = bool(task.get("to_vault")) and vault_cb is not None
    writer = _Writer(part_dir, to_vault=bool(task.get("to_vault")), vault_cb=vault_cb)
    meta = _validators(resp_headers)
    if not to_vault:
        if writer.total_existing() > 0 and not _resume_matches(part_dir, meta):
            writer.cleanup()
        _write_resume_meta(part_dir, meta)
    handle.downloaded = writer.total_existing() if not to_vault else 0
    threads = max(1, min(32, int(task.get("threads") or 1)))
    limiter = RateLimiter(task.get("speed_limit") or 0)
    support_range = "bytes" in accept_ranges
    if total > 0:
        # 自适应分片：每段至少 512KB，小文件不开一堆连接
        threads = min(threads, max(1, total // (512 * 1024)))

    final_path = None
    if not to_vault:
        save = task.get("save_path") or "."
        final_path = Path(save) / filename
        if task.get("extra", {}).get("overwrite") and final_path.exists():
            # 旧文件可能正被播放器、杀毒软件或另一个下载任务短暂占用。
            # 删除失败不应阻止下载，收尾替换时会再尝试并在必要时另存。
            try:
                final_path.unlink()
            except PermissionError:
                pass
        need = max(0, total - handle.downloaded)
        free = _free_bytes(final_path.parent)
        if total > 0 and free >= 0 and free < need + 65536:
            raise DownloadError(f"磁盘空间不足：需要约 {need} 字节，剩余 {free} 字节", permanent=True)
        if handle.downloaded > 0 and support_range:
            validator = meta.get("etag") or meta.get("last_modified")
            if validator:
                headers["If-Range"] = validator

    try:
        if to_vault:
            # 隐私空间：单流直接加密写入，不明文落盘
            handle.segments = [{"index": 0, "start": 0, "end": total, "have": 0, "status": "下载中", "speed": 0.0}]
            _download_stream(task, handle, headers, None, limiter, vault_cb=vault_cb, writer=writer)
            handle.segments[0]["status"] = "完成"
            handle.result_path = Path(task.get("vault_ref") or "vault")
            return handle.result_path

        if single_stream or not (total > 0 and support_range and threads > 1):
            have = writer.existing(0) if not to_vault else 0
            handle.segments = [{"index": 0, "start": 0, "end": total, "have": have,
                                "status": "下载中", "speed": 0.0}]
            if total > 0 and have >= total:
                handle.segments[0]["status"] = "完成"
            else:
                _download_single(task, handle, headers, total, limiter, writer, support_range)
                handle.segments[0]["have"] = writer.existing(0)
                handle.segments[0]["status"] = "完成"
        else:
            # 分段下载
            ranges = _split_ranges(total, threads)
            try:
                _run_segments(task, handle, writer, ranges, limiter, headers)
            except RangeNotSupported:
                # 服务器不支持 Range → 单流重下
                writer.cleanup()
                handle.downloaded = 0
                handle.request_resume()
                handle.segments = [{"index": 0, "start": 0, "end": total, "have": 0, "status": "下载中", "speed": 0.0}]
                _download_stream(task, handle, headers, None, limiter, writer=writer)
                handle.segments[0]["status"] = "完成"
    except PauseSignal:
        raise
    except DownloadError:
        raise

    # ---- 合并分片 ----
    part_paths = sorted(part_dir.glob("part.*"), key=lambda p: int(p.name.split(".")[1]))
    if part_paths:
        final_path.parent.mkdir(parents=True, exist_ok=True)
        requested_path = final_path
        final_path = _merge_parts(part_paths, requested_path)
        if final_path != requested_path:
            task.setdefault("extra", {})["renamed_on_collision"] = final_path.name
    writer.cleanup()
    handle.result_path = final_path
    return final_path

def _split_ranges(total: int, threads: int) -> List[Tuple[int, int, int]]:
    """?? [(index, start, end_exclusive), ...]"""
    seg = total // threads
    ranges = []
    start = 0
    for i in range(threads):
        end = total if i == threads - 1 else start + seg
        if end > start:
            ranges.append((i, start, end))
        start = end
    return ranges

def _run_segments(task, handle, writer, ranges, limiter, headers):
    stop = handle.stop
    errors: List[BaseException] = []

    def worker(seg_range):
        index, start, end = seg_range
        seg = {"index": index, "start": start, "end": end, "have": 0,
               "status": "等待", "speed": 0.0, "retries": 0}
        handle.segments.append(seg)
        try:
            while not stop.is_set():
                have = writer.existing(index)
                seg["have"] = have
                if have >= (end - start):
                    seg["status"] = "完成"
                    return
                try:
                    seg["status"] = "活跃"
                    _download_stream(task, handle, headers, (start + have, end), limiter,
                                     segment=seg, writer=writer, index=index)
                    seg["status"] = "完成"
                    return
                except PauseSignal:
                    seg["status"] = "暂停"
                    return
                except RangeNotSupported:
                    raise
                except DownloadError as e:
                    if stop.is_set():
                        seg["status"] = "暂停"
                        return
                    if e.permanent or e.status_code in (401, 403, 404, 410):
                        raise
                    seg["retries"] += 1
                    if seg["retries"] >= MAX_SEGMENT_RETRIES:
                        seg["status"] = "失败"
                        raise DownloadError(
                            f"分段 {index} 重试 {seg['retries']} 次仍失败: {e}",
                            status_code=e.status_code) from e
                    seg["status"] = "重试"
                    seg["error"] = str(e)
                    time.sleep(min(2.0, 0.5 * seg["retries"]))
                except Exception as exc:
                    if stop.is_set():
                        seg["status"] = "暂停"
                        return
                    seg["retries"] += 1
                    if seg["retries"] >= MAX_SEGMENT_RETRIES:
                        seg["status"] = "失败"
                        raise DownloadError(
                            f"分段 {index} 重试 {seg['retries']} 次仍失败: {exc}") from exc
                    seg["status"] = "重试"
                    time.sleep(1.0)
        except Exception as e:
            stop.set()          # 通知其他线程停止
            errors.append(e)

    threads = [threading.Thread(target=worker, args=(r,), daemon=True) for r in ranges]
    for t in threads: t.start()
    for t in threads: t.join()
    if errors:
        raise errors[0]
    if stop.is_set():
        raise PauseSignal()

def _download_stream(task, handle, headers, byte_range: Optional[Tuple[int, int]],
                     limiter: RateLimiter, sink: Optional[BinaryIO] = None,
                     vault_cb: Optional[Callable] = None,
                     segment: Optional[Dict] = None,
                     writer: Optional[_Writer] = None, index: int = 0) -> int:
    """下载单个字节区间（或全文件）。byte_range 为 (start, end_exclusive)。"""
    url = task["url"]
    proxy_args = handle.proxy_args()
    timeout = handle.timeout()
    hdrs = dict(headers)
    if byte_range:
        hdrs["Range"] = f"bytes={byte_range[0]}-{byte_range[1] - 1}"
    resp = None
    sem = _host_semaphore(url)
    sem.acquire()
    try:
        resp = open_http(url, headers=hdrs, timeout=timeout, follow_redirects=True, **proxy_args)
        code = resp.status
        if code == 416:
            raise RangeNotSupported("服务器返回 416（范围不可满足）", status_code=416)
        if code not in (200, 206):
            raise DownloadError(f"服务器返回 {code}", status_code=code, permanent=code in (401, 403, 404, 410))
        if byte_range and code == 200:
            raise RangeNotSupported("服务器忽略 Range，不支持分段下载", status_code=200)
        if byte_range and code == 206:
            content_range = (resp.getheader("content-range") or "").strip()
            m = re.match(r"bytes\s+(\d+)-(\d+)/(\d+|\*)", content_range, re.I)
            if m and int(m.group(1)) != byte_range[0]:
                raise DownloadError(f"Content-Range 起点不符: {content_range}", permanent=False)
        read_len = 0
        while True:
            if handle.stop.is_set():
                raise PauseSignal()
            chunk = resp.read(CHUNK)
            if not chunk:
                break
            read_len += len(chunk)
            if limiter: limiter.acquire(len(chunk))
            if handle.global_limiter: handle.global_limiter.acquire(len(chunk))
            if vault_cb is not None:
                vault_cb(chunk)
            elif sink is not None:
                sink.write(chunk)
            elif writer is not None:
                writer.write(index, chunk)
            else:
                part_dir = Path(task.get("_part_dir") or "parts")
                part_dir.mkdir(parents=True, exist_ok=True)
                with open(part_dir / "part.0", "ab") as f:
                    f.write(chunk)
            handle._bump(len(chunk))
            if segment:
                segment["have"] = segment.get("have", 0) + len(chunk)
                segment["speed"] = handle.speed
        expected = None
        if byte_range:
            expected = byte_range[1] - byte_range[0]
        elif handle.total:
            expected = int(handle.total)
        if expected is not None and read_len != expected:
            raise DownloadError(f"下载长度不符：期望 {expected} 字节，实际 {read_len} 字节", permanent=False)
        return read_len
    finally:
        if resp: resp.close()
        sem.release()

def _download_single(task, handle, headers, total, limiter, writer,
                     support_range: bool) -> None:
    """单流下载：对网络抖动做有上限的重试，并在每次重试时从已有分片续传。"""
    retries = 0
    while not handle.stop.is_set():
        have = writer.existing(0)
        if total > 0 and have >= total:
            return
        try:
            if have > 0 and support_range and total > have:
                _download_stream(task, handle, headers, (have, total), limiter, writer=writer, index=0)
            else:
                if have > 0:
                    writer.cleanup()
                    handle.downloaded = 0
                _download_stream(task, handle, headers, None, limiter, writer=writer)
            return
        except PauseSignal:
            raise
        except RangeNotSupported:
            writer.cleanup()
            handle.downloaded = 0
            if have > 0:
                continue
            return
        except DownloadError as exc:
            if exc.permanent or exc.status_code in (401, 403, 404, 410) or handle.stop.is_set():
                raise
            retries += 1
            if retries >= MAX_SEGMENT_RETRIES:
                raise DownloadError(f"单流下载重试 {retries} 次仍失败: {exc}") from exc
            time.sleep(min(2.0, 0.5 * retries))
        except Exception as exc:
            if handle.stop.is_set():
                raise PauseSignal() from exc
            retries += 1
            if retries >= MAX_SEGMENT_RETRIES:
                raise DownloadError(f"单流下载重试 {retries} 次仍失败: {exc}") from exc
            time.sleep(1.0)


def _download_ftp(task, handle, part_dir) -> Path:
    import ftplib
    u = urllib.parse.urlsplit(task["url"])
    ftp = ftplib.FTP()
    try:
        ftp.connect(u.hostname or "", u.port or 21, timeout=handle.timeout())
        extra = task.get("extra") or {}
        ftp.login(extra.get("ftp_user") or "anonymous", extra.get("ftp_pass") or "anonymous@")
        path = u.path
        try:
            size = ftp.size(path) or 0
        except Exception:
            size = 0
        handle.total = size
        filename = task.get("filename") or path.rstrip("/").split("/")[-1] or "download"
        final_path = Path(task["save_path"]) / filename
        final_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = part_dir / "ftp.part"
        have = tmp.stat().st_size if tmp.exists() else 0
        sock = ftp.transfercmd(f"RETR {path}", rest=have if have else None)
        try:
            with open(tmp, "ab") as f:
                while True:
                    if handle.stop.is_set():
                        raise PauseSignal()
                    b = sock.recv(CHUNK)
                    if not b: break
                    f.write(b)
                    handle._bump(len(b))
        finally:
            sock.close()
        ftp.voidresp()
        shutil.move(tmp, final_path)
        handle.segments = [{"index": 0, "start": 0, "end": size, "have": size, "status": "完成", "speed": 0.0}]
        handle.result_path = final_path
        return final_path
    finally:
        try: ftp.quit()
        except Exception: pass

def _download_sftp(task, handle, part_dir) -> Path:
    try:
        import paramiko  # type: ignore
    except ImportError:
        raise DownloadError("SFTP 下载需要 paramiko，请执行: pip install paramiko", permanent=True)
    u = urllib.parse.urlsplit(task["url"])
    extra = task.get("extra") or {}
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(u.hostname or "", port=u.port or 22,
                   username=extra.get("sftp_user") or "root",
                   password=extra.get("sftp_pass") or None)
    try:
        sftp = client.open_sftp()
        try:
            st = sftp.stat(u.path)
            handle.total = st.st_size
            filename = task.get("filename") or u.path.rstrip("/").split("/")[-1] or "download"
            final_path = Path(task["save_path"]) / filename
            final_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = part_dir / "sftp.part"
            have = tmp.stat().st_size if tmp.exists() else 0
            with sftp.open(u.path, "rb") as rf, open(tmp, "ab" if have else "wb") as f:
                rf.seek(have)
                while True:
                    if handle.stop.is_set():
                        raise PauseSignal()
                    b = rf.read(CHUNK)
                    if not b: break
                    f.write(b)
                    handle._bump(len(b))
            shutil.move(tmp, final_path)
            handle.segments = [{"index": 0, "start": 0, "end": st.st_size, "have": st.st_size, "status": "完成", "speed": 0.0}]
            handle.result_path = final_path
            return final_path
        finally:
            sftp.close()
    finally:
        client.close()

def verify_hash(path: Path, expected: str) -> Tuple[bool, str]:
    parsed = _parse_hash(expected)
    if not parsed:
        return True, ""
    algo, val = parsed
    actual = compute_hash(path, algo)
    return actual == val, actual
