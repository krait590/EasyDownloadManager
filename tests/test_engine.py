# -*- coding: utf-8 -*-
"""引擎集成测试：任务生命周期、快照、重下载、错误分析、隐身、加密空间下载。"""
import os, sys, time, threading, hashlib, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import http.server, socketserver
DATA = os.urandom(1 * 1024 * 1024)

class _H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_HEAD(self):
        if self.path.startswith("/nope"):
            self.send_response(404); self.end_headers(); return
        self.send_response(200); self.send_header("Content-Length", str(len(DATA)))
        self.send_header("Accept-Ranges", "bytes"); self.end_headers()
    def do_GET(self):
        if self.path.startswith("/nope"):
            self.send_response(404); self.end_headers(); return
        self.send_response(200); self.send_header("Content-Length", str(len(DATA)))
        self.end_headers(); self.wfile.write(DATA)

_srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _H)
threading.Thread(target=_srv.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{_srv.server_address[1]}"

def _wait(engine, tid, timeout=30):
    deadline = time.time() + timeout
    while time.time() < deadline:
        time.sleep(0.1)
        t = engine.get_task(tid)
        if t is None:
            return "completed"      # 隐私空间任务完成后会移出主空间
        st = t["status"]
        if st in ("completed", "failed", "cancelled"):
            return st
    t = engine.get_task(tid)
    return t["status"] if t else "completed"

def test_engine():
    from edm.config import Config
    from edm.database import Database
    from edm.engine import DownloadManager
    from edm.models import DownloadTask
    tmp = Path(tempfile.mkdtemp())
    db = Database(tmp / "c.db")
    cfg = Config(db)
    engine = DownloadManager(db, cfg)
    engine.data_dir = tmp / "appdata"
    engine.vault.root = tmp / "vr"; engine.vault.root.mkdir(parents=True, exist_ok=True)
    engine.vault.meta_path = engine.vault.root / "vault_meta.json"
    engine.start()
    try:
        # 完成 + 快照
        t1 = DownloadTask(url=BASE + "/s.bin", filename="s.bin", save_path=str(tmp / "dl"), threads=4)
        id1 = engine.add_task(t1)
        assert _wait(engine, id1) == "completed"
        snaps = db.list_snapshots(source="completed")
        assert snaps and snaps[0]["filename"] == "s.bin"
        # 重下载
        id2 = engine.redownload(snaps[0]["id"])
        assert _wait(engine, id2) == "completed"
        # 404
        id3 = engine.add_task(DownloadTask(url=BASE + "/nope.bin", filename="x.bin", save_path=str(tmp)))
        assert _wait(engine, id3) == "failed"
        errs = db.list_errors(5)
        assert errs and errs[0]["status_code"] == 404 and errs[0]["suggestion"]
        # 删除 → 回收站
        id4 = engine.add_task(DownloadTask(url=BASE + "/d.bin", filename="d.bin", save_path=str(tmp)))
        assert _wait(engine, id4) == "completed"
        engine.delete(id4)
        assert any(s["source"] == "deleted" and s["filename"] == "d.bin" for s in db.list_snapshots())
        # 隐身
        cfg.set("stealth_mode", True)
        id5 = engine.add_task(DownloadTask(url=BASE + "/st.bin", filename="st.bin", save_path=str(tmp)))
        assert _wait(engine, id5) == "completed"
        assert not any(t["filename"] == "st.bin" for t in db.load_tasks())
        cfg.set("stealth_mode", False)
        # 暂停/继续
        id6 = engine.add_task(DownloadTask(url=BASE + "/p.bin", filename="p.bin", save_path=str(tmp / "d2"), threads=4))
        def pause_later(): time.sleep(0.1); engine.pause(id6)
        threading.Thread(target=pause_later, daemon=True).start()
        time.sleep(0.35)
        assert engine.get_task(id6)["status"] == "paused"
        engine.resume(id6)
        assert _wait(engine, id6) == "completed"
        assert Path(engine.get_task(id6)["result_path"]).stat().st_size == len(DATA)
        # 加密空间流式下载
        engine.vault.create("pw", "aes256"); engine.vault.mount("pw")
        id7 = engine.add_task(DownloadTask(url=BASE + "/v.bin", filename="v.bin", save_path=str(tmp), to_vault=True))
        assert _wait(engine, id7) == "completed"
        e = [x for x in engine.vault.list_entries() if x["display_name"] == "v.bin"][0]
        out = engine.vault.extract(e["id"], tmp / "o")
        assert out.read_bytes() == DATA
    finally:
        engine.shutdown()

if __name__ == "__main__":
    test_engine()
    print("ENGINE INTEGRATION TESTS PASSED")


# ---------- 卡 11：无痕迹统计与重启恢复 ----------

def test_sample_stats_excludes_vault_active():
    from edm.config import Config
    from edm.database import Database
    from edm.engine import DownloadManager
    from types import SimpleNamespace
    tmp = Path(tempfile.mkdtemp())
    db = Database(tmp / "s.db")
    engine = DownloadManager(db, Config(db))
    engine.tasks["n1"] = {"id": "n1", "to_vault": False}
    engine.tasks["v1"] = {"id": "v1", "to_vault": True}
    engine.handles["n1"] = SimpleNamespace(speed=100.0)
    engine.handles["v1"] = SimpleNamespace(speed=200.0)
    got = []
    engine.events.on("stats_updated", lambda data: got.append(dict(data)))
    engine.sample_stats()
    # active 不含隐私任务；total_speed 保留聚合值
    assert got[0]["active"] == 1
    assert got[0]["total_speed"] == 300.0


def test_load_tasks_vault_task_forced_paused():
    from edm.config import Config
    from edm.database import Database
    from edm.engine import DownloadManager
    from edm.models import DownloadTask
    tmp = Path(tempfile.mkdtemp())
    db = Database(tmp / "l.db")
    row = DownloadTask(url="http://x/v.bin", filename="v.bin", save_path=str(tmp),
                       to_vault=True, status="running").to_dict()
    row["id"] = "vtask-1"
    db.save_task(row)
    engine = DownloadManager(db, Config(db))
    t = engine.get_task("vtask-1")
    assert t is not None
    assert t["status"] == "paused"
    assert "vtask-1" not in engine._queue
    # 状态变更已持久化
    assert db.get_task("vtask-1")["status"] == "paused"
