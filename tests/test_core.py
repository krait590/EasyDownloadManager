# -*- coding: utf-8 -*-
"""核心模块测试：分段下载/续传/哈希、加密空间、协作、分类归档、动作链。"""
import os, sys, time, threading, hashlib, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import http.server, socketserver

DATA = os.urandom(5 * 1024 * 1024)

class _H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _body(self):
        self.send_response(200)
        self.send_header("Content-Length", str(len(DATA)))
        self.send_header("Accept-Ranges", "bytes")
        self.end_headers()
    def do_HEAD(self): self._body()
    def do_GET(self):
        rng = self.headers.get("Range")
        if rng:
            start, end = rng.replace("bytes=", "").split("-")
            start = int(start); end = int(end) if end else len(DATA) - 1
            end = min(end, len(DATA) - 1)
            body = DATA[start:end + 1]
            self.send_response(206)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Range", f"bytes {start}-{end}/{len(DATA)}")
            self.end_headers(); self.wfile.write(body)
        else:
            self._body(); self.wfile.write(DATA)

_srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _H)
threading.Thread(target=_srv.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{_srv.server_address[1]}"

def test_segmented_download_and_hash():
    from edm.downloader import download_file, DownloadHandle, verify_hash
    tmp = Path(tempfile.mkdtemp())
    task = {"url": BASE + "/t.bin", "filename": "t.bin", "save_path": str(tmp / "dl"), "threads": 8,
            "speed_limit": 0, "referer": "", "cookie": "", "user_agent": "test", "proxy": "",
            "proxy_user": "", "proxy_pass": "", "to_vault": False,
            "expected_hash": "sha256:" + hashlib.sha256(DATA).hexdigest(), "extra": {}}
    h = DownloadHandle(task)
    path = download_file(task, h, tmp / "parts")
    assert h.downloaded == len(DATA) and path.stat().st_size == len(DATA)
    ok, _ = verify_hash(path, task["expected_hash"])
    assert ok

def test_pause_resume():
    from edm.downloader import download_file, DownloadHandle
    tmp = Path(tempfile.mkdtemp())
    task = {"url": BASE + "/t.bin", "filename": "r.bin", "save_path": str(tmp / "dl"), "threads": 4,
            "speed_limit": 0, "referer": "", "cookie": "", "user_agent": "t", "proxy": "",
            "proxy_user": "", "proxy_pass": "", "to_vault": False, "expected_hash": "", "extra": {}}
    h = DownloadHandle(task)
    def stop(): time.sleep(0.03); h.request_pause()
    threading.Thread(target=stop, daemon=True).start()
    try:
        download_file(task, h, tmp / "parts")
    except Exception:
        pass
    h.request_resume()
    path = download_file(task, h, tmp / "parts")
    assert path.stat().st_size == len(DATA)

def test_vault_roundtrips():
    from edm.database import Database
    from edm.vault import Vault
    tmp = Path(tempfile.mkdtemp())
    db = Database(tmp / "c.db")
    src = tmp / "f.bin"; src.write_bytes(DATA)
    for lvl in ("aes256", "aes128", "xor"):
        v = Vault(db, root=tmp / f"v{lvl}")
        v.create("pw", lvl); v.mount("pw")
        e = v.encrypt_file(src, display_name="私密.txt")
        out = v.extract(e["id"], tmp / f"o{lvl}")
        assert out.read_bytes() == DATA
        assert v.list_entries()[0]["display_name"] == "私密.txt"

def test_collab():
    from edm.collab import export_tasks, import_tasks, export_chain, import_chain
    from edm.models import ActionChain
    tmp = Path(tempfile.mkdtemp())
    t = {"url": BASE + "/t.bin", "filename": "a.bin", "save_path": "D:/Downloads", "threads": 8,
         "referer": "", "cookie": "", "user_agent": "", "note": "协作测试", "media_quality": "auto",
         "mirror_depth": 2, "to_vault": False, "created_at": time.time()}
    f = tmp / "t.edmtask"
    export_tasks([t], f)
    tasks = import_tasks(f)
    assert tasks[0].url == BASE + "/t.bin" and tasks[0].note == "协作测试"
    c = ActionChain(name="整理", conditions=[{"type": "file_extension", "match": [".mp4"]}],
                    actions=[{"type": "move", "destination": "D:/M"}])
    fc = tmp / "c.edmchain"
    export_chain(c, fc)
    c2 = import_chain(fc)
    assert c2.actions[0]["destination"] == "D:/M"

def test_categorizer_and_actionchain():
    from edm.categorizer import archive_file
    from edm.actionchain import apply_chain
    from edm.models import ActionChain
    from edm.config import CATEGORY_DEFAULTS
    tmp = Path(tempfile.mkdtemp())
    src = tmp / "m.mp4"; src.write_bytes(b"x")
    np = archive_file(src, CATEGORY_DEFAULTS, tmp / "cats")
    assert np and "视频" in str(np) and "2026" in str(np)
    f2 = tmp / "c.mp4"; f2.write_bytes(b"abc")
    chain = ActionChain(name="t", actions=[{"type": "move", "destination": str(tmp / "mv")}])
    r = apply_chain(chain, f2, {"url": BASE})
    assert r["ok"] and (tmp / "mv" / "c.mp4").exists()

if __name__ == "__main__":
    for fn in [test_segmented_download_and_hash, test_pause_resume, test_vault_roundtrips,
               test_collab, test_categorizer_and_actionchain]:
        fn(); print(f"{fn.__name__} OK")
    print("ALL CORE TESTS PASSED")
