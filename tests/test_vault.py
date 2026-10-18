# -*- coding: utf-8 -*-
"""隐私空间手势密码（卡 12）测试：包裹主密钥材料方案 + 桥接方法。"""
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from edm.database import Database
from edm.config import Config
from edm.engine import DownloadManager
from edm.vault import Vault, VaultError
from edm.bridge.api import BridgeAPI


def _new_vault(name: str) -> Vault:
    tmp = Path(tempfile.mkdtemp())
    db = Database(tmp / "edm.db")
    return Vault(db, root=tmp / name)


def _make_api() -> BridgeAPI:
    tmp = Path(tempfile.mkdtemp())
    db = Database(tmp / "edm.db")
    config = Config(db)
    engine = DownloadManager(db, config)
    engine.data_dir = tmp / "appdata"
    engine.vault = Vault(db, root=tmp / "vault")
    return BridgeAPI(engine, lambda: None)


def test_set_pattern_then_mount_and_file_roundtrip():
    v = _new_vault("v1")
    v.create("pw123")
    v.set_pattern("01258")
    v.lock()
    assert not v.is_mounted()
    v.mount_pattern("01258")
    assert v.is_mounted()
    # 加密文件往返：密码加密 → 手势解锁 → 解密内容一致
    tmp = Path(tempfile.mkdtemp())
    src = tmp / "src.bin"
    src.write_bytes(b"hello vault" * 1000)
    e = v.encrypt_file(src, display_name="secret.bin")
    v.lock()
    v.mount_pattern("01258")
    out = v.extract(e["id"], tmp / "out")
    assert out.read_bytes() == src.read_bytes()


def test_mount_pattern_wrong_gesture_not_mounted():
    v = _new_vault("v2")
    v.create("pw123")
    v.set_pattern("01258")
    v.lock()
    with pytest.raises(VaultError):
        v.mount_pattern("98765")
    assert not v.is_mounted()


def test_mount_pattern_failure_restores_session():
    """边界：mount_pattern 失败必须恢复旧会话密钥。"""
    v = _new_vault("v3")
    v.create("pw123")
    v.mount("pw123")
    v.set_pattern("01258")
    tmp = Path(tempfile.mkdtemp())
    src = tmp / "src.bin"
    src.write_bytes(b"keep session" * 10)
    e = v.encrypt_file(src, display_name="a.bin")
    with pytest.raises(VaultError, match="手势错误"):
        v.mount_pattern("98765")
    # 原会话未被清掉，仍可正常解密
    assert v.is_mounted()
    assert v.extract(e["id"], tmp / "out").read_bytes() == src.read_bytes()


def test_has_pattern_and_clear():
    v = _new_vault("v4")
    v.create("pw123")
    assert v.has_pattern() is False
    v.mount("pw123")
    v.set_pattern("01258")
    assert v.has_pattern() is True
    v.clear_pattern()
    assert v.has_pattern() is False
    v.lock()
    with pytest.raises(VaultError, match="未设置手势密码"):
        v.mount_pattern("01258")


def test_set_pattern_requires_mount_and_min_length():
    v = _new_vault("v5")
    # 未创建空间
    with pytest.raises(VaultError, match="请先解锁隐私空间"):
        v.set_pattern("01258")
    v.create("pw123")
    v.lock()
    with pytest.raises(VaultError, match="请先解锁隐私空间"):
        v.set_pattern("01258")
    v.mount("pw123")
    with pytest.raises(VaultError, match="手势至少连接 4 个点"):
        v.set_pattern("012")


def test_bridge_vault_pattern_methods():
    api = _make_api()
    # 未创建空间 → has False
    assert api.vault_has_pattern() == {"ok": True, "has": False}
    api.vault_create("pw123")
    assert api.vault_has_pattern() == {"ok": True, "has": False}
    assert api.vault_set_pattern("01258") == {"ok": True}
    assert api.vault_has_pattern() == {"ok": True, "has": True}
    assert api.vault_clear_pattern() == {"ok": True}
    assert api.vault_has_pattern() == {"ok": True, "has": False}
    # 重新设置后，错误手势经 @_safe 返回 ok False + 「手势错误」
    api.vault_set_pattern("01258")
    api.vault_lock()
    res = api.vault_mount_pattern("98765")
    assert res["ok"] is False
    assert res["error"] == "手势错误"
    # 正确手势可挂载
    assert api.vault_mount_pattern("01258") == {"ok": True}
    assert api.engine.vault.is_mounted()


@pytest.mark.parametrize("level", ["xor", "aes128", "aes256"])
def test_pattern_roundtrip_all_levels(level):
    """三种加密级别：密码创建 → 手势解锁 → 文件往返（参考 main.py selftest）。"""
    v = _new_vault(f"v_{level}")
    v.create("pw", level)
    v.set_pattern("01258")
    v.lock()
    v.mount_pattern("01258")
    tmp = Path(tempfile.mkdtemp())
    data = b"level-roundtrip-" * 500
    src = tmp / "src.bin"
    src.write_bytes(data)
    e = v.encrypt_file(src, display_name="t.bin")
    v.lock()
    v.mount_pattern("01258")
    assert v.extract(e["id"], tmp / "out").read_bytes() == data
