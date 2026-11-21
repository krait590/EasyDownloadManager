import sys
import json
import threading
import http.client
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

from edm.link.protocol import Announcement, ClipboardMsg, Offer, FileMeta, content_hash
from edm.link.server import LinkServer
from edm.link.client import LinkClient


class Identity:
    device_id = "desktop-1"
    name = "测试电脑"
    os = "windows"
    fp = "fp1"


@pytest.fixture()
def server(tmp_path):
    received = {"clipboard": [], "offers": []}
    f = tmp_path / "a.txt"
    f.write_text("hello", encoding="utf-8")

    def on_clipboard(msg, peer_id):
        received["clipboard"].append((msg, peer_id))
        return True

    def on_offer(offer, peer_id, remote_host=None):
        received["offers"].append((offer, peer_id))
        return True

    def read_file(transfer_id, index):
        if transfer_id == "t1" and index == 0:
            return str(f), "text/plain"
        return None

    tokens = {"phone-1": "tok-phone"}
    srv = LinkServer(port=0, identity=Identity(), tokens=lambda: tokens,
                     on_clipboard=on_clipboard, on_offer=on_offer,
                     read_file=read_file,
                     on_pair=lambda req: {"token": "tok-desktop", "deviceId": "desktop-1",
                                          "name": "测试电脑", "fp": "fp1"})
    srv.start()
    yield srv, received, tokens
    srv.stop()


def _req(port, method, path, body=None, token=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    conn.request(method, path, body=json.dumps(body) if body is not None else None, headers=headers)
    resp = conn.getresponse()
    data = resp.read()
    conn.close()
    try:
        return resp.status, json.loads(data)
    except Exception:
        return resp.status, data


def test_info_open(server):
    srv, _, _ = server
    status, body = _req(srv.actual_port, "GET", "/info")
    assert status == 200
    assert body["deviceId"] == "desktop-1"


def test_clipboard_requires_token(server):
    srv, received, _ = server
    msg = ClipboardMsg(kind="text", text="hi", hash=content_hash("hi"), origin="phone-1")
    status, _ = _req(srv.actual_port, "POST", "/clipboard", msg.to_dict())
    assert status == 401
    assert not received["clipboard"]


def test_clipboard_wrong_token(server):
    srv, received, _ = server
    msg = ClipboardMsg(kind="text", text="hi", hash=content_hash("hi"), origin="phone-1")
    status, _ = _req(srv.actual_port, "POST", "/clipboard", msg.to_dict(), token="bad")
    assert status == 401
    assert not received["clipboard"]


def test_clipboard_with_token(server):
    srv, received, _ = server
    msg = ClipboardMsg(kind="text", text="你好", hash=content_hash("你好"), origin="phone-1")
    status, body = _req(srv.actual_port, "POST", "/clipboard", msg.to_dict(), token="tok-phone")
    assert status == 200 and body["ok"] is True
    assert received["clipboard"][0][0].text == "你好"


def test_clipboard_oversize_rejected(server):
    srv, received, _ = server
    msg = ClipboardMsg(kind="text", text="x" * (1024 * 1024 + 1), hash="h", origin="phone-1")
    status, _ = _req(srv.actual_port, "POST", "/clipboard", msg.to_dict(), token="tok-phone")
    assert status == 413
    assert not received["clipboard"]


def test_offer_and_file_download(server):
    srv, received, _ = server
    offer = Offer(transfer_id="t1", files=[FileMeta(name="a.txt", size=5)],
                  origin="phone-1", total_size=5)
    status, body = _req(srv.actual_port, "POST", "/offer", offer.to_dict(), token="tok-phone")
    assert status == 200 and body["accept"] is True
    conn = http.client.HTTPConnection("127.0.0.1", srv.actual_port, timeout=5)
    conn.request("GET", "/file/t1/0", headers={"Authorization": "Bearer tok-phone"})
    resp = conn.getresponse()
    assert resp.status == 200
    assert resp.read() == b"hello"
    conn.close()


def test_file_traversal_404(server):
    srv, _, _ = server
    conn = http.client.HTTPConnection("127.0.0.1", srv.actual_port, timeout=5)
    conn.request("GET", "/file/..%2F..%2Fsecret/0", headers={"Authorization": "Bearer tok-phone"})
    resp = conn.getresponse()
    resp.read()
    assert resp.status in (400, 404)
    conn.close()


def test_file_requires_token(server):
    srv, _, _ = server
    conn = http.client.HTTPConnection("127.0.0.1", srv.actual_port, timeout=5)
    conn.request("GET", "/file/t1/0")
    resp = conn.getresponse()
    resp.read()
    assert resp.status == 401
    conn.close()


def test_head_probe_supported(server):
    srv, _, _ = server
    conn = http.client.HTTPConnection("127.0.0.1", srv.actual_port, timeout=5)
    conn.request("HEAD", "/file/t1/0", headers={"Authorization": "Bearer tok-phone"})
    resp = conn.getresponse()
    body = resp.read()
    assert resp.status == 200
    assert resp.getheader("Content-Length") == "5"
    assert body == b""
    conn.close()


def test_pair_open_endpoint(server):
    srv, _, _ = server
    status, body = _req(srv.actual_port, "POST", "/pair",
                        {"deviceId": "phone-2", "name": "新手机", "os": "android", "pin": "123456"})
    assert status == 200
    assert body["token"] == "tok-desktop"


def test_client_timeout_no_crash():
    client = LinkClient(host="127.0.0.1", port=1, token=None, timeout=0.3)
    result = client.send_clipboard(ClipboardMsg(kind="text", text="x", hash="h", origin="d"))
    assert result["ok"] is False
    assert "error" in result


def test_client_roundtrip(server):
    srv, received, _ = server
    client = LinkClient(host="127.0.0.1", port=srv.actual_port, token="tok-phone")
    msg = ClipboardMsg(kind="text", text="via client", hash=content_hash("via client"), origin="phone-1")
    result = client.send_clipboard(msg)
    assert result["ok"] is True
    assert received["clipboard"][-1][0].text == "via client"
