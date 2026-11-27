# -*- coding: utf-8 -*-
"""链接解析（probe_links）、磁盘空间与加入即暂停的桥接层测试。"""
import os
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import http.server
import socketserver

from edm.database import Database
from edm.config import Config
from edm.engine import DownloadManager
from edm.vault import Vault
from edm.bridge.api import BridgeAPI

DATA = os.urandom(200 * 1024)


class _H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _headers(self):
        self.send_response(200)
        self.send_header("Content-Length", str(len(DATA)))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Disposition", 'attachment; filename="model.bin"')
        self.end_headers()

    def do_HEAD(self):
        if self.path.startswith("/model.bin"):
            self._headers()
        else:
            self.send_response(404)
            self.end_headers()

    def do_GET(self):
        if self.path.startswith("/model.bin"):
            self._headers()
            self.wfile.write(DATA)
        else:
            self.send_response(404)
            self.end_headers()


_srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _H)
_srv.daemon_threads = True
threading.Thread(target=_srv.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{_srv.server_address[1]}"


def _make_api() -> BridgeAPI:
    tmp = Path(tempfile.mkdtemp())
    db = Database(tmp / "edm.db")
    config = Config(db)
    engine = DownloadManager(db, config)
    engine.data_dir = tmp / "appdata"
    engine.vault = Vault(db, root=tmp / "vault")
    return BridgeAPI(engine, lambda: None)


def test_probe_links_reports_metadata_and_flags_local_path():
    api = _make_api()
    bad = '"E:\\EasyDownloadManager\\build\\EasyDownloadManager.exe"'
    res = api.probe_links({"urls": [BASE + "/model.bin", bad]})
    assert res["ok"] is True
    items = {it["url"]: it for it in res["items"]}

    good = items[BASE + "/model.bin"]
    assert good["ok"] is True
    assert good["filename"] == "model.bin"
    assert good["size"] == len(DATA)
    assert good["type"] == "bin"

    invalid = items[bad]
    assert invalid["ok"] is False
    assert "http" in invalid["error"]


def test_probe_links_returns_magnet_without_network():
    api = _make_api()
    magnet = "magnet:?xt=urn:btih:" + "0" * 40 + "&dn=Sample"
    res = api.probe_links({"urls": [magnet]})
    assert res["ok"] is True
    item = res["items"][0]
    assert item["ok"] is True
    assert item["type"] == "bt"
    assert item["filename"] == "Sample"


def test_disk_usage_returns_free_space():
    api = _make_api()
    res = api.disk_usage(str(Path(tempfile.gettempdir())))
    assert res["ok"] is True
    assert res["free"] > 0


def test_add_task_paused_keeps_task_paused():
    api = _make_api()
    res = api.add_task({"url": "http://x/p.zip", "paused": True})
    assert res["ok"] is True
    assert api.engine.get_task(res["id"])["status"] == "paused"


def test_sniffer_persists_and_batch_downloads():
    from edm.sniffer import SniffItem

    api = _make_api()
    engine = api.engine
    first = engine.sniffer.add(SniffItem(url="http://127.0.0.1:1/a.mp4", kind="video", filename="a.mp4"))
    engine.sniffer.add(SniffItem(url="http://127.0.0.1:1/b.m3u8", kind="stream", filename="b.m3u8"))
    engine._save_sniffer()
    assert (engine.data_dir / "sniffer.json").exists()
    engine.sniffer.clear()
    engine._load_sniffer()
    assert len(engine.sniffer.list()) == 2

    res = api.sniff_batch_download([it.id for it in engine.sniffer.list()])
    assert res["ok"] is True and res["count"] == 2
    assert first.url in [t["url"] for t in engine.tasks.values()]
