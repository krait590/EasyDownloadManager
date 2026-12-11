# -*- coding: utf-8 -*-
"""aria2 real-process integration smoke tests."""
import hashlib
import http.server
import os
import socketserver
import tempfile
import threading
import time
from pathlib import Path

import pytest

from edm.aria2 import Aria2Client
from edm.config import Config
from edm.database import Database
from edm.downloader import DownloadHandle
from edm.aria2 import download as aria2_download
from edm.aria2 import _aria_options

DATA = os.urandom(768 * 1024)

class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        start = 0
        end = len(DATA) - 1
        status = 200
        value = self.headers.get("Range", "")
        if value.startswith("bytes="):
            try:
                first, last = value[6:].split("-", 1)
                start = int(first)
                end = min(end, int(last or end))
                status = 206
            except ValueError:
                self.send_response(416)
                self.end_headers()
                return
        payload = DATA[start:end + 1]
        self.send_response(status)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Accept-Ranges", "bytes")
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{len(DATA)}")
        self.end_headers()
        self.wfile.write(payload)


def test_aria2_rpc_download_and_shutdown():
    tmp = Path(tempfile.mkdtemp())
    db = Database(tmp / "a.db")
    cfg = Config(db)
    client = Aria2Client(cfg, fallback_dir=tmp / "rpc")
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        task = {
            "url": f"http://127.0.0.1:{server.server_address[1]}/blob.bin",
            "filename": "blob.bin", "save_path": str(tmp / "dl"), "threads": 4,
            "task_type": "file", "cookie": "", "referer": "", "user_agent": "edm-test",
            "proxy": "", "proxy_user": "", "proxy_pass": "", "speed_limit": 0,
            "extra": {},
        }
        handle = DownloadHandle(task)
        out = aria2_download(task, handle, cfg, client, tmp / "parts")
        assert Path(out).read_bytes() == DATA
        assert task["engine"] == "aria2"
        assert handle.downloaded == len(DATA)
    finally:
        client.shutdown()
        server.shutdown()
        server.server_close()


def test_aria2_pause_and_resume():
    tmp = Path(tempfile.mkdtemp())
    cfg = Config(Database(tmp / "pause.db"))
    client = Aria2Client(cfg, fallback_dir=tmp / "rpc")
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    task = {
        "url": f"http://127.0.0.1:{server.server_address[1]}/pause.bin",
        "filename": "pause.bin", "save_path": str(tmp / "dl"), "threads": 2,
        "task_type": "file", "cookie": "", "referer": "", "user_agent": "edm-test",
        "proxy": "", "proxy_user": "", "proxy_pass": "", "speed_limit": 64,
        "extra": {},
    }
    try:
        handle = DownloadHandle(task)
        timer = threading.Timer(0.6, handle.stop.set)
        timer.start()
        with pytest.raises(Exception) as paused:
            aria2_download(task, handle, cfg, client, tmp / "parts")
        timer.cancel()
        assert paused.value.__class__.__name__ == "PauseSignal"
        task["speed_limit"] = 0
        out = aria2_download(task, DownloadHandle(task), cfg, client, tmp / "parts2")
        assert Path(out).read_bytes() == DATA
    finally:
        client.shutdown()
        server.shutdown()
        server.server_close()


def test_aria2_rpc_crash_recovery():
    tmp = Path(tempfile.mkdtemp())
    cfg = Config(Database(tmp / "crash.db"))
    client = Aria2Client(cfg, fallback_dir=tmp / "rpc")
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    task = {
        "url": f"http://127.0.0.1:{server.server_address[1]}/crash.bin",
        "filename": "crash.bin", "save_path": str(tmp / "dl"), "threads": 2,
        "task_type": "file", "cookie": "", "referer": "", "user_agent": "edm-test",
        "proxy": "", "proxy_user": "", "proxy_pass": "", "speed_limit": 32, "extra": {},
    }

    pids = {"old": None}

    def crash_rpc():
        try:
            client.ensure()
            pids["old"] = client.proc.pid
            client.proc.kill()
        except Exception:
            pass

    timer = threading.Timer(0.8, crash_rpc)
    timer.start()
    try:
        out = aria2_download(task, DownloadHandle(task), cfg, client, tmp / "parts")
        assert Path(out).read_bytes() == DATA
        assert pids["old"] is not None
        assert client.proc is not None and client.proc.pid != pids["old"]
    finally:
        timer.cancel()
        client.shutdown()
        server.shutdown()
        server.server_close()


def test_aria2_options_cover_seed_selection_and_limits(tmp_path):
    class Cfg:
        def get(self, key, default=None):
            return {"per_task_speed_limit": 0, "proxy": "", "proxy_user": "", "proxy_pass": ""}.get(key, default)
    task = {"save_path": str(tmp_path), "filename": "x.bin", "threads": 8, "speed_limit": 128,
            "extra": {"select_file": "1,3"}, "proxy": ""}
    options = _aria_options(task, Cfg())
    assert options["seed-time"] == "0"
    assert options["select-file"] == "1,3"
    assert options["max-download-limit"] == "128K"


def test_engine_bt_via_aria2():
    import hashlib
    from tests.test_torrent import FakeTracker, Seed, _make_info, bencode, PIECE
    from edm.engine import DownloadManager
    from edm.models import DownloadTask
    tmp = Path(tempfile.mkdtemp())
    data = os.urandom(10 * PIECE)
    info = _make_info(data)
    info_hash = hashlib.sha1(bencode(info)).digest()
    seed = Seed(data, PIECE, info_hash)
    tracker = FakeTracker([("127.0.0.1", seed.port)])
    torrent = tmp / "bt.torrent"
    torrent.write_bytes(bencode({b"announce": tracker.url.encode(), b"info": info}))
    cfg = Config(Database(tmp / "bt.db"))
    cfg.set("aria2_enabled", True)
    engine = DownloadManager(Database(tmp / "e.db"), cfg)
    engine.data_dir = tmp / "data"
    engine.start()
    try:
        task = DownloadTask(url=str(torrent), save_path=str(tmp / "out"),
                            filename="btdata", threads=1)
        task.task_type = "bt"
        task.extra = {"torrent_path": str(torrent)}
        tid = engine.add_task(task)
        deadline = time.time() + 30
        status = "queued"
        while time.time() < deadline:
            time.sleep(0.2)
            status = engine.get_task(tid)["status"]
            if status in {"completed", "failed"}:
                break
        assert status == "completed", engine.get_task(tid)["error"]
        item = engine.get_task(tid)
        assert item["engine"] == "aria2"
        assert (tmp / "out" / "data.bin").read_bytes() == data
        assert any(event[0] == "request" for event in seed.events)
    finally:
        engine.shutdown()
