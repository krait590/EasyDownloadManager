# -*- coding: utf-8 -*-
"""新功能回归测试：媒体索引、Native Messaging 协议、保存目录与隐私分类。"""
import io, os, sys, json, tempfile, struct
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from edm.config import Config, CATEGORY_DEFAULTS
from edm.database import Database
from edm.engine import DownloadManager
from edm.sniffer import SniffItem, Sniffer, kind_from_url, is_media_url
from edm.ipc import MessageTooLarge, decode_frame, encode_message
from edm.native_host import ProtocolError, validate_origin, validate_request


def _engine(tmp, sniff=False):
    db = Database(tmp / "f.db")
    cfg = Config(db)
    if not sniff:
        cfg.set("sniff_enabled", False)
    eng = DownloadManager(db, cfg)
    eng.data_dir = tmp / "appdata"
    eng.vault.root = tmp / "vr"
    eng.vault.root.mkdir(parents=True, exist_ok=True)
    eng.vault.meta_path = eng.vault.root / "vault_meta.json"
    return eng


def test_categorizer_helpers():
    from edm import categorizer
    assert categorizer.category_of("movie.mp4", CATEGORY_DEFAULTS) == "视频"
    assert categorizer.category_of("song.mp3", CATEGORY_DEFAULTS) == "音频"
    assert categorizer.category_of("x.unknownext", CATEGORY_DEFAULTS) == "其它"
    names = categorizer.category_names(CATEGORY_DEFAULTS)
    assert "视频" in names and "其它" in names
    assert categorizer.default_save_dir("视频", CATEGORY_DEFAULTS, "/tmp/root").endswith("视频")
    assert categorizer.default_save_dir("视频", CATEGORY_DEFAULTS, "/tmp/root",
                                        {"视频": "/custom/v"}) == "/custom/v"


def test_sniffer_detection():
    assert kind_from_url("https://a/b.m3u8") == "stream"
    assert kind_from_url("https://a/b.mp4") == "video"
    assert kind_from_url("https://a/b.MP3?x=1") == "audio"
    assert kind_from_url("https://a/b.jpg") == "image"
    assert kind_from_url("https://a/page.html") is None
    assert kind_from_url("https://a/x", "video/mp4") == "video"
    assert is_media_url("https://a/b.png") and not is_media_url("https://a/b.html")
    it = SniffItem("https://a/b.m3u8")
    assert it.is_stream and it.filename == "b.m3u8" and it.kind == "stream"


def test_sniff_index_and_native_protocol():
    sn = Sniffer()
    item = sn.add(SniffItem("https://x/a.mp4", kind="video"))
    assert sn.list()[0].url == item.url
    sn.request_download(item)
    assert sn.take_pending()[0].url == "https://x/a.mp4"
    # 4 字节小端长度 + UTF-8 JSON，多字节内容完整往返
    frame = encode_message({"v": 1, "type": "hello", "文本": "测试"})
    stream = io.BytesIO(frame)
    assert decode_frame(stream.read)["文本"] == "测试"
    # 超限长度头和 1 MiB 正文都必须拒绝
    try:
        decode_frame(io.BytesIO(struct.pack("<I", 1024 * 1024 + 1)).read)
        raise AssertionError("oversize frame accepted")
    except MessageTooLarge:
        pass
    try:
        encode_message({"v": 1, "payload": "x" * (1024 * 1024)})
        raise AssertionError("oversize message accepted")
    except MessageTooLarge:
        pass
    try:
        decode_frame(io.BytesIO(struct.pack("<I", 2) + b"[]").read)
        raise AssertionError("non-object accepted")
    except ValueError:
        pass

    origin = "chrome-extension://glkfnenjhhebbojbmlilgdelmmndlohn/"
    assert validate_origin([origin])
    assert not validate_origin(["chrome-extension://evil/", origin + "extra"])
    request = {"v": 1, "id": "r1", "type": "hello", "payload": {}}
    assert validate_request(request)["id"] == "r1"
    for bad in (
        {"v": 1, "id": "r2", "type": "shell", "payload": {}},
        {"v": 2, "id": "r3", "type": "hello", "payload": {}},
        {"v": 1, "id": "", "type": "hello", "payload": {}},
        {"v": 1, "id": "r4", "type": "hello", "payload": []},
    ):
        try:
            validate_request(bad)
            raise AssertionError(f"invalid request accepted: {bad}")
        except ProtocolError:
            pass


def test_native_host_manifest_uses_fixed_origin():
    from edm.runtime import build_native_host_manifest

    manifest = build_native_host_manifest(Path(r"C:\Program Files\EDM\EasyDownloadManager.exe"))
    assert manifest["name"] == "com.easydownloadmanager.host"
    assert manifest["type"] == "stdio"
    assert manifest["path"] == r"C:\Program Files\EDM\EasyDownloadManager.exe"
    assert manifest["allowed_origins"] == [
        "chrome-extension://glkfnenjhhebbojbmlilgdelmmndlohn/"
    ]


def test_engine_sniff_task_and_save_dir():
    tmp = Path(tempfile.mkdtemp())
    eng = _engine(tmp)
    try:
        t = eng.sniff_task(SniffItem("https://x/v.m3u8", page_url="https://x/p"))
        assert t.task_type == "hls" and t.filename == "v"
        assert t.save_path.endswith("视频")
        assert t.referer == "https://x/p"
        t2 = eng.sniff_task(SniffItem("https://x/a.mp3"))
        assert t2.task_type == "file" and t2.save_path.endswith("音频")
        t3 = eng.sniff_task(SniffItem("https://x/img.png"), category="图片")
        assert t3.save_path.endswith("图片")
    finally:
        eng.shutdown()


def test_vault_category_and_rename():
    tmp = Path(tempfile.mkdtemp())
    eng = _engine(tmp)
    try:
        eng.vault.create("pw1234")
        eng.vault.mount("pw1234")
        src = tmp / "pic.png"
        src.write_bytes(b"PNGDATA")
        entry = eng.vault.encrypt_file(src)
        assert entry["category"] == "图片"
        entries = eng.vault.list_entries()
        assert entries[0]["category"] == "图片"
        eng.vault.rename_entry(entries[0]["id"], "renamed.mp3")
        assert eng.vault.list_entries()[0]["category"] == "音频"
        assert eng.vault.list_entries()[0]["display_name"] == "renamed.mp3"
    finally:
        eng.shutdown()


if __name__ == "__main__":
    test_categorizer_helpers(); print("categorizer OK")
    test_sniffer_detection(); print("sniffer detect OK")
    test_sniff_index_and_native_protocol(); print("native protocol OK")
    test_native_host_manifest_uses_fixed_origin(); print("native host manifest OK")
    test_engine_sniff_task_and_save_dir(); print("engine sniff task OK")
    test_vault_category_and_rename(); print("vault category OK")
    print("ALL FEATURE TESTS PASSED")
