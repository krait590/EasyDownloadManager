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
    engine.vault.create("pw", "aes256"); engine.vault.mount("pw")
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
    # 隐私活动的速度和活跃数都不能进入统计
    assert got[0]["active"] == 1
    assert got[0]["total_speed"] == 100.0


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
    engine.vault.root = tmp / "vr"; engine.vault.root.mkdir(parents=True, exist_ok=True)
    engine.vault.meta_path = engine.vault.root / "vault_meta.json"
    # 解锁前连任务存在性都不可见
    assert engine.get_task("vtask-1") is None
    assert engine.db.get_task("vtask-1") is not None
    engine.vault.create("pw", "aes256"); engine.vault.mount("pw")
    engine.on_vault_unlocked()
    t = engine.get_task("vtask-1")
    assert t is not None
    assert t["status"] == "paused"
    assert "vtask-1" not in engine._queue
    # 迁移后主库不再保留隐私任务，加密索引里是暂停态
    assert db.get_task("vtask-1") is None
    assert engine.private_index.load()[0]["status"] == "paused"


def test_private_mirror_outputs_encrypted():
    from edm.config import Config
    from edm.database import Database
    from edm.engine import DownloadManager
    from edm.models import DownloadTask
    from edm.vault import Vault
    tmp = Path(tempfile.mkdtemp())
    db = Database(tmp / "m.db")
    cfg = Config(db)
    engine = DownloadManager(db, cfg)
    engine.data_dir = tmp / "appdata"
    engine.vault = Vault(db, root=tmp / "vault")
    engine.vault.create("pw", "aes256")
    engine.vault.mount("pw")
    engine.start()
    try:
        save_path = tmp / "user-mirror"
        task = DownloadTask(url=BASE + "/", filename="site", save_path=str(save_path),
                            to_vault=True, mirror_depth=1)
        task.task_type = "mirror"
        tid = engine.add_task(task)
        assert _wait(engine, tid) == "completed"
        assert not save_path.exists()
        assert not (engine.data_dir / "temp" / tid).exists()
        assert db.get_task(tid) is None
        index = {row["id"]: row for row in engine.private_index.load(refresh=True)}
        assert index[tid]["status"] == "completed"
        entries = engine.vault.list_entries()
        assert [e["display_name"] for e in entries] == ["index.html"]
        assert engine.vault.extract(entries[0]["id"], tmp / "mirror-out").stat().st_size > 0
    finally:
        engine.shutdown()


def test_engine_falls_back_to_internal_when_aria2_fails(monkeypatch):
    from edm.config import Config
    from edm.database import Database
    from edm.engine import DownloadManager
    from edm.models import DownloadTask
    tmp = Path(tempfile.mkdtemp())
    db = Database(tmp / "fallback.db")
    cfg = Config(db)
    engine = DownloadManager(db, cfg)
    engine.data_dir = tmp / "appdata"
    monkeypatch.setattr(engine, "_can_use_aria2", lambda task: True)

    def fail_aria2(*args, **kwargs):
        raise RuntimeError("aria2 test failure")

    monkeypatch.setattr(engine, "_run_aria2", fail_aria2)
    engine.start()
    try:
        task = DownloadTask(url=BASE + "/fallback.bin", filename="fallback.bin",
                            save_path=str(tmp / "dl"), threads=2)
        tid = engine.add_task(task)
        assert _wait(engine, tid) == "completed"
        item = engine.get_task(tid)
        assert item["engine"] == "internal"
        assert "aria2 test failure" in item["extra"]["aria2_fallback"]
        assert Path(item["result_path"]).stat().st_size == len(DATA)
    finally:
        engine.shutdown()


def test_engine_fallback_uses_unique_file_when_existing_target_is_locked(monkeypatch, tmp_path):
    from edm.config import Config
    from edm.database import Database
    from edm.engine import DownloadManager
    from edm.models import DownloadTask

    db = Database(tmp_path / "locked.db")
    cfg = Config(db)
    cfg.set("retry_max_attempts", 0)
    engine = DownloadManager(db, cfg)
    engine.data_dir = tmp_path / "appdata"
    monkeypatch.setattr(engine, "_can_use_aria2", lambda task: True)

    def fail_aria2(*args, **kwargs):
        raise RuntimeError("aria2 test failure")

    monkeypatch.setattr(engine, "_run_aria2", fail_aria2)
    target = tmp_path / "dl" / "fallback.bin"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"existing")

    engine.start()
    try:
        with open(target, "rb"):
            tid = engine.add_task(DownloadTask(
                url=BASE + "/locked-fallback.bin",
                filename="fallback.bin",
                save_path=str(target.parent),
                threads=2,
            ))
            assert _wait(engine, tid) == "completed"
            item = engine.get_task(tid)
            result = Path(item["result_path"])
            assert result == target.with_name("fallback (1).bin")
            assert result.read_bytes() == DATA
            assert target.read_bytes() == b"existing"
            assert item["extra"]["renamed_on_collision"] == "fallback (1).bin"
    finally:
        engine.shutdown()


def test_permanent_failure_emits_visible_notification():
    from edm.config import Config
    from edm.database import Database
    from edm.engine import DownloadManager
    from edm.models import DownloadTask
    from edm.httpclient import DownloadError

    tmp = Path(tempfile.mkdtemp())
    db = Database(tmp / "notify.db")
    cfg = Config(db)
    engine = DownloadManager(db, cfg)
    engine.data_dir = tmp / "appdata"
    notices = []
    engine.events.on("notification", lambda title, message="": notices.append((title, message)))
    tid = engine.add_task(DownloadTask(
        url="http://x/permanent.bin",
        filename="permanent.bin",
        save_path=str(tmp),
    ))

    engine._on_failure(tid, DownloadError("locked target", permanent=True))

    assert engine.tasks[tid]["status"] == "failed"
    assert any(title == "下载失败" and "permanent.bin" in message for title, message in notices)


def test_queue_priority_and_schedule_start(monkeypatch):
    from edm.config import Config
    from edm.database import Database
    from edm.engine import DownloadManager
    from edm.models import DownloadTask
    tmp = Path(tempfile.mkdtemp())
    db = Database(tmp / "queue.db")
    cfg = Config(db)
    cfg.set("max_concurrent", 1)
    engine = DownloadManager(db, cfg)
    engine.data_dir = tmp / "appdata"
    low = engine.add_task(DownloadTask(url="http://x/low.bin", filename="low.bin",
                                       save_path=str(tmp), priority=1))
    high = engine.add_task(DownloadTask(url="http://x/high.bin", filename="high.bin",
                                        save_path=str(tmp), priority=10))
    future = engine.add_task(DownloadTask(
        url="http://x/future.bin", filename="future.bin", save_path=str(tmp),
        priority=99, schedule_start="2999-01-01 00:00"))

    started = []

    class FakeThread:
        def __init__(self, target, args=(), daemon=None):
            self.target = target
            self.args = args

        def start(self):
            started.append(self.args[0])

    monkeypatch.setattr("edm.engine.threading.Thread", FakeThread)
    engine._pump_queue()
    assert started == [high]
    assert engine.tasks[future]["status"] == "queued"
    assert engine.tasks[low]["status"] == "queued"
    engine._active.clear()
    engine._queue[:] = [future]
    engine.tasks[future]["schedule_start"] = "2000-01-01 00:00"
    started.clear()
    engine._pump_queue()
    assert started == [future]
    assert engine._active[future] is True


def test_transient_failure_retries_then_reports():
    from edm.config import Config
    from edm.database import Database
    from edm.engine import DownloadManager
    from edm.models import DownloadTask
    from edm.httpclient import DownloadError
    tmp = Path(tempfile.mkdtemp())
    db = Database(tmp / "retry.db")
    cfg = Config(db)
    cfg.set("retry_max_attempts", 2)
    engine = DownloadManager(db, cfg)
    engine.data_dir = tmp / "appdata"
    tid = engine.add_task(DownloadTask(url="http://x/r.bin", filename="r.bin",
                                       save_path=str(tmp)))
    engine._on_failure(tid, DownloadError("temporary network failure"))
    assert engine.tasks[tid]["status"] == "queued"
    assert engine.tasks[tid]["extra"]["retry_count"] == 1
    engine._on_failure(tid, DownloadError("temporary network failure"))
    assert engine.tasks[tid]["status"] == "queued"
    assert engine.tasks[tid]["extra"]["retry_count"] == 2
    engine._on_failure(tid, DownloadError("temporary network failure"))
    assert engine.tasks[tid]["status"] == "failed"
    assert db.list_errors(5)[0]["filename"] == "r.bin"
    engine.resume(tid)
    assert engine.tasks[tid]["status"] == "queued"
    assert engine.tasks[tid]["extra"].get("retry_count") is None


def test_add_task_paused_waits_until_resumed():
    from edm.config import Config
    from edm.database import Database
    from edm.engine import DownloadManager
    from edm.models import DownloadTask
    tmp = Path(tempfile.mkdtemp())
    db = Database(tmp / "paused.db")
    cfg = Config(db)
    engine = DownloadManager(db, cfg)
    engine.data_dir = tmp / "appdata"
    engine.start()
    try:
        tid = engine.add_task(DownloadTask(url=BASE + "/p.bin", filename="p.bin",
                                           save_path=str(tmp / "dl"), threads=2), paused=True)
        time.sleep(0.6)
        assert engine.get_task(tid)["status"] == "paused"
        assert not (tmp / "dl" / "p.bin").exists()
        engine.resume(tid)
        assert _wait(engine, tid) == "completed"
    finally:
        engine.shutdown()


def test_pause_before_start_is_honored():
    from edm.config import Config
    from edm.database import Database
    from edm.engine import DownloadManager
    from edm.models import DownloadTask
    tmp = Path(tempfile.mkdtemp())
    db = Database(tmp / "race.db")
    engine = DownloadManager(db, Config(db))
    engine.data_dir = tmp / "appdata"
    tid = engine.add_task(DownloadTask(url="http://x/z.bin", filename="z.bin", save_path=str(tmp)))
    engine.pause(tid)
    assert engine.get_task(tid)["status"] == "paused"
    assert engine._start_task(tid) is False
    assert engine.get_task(tid)["status"] == "paused"
    engine.resume(tid)
    assert engine.get_task(tid)["status"] == "queued"
    engine._on_pause(tid)   # 迟到的暂停回调不应覆盖“继续”
    assert engine.get_task(tid)["status"] == "queued"


def test_success_clears_stale_error():
    """续传成功后不应残留上一次重试的错误文本。"""
    from edm.config import Config
    from edm.database import Database
    from edm.downloader import DownloadHandle
    from edm.engine import DownloadManager
    from edm.models import DownloadTask
    tmp = Path(tempfile.mkdtemp())
    db = Database(tmp / "stale.db")
    engine = DownloadManager(db, Config(db))
    engine.data_dir = tmp / "appdata"
    tid = engine.add_task(DownloadTask(url=BASE + "/ok.bin", filename="ok.bin", save_path=str(tmp)))
    engine.tasks[tid]["error"] = "分段 0 重试 8 次仍失败: SSL"
    target = tmp / "ok.bin"
    target.write_bytes(DATA)
    handle = DownloadHandle(engine.tasks[tid])
    handle.total = len(DATA)
    handle.downloaded = len(DATA)
    engine._on_success(tid, str(target), handle)
    assert engine.tasks[tid]["status"] == "completed"
    assert engine.tasks[tid]["error"] == ""


def test_bump_notifies_progress_callback():
    """写入字节时必须触发进度回调，否则跨进程 status 永远显示 0。"""
    from edm.downloader import DownloadHandle
    calls = []
    handle = DownloadHandle({}, progress_cb=lambda: calls.append(1))
    handle._bump(1024)
    assert len(calls) == 1
    handle._bump(1024)  # 0.2s 节流
    assert len(calls) == 1
