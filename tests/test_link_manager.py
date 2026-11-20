import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

from edm.link.protocol import ClipboardMsg, Offer, FileMeta, content_hash
from edm.link.manager import LinkManager
from edm.link.policy import default_policy


class FakeConfig:
    def __init__(self):
        self.store = {
            "link_enabled": True, "link_name": "测试电脑", "link_port": 0,
            "link_device_id": "desktop-1", "link_devices": {},
            "save_dir": "C:/Downloads",
        }

    def get(self, key, default=None):
        return self.store.get(key, default)

    def set(self, key, value):
        self.store[key] = value


class FakeEngine:
    def __init__(self, config):
        self.config = config
        self.added = []

    def add_task(self, task):
        self.added.append(task)
        return "task-" + str(len(self.added))


@pytest.fixture()
def env():
    cfg = FakeConfig()
    engine = FakeEngine(cfg)
    events = []
    mgr = LinkManager(engine, cfg, emit=lambda name, *a: events.append((name, a)),
                      start_network=False)
    # 已配对手机
    mgr.register_device({"device_id": "phone-1", "name": "手机", "token": "tok",
                         "fp": "f", "host": "127.0.0.1", "port": 42990,
                         **default_policy()})
    yield mgr, cfg, engine, events
    mgr.stop()


def _msg(text, origin="phone-1"):
    return ClipboardMsg(kind="text", text=text, hash=content_hash(text), origin=origin)


def test_incoming_clipboard_applied_and_loop_guard(env):
    mgr, cfg, engine, events = env
    applied = []
    mgr.clipboard_writer = lambda msg: applied.append(msg)
    assert mgr.handle_incoming_clipboard(_msg("你好"), "phone-1") is True
    assert applied[0].text == "你好"
    # 本端写入引发的事件：同 hash 必须被忽略，不再外发
    sent = []
    mgr._broadcast_clipboard = lambda msg: sent.append(msg)
    mgr.handle_local_clipboard_change(_msg("你好", origin="desktop-1"))
    assert sent == []


def test_local_change_broadcasts(env):
    mgr, *_ = env
    sent = []
    mgr._broadcast_clipboard = lambda msg: sent.append(msg)
    mgr.handle_local_clipboard_change(_msg("新内容", origin="desktop-1"))
    assert len(sent) == 1 and sent[0].text == "新内容"


def test_clipboard_receive_off_rejects(env):
    mgr, *_ = env
    mgr.set_policy("phone-1", clipboard_receive=False)
    mgr.clipboard_writer = lambda msg: pytest.fail("should not write")
    assert mgr.handle_incoming_clipboard(_msg("x"), "phone-1") is False


def test_offer_ask_goes_pending(env):
    mgr, cfg, engine, events = env
    offer = Offer(transfer_id="t1", files=[FileMeta(name="a.txt", size=3)],
                  origin="phone-1", total_size=3)
    accept = mgr.handle_incoming_offer(offer, "phone-1", host="127.0.0.1", port=1234)
    assert accept is True  # ask 模式先接受 offer，等用户确认后拉取
    pending = mgr.pending_offers()
    assert len(pending) == 1 and pending[0]["transferId"] == "t1"
    assert engine.added == []


def test_offer_auto_downloads(env, tmp_path):
    mgr, cfg, engine, events = env
    mgr.set_policy("phone-1", file_receive_mode="auto", save_dir=str(tmp_path))
    offer = Offer(transfer_id="t2", files=[FileMeta(name="b.bin", size=5)],
                  origin="phone-1", total_size=5)
    assert mgr.handle_incoming_offer(offer, "phone-1", host="127.0.0.1", port=1234) is True
    assert len(engine.added) == 1
    task = engine.added[0]
    assert task.url == "http://127.0.0.1:1234/file/t2/0"
    assert task.extra["headers"]["Authorization"] == "Bearer tok"
    assert task.save_path == str(tmp_path)
    assert task.filename == "b.bin"


def test_offer_off_rejects(env):
    mgr, *_ = env
    mgr.set_policy("phone-1", file_receive_mode="off")
    offer = Offer(transfer_id="t3", files=[FileMeta(name="c", size=1)],
                  origin="phone-1", total_size=1)
    assert mgr.handle_incoming_offer(offer, "phone-1", host="h", port=1) is False
    assert mgr.pending_offers() == []


def test_respond_offer_accept_downloads(env, tmp_path):
    mgr, cfg, engine, events = env
    offer = Offer(transfer_id="t4", files=[FileMeta(name="d.txt", size=2)],
                  origin="phone-1", total_size=2)
    mgr.handle_incoming_offer(offer, "phone-1", host="127.0.0.1", port=999)
    result = mgr.respond_offer("t4", True, save_dir=str(tmp_path))
    assert result["ok"] is True
    assert len(engine.added) == 1
    assert mgr.pending_offers() == []


def test_send_files_sanitizes_and_offers(env, tmp_path, monkeypatch):
    mgr, *_ = env
    f = tmp_path / "报告.txt"
    f.write_text("内容", encoding="utf-8")
    captured = {}

    def fake_send_offer(device, offer):
        captured["device"] = device
        captured["offer"] = offer
        return {"ok": True, "accept": True}

    monkeypatch.setattr(mgr, "_send_offer_to", fake_send_offer)
    result = mgr.send_files([str(f)], device_id="phone-1")
    assert result["ok"] is True
    offer = captured["offer"]
    assert offer.files[0].name == "报告.txt"
    assert offer.total_size == f.stat().st_size
    # read_file 能按 transferId/index 找到真实路径
    path, mime = mgr.read_outgoing_file(offer.transfer_id, 0)
    assert Path(path) == f


def test_pair_flow(env):
    mgr, cfg, engine, events = env
    req = {"deviceId": "phone-2", "name": "新手机", "os": "android", "pin": "654321"}
    mgr.handle_pair_request(req, host="192.168.1.5", port=42990)
    # 未允许前 on_pair 返回 None（HTTP 层转 403）——manager 用事件等待用户
    pending = mgr.pending_pairs()
    assert len(pending) == 1 and pending[0]["pin"] == "654321"
    result = mgr.respond_pair(pending[0]["reqId"], True)
    assert result["ok"] is True
    devices = mgr.devices()
    assert "phone-2" in devices
    assert devices["phone-2"]["token"]
    assert devices["phone-2"]["file_receive_mode"] == "ask"
