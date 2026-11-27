# -*- coding: utf-8 -*-
"""续传完整性测试：单流续传不重复、校验值变化丢弃、长度不符报错。"""
import json
import os
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import http.server
import socketserver

DATA = os.urandom(512 * 1024)
ETAG = '"v1"'


class _H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_HEAD(self):
        p = self.path.split("?")[0]
        if p in ("/f.bin", "/short.bin"):
            self.send_response(200)
            self.send_header("Content-Length", str(len(DATA)))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("ETag", ETAG)
            self.end_headers()
        else:
            self.send_response(404)
            self.end_headers()

    def do_GET(self):
        p = self.path.split("?")[0]
        if p == "/short.bin":
            self.send_response(200)
            self.send_header("Content-Length", str(len(DATA)))
            self.end_headers()
            self.wfile.write(DATA[: len(DATA) // 2])
            return
        if p != "/f.bin":
            self.send_response(404)
            self.end_headers()
            return
        rng = self.headers.get("Range")
        if rng and (self.headers.get("If-Range") in (None, ETAG)):
            start, end = rng.replace("bytes=", "").split("-")
            start = int(start)
            end = int(end) if end else len(DATA) - 1
            end = min(end, len(DATA) - 1)
            body = DATA[start:end + 1]
            self.send_response(206)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Content-Range", f"bytes {start}-{end}/{len(DATA)}")
            self.send_header("ETag", ETAG)
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(200)
            self.send_header("Content-Length", str(len(DATA)))
            self.send_header("ETag", ETAG)
            self.end_headers()
            self.wfile.write(DATA)


_srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _H)
_srv.daemon_threads = True
threading.Thread(target=_srv.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{_srv.server_address[1]}"


def _task(url, tmp):
    return {"url": url, "filename": "f.bin", "save_path": str(tmp / "dl"), "threads": 1,
            "speed_limit": 0, "referer": "", "cookie": "", "user_agent": "test",
            "proxy": "", "proxy_user": "", "proxy_pass": "", "to_vault": False,
            "expected_hash": "", "extra": {}}


def _seed_part(tmp, have, meta):
    parts = tmp / "parts"
    parts.mkdir(parents=True, exist_ok=True)
    (parts / "part.0").write_bytes(DATA[:have])
    (parts / "resume.json").write_text(json.dumps(meta), encoding="utf-8")
    return parts


def test_single_stream_resume_does_not_duplicate():
    from edm.downloader import download_file, DownloadHandle

    tmp = Path(tempfile.mkdtemp())
    have = 200 * 1024
    parts = _seed_part(tmp, have, {"total": len(DATA), "etag": ETAG, "last_modified": ""})
    task = _task(BASE + "/f.bin", tmp)
    h = DownloadHandle(task)
    path = download_file(task, h, parts)
    assert path.stat().st_size == len(DATA)
    assert path.read_bytes() == DATA


def test_changed_validator_discards_partial():
    from edm.downloader import download_file, DownloadHandle

    tmp = Path(tempfile.mkdtemp())
    have = 123 * 1024
    parts = _seed_part(tmp, have, {"total": len(DATA), "etag": '"old"', "last_modified": ""})
    task = _task(BASE + "/f.bin", tmp)
    h = DownloadHandle(task)
    path = download_file(task, h, parts)
    assert path.stat().st_size == len(DATA)
    assert path.read_bytes() == DATA


def test_short_body_raises_instead_of_silent_truncation():
    from edm.downloader import download_file, DownloadHandle, DownloadError

    tmp = Path(tempfile.mkdtemp())
    task = _task(BASE + "/short.bin", tmp)
    h = DownloadHandle(task)
    try:
        download_file(task, h, tmp / "parts")
    except DownloadError:
        pass
    else:
        raise AssertionError("截断响应应抛 DownloadError")
