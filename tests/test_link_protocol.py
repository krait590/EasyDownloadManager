import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

from edm.link.protocol import (
    Announcement, ClipboardMsg, Offer, FileMeta,
    content_hash, sanitize_filename, validate_clipboard, PayloadTooLarge,
    MCAST_GROUP, MCAST_PORT, HTTP_PORT, TEXT_LIMIT, IMAGE_LIMIT,
)
from edm.link.policy import default_policy, load_devices, save_device, new_token


def test_announcement_roundtrip():
    a = Announcement(device_id="d1", name="我的电脑", os="windows", port=42990, fp="abcd")
    b = Announcement.decode(a.encode())
    assert b == a


def test_announcement_decode_rejects_garbage():
    with pytest.raises(ValueError):
        Announcement.decode(b"not json")
    with pytest.raises(ValueError):
        Announcement.decode(b'{"v": 2}')


def test_constants_match_spec():
    assert MCAST_GROUP == "239.255.42.99"
    assert MCAST_PORT == 42999
    assert HTTP_PORT == 42990
    assert TEXT_LIMIT == 1 * 1024 * 1024
    assert IMAGE_LIMIT == 8 * 1024 * 1024


def test_content_hash_stable():
    assert content_hash("你好") == content_hash("你好")
    assert content_hash("a") != content_hash("b")
    assert len(content_hash("x")) == 64


def test_sanitize_filename_traversal():
    assert sanitize_filename("..\\..\\evil.exe") == "evil.exe"
    assert sanitize_filename("../../evil.exe") == "evil.exe"
    assert sanitize_filename("C:\\Windows\\system32\\cmd.exe") == "cmd.exe"
    assert sanitize_filename("/etc/passwd") == "passwd"
    assert sanitize_filename('a<b>c"d|e?f*g.txt') == "a_b_c_d_e_f_g.txt"
    assert sanitize_filename("dir/sub/name.txt") == "name.txt"
    assert sanitize_filename("") == "file"
    assert sanitize_filename("...") == "file"


def test_validate_clipboard_limits():
    ok = ClipboardMsg(kind="text", text="hello", hash=content_hash("hello"), origin="d1")
    validate_clipboard(ok)
    big = ClipboardMsg(kind="text", text="x" * (TEXT_LIMIT + 1), hash="h", origin="d1")
    with pytest.raises(PayloadTooLarge):
        validate_clipboard(big)
    img = ClipboardMsg(kind="image", image_b64="A" * (IMAGE_LIMIT + 1), hash="h", origin="d1")
    with pytest.raises(PayloadTooLarge):
        validate_clipboard(img)


def test_offer_roundtrip():
    o = Offer(transfer_id="t1", files=[FileMeta(name="a.txt", size=3, mime="text/plain")],
              origin="d1", total_size=3)
    o2 = Offer.from_dict(o.to_dict())
    assert o2 == o


def test_default_policy_smart():
    p = default_policy()
    assert p["clipboard_send"] is True
    assert p["clipboard_receive"] is True
    assert p["file_receive_mode"] == "ask"


class _FakeConfig:
    def __init__(self):
        self.store = {}

    def get(self, key, default=None):
        return self.store.get(key, default)

    def set(self, key, value):
        self.store[key] = value


def test_save_and_load_devices():
    cfg = _FakeConfig()
    dev = {"device_id": "d1", "name": "手机", "token": "t", "fp": "f", **default_policy()}
    save_device(cfg, dev)
    devices = load_devices(cfg)
    assert devices["d1"]["name"] == "手机"
    assert devices["d1"]["file_receive_mode"] == "ask"


def test_new_token_random_hex():
    t1, t2 = new_token(), new_token()
    assert t1 != t2
    assert len(t1) == 64
    int(t1, 16)
