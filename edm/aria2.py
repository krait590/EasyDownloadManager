# -*- coding: utf-8 -*-
"""Bundled aria2 process management and localhost JSON-RPC client."""
from __future__ import annotations

import base64
import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional

from . import downloader
from .httpclient import DownloadError

ARIA2_VERSION = "1.37.0"
ARIA2_SHA256 = "BE2099C214F63A3CB4954B09A0BECD6E2E34660B886D4C898D260FEBFE9D70C2"
ARIA2_SIZE = 5649408


class Aria2Error(RuntimeError):
    pass


class Aria2Unavailable(Aria2Error):
    pass


def bundled_path() -> str:
    candidates = []
    if getattr(sys, "frozen", False):
        base = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
        candidates.append(base / "vendor" / "aria2" / "aria2c.exe")
    root = Path(__file__).resolve().parent.parent
    candidates.append(root / "vendor" / "aria2" / "aria2c.exe")
    for path in candidates:
        if path.is_file():
            return str(path)
    return ""


def find_aria2(config) -> str:
    configured = str(config.get("aria2_path", "") or "").strip()
    if configured:
        path = Path(configured)
        return str(path) if path.is_file() else ""
    found = bundled_path()
    if found:
        return found
    return shutil.which("aria2c.exe") or shutil.which("aria2c") or ""


def _free_port() -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])
    finally:
        sock.close()


class Aria2Client:
    def __init__(self, config, executable: Optional[str] = None, fallback_dir: Optional[Path] = None):
        self.config = config
        self.executable = executable or find_aria2(config)
        self.fallback_dir = Path(fallback_dir) if fallback_dir else Path(os.environ.get("TEMP", "."))
        self.proc: Optional[subprocess.Popen] = None
        self.port = 0
        self.secret = ""
        self._rpc_id = 0
        self._lock = threading.RLock()
        self._restarts = 0
        self.last_error = ""

    @property
    def available(self) -> bool:
        return bool(self.executable and Path(self.executable).is_file())

    def _args(self) -> list[str]:
        self.port = _free_port()
        self.secret = base64.urlsafe_b64encode(os.urandom(32)).decode("ascii").rstrip("=")
        args = [
            self.executable,
            "--enable-rpc=true",
            "--rpc-listen-all=false",
            "--rpc-listen-port=" + str(self.port),
            "--rpc-secret=" + self.secret,
            "--rpc-allow-origin-all=false",
            "--continue=true",
            "--seed-time=0",
            "--file-allocation=none",
            "--disk-cache=0",
            "--auto-file-renaming=false",
            "--allow-overwrite=true",
            "--summary-interval=0",
            "--console-log-level=error",
            "--disable-ipv6=false",
            "--follow-torrent=mem",
            "--bt-enable-lpd=false",
            "--bt-save-metadata=false",
            "--bt-min-crypto-level=plain",
            "--bt-require-crypto=false",
            "--dir=" + str(self.fallback_dir),
        ]
        args.append("--enable-dht=" + ("true" if self.config.get("aria2_dht_enabled", True) else "false"))
        args.append("--enable-peer-exchange=" + ("true" if self.config.get("aria2_pex_enabled", True) else "false"))
        return args

    def start(self) -> bool:
        with self._lock:
            if self.proc is not None and self.proc.poll() is None:
                return True
            if not self.available:
                raise Aria2Unavailable("aria2 组件缺失；将使用内置下载引擎")
            self.fallback_dir.mkdir(parents=True, exist_ok=True)
            flags = 0x08000000 if os.name == "nt" else 0
            try:
                self.proc = subprocess.Popen(
                    self._args(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, creationflags=flags, close_fds=True)
            except Exception as exc:
                raise Aria2Unavailable(f"aria2 启动失败: {exc}") from exc
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                if self.proc.poll() is not None:
                    code = self.proc.returncode
                    self.proc = None
                    raise Aria2Unavailable(f"aria2 启动后退出，代码 {code}")
                try:
                    self.call("aria2.getVersion")
                    return True
                except Exception:
                    time.sleep(0.12)
            self.shutdown()
            raise Aria2Unavailable("aria2 RPC 启动超时")

    def ensure(self) -> bool:
        with self._lock:
            if self.proc is not None and self.proc.poll() is None:
                try:
                    self.call("aria2.getVersion")
                    return True
                except Exception as exc:
                    self.last_error = str(exc)
            if self.proc is not None:
                try:
                    self.proc.wait(timeout=1)
                except Exception:
                    try:
                        self.proc.kill()
                    except Exception:
                        pass
                self.proc = None
            if self._restarts >= 3:
                raise Aria2Unavailable("aria2 连续崩溃，已停止自动重启")
            if self._restarts:
                time.sleep(min(2.0, 0.25 * self._restarts))
            started = self.start()
            self._restarts += 1
            return started

    def reset_restarts(self):
        self._restarts = 0

    def call(self, method: str, *params: Any) -> Any:
        if not self.port or not self.secret:
            raise Aria2Error("aria2 RPC 尚未启动")
        self._rpc_id += 1
        payload = json.dumps({
            "jsonrpc": "2.0", "id": self._rpc_id, "method": method,
            "params": ["token:" + self.secret, *params],
        }, separators=(",", ":")).encode("utf-8")
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=8)
        try:
            conn.request("POST", "/jsonrpc", body=payload,
                         headers={"Content-Type": "application/json"})
            response = conn.getresponse()
            body = response.read(32 * 1024 * 1024)
            if response.status != 200:
                raise Aria2Error(f"aria2 RPC HTTP {response.status}")
            try:
                data = json.loads(body.decode("utf-8"))
            except ValueError as exc:
                raise Aria2Error("aria2 RPC 响应无法解析（可能过大或已损坏）") from exc
            if data.get("error"):
                error = data["error"]
                raise Aria2Error(str(error.get("message") or error))
            return data.get("result")
        except (OSError, http.client.HTTPException, ValueError) as exc:
            raise Aria2Error(f"aria2 RPC 不可用: {exc}") from exc
        finally:
            conn.close()

    def shutdown(self):
        with self._lock:
            proc = self.proc
            if proc is None:
                return
            try:
                if proc.poll() is None:
                    self.call("aria2.shutdown")
            except Exception:
                pass
            try:
                proc.wait(timeout=5)
            except Exception:
                try:
                    proc.terminate()
                    proc.wait(timeout=3)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
            self.proc = None
            self.port = 0
            self.secret = ""


def _aria_options(task: dict, config) -> dict:
    extra = task.get("extra") or {}
    options: Dict[str, Any] = {
        "continue": "true",
        "max-connection-per-server": str(max(1, min(32, int(task.get("threads") or 8)))),
        "split": str(max(1, min(32, int(task.get("threads") or 8)))),
        "min-split-size": "1M",
        "auto-file-renaming": "false",
        "allow-overwrite": "true",
        "seed-time": "0",
        "follow-torrent": "mem",
    }
    save_path = str(task.get("save_path") or "")
    if save_path:
        Path(save_path).mkdir(parents=True, exist_ok=True)
        options["dir"] = save_path
    filename = Path(str(task.get("filename") or "download")).name
    if filename and task.get("task_type") != "bt":
        options["out"] = filename
        # aria2 的 allow-overwrite=true 会让 continue=true 失效；存在 .aria2
        # 控制文件时改为不覆盖，才能从上次中断处续传。
        target = Path(save_path or ".") / filename
        if target.with_name(target.name + ".aria2").exists():
            options["allow-overwrite"] = "false"
    if task.get("user_agent"):
        options["user-agent"] = str(task["user_agent"])
    if task.get("referer"):
        options["referer"] = str(task["referer"])
    headers = []
    if task.get("cookie"):
        headers.append("Cookie: " + str(task["cookie"]))
    for name, value in (extra.get("request_headers") or {}).items():
        if str(name).lower() not in {"cookie", "host", "content-length"}:
            headers.append(f"{name}: {value}")
    if headers:
        options["header"] = headers
    proxy = str(task.get("proxy") or config.get("proxy", "") or "")
    if proxy:
        options["all-proxy"] = proxy
        if task.get("proxy_user") or config.get("proxy_user"):
            options["all-proxy-user"] = str(task.get("proxy_user") or config.get("proxy_user"))
        if task.get("proxy_pass") or config.get("proxy_pass"):
            options["all-proxy-passwd"] = str(task.get("proxy_pass") or config.get("proxy_pass"))
    limit = int(task.get("speed_limit") or config.get("per_task_speed_limit", 0) or 0)
    if limit > 0:
        options["max-download-limit"] = f"{limit}K"
    select_file = str(extra.get("select_file") or "").strip()
    if select_file:
        options["select-file"] = select_file
    return options


def _status_path(status: dict, task: dict) -> Path:
    files = status.get("files") or []
    if files:
        path = str(files[0].get("path") or "")
        if Path(path).name == "[METADATA]":
            path = ""
        if path:
            return Path(path)
    return Path(str(task.get("save_path") or ".")) / str(task.get("filename") or "")


def _add(client: Aria2Client, task: dict, config) -> str:
    options = _aria_options(task, config)
    extra = task.get("extra") or {}
    torrent = str(extra.get("torrent_path") or "")
    if torrent and Path(torrent).is_file():
        data = base64.b64encode(Path(torrent).read_bytes()).decode("ascii")
        return str(client.call("aria2.addTorrent", data, [], options))
    return str(client.call("aria2.addUri", [str(task.get("url") or "")], options))


def download(task: dict, handle: downloader.DownloadHandle, config,
             client: Aria2Client, part_dir: Optional[Path] = None) -> Path:
    """Run an aria2 task to completion while mirroring progress into DownloadHandle."""
    if not client.available:
        raise Aria2Unavailable("aria2 组件缺失")
    client.ensure()
    try:
        global_limit = int(config.get("global_speed_limit", 0) or 0)
        client.call("aria2.changeGlobalOption", {
            "max-overall-download-limit": f"{global_limit}K" if global_limit > 0 else "0"
        })
    except Exception:
        pass
    gid = ""
    previous_gid = str(task.get("aria2_gid") or "")
    if previous_gid:
        try:
            previous = client.call("aria2.tellStatus", previous_gid, ["status"])
            previous_state = str(previous.get("status") or "")
            if previous_state == "paused":
                client.call("aria2.unpause", previous_gid)
                gid = previous_gid
            elif previous_state in {"active", "waiting", "complete"}:
                gid = previous_gid
            else:
                task.pop("aria2_gid", None)
        except Exception:
            task.pop("aria2_gid", None)
    if not gid:
        gid = _add(client, task, config)
    task["aria2_gid"] = gid
    task["engine"] = "aria2"
    crashes = 0
    last = (time.monotonic(), 0)
    last_state = ""
    while True:
        if handle.stop.is_set():
            try:
                if last_state in {"active", "waiting"}:
                    client.call("aria2.pause", gid)
            except Exception:
                pass
            raise downloader.PauseSignal()
        try:
            status = client.call("aria2.tellStatus", gid, [
                "status", "completedLength", "totalLength", "downloadSpeed",
                "uploadSpeed", "errorCode", "errorMessage", "files", "connections",
                "numSeeders", "seeder", "bittorrent",
            ])
        except Aria2Error as exc:
            crashes += 1
            if crashes >= 3:
                raise Aria2Error(f"aria2 下载中断: {exc}") from exc
            client.ensure()
            try:
                gid = _add(client, task, config)
                task["aria2_gid"] = gid
                continue
            except Exception as retry_exc:
                raise Aria2Error(f"aria2 恢复失败: {retry_exc}") from retry_exc
        state = str(status.get("status") or "")
        last_state = state
        completed = int(status.get("completedLength") or 0)
        total = int(status.get("totalLength") or 0)
        speed = float(status.get("downloadSpeed") or 0)
        handle.downloaded = completed
        handle.total = total
        handle.speed = speed
        handle.eta = (total - completed) / speed if speed > 0 and total > completed else 0.0
        connections = int(status.get("connections") or 0)
        if connections:
            handle.segments = [{"index": i, "speed": speed / connections}
                               for i in range(connections)]
        if handle.progress_cb:
            handle.progress_cb()
        if state == "complete":
            client.reset_restarts()
            return _status_path(status, task)
        if state == "error":
            message = str(status.get("errorMessage") or "aria2 下载失败")
            code = status.get("errorCode")
            # 仅资源不存在/磁盘不足/域名解析失败视为永久错误，其余交给上层重试
            raise DownloadError(f"{message} (aria2 code {code})", permanent=code in (3, 9, 19))
        if state in ("removed", "paused"):
            raise downloader.PauseSignal()
        if time.monotonic() - last[0] >= 1.0:
            last = (time.monotonic(), completed)
        time.sleep(0.35)


def health(config) -> dict:
    exe = find_aria2(config)
    return {"available": bool(exe), "path": exe, "version": ARIA2_VERSION,
            "sha256": ARIA2_SHA256, "size": ARIA2_SIZE, "running": False,
            "license": "GPL-2.0-or-later"}
