# -*- coding: utf-8 -*-
"""桥接层测试：不启动 webview，直接实例化 BridgeAPI（窗口为 None 时事件推送静默跳过）。"""
import base64
import hashlib
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from edm.database import Database
from edm.config import Config
from edm.engine import DownloadManager
from edm.vault import Vault
from edm.torrent import bencode
from edm.bridge.api import BridgeAPI


def _make_api() -> BridgeAPI:
    tmp = Path(tempfile.mkdtemp())
    db = Database(tmp / "edm.db")
    config = Config(db)
    engine = DownloadManager(db, config)
    engine.data_dir = tmp / "appdata"
    # 隔离隐私空间：避免读写 %APPDATA%/EDM 下已存在的隐私空间
    engine.vault = Vault(db, root=tmp / "vault")
    return BridgeAPI(engine, lambda: None)


def test_config_get_returns_full_dict_with_save_dir():
    api = _make_api()
    res = api.config_get()
    assert res["ok"] is True
    assert "save_dir" in res


def test_config_set_then_get():
    api = _make_api()
    assert api.config_set("default_threads", 4)["ok"] is True
    assert api.config_get("default_threads")["value"] == 4


def test_add_task_appears_in_list():
    api = _make_api()
    res = api.add_task({"url": "http://x/a.zip"})
    assert res["ok"] is True
    listing = api.list_tasks()
    assert listing["ok"] is True
    assert len(listing["tasks"]) == 1
    assert listing["tasks"][0]["url"] == "http://x/a.zip"


def test_add_task_without_url_fails():
    api = _make_api()
    res = api.add_task({})
    assert res["ok"] is False


def test_pause_missing_task_does_not_raise():
    api = _make_api()
    res = api.pause_task("no-such-id")
    assert isinstance(res, dict)


def test_open_path_nonexistent_returns_not_ok():
    api = _make_api()
    missing = Path(tempfile.mkdtemp()) / "no_such_path_123"
    res = api.open_path(str(missing))
    assert res["ok"] is False
    assert res["error"] == "路径不存在"


def test_vault_status_default():
    api = _make_api()
    assert api.vault_status() == {"ok": True, "exists": False, "mounted": False}


# ---------- 批次 B：下载主流程与高频补齐 ----------

def _min_torrent_bytes() -> bytes:
    """最小合法 .torrent（参考 tests/test_torrent.py 的构造方式）。"""
    info = {b"name": b"tdata.bin", b"piece length": 16384,
            b"pieces": hashlib.sha1(b"piece0").digest(), b"length": 1}
    return bencode({b"announce": b"http://127.0.0.1:1/announce", b"info": info})


def test_add_torrent_file_creates_bt_task():
    api = _make_api()
    b64 = base64.b64encode(_min_torrent_bytes()).decode()
    res = api.add_torrent_file("tdata.torrent", b64)
    assert res["ok"] is True
    assert res["name"] == "tdata.bin"
    t = api.engine.get_task(res["id"])
    assert t is not None
    assert t["task_type"] == "bt"
    assert Path(t["extra"]["torrent_path"]).exists()


def test_add_torrent_file_invalid_input():
    api = _make_api()
    # 非法 base64
    res1 = api.add_torrent_file("x.torrent", "!!!not-base64!!!")
    assert res1["ok"] is False
    # 合法 base64 但不是种子字节
    res2 = api.add_torrent_file("x.torrent", base64.b64encode(b"hello world").decode())
    assert res2["ok"] is False
    assert api.list_tasks()["tasks"] == []


def test_import_dropped_task_edmtask_and_unsupported():
    from edm import collab
    api = _make_api()
    before = len(api.list_tasks()["tasks"])
    tmp = Path(tempfile.mkdtemp())
    edmpath = collab.export_tasks(
        [{"url": "http://x/imported.zip", "filename": "imported.zip"}], tmp / "t.edmtask")
    b64 = base64.b64encode(edmpath.read_bytes()).decode()
    res = api.import_dropped_task("t.edmtask", b64)
    assert res["ok"] is True
    listing = api.list_tasks()
    assert listing["ok"] is True
    assert len(listing["tasks"]) == before + 1
    # 不支持的扩展名
    res2 = api.import_dropped_task("evil.exe", base64.b64encode(b"MZ").decode())
    assert res2["ok"] is False


def test_batch_ops_skip_missing_ids():
    api = _make_api()
    tid = api.add_task({"url": "http://x/b1.zip"})["id"]
    # 不存在的 id 被跳过，count 只统计成功项
    assert api.pause_tasks([tid, "no-such"]) == {"ok": True, "count": 1}
    assert api.engine.get_task(tid)["status"] == "paused"
    assert api.resume_tasks([tid, "no-such"]) == {"ok": True, "count": 1}
    assert api.engine.get_task(tid)["status"] == "queued"
    assert api.delete_tasks([tid, "no-such"]) == {"ok": True, "count": 1}
    assert api.engine.get_task(tid) is None


def test_retry_failed_requeues():
    api = _make_api()
    tid = api.add_task({"url": "http://x/r1.zip"})["id"]
    api.engine.tasks[tid]["status"] = "failed"
    res = api.retry_failed()
    assert res["ok"] is True and res["count"] == 1
    # engine.resume 的实际行为：status 置回 queued 并重新入队
    assert api.engine.get_task(tid)["status"] == "queued"
    assert tid in api.engine._queue


# ---------- 批次 C：其它页面（回收站 / 设置 / 扩展目录） ----------

def test_trash_file_exists():
    api = _make_api()
    tmp = Path(tempfile.mkdtemp())
    # 构造一条快照：save_path 为目录，filename 为目录下真实存在的文件
    f = tmp / "kept.zip"
    f.write_bytes(b"data")
    sid = api.engine.db.add_snapshot({
        "url": "http://x/kept.zip", "filename": "kept.zip",
        "save_path": str(tmp), "total_size": 4, "source": "deleted",
    })
    res = api.trash_file_exists(sid)
    assert res["ok"] is True
    assert res["exists"] is True
    # 不存在的文件路径
    sid2 = api.engine.db.add_snapshot({
        "url": "http://x/gone.zip", "filename": "gone.zip",
        "save_path": str(tmp), "total_size": 0, "source": "deleted",
    })
    res2 = api.trash_file_exists(sid2)
    assert res2["ok"] is True
    assert res2["exists"] is False


def test_trash_purge_one_removes_only_target():
    api = _make_api()
    s1 = api.engine.db.add_snapshot({
        "url": "http://x/a.zip", "filename": "a.zip", "save_path": "C:/dl", "source": "deleted",
    })
    s2 = api.engine.db.add_snapshot({
        "url": "http://x/b.zip", "filename": "b.zip", "save_path": "C:/dl", "source": "deleted",
    })
    res = api.trash_purge_one(s1)
    assert res["ok"] is True
    ids = [s["id"] for s in api.trash_list()["snapshots"]]
    assert s1 not in ids
    assert s2 in ids
    # 不存在的快照返回 not ok
    assert api.trash_purge_one(s1)["ok"] is False


def test_config_reset_restores_defaults():
    from edm.config import DEFAULT_CONFIG
    api = _make_api()
    assert api.config_set("default_threads", 4)["ok"] is True
    assert api.config_get("default_threads")["value"] == 4
    res = api.config_reset(["default_threads"])
    assert res["ok"] is True and res["count"] == 1
    assert api.config_get("default_threads")["value"] == DEFAULT_CONFIG["default_threads"]


def test_open_extension_dir(monkeypatch):
    started = []
    monkeypatch.setattr(os, "startfile", lambda p: started.append(str(p)))
    api = _make_api()
    res = api.open_extension_dir()
    assert res["ok"] is True
    assert res["path"]
    assert started == [res["path"]]  # 未真的打开资源管理器
