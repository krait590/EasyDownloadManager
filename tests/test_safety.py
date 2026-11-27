# -*- coding: utf-8 -*-
"""落盘路径净化测试：文件名、种子内路径、镜像本地路径。"""
import sys
import stat
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def test_sanitize_filename_blocks_traversal_and_illegal():
    from edm.fsutil import sanitize_filename

    assert sanitize_filename("..\\..\\evil.exe") == "evil.exe"
    assert "/" not in sanitize_filename("a/b/c.txt") and "\\" not in sanitize_filename("a/b/c.txt")
    assert sanitize_filename("CON") == "_CON"
    assert sanitize_filename("bad:name?.txt") == "bad_name_.txt"
    assert sanitize_filename("trail. ") == "trail"
    assert sanitize_filename("") == "download"


def test_torrent_file_paths_are_sanitized():
    from edm.torrent import Torrent, bencode

    tmp = Path(tempfile.mkdtemp())
    info = {b"name": b"sample", b"piece length": 16384, b"pieces": b"0" * 20,
            b"files": [{b"path": [b"..", b"..", b"evil.txt"], b"length": 1}]}
    tp = tmp / "x.torrent"
    tp.write_bytes(bencode({b"announce": b"http://t/announce", b"info": info}))
    tor = Torrent(tp)
    rel = tor.files[0][0]
    assert ".." not in rel.replace("_", "")
    assert not rel.startswith("/") and ":" not in rel


def test_mirror_local_path_stays_under_dest():
    from edm.mirror import MirrorTask

    dest = Path(tempfile.mkdtemp()) / "mirror"
    mt = MirrorTask("http://example.test/index.html", dest)
    p = mt._local_path("http://example.test/../../../../Windows/evil.txt")
    assert dest.resolve() in p.resolve().parents


def test_safe_json_tolerates_corruption():
    from edm.database import _safe_json

    assert _safe_json("{bad json", {}) == {}
    assert _safe_json("[1,2]", {}) == {}
    assert _safe_json('{"a":1}', {}) == {"a": 1}
    assert _safe_json("", []) == []


def test_readonly_database_raises_clear_error():
    from edm.database import Database, DatabaseError

    path = Path(tempfile.mkdtemp()) / "ro.db"
    import os, sqlite3
    conn = sqlite3.connect(str(path))
    conn.execute("CREATE TABLE tasks (id TEXT PRIMARY KEY, url TEXT)")
    conn.execute("CREATE TABLE config (key TEXT PRIMARY KEY, value TEXT)")
    conn.commit()
    conn.close()
    os.chmod(path, stat.S_IREAD)
    try:
        try:
            Database(path)
        except DatabaseError as exc:
            assert "不可写" in str(exc)
        else:
            raise AssertionError("只读库应抛 DatabaseError")
    finally:
        os.chmod(path, stat.S_IWRITE)


def test_private_rejects_plaintext_protocols():
    from edm.config import Config
    from edm.database import Database
    from edm.engine import DownloadManager
    from edm.models import DownloadTask

    tmp = Path(tempfile.mkdtemp())
    db = Database(tmp / "e.db")
    engine = DownloadManager(db, Config(db))
    for task in (DownloadTask(url="ftp://x/a.bin", to_vault=True),
                 DownloadTask(url="sftp://x/a.bin", to_vault=True)):
        try:
            engine.add_task(task)
        except RuntimeError:
            pass
        else:
            raise AssertionError("隐私空间应拒绝 FTP/SFTP 明文协议")


def test_link_server_port_zero_binds_random():
    from edm.link.server import LinkServer
    from edm.link.protocol import HTTP_PORT

    srv = LinkServer(0, identity=None, tokens=lambda: {}, on_clipboard=lambda *a: None,
                     on_offer=lambda *a: None, read_file=lambda *a: None, on_pair=lambda *a: None)
    srv.start()
    try:
        assert srv.actual_port and srv.actual_port != HTTP_PORT
    finally:
        srv._httpd.shutdown()
        srv._httpd.server_close()


def test_vault_change_level_keeps_data():
    from edm.database import Database
    from edm.vault import Vault

    tmp = Path(tempfile.mkdtemp())
    db = Database(tmp / "v.db")
    vault = Vault(db, root=tmp / "vroot")
    vault.create("pw", "aes128")
    payload = b"hello-vault" * 50000
    src = tmp / "f.bin"
    src.write_bytes(payload)
    entry = vault.encrypt_file(src, display_name="a.txt")
    vault.change_level("aes256", "pw")
    vault.lock()
    vault.mount("pw")
    out = vault.extract(entry["id"], tmp / "out")
    assert out.read_bytes() == payload
    assert vault.level == "aes256"
