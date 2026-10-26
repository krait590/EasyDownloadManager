# -*- coding: utf-8 -*-
"""BitTorrent 功能测试：.torrent 解析 + peer wire 下载、磁力链接元数据获取。"""
import base64, os, sys, struct, threading, hashlib, socket, tempfile, urllib.parse
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from edm.torrent import (bencode, bdecode, Torrent, TorrentDownloader,
                         parse_magnet, magnet_to_torrent)

PIECE = 32 * 1024
META_PIECE = 16 * 1024


def compact_peer(ip, port):
    return socket.inet_aton(ip) + struct.pack(">H", port)


class FakeTracker:
    def __init__(self, peers):
        import http.server, socketserver
        self.peers = peers
        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_GET(self, _peers=peers):
                body = bencode({b"interval": 60,
                                b"peers": b"".join(compact_peer(*p) for p in _peers)})
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
        self.srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}/announce"


def _recv_exact(conn, n):
    buf = b""
    while len(buf) < n:
        c = conn.recv(n - len(buf))
        if not c:
            return None
        buf += c
    return buf


def _send(conn, mid, payload):
    conn.sendall(struct.pack(">I", 1 + len(payload)) + bytes([mid]) + payload)


class Seed:
    """只做种的 peer：握手、发 bitfield+unchoke、响应 request。"""
    def __init__(self, data, piece_len, info_hash):
        self.data = data
        self.piece_len = piece_len
        self.info_hash = info_hash
        self.peer_id = b"-ED0001-" + os.urandom(12).hex().encode()[:12]
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.events = []
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(8)
        self.sock.settimeout(0.5)
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            self.events.append(("accept", conn.getpeername()))
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _handle(self, conn):
        try:
            conn.settimeout(30)
            hdr = _recv_exact(conn, 68)
            if hdr is None:
                conn.close(); return
            self.events.append(("handshake", len(hdr), hdr[:20], hdr[20:28].hex()))
            if not hdr.startswith(b"\x13BitTorrent protocol"):
                self.events.append(("encrypted_handshake_rejected",))
                conn.close()
                return
            conn.sendall(b"\x13BitTorrent protocol" + b"\x00" * 8 + self.info_hash + self.peer_id)
            nbits = (len(self.data) + self.piece_len - 1) // self.piece_len
            bitfield = bytearray((nbits + 7) // 8)
            for index in range(nbits):
                bitfield[index // 8] |= 1 << (7 - (index % 8))
            bitfield = bytes(bitfield)
            _send(conn, 5, bitfield)
            self.events.append(("bitfield", len(bitfield)))
            _send(conn, 1, b"")   # unchoke
            self.events.append(("unchoke", 0))
            buf = b""
            while True:
                c = conn.recv(65536)
                if not c:
                    break
                buf += c
                while len(buf) >= 4:
                    (mlen,) = struct.unpack(">I", buf[:4])
                    if len(buf) < 4 + mlen:
                        break
                    msg = buf[4:4 + mlen]; buf = buf[4 + mlen:]
                    if not msg:
                        continue
                    mid = msg[0]
                    if mid == 6:
                        self.events.append(("request", len(msg)))
                    if mid == 6 and len(msg) >= 13:  # request
                        index, begin, length = struct.unpack(">III", msg[1:13])
                        off = index * self.piece_len + begin
                        blk = self.data[off:off + length]
                        _send(conn, 7, struct.pack(">II", index, begin) + blk)
        except OSError:
            pass
        finally:
            try:
                conn.close()
            except Exception:
                pass


class MetaPeer:
    """通过 ut_metadata 扩展提供 info 元数据的 peer。"""
    def __init__(self, info_bytes, info_hash):
        self.info_bytes = info_bytes
        self.info_hash = info_hash
        self.peer_id = b"-ED0001-" + os.urandom(12).hex().encode()[:12]
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(8)
        self.sock.settimeout(0.5)
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _handle(self, conn):
        try:
            conn.settimeout(30)
            hdr = _recv_exact(conn, 68)
            if hdr is None:
                conn.close(); return
            conn.sendall(b"\x13BitTorrent protocol" + b"\x00\x00\x00\x00\x00\x10\x00\x00"
                         + self.info_hash + self.peer_id)
            _send(conn, 20, b"\x00" + bencode({b"m": {b"ut_metadata": 3},
                                               b"metadata_size": len(self.info_bytes)}))
            buf = b""
            while True:
                c = conn.recv(65536)
                if not c:
                    break
                buf += c
                while len(buf) >= 4:
                    (mlen,) = struct.unpack(">I", buf[:4])
                    if len(buf) < 4 + mlen:
                        break
                    msg = buf[4:4 + mlen]; buf = buf[4 + mlen:]
                    if len(msg) < 2 or msg[0] != 20:
                        continue
                    ext = msg[1]
                    if ext == 0:
                        continue
                    try:
                        h2, _ = bdecode(msg[2:])
                    except Exception:
                        continue
                    if h2.get(b"msg_type") == 0:  # request
                        piece = h2.get(b"piece", 0)
                        data = self.info_bytes[piece * META_PIECE:(piece + 1) * META_PIECE]
                        _send(conn, 20, bytes([3]) + bencode({b"msg_type": 1, b"piece": piece,
                                                              b"total_size": len(self.info_bytes)}) + data)
        except OSError:
            pass
        finally:
            try:
                conn.close()
            except Exception:
                pass


def _make_info(data, name=b"data.bin"):
    return {b"name": name, b"piece length": PIECE,
            b"pieces": b"".join(hashlib.sha1(data[i:i + PIECE]).digest()
                                for i in range(0, len(data), PIECE)),
            b"length": len(data)}


def test_torrent_file_download():
    data = os.urandom(10 * PIECE)
    info = _make_info(data)
    info_hash = hashlib.sha1(bencode(info)).digest()
    seed = Seed(data, PIECE, info_hash)
    tracker = FakeTracker([("127.0.0.1", seed.port)])
    top = {b"announce": tracker.url.encode(), b"info": info}
    tmp = Path(tempfile.mkdtemp())
    tpath = tmp / "a.torrent"
    tpath.write_bytes(bencode(top))
    tor = Torrent(tpath)
    assert tor.total == len(data) and tor.name == "data.bin"
    save = tmp / "out"
    dl = TorrentDownloader(tor, save, max_peers=4, timeout=15, idle_timeout=40)
    assert dl.run() is True
    assert (save / "data.bin").read_bytes() == data
    # 断点续传：重跑立即全部命中
    dl2 = TorrentDownloader(tor, save, max_peers=4, timeout=15)
    assert dl2.run() is True


def test_magnet_metadata():
    data = os.urandom(10 * PIECE)
    info = _make_info(data)
    info_bytes = bencode(info)
    info_hash = hashlib.sha1(info_bytes).digest()
    meta = MetaPeer(info_bytes, info_hash)
    tracker = FakeTracker([("127.0.0.1", meta.port)])
    magnet = ("magnet:?xt=urn:btih:" + info_hash.hex() + "&dn=test&tr="
              + urllib.parse.quote(tracker.url))
    p = parse_magnet(magnet)
    assert p["info_hash"] == info_hash and p["trackers"] == [tracker.url]
    tor = magnet_to_torrent(magnet, timeout=15)
    assert tor.name == "data.bin" and tor.total == len(data)
    # 元数据可直接用于下载
    save = Path(tempfile.mkdtemp()) / "m"
    seed = Seed(data, PIECE, info_hash)
    tracker2 = FakeTracker([("127.0.0.1", seed.port)])
    tor.announce_list = [tracker2.url]
    dl = TorrentDownloader(tor, save, max_peers=4, timeout=15, idle_timeout=40)
    assert dl.run() is True
    assert (save / "data.bin").read_bytes() == data




def test_engine_bt():
    import time as _time
    import edm.engine as eng_mod
    from edm.config import Config
    from edm.database import Database
    from edm.engine import DownloadManager
    from edm.models import DownloadTask
    tmp = Path(tempfile.mkdtemp())
    data = os.urandom(10 * PIECE)
    info = _make_info(data)
    info_hash = hashlib.sha1(bencode(info)).digest()
    seed = Seed(data, PIECE, info_hash)
    tracker = FakeTracker([("127.0.0.1", seed.port)])
    top = {b"announce": tracker.url.encode(), b"info": info}
    tpath = tmp / "b.torrent"
    tpath.write_bytes(bencode(top))
    db = Database(tmp / "c.db")
    cfg = Config(db)
    cfg.set("aria2_enabled", False)
    engine = DownloadManager(db, cfg)
    engine.data_dir = tmp / "appdata"   # 隔离应用数据目录
    engine.start()
    try:
        task = DownloadTask(url=str(tpath), save_path=str(tmp / "btout"),
                            filename="btdata", threads=1)
        task.task_type = "bt"
        task.extra = {"torrent_path": str(tpath)}
        tid = engine.add_task(task)
        deadline = _time.time() + 60
        st = "queued"
        while _time.time() < deadline:
            _time.sleep(0.2)
            st = engine.get_task(tid)["status"]
            if st in ("completed", "failed"):
                break
        assert st == "completed", engine.get_task(tid)["error"]
        out = tmp / "btout" / "btdata" / "data.bin"
        assert out.read_bytes() == data
        # 磁力任务：tracker 同时公布元数据 peer 与做种 peer
        meta_peer = MetaPeer(bencode(info), info_hash)
        data_seed = Seed(data, PIECE, info_hash)
        tracker2 = FakeTracker([("127.0.0.1", meta_peer.port), ("127.0.0.1", data_seed.port)])
        magnet = ("magnet:?xt=urn:btih:" + info_hash.hex() + "&tr="
                  + urllib.parse.quote(tracker2.url))
        task2 = DownloadTask(url=magnet, save_path=str(tmp / "btout2"), filename="mbt", threads=1)
        task2.task_type = "bt"
        tid2 = engine.add_task(task2)
        deadline = _time.time() + 60
        st2 = "queued"
        while _time.time() < deadline:
            _time.sleep(0.2)
            st2 = engine.get_task(tid2)["status"]
            if st2 in ("completed", "failed"):
                break
        assert st2 == "completed", engine.get_task(tid2)["error"]
        assert (tmp / "btout2" / "mbt" / "data.bin").read_bytes() == data
    finally:
        engine.shutdown()


def test_private_bt_metadata_and_outputs_encrypted():
    import time as _time
    from edm.config import Config
    from edm.database import Database
    from edm.engine import DownloadManager
    from edm.models import DownloadTask
    from edm.vault import Vault

    tmp = Path(tempfile.mkdtemp())
    data = os.urandom(PIECE)
    info = _make_info(data)
    info_hash = hashlib.sha1(bencode(info)).digest()
    seed = Seed(data, PIECE, info_hash)
    tracker = FakeTracker([("127.0.0.1", seed.port)])
    raw_torrent = bencode({b"announce": tracker.url.encode(), b"info": info})

    db = Database(tmp / "private.db")
    cfg = Config(db)
    cfg.set("aria2_enabled", False)
    engine = DownloadManager(db, cfg)
    engine.data_dir = tmp / "appdata"
    engine.data_dir.mkdir(parents=True, exist_ok=True)
    engine.vault = Vault(db, root=tmp / "vault")
    engine.vault.create("pw", "aes256")
    engine.vault.mount("pw")
    engine.start()
    try:
        task = DownloadTask(url="private.torrent", filename="data.bin",
                            save_path=str(tmp / "user-output"), to_vault=True)
        task.task_type = "bt"
        task.extra = {
            "torrent_file_name": "private.torrent",
            "torrent_data_b64": base64.b64encode(raw_torrent).decode("ascii"),
            "idle_timeout": 30,
        }
        tid = engine.add_task(task)
        assert engine.get_task(tid)["extra"].get("torrent_data_b64")
        assert not (engine.data_dir / "torrents").exists()

        deadline = _time.time() + 60
        while _time.time() < deadline:
            _time.sleep(0.1)
            current = engine.get_task(tid)
            if current is None or current["status"] in ("completed", "failed"):
                break
        index = {row["id"]: row for row in engine.private_index.load(refresh=True)}
        assert index[tid]["status"] == "completed", index[tid].get("error")

        assert not (engine.data_dir / "torrents").exists()
        assert not (tmp / "user-output").exists()
        assert not (engine.data_dir / "temp" / tid).exists()
        for path in engine.data_dir.rglob("*"):
            if path.is_file():
                assert raw_torrent not in path.read_bytes()

        entries = [e for e in engine.vault.list_entries()
                   if e["display_name"] == "data.bin"]
        assert entries
        output = tmp / "extracted"
        extracted = engine.vault.extract(entries[0]["id"], output)
        assert extracted.read_bytes() == data
    finally:
        engine.shutdown()


if __name__ == "__main__":
    test_torrent_file_download(); print("torrent file download OK")
    test_magnet_metadata(); print("magnet metadata OK")
    test_engine_bt(); print("engine bt OK")
    test_private_bt_metadata_and_outputs_encrypted(); print("private bt OK")
    print("ALL TORRENT TESTS PASSED")
