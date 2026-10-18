# -*- coding: utf-8 -*-
"""桥接层测试：不启动 webview，直接实例化 BridgeAPI（窗口为 None 时事件推送静默跳过）。"""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from edm.database import Database
from edm.config import Config
from edm.engine import DownloadManager
from edm.vault import Vault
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


def test_vault_status_default():
    api = _make_api()
    assert api.vault_status() == {"ok": True, "exists": False, "mounted": False}
