# -*- coding: utf-8 -*-
"""自研引擎重定向与重试上限测试：302 直链、重定向环、分段重试封顶。"""
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import http.server
import socketserver

DATA = os.urandom(1024 * 1024)


class _H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_HEAD(self):
        p = self.path.split("?")[0]
        if p == "/redir.bin":
            self.send_response(302)
            self.send_header("Location", "/final.bin")
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif p == "/loop":
            target = "/loop" if "h=" in self.path else "/loop?h=1"
            self.send_response(302)
            self.send_header("Location", target)
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif p == "/final.bin":
            self._ok_head()
        elif p == "/flaky.bin":
            self._ok_head()
        else:
            self.send_response(404)
            self.end_headers()

    def _ok_head(self):
        self.send_response(200)
        self.send_header("Content-Length", str(len(DATA)))
        self.send_header("Accept-Ranges", "bytes")
        self.end_headers()

    def do_GET(self):
        p = self.path.split("?")[0]
        if p == "/redir.bin":
            self.send_response(302)
            self.send_header("Location", "/final.bin")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if p == "/loop":
            target = "/loop" if "h=" in self.path else "/loop?h=1"
            self.send_response(302)
            self.send_header("Location", target)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if p == "/flaky.bin":
            # HEAD 声称支持分段，但分段 GET 持续 500，用于验证重试封顶
            self.send_response(500)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if p == "/final.bin":
            rng = self.headers.get("Range")
            if rng:
                start, end = rng.replace("bytes=", "").split("-")
                start = int(start)
                end = int(end) if end else len(DATA) - 1
                end = min(end, len(DATA) - 1)
                body = DATA[start:end + 1]
                self.send_response(206)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Range", f"bytes {start}-{end}/{len(DATA)}")
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_response(200)
                self.send_header("Content-Length", str(len(DATA)))
                self.end_headers()
                self.wfile.write(DATA)
            return
        self.send_response(404)
        self.end_headers()


_srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _H)
_srv.daemon_threads = True
threading.Thread(target=_srv.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{_srv.server_address[1]}"


def _task(url, threads):
    return {"url": url, "filename": "r.bin", "save_path": "", "threads": threads,
            "speed_limit": 0, "referer": "", "cookie": "", "user_agent": "test",
            "proxy": "", "proxy_user": "", "proxy_pass": "", "to_vault": False,
            "expected_hash": "", "extra": {}}


def test_download_follows_302_redirect():
    from edm.downloader import download_file, DownloadHandle

    tmp = Path(tempfile.mkdtemp())
    task = _task(BASE + "/redir.bin", threads=1)
    task["save_path"] = str(tmp / "dl")
    h = DownloadHandle(task)
    path = download_file(task, h, tmp / "parts")
    assert path.stat().st_size == len(DATA)


def test_segmented_download_follows_302():
    from edm.downloader import download_file, DownloadHandle

    tmp = Path(tempfile.mkdtemp())
    task = _task(BASE + "/redir.bin", threads=4)
    task["save_path"] = str(tmp / "dl")
    h = DownloadHandle(task)
    path = download_file(task, h, tmp / "parts")
    assert path.stat().st_size == len(DATA)
    assert len(h.segments) > 1, "302 直链应走多线程分段下载"


def test_probe_url_redirect_loop_is_capped():
    from edm.httpclient import probe_url, DownloadError

    try:
        probe_url(BASE + "/loop", timeout=5, method="GET")
    except DownloadError as exc:
        assert "重定向" in str(exc), f"unexpected error: {exc}"
    else:
        raise AssertionError("redirect loop should raise DownloadError")


def test_segment_retries_are_capped(monkeypatch):
    import edm.downloader as dl

    monkeypatch.setattr(dl, "MAX_SEGMENT_RETRIES", 2)
    tmp = Path(tempfile.mkdtemp())
    task = _task(BASE + "/flaky.bin", threads=2)
    task["save_path"] = str(tmp / "dl")
    h = dl.DownloadHandle(task)
    outcome = {}

    def run():
        try:
            dl.download_file(task, h, tmp / "parts")
            outcome["ok"] = True
        except Exception as exc:  # noqa: BLE001 - 测试记录异常
            outcome["error"] = exc

    th = threading.Thread(target=run, daemon=True)
    th.start()
    th.join(8)
    assert not th.is_alive(), "分段下载在持续失败时卡死（重试未封顶）"
    assert "error" in outcome, "持续失败的下载应抛错而不是静默成功"
