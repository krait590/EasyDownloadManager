import sys
import json
import http.client
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

from edm.bridge.api import BridgeAPI
from edm.sniffer import Sniffer, SniffServer


class FakeEvents:
    def __init__(self):
        self.emitted = []

    def emit(self, name, *a):
        self.emitted.append((name, a))

    def on(self, *a, **k):
        pass


class FakeLink:
    def __init__(self):
        self.calls = []

    def status(self):
        return {"enabled": True, "running": True, "deviceId": "d1", "name": "pc", "port": 42990}

    def devices(self):
        return {"phone-1": {"name": "手机"}}

    def peers(self):
        return []

    def set_policy(self, device_id, **kw):
        self.calls.append(("set_policy", device_id, kw))
        return {"ok": True}

    def send_files(self, paths, device_id=None):
        self.calls.append(("send_files", paths, device_id))
        return {"ok": True}

    def send_clipboard_now(self):
        return {"ok": True}

    def pending_offers(self):
        return [{"transferId": "t1"}]

    def respond_offer(self, tid, accept, save_dir=None):
        self.calls.append(("respond_offer", tid, accept, save_dir))
        return {"ok": True}

    def pair_start(self, device_id):
        return {"ok": True, "pin": "123456"}

    def pending_pairs(self):
        return []

    def respond_pair(self, req_id, allow):
        return {"ok": True, "allowed": allow}

    def remove(self, device_id):
        return {"ok": True}

    def restart(self):
        pass


class FakeEngine:
    def __init__(self, data_dir):
        self.events = FakeEvents()
        self.link_manager = FakeLink()
        self.config = None
        self.data_dir = data_dir


@pytest.fixture()
def api(tmp_path):
    engine = FakeEngine(tmp_path)
    return BridgeAPI(engine, lambda: None), engine.link_manager


def test_link_status(api):
    a, _ = api
    r = a.link_status()
    assert r["ok"] is True and r["deviceId"] == "d1"


def test_link_devices(api):
    a, _ = api
    r = a.link_devices()
    assert r["ok"] and "phone-1" in r["devices"]


def test_link_set_policy_forwarding(api):
    a, link = api
    r = a.link_set_policy("phone-1", {"file_receive_mode": "auto"})
    assert r["ok"]
    assert link.calls[-1] == ("set_policy", "phone-1", {"file_receive_mode": "auto"})


def test_link_send_files(api):
    a, link = api
    r = a.link_send_files(["C:/x.txt"], "phone-1")
    assert r["ok"]
    assert link.calls[-1] == ("send_files", ["C:/x.txt"], "phone-1")


def test_link_missing_manager_safe(tmp_path):
    engine = FakeEngine(tmp_path)
    engine.link_manager = None
    a = BridgeAPI(engine, lambda: None)
    r = a.link_status()
    assert r["ok"] is False and "error" in r


def test_link_respond_offer(api):
    a, link = api
    r = a.link_respond_offer("t1", True, "D:/save")
    assert r["ok"]
    assert link.calls[-1] == ("respond_offer", "t1", True, "D:/save")


def test_sendto_route(tmp_path):
    f = tmp_path / "x.txt"
    f.write_text("x")
    received = []
    sniffer = Sniffer()
    srv = SniffServer(sniffer, port=0)
    srv.sendto_handler = lambda paths: (received.append(paths), {"ok": True})[1]
    assert srv.start()
    try:
        conn = http.client.HTTPConnection("127.0.0.1", srv.bound_port, timeout=5)
        conn.request("POST", "/send-to", body=json.dumps({"paths": [str(f)]}),
                     headers={"Content-Type": "application/json"})
        resp = conn.getresponse()
        assert resp.status == 200
        assert json.loads(resp.read())["ok"] is True
        assert received == [[str(f)]]
        conn.close()
    finally:
        srv.stop()


def test_download_route_non_media_capture():
    captured = []
    sniffer = Sniffer()
    srv = SniffServer(sniffer, port=0)
    srv.download_handler = lambda data: (captured.append(data), {"ok": True, "taskId": "t"})[1]
    assert srv.start()
    try:
        conn = http.client.HTTPConnection("127.0.0.1", srv.bound_port, timeout=5)
        conn.request("POST", "/download",
                     body=json.dumps({"url": "https://example.com/setup.exe",
                                      "filename": "setup.exe", "cookie": "a=b",
                                      "referer": "https://example.com/",
                                      "source": "capture"}),
                     headers={"Content-Type": "application/json"})
        resp = conn.getresponse()
        assert resp.status == 200
        body = json.loads(resp.read())
        assert body["ok"] is True
        assert captured[0]["cookie"] == "a=b"
        conn.close()
    finally:
        srv.stop()
