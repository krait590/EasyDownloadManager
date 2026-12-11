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
from edm.browser import BrowserService
from edm.models import DownloadTask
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


def test_browser_cancel_all_clears_pending_through_bridge():
    api = _make_api()
    api.browser_service = BrowserService(api.engine)
    api.browser_service.capture({
        "capture_id": "dl-1",
        "url": "https://download.test/tool.exe",
        "filename": "tool.exe",
        "size": 5000000,
    })

    result = api.browser_cancel_all()

    assert result["ok"] is True
    assert result["result"]["count"] == 1
    assert api.browser_pending()["pending"] == []


def test_open_extensions_page_uses_the_runtime_launcher(monkeypatch):
    api = _make_api()
    monkeypatch.setattr(
        "edm.runtime.open_extensions_page",
        lambda browser: {"ok": True, "browser": browser, "url": f"{browser}://extensions/"},
    )

    result = api.open_extensions_page("edge")

    assert result == {"ok": True, "browser": "edge", "url": "edge://extensions/"}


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


def test_add_task_emits_one_grouped_download_started_event():
    api = _make_api()
    events = []
    api.engine.events.on("download_started", events.append)

    res = api.add_task({
        "urls": ["http://x/a.zip", "http://x/b.zip"],
        "save_path": str(Path(tempfile.mkdtemp())),
    })

    assert res["ok"] is True and res["count"] == 2
    assert len(events) == 1
    assert events[0]["count"] == 2
    assert events[0]["ids"] == res["ids"]
    assert events[0]["source"] == "manual"


def test_add_task_detects_magnet_and_torrent_url():
    api = _make_api()
    magnet = "magnet:?xt=urn:btih:" + "0" * 40 + "&dn=Sample"
    res = api.add_task({"url": magnet})
    assert res["ok"] is True
    task = api.engine.get_task(res["id"])
    assert task["task_type"] == "bt"
    assert task["filename"] == "Sample"
    res2 = api.add_task({"url": "https://example.test/files/sample.torrent"})
    assert api.engine.get_task(res2["id"])["task_type"] == "bt"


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


def test_private_torrent_stays_out_of_appdata_and_public_views():
    api = _make_api()
    api.engine.vault.create("pw", "aes256")
    api.engine.vault.mount("pw")
    b64 = base64.b64encode(_min_torrent_bytes()).decode()
    res = api.add_torrent_file("private.torrent", b64, to_vault=True)
    assert res["ok"] is True
    t = api.engine.get_task(res["id"])
    assert t["to_vault"] is True
    assert "torrent_path" not in t["extra"]
    assert t["extra"]["torrent_data_b64"] == b64
    assert not (api.engine.data_dir / "torrents").exists()
    assert res["id"] not in [row["id"] for row in api.list_tasks()["tasks"]]
    vault_row = api.vault_tasks()["tasks"][0]
    assert "torrent_data_b64" not in vault_row["extra"]
    assert vault_row["extra"]["torrent_metadata_present"] is True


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


def test_redownload_task_resets_failed_task_state():
    api = _make_api()
    tid = api.add_task({"url": "http://x/retry.bin", "filename": "retry.bin",
                        "save_path": str(Path(tempfile.mkdtemp()))})["id"]
    api.engine._queue.remove(tid)
    task = api.engine.tasks[tid]
    task.update({
        "status": "failed",
        "downloaded": 7,
        "total_size": 11,
        "error": "old failure",
        "result_path": "old.bin",
        "extra": {"retry_count": 2, "retry_at": 123},
    })

    res = api.redownload_task(tid)

    assert res["ok"] is True
    assert task["status"] == "queued"
    assert task["downloaded"] == 0
    assert task["total_size"] == 0
    assert task["error"] == ""
    assert task["result_path"] == ""
    assert task["extra"]["overwrite"] is True
    assert task["extra"].get("retry_count") is None
    assert task["extra"].get("retry_at") is None
    assert tid in api.engine._queue


def test_rename_and_move_task_update_result_path(tmp_path):
    api = _make_api()
    save_dir = tmp_path / "downloads"
    save_dir.mkdir()
    source = save_dir / "before.txt"
    source.write_text("payload", encoding="utf-8")
    tid = api.add_task({"url": "http://x/file.txt", "filename": "before.txt",
                        "save_path": str(save_dir)})["id"]
    task = api.engine.tasks[tid]
    task.update({"status": "completed", "result_path": str(source)})

    renamed = api.rename_task(tid, "after.txt")
    assert renamed["ok"] is True
    renamed_path = save_dir / "after.txt"
    assert renamed_path.read_text(encoding="utf-8") == "payload"
    assert not source.exists()
    assert task["filename"] == "after.txt"
    assert task["result_path"] == str(renamed_path)

    target_dir = tmp_path / "moved"
    target_dir.mkdir()
    moved = api.move_task(tid, str(target_dir))
    assert moved["ok"] is True
    moved_path = target_dir / "after.txt"
    assert moved_path.read_text(encoding="utf-8") == "payload"
    assert not renamed_path.exists()
    assert task["save_path"] == str(target_dir)
    assert task["result_path"] == str(moved_path)


def test_task_properties_reports_real_file_metadata(tmp_path):
    api = _make_api()
    path = tmp_path / "props.bin"
    path.write_bytes(b"12345")
    tid = api.add_task({"url": "http://x/props.bin", "filename": "props.bin",
                        "save_path": str(tmp_path)})["id"]
    task = api.engine.tasks[tid]
    task.update({"status": "completed", "result_path": str(path),
                 "total_size": 5, "downloaded": 5})

    res = api.task_properties(tid)

    assert res["ok"] is True
    assert res["path"] == str(path)
    assert res["filename"] == "props.bin"
    assert res["size"] == 5
    assert res["status"] == "completed"
    assert res["url"] == "http://x/props.bin"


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


# ---------- 卡 11：后端无痕迹 ----------

def _insert_vault_task(api) -> str:
    """直接往 engine.tasks 插入一个 to_vault 任务（绕过 add_task 的挂载检查）。"""
    t = DownloadTask(url="http://x/secret.bin", filename="secret.bin",
                     save_path="C:/dl", to_vault=True).to_dict()
    t["id"] = "vault-task-1"
    t["status"] = "paused"
    api.engine.tasks[t["id"]] = t
    return t["id"]


def test_main_space_hides_vault_task():
    api = _make_api()
    normal_id = api.add_task({"url": "http://x/a.zip"})["id"]
    vault_id = _insert_vault_task(api)
    listing = api.list_tasks()
    assert listing["ok"] is True
    ids = [t["id"] for t in listing["tasks"]]
    assert normal_id in ids
    assert vault_id not in ids
    # 主空间视角下隐私任务不存在
    detail = api.task_detail(vault_id)
    assert detail == {"ok": False, "error": "任务不存在"}
    assert api.task_detail(normal_id)["ok"] is True


def test_vault_tasks_mounted_and_unmounted(monkeypatch):
    api = _make_api()
    vault_id = _insert_vault_task(api)
    # 未挂载：返回空列表
    res = api.vault_tasks()
    assert res == {"ok": True, "tasks": []}
    # 挂载后：返回隐私任务
    monkeypatch.setattr(api.engine.vault, "is_mounted", lambda: True)
    res2 = api.vault_tasks()
    assert res2["ok"] is True
    assert [t["id"] for t in res2["tasks"]] == [vault_id]


def test_batch_ops_skip_vault_tasks():
    api = _make_api()
    vault_id = _insert_vault_task(api)
    # retry_failed 不作用于隐私任务
    api.engine.tasks[vault_id]["status"] = "failed"
    res = api.retry_failed()
    assert res["ok"] is True and res["count"] == 0
    assert api.engine.tasks[vault_id]["status"] == "failed"
    # pause_all 不作用于隐私任务
    api.engine.tasks[vault_id]["status"] = "running"
    res2 = api.pause_all()
    assert res2["ok"] is True and res2["count"] == 0
    assert api.engine.tasks[vault_id]["status"] == "running"
    # 按 id 操作仍然可用
    assert api.pause_task(vault_id)["ok"] is True
    assert api.engine.tasks[vault_id]["status"] == "paused"
