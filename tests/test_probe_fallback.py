# -*- coding: utf-8 -*-
"""回归测试：HEAD 缺少长度/Range 的 CDN、下载中断后自动续传、CLI 结果输出。"""
import io
import json
import os
import socket
import sys
import tempfile
import threading
import time
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import http.server
import socketserver

DATA = os.urandom(1024 * 1024 + 731)
ETAG = '"cdn-v1"'
STATE = {"drop_once": False, "drops": 0, "ranges": []}


class _H(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a):
        pass

    def do_HEAD(self):
        # 模拟 ModelScope：HEAD 有 Accept-Ranges 但没有 Content-Length
        self.send_response(200)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("ETag", ETAG)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        rng = self.headers.get("Range", "")
        if STATE["drop_once"] and STATE["drops"] == 0 and rng != "bytes=0-0":
            STATE["drops"] += 1
            self.send_response(206)
            self.send_header("Content-Length", str(len(DATA)))
            self.send_header("Content-Range", f"bytes 0-{len(DATA)-1}/{len(DATA)}")
            self.end_headers()
            try:
                self.wfile.write(DATA[:64 * 1024])
                self.wfile.flush()
            except Exception:
                pass
            self.close_connection = True
            return
        if rng and rng.startswith("bytes="):
            first, last = rng[6:].split("-", 1)
            start = int(first)
            end = min(int(last) if last else len(DATA) - 1, len(DATA) - 1)
            STATE["ranges"].append((start, end))
            body = DATA[start:end + 1]
            self.send_response(206)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Content-Range", f"bytes {start}-{end}/{len(DATA)}")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("ETag", ETAG)
            self.end_headers()
            self.wfile.write(body)
            return
        if rng == "bytes=0-0":
            pass
        self.send_response(200)
        self.send_header("Content-Length", str(len(DATA)))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("ETag", ETAG)
        self.end_headers()
        self.wfile.write(DATA)


_srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _H)
_srv.daemon_threads = True
threading.Thread(target=_srv.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{_srv.server_address[1]}"


def _task(tmp, threads=1):
    return {"url": BASE + "/f.bin", "filename": "f.bin", "save_path": str(tmp / "dl"),
            "threads": threads, "speed_limit": 0, "referer": "", "cookie": "",
            "user_agent": "test", "proxy": "", "proxy_user": "", "proxy_pass": "",
            "to_vault": False, "expected_hash": "", "extra": {}}


def test_probe_fallback_discovers_size_and_ranges():
    from edm.downloader import download_file, DownloadHandle
    tmp = Path(tempfile.mkdtemp())
    task = _task(tmp, threads=4)
    h = DownloadHandle(task)
    path = download_file(task, h, tmp / "parts")
    assert path.stat().st_size == len(DATA)
    assert path.read_bytes() == DATA
    assert h.total == len(DATA)


def test_single_stream_survives_mid_stream_disconnect():
    from edm.downloader import download_file, DownloadHandle
    STATE["drop_once"] = True
    STATE["drops"] = 0
    STATE["ranges"].clear()
    tmp = Path(tempfile.mkdtemp())
    task = _task(tmp, threads=1)
    h = DownloadHandle(task)
    path = download_file(task, h, tmp / "parts")
    assert path.read_bytes() == DATA
    assert STATE["drops"] == 1
    assert any(start > 0 for start, _ in STATE["ranges"]), "中断后应从断点续传"
    STATE["drop_once"] = False


def test_aria2_resume_uses_no_overwrite_when_control_file_exists(tmp_path):
    from edm.aria2 import _aria_options
    task = {"save_path": str(tmp_path), "filename": "x.bin", "threads": 8,
            "task_type": "file", "speed_limit": 0, "extra": {}}
    cfg = type("C", (), {"get": lambda self, k, d=None: {"proxy": "", "per_task_speed_limit": 0}.get(k, d)})()
    assert _aria_options(task, cfg)["allow-overwrite"] == "true"
    (tmp_path / "x.bin.aria2").write_bytes(b"control")
    assert _aria_options(task, cfg)["allow-overwrite"] == "false"


def test_cli_download_returns_json(tmp_path):
    from edm.cli import main
    out = tmp_path / "out"
    state = tmp_path / "state"
    args = ["download", BASE + "/cli.bin", "-o", str(out), "--name", "cli.bin",
            "--engine", "internal", "--threads", "2", "--state-dir", str(state), "--quiet"]
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = main(args)
    result = json.loads(buf.getvalue().strip().splitlines()[-1])
    assert code == 0 and result["ok"], result
    assert (out / "cli.bin").read_bytes() == DATA
