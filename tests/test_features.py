# -*- coding: utf-8 -*-
"""新功能回归测试：媒体嗅探服务、按类型保存目录、隐私空间分类与会话锁。"""
import os, sys, json, tempfile, urllib.request
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from edm.config import Config, CATEGORY_DEFAULTS
from edm.database import Database
from edm.engine import DownloadManager
from edm.sniffer import SniffItem, Sniffer, SniffServer, kind_from_url, is_media_url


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


def test_sniff_server_endpoints():
    sn = Sniffer()
    srv = SniffServer(sn, port=0)
    assert srv.start()
    base = f"http://127.0.0.1:{srv.bound_port}"
    try:
        with urllib.request.urlopen(base + "/ping", timeout=5) as r:
            assert json.load(r)["ok"]
        req = urllib.request.Request(
            base + "/sniff",
            data=json.dumps({"url": "https://x/a.mp4", "kind": "video"}).encode(),
            headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=5) as r:
            assert json.load(r)["ok"]
        with urllib.request.urlopen(base + "/items", timeout=5) as r:
            items = json.load(r)["items"]
        assert items and items[0]["url"] == "https://x/a.mp4"
        # 非媒体资源应被拒绝
        bad = urllib.request.Request(
            base + "/sniff", data=json.dumps({"url": "https://x/page.html"}).encode(),
            headers={"Content-Type": "application/json"}, method="POST")
        try:
            urllib.request.urlopen(bad, timeout=5)
            raise AssertionError("非媒体资源不应被接受")
        except urllib.error.HTTPError as e:
            assert e.code == 400
        # 下载请求进入待处理队列
        dl = urllib.request.Request(
            base + "/download", data=json.dumps({"url": "https://x/a.mp4"}).encode(),
            headers={"Content-Type": "application/json"}, method="POST")
        urllib.request.urlopen(dl, timeout=5).read()
        pend = sn.take_pending()
        assert pend and pend[0].url == "https://x/a.mp4"
    finally:
        srv.stop()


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
    test_sniff_server_endpoints(); print("sniff server OK")
    test_engine_sniff_task_and_save_dir(); print("engine sniff task OK")
    test_vault_category_and_rename(); print("vault category OK")
    print("ALL FEATURE TESTS PASSED")
