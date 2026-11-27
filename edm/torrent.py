# -*- coding: utf-8 -*-
"""内置 BitTorrent 客户端（纯 Python）。

支持：
- .torrent 文件（bencode 解析，info_hash 按原始字节计算）
- 磁力链接（magnet:）通过扩展协议 ut_metadata (BEP 9/10) 从 peers 获取元数据
- HTTP tracker announce（compact / list 两种 peers 格式）
- TCP peer wire 协议：握手 / interested / unchoke / request / piece
- 顺序分块下载 + SHA1 校验 + 多文件写出
- 断点续传：启动时校验磁盘上已完成的 piece

限制：不支持 DHT / uTP / UDP tracker。
"""
import os, io, re, time, socket, struct, hashlib, random, threading, urllib.parse
from pathlib import Path
from typing import Optional, Dict, List, Tuple, Callable
from .fsutil import sanitize_filename, sanitize_relpath

BLOCK = 16 * 1024          # peer wire 请求块大小
META_PIECE = 16 * 1024     # ut_metadata 元数据分片大小
PROTO = b"BitTorrent protocol"
MAX_TORRENT_BYTES = 32 * 1024 * 1024
RESERVED = b"\x00" * 8
EXT_RESERVED = b"\x00\x00\x00\x00\x00\x10\x00\x00"  # BEP 10 扩展协议位


def _recv_exact(sock, n):
    buf = b""
    while len(buf) < n:
        try:
            c = sock.recv(n - len(buf))
        except OSError:
            return None
        if not c:
            return None
        buf += c
    return buf


def _send_frame(sock, mid, payload):
    try:
        sock.sendall(struct.pack(">I", 1 + len(payload)) + bytes([mid]) + payload)
    except OSError:
        pass


# ---------------- bencode ----------------
def bdecode(data: bytes, pos: int = 0):
    c = data[pos:pos + 1]
    if c == b"i":
        end = data.index(b"e", pos)
        return int(data[pos + 1:end]), end + 1
    if c == b"l":
        out = []; pos += 1
        while data[pos:pos + 1] != b"e":
            v, pos = bdecode(data, pos)
            out.append(v)
        return out, pos + 1
    if c == b"d":
        out = {}; pos += 1
        while data[pos:pos + 1] != b"e":
            k, pos = bdecode(data, pos)
            v, pos = bdecode(data, pos)
            out[k] = v
        return out, pos + 1
    if c.isdigit():
        end = data.index(b":", pos)
        n = int(data[pos:end])
        return data[end + 1:end + 1 + n], end + 1 + n
    raise ValueError(f"bencode decode error at {pos}")


def bencode(obj) -> bytes:
    if isinstance(obj, int):
        return b"i" + str(obj).encode() + b"e"
    if isinstance(obj, bytes):
        return str(len(obj)).encode() + b":" + obj
    if isinstance(obj, str):
        return bencode(obj.encode())
    if isinstance(obj, list):
        return b"l" + b"".join(bencode(x) for x in obj) + b"e"
    if isinstance(obj, dict):
        return b"d" + b"".join(bencode(k) + bencode(obj[k]) for k in sorted(obj)) + b"e"
    raise TypeError(type(obj))


class TorrentError(Exception):
    pass


class Torrent:
    """解析后的 .torrent 元数据。支持从文件或（磁力获取的）info 字典构建。"""

    def __init__(self, path: Optional[Path] = None, info: Optional[dict] = None,
                 data: Optional[bytes] = None,
                 info_raw: Optional[bytes] = None, announce_list: Optional[List[str]] = None):
        if path is not None or data is not None:
            raw = Path(path).read_bytes() if path is not None else bytes(data or b"")
            try:
                top, _ = bdecode(raw)
            except Exception as e:
                raise TorrentError(f"无法解析 .torrent 文件: {e}")
            info = top.get(b"info")
            if not isinstance(info, dict):
                raise TorrentError("torrent 缺少 info 段")
            info_raw = self._locate_info_raw(raw) or bencode(info)
            self.announce_list = []
            for tier in top.get(b"announce-list", []) or []:
                for url in tier:
                    u = url.decode(errors="replace")
                    if u.startswith("http"):
                        self.announce_list.append(u)
            ann = top.get(b"announce", b"").decode(errors="replace")
            if not self.announce_list and ann.startswith("http"):
                self.announce_list.append(ann)
        else:
            if not isinstance(info, dict):
                raise TorrentError("缺少种子元数据")
            info_raw = info_raw if info_raw is not None else bencode(info)
            self.announce_list = [u for u in (announce_list or []) if u.startswith("http")]
        self.info_raw = info_raw
        self.info_hash = hashlib.sha1(info_raw).digest()

        self.piece_length = info.get(b"piece length", 0)
        pieces = info.get(b"pieces", b"")
        self.pieces = [pieces[i:i + 20] for i in range(0, len(pieces), 20)]
        self.name = info.get(b"name", b"download").decode("utf-8", errors="replace")
        self.private = bool(info.get(b"private", 0))

        # 文件列表
        self.files: List[Tuple[str, int]] = []   # (相对路径, 大小)
        if b"length" in info:
            self.files.append((sanitize_filename(self.name), info[b"length"]))
        else:
            for f in info.get(b"files", []):
                parts = [p.decode("utf-8", errors="replace") for p in f.get(b"path", [])]
                rel = sanitize_relpath(parts, fallback=sanitize_filename(self.name))
                self.files.append((rel, f.get(b"length", 0)))
        self.total = sum(s for _, s in self.files)
        self.num_pieces = len(self.pieces)

    @staticmethod
    def _skip_value(data: bytes, pos: int) -> int:
        """跳过任意 bencode 值，返回结束位置。"""
        c = data[pos:pos + 1]
        if c == b"i":
            return data.index(b"e", pos) + 1
        if c == b"l":
            pos += 1
            while data[pos:pos + 1] != b"e":
                pos = Torrent._skip_value(data, pos)
            return pos + 1
        if c == b"d":
            pos += 1
            while data[pos:pos + 1] != b"e":
                pos = Torrent._skip_value(data, pos)
            return pos + 1
        if c.isdigit():
            end = data.index(b":", pos)
            n = int(data[pos:end])
            return end + 1 + n
        raise ValueError(f"bad bencode at {pos}")

    @staticmethod
    def _locate_info_raw(raw: bytes) -> Optional[bytes]:
        """按 bencode 结构定位顶层 info 字典的原始字节（info_hash 必须基于原始编码）。"""
        if raw[:1] != b"d":
            return None
        pos = 1
        while pos < len(raw) and raw[pos:pos + 1] != b"e":
            if not raw[pos:pos + 1].isdigit():
                return None
            colon = raw.index(b":", pos)
            n = int(raw[pos:colon])
            key = raw[colon + 1:colon + 1 + n]
            vstart = colon + 1 + n
            vend = Torrent._skip_value(raw, vstart)
            if key == b"info":
                return raw[vstart:vend]
            pos = vend
        return None

    def piece_size(self, idx: int) -> int:
        if idx == self.num_pieces - 1:
            return self.total - idx * self.piece_length
        return self.piece_length


# ---------------- 磁力链接 ----------------
def parse_magnet(uri: str) -> dict:
    """解析磁力链接，返回 {info_hash, name, trackers}。"""
    import base64
    u = urllib.parse.urlparse(uri.strip())
    if u.scheme.lower() != "magnet":
        raise TorrentError("不是有效的磁力链接 (magnet:...)")
    params = urllib.parse.parse_qs(u.query)
    info_hash = None
    for xt in params.get("xt", []):
        if xt.startswith("urn:btih:"):
            h = xt[9:].strip()
            try:
                if len(h) == 40:
                    info_hash = bytes.fromhex(h)
                else:
                    info_hash = base64.b32decode(h.upper())
            except Exception:
                continue
            break
    if not info_hash:
        raise TorrentError("磁力链接缺少 info_hash (btih)")
    trackers = [tr for tr in params.get("tr", []) if tr.startswith(("http://", "https://"))]
    name = params.get("dn", [""])[0] or "download"
    return {"info_hash": info_hash, "name": name, "trackers": trackers}


def announce_peers(info_hash: bytes, peer_id: bytes, trackers: List[str],
                   port: int = 6881, max_peers: int = 24, timeout: float = 15) -> List[Tuple[str, int]]:
    """向 HTTP tracker 请求 peers（compact / list 两种格式）。"""
    from .httpclient import open_http
    peers = []
    for url in trackers:
        try:
            sep = "&" if "?" in url else "?"
            params = {"info_hash": info_hash, "peer_id": peer_id, "port": port,
                      "uploaded": 0, "downloaded": 0, "left": 1,
                      "compact": 1, "numwant": max_peers}
            q = sep + "&".join(f"{k}={urllib.parse.quote_from_bytes(v) if isinstance(v, bytes) else v}"
                               for k, v in params.items())
            resp = open_http(url + q, headers={"User-Agent": "EasyDownloadManager/2.0"}, timeout=timeout)
            try:
                data = resp.read()
                if resp.status >= 400:
                    continue
            finally:
                resp.close()
            tr = bdecode(data)[0]
            if b"failure reason" in tr:
                continue
            raw = tr.get(b"peers", b"")
            if isinstance(raw, bytes) and len(raw) % 6 == 0:
                for i in range(0, len(raw), 6):
                    peers.append((socket.inet_ntoa(raw[i:i + 4]), struct.unpack(">H", raw[i + 4:i + 6])[0]))
            elif isinstance(raw, list):
                for p in raw:
                    ip = p.get(b"ip", b"").decode(errors="replace")
                    prt = p.get(b"port", 0)
                    if ip:
                        peers.append((ip, prt))
            if peers:
                break
        except Exception:
            continue
    return peers


def _metadata_from_peer(ip: str, port: int, info_hash: bytes, peer_id: bytes,
                        timeout: float = 20) -> Optional[bytes]:
    """连接单个 peer，通过 ut_metadata 扩展协议获取 info 元数据。"""
    sock = socket.create_connection((ip, port), timeout=timeout)
    sock.settimeout(timeout)
    try:
        sock.sendall(b"\x13" + PROTO + EXT_RESERVED + info_hash + peer_id)
        hdr = _recv_exact(sock, 68)
        if hdr is None or hdr[0:20] != b"\x13" + PROTO or hdr[28:48] != info_hash:
            return None
        # 发送扩展握手（声明支持 ut_metadata）
        _send_frame(sock, 20, b"\x00" + bencode({b"m": {b"ut_metadata": 1}, b"v": b"EasyDownloadManager/2.0"}))
        ut_id = None
        pieces: Dict[int, bytes] = {}
        total_size = None
        buf = b""
        last = time.time()
        while time.time() - last < timeout:
            try:
                chunk = sock.recv(65536)
            except socket.timeout:
                chunk = b""
            except OSError:
                break
            if chunk:
                last = time.time()
            buf += chunk
            while len(buf) >= 4:
                (mlen,) = struct.unpack(">I", buf[:4])
                if mlen == 0:
                    buf = buf[4:]
                    continue
                if len(buf) < 4 + mlen:
                    break
                msg = buf[4:4 + mlen]
                buf = buf[4 + mlen:]
                if msg[0:1] != b"\x14":     # 仅关心扩展消息 (id=20)
                    continue
                payload = msg[1:]
                if not payload:
                    continue
                ext = payload[0]
                if ext == 0:                # 对端扩展握手
                    try:
                        h2, _ = bdecode(payload[1:])
                        ut_id = (h2.get(b"m") or {}).get(b"ut_metadata")
                    except Exception:
                        ut_id = None
                    if ut_id is None:
                        return None
                    _send_frame(sock, 20, bytes([ut_id]) + bencode({b"msg_type": 0, b"piece": 0}))
                elif ut_id is not None and ext == ut_id:
                    try:
                        h3, pos = bdecode(payload[1:])
                    except Exception:
                        return None
                    mt = h3.get(b"msg_type")
                    if mt == 1:             # data
                        piece = h3.get(b"piece", 0)
                        total_size = h3.get(b"total_size", total_size)
                        pieces[piece] = payload[1 + pos:]
                        _send_frame(sock, 20, bytes([ut_id]) + bencode({b"msg_type": 0, b"piece": piece + 1}))
                    elif mt == 2:           # reject
                        return None
            if total_size is not None:
                expect = (total_size + META_PIECE - 1) // META_PIECE
                if len(pieces) >= expect and all(i in pieces for i in range(expect)):
                    meta = b"".join(pieces[i] for i in range(expect))
                    if len(meta) == total_size and hashlib.sha1(meta).digest() == info_hash:
                        return meta
                    return None
        return None
    finally:
        try:
            sock.close()
        except Exception:
            pass


def fetch_metadata(info_hash: bytes, trackers: List[str], timeout: float = 25,
                   max_peers: int = 16) -> bytes:
    """通过扩展协议从 peers 获取 info 元数据字节。"""
    if not trackers:
        raise TorrentError("磁力链接没有可用的 HTTP tracker")
    peer_id = b"-ED0001-" + os.urandom(12).hex().encode()[:12]
    peers = announce_peers(info_hash, peer_id, trackers, max_peers=max_peers,
                           timeout=min(15.0, timeout))
    if not peers:
        raise TorrentError("无法获取 peers：tracker 未返回可用节点")
    for ip, port in peers[:max_peers]:
        if port == 0:
            continue
        try:
            meta = _metadata_from_peer(ip, port, info_hash, peer_id, timeout)
        except Exception:
            meta = None
        if meta:
            return meta
    raise TorrentError("未能从 peers 获取磁力链接元数据（可能无人做种）")


def magnet_to_torrent(uri: str, timeout: float = 25) -> "Torrent":
    """将磁力链接解析为 Torrent 对象。"""
    info = parse_magnet(uri)
    meta = fetch_metadata(info["info_hash"], info["trackers"], timeout=timeout)
    try:
        top, _ = bdecode(meta)
    except Exception as e:
        raise TorrentError(f"磁力元数据解析失败: {e}")
    return Torrent(info=top, info_raw=meta, announce_list=info["trackers"])


class _Peer:
    __slots__ = ("ip", "port", "sock", "choked", "peer_id")

    def __init__(self, ip, port):
        self.ip = ip
        self.port = port
        self.sock = None
        self.choked = True
        self.peer_id = b""


class TorrentDownloader:
    """下载器：内部起多个 peer 线程。run() 阻塞直到完成或 stop 置位。"""

    def __init__(self, torrent: Torrent, save_dir: Path, port: int = 6881,
                 stop_event=None, progress_cb: Optional[Callable[[int, int, float], None]] = None,
                 limiter=None, max_peers: int = 24, timeout: int = 30, idle_timeout: int = 180):
        self.torrent = torrent
        self.save_dir = Path(save_dir)
        self.port = port
        self.stop_event = stop_event or threading.Event()
        self.progress_cb = progress_cb
        self.limiter = limiter
        self.max_peers = max_peers
        self.timeout = timeout
        self.idle_timeout = idle_timeout
        self.peer_id = b"-ED0001-" + os.urandom(12).hex().encode()[:12]
        self.done = False
        self._lock = threading.Lock()
        self._done_pieces: set = set()
        self._started: set = set()
        self._piece_blocks: Dict[int, Dict[int, bytes]] = {}
        self._files: Dict[str, object] = {}
        self._file_offsets: List[Tuple[str, int, int]] = []   # (path, start, end)
        self.downloaded_bytes = 0
        self.start_time = time.time()
        self.threads: List[threading.Thread] = []
        self.announced_stopped = False

    # ---------- 文件布局 ----------
    def _setup_files(self):
        offset = 0
        for rel, size in self.torrent.files:
            p = self.save_dir / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            self._file_offsets.append((str(p), offset, offset + size))
            offset += size
        # 预分配（稀疏文件），保证后续 r+b 定位写入可用
        for rel, size in self.torrent.files:
            p = self.save_dir / rel
            try:
                with open(p, "r+b") as f:
                    if f.seek(0, 2) < size:
                        f.truncate(size)
            except FileNotFoundError:
                with open(p, "wb") as f:
                    f.truncate(size)

    def _write_block(self, piece: int, begin: int, data: bytes):
        """把 piece 的 block 写入对应文件（可能跨文件）。"""
        start = piece * self.torrent.piece_length + begin
        cur = start
        pos = 0
        while pos < len(data):
            for rel, s, e in self._file_offsets:
                if s <= cur < e:
                    off = cur - s
                    take = min(len(data) - pos, e - cur)
                    with open(rel, "r+b") as f:
                        f.seek(off)
                        f.write(data[pos:pos + take])
                    cur += take
                    pos += take
                    break
            else:
                raise TorrentError(f"写入越界 piece={piece} begin={begin}")

    def _read_region(self, piece: int) -> Optional[bytes]:
        """读取整块 piece 区域（用于校验）。"""
        start = piece * self.torrent.piece_length
        size = self.torrent.piece_size(piece)
        out = bytearray()
        cur = start
        want = size
        while want > 0:
            for rel, s, e in self._file_offsets:
                if s <= cur < e:
                    off = cur - s
                    take = min(want, e - cur)
                    try:
                        with open(rel, "rb") as f:
                            f.seek(off)
                            out += f.read(take)
                    except OSError:
                        return None
                    cur += take
                    want -= take
                    break
            else:
                return None
        return bytes(out)

    def _check_existing(self):
        """续传：校验磁盘上已完成的 piece。"""
        for i in range(self.torrent.num_pieces):
            if self.stop_event.is_set():
                break
            region = self._read_region(i)
            if region is not None and len(region) == self.torrent.piece_size(i) \
                    and hashlib.sha1(region).digest() == self.torrent.pieces[i]:
                self._done_pieces.add(i)
        self._refresh_progress()

    # ---------- tracker ----------
    def _announce(self, event: str = "") -> Tuple[List[Tuple[str, int]], int]:
        from .httpclient import open_http
        peers = []
        interval = 120
        for url in self.torrent.announce_list:
            try:
                sep = "&" if "?" in url else "?"
                params = {
                    "info_hash": self.torrent.info_hash,
                    "peer_id": self.peer_id,
                    "port": self.port,
                    "uploaded": 0,
                    "downloaded": self.downloaded_bytes,
                    "left": max(0, self.torrent.total - self.downloaded_bytes),
                    "compact": 1,
                    "numwant": self.max_peers,
                }
                if event:
                    params["event"] = event
                q = sep + "&".join(f"{k}={urllib.parse.quote_from_bytes(v) if isinstance(v, bytes) else v}"
                                   for k, v in params.items())
                resp = open_http(url + q, headers={"User-Agent": "EasyDownloadManager/2.0"}, timeout=15)
                try:
                    data = resp.read()
                    if resp.status >= 400:
                        continue
                finally:
                    resp.close()
                tr = bdecode(data)[0]
                if b"failure reason" in tr:
                    continue
                interval = tr.get(b"interval", interval)
                raw = tr.get(b"peers", b"")
                if isinstance(raw, bytes):
                    if len(raw) % 6 == 0:
                        for i in range(0, len(raw), 6):
                            ip = socket.inet_ntoa(raw[i:i + 4])
                            port = struct.unpack(">H", raw[i + 4:i + 6])[0]
                            peers.append((ip, port))
                elif isinstance(raw, list):
                    for p in raw:
                        ip = p.get(b"ip", b"").decode(errors="replace")
                        prt = p.get(b"port", 0)
                        if ip:
                            peers.append((ip, prt))
                if peers:
                    break
            except Exception:
                continue
        return peers, int(interval)

    # ---------- peer 线程 ----------
    def _peer_worker(self, ip: str, port: int):
        sock = None
        current = None
        unchoked = False
        try:
            sock = socket.create_connection((ip, port), timeout=self.timeout)
            sock.settimeout(self.timeout)
            sock.sendall(b"\x13" + PROTO + RESERVED + self.torrent.info_hash + self.peer_id)
            hdr = self._recv_exact(sock, 68)
            if hdr is None or hdr[0:20] != b"\x13" + PROTO:
                return
            if hdr[28:48] != self.torrent.info_hash:
                return
            # bitfield（空）+ interested
            self._send_msg(sock, 5, b"\x00" * ((self.torrent.num_pieces + 7) // 8))
            self._send_msg(sock, 2, b"")
            buf = b""
            last_active = time.time()
            while not self.stop_event.is_set() and not self.done:
                try:
                    chunk = sock.recv(64 * 1024)
                except socket.timeout:
                    chunk = b""
                except OSError:
                    break
                if chunk:
                    last_active = time.time()
                    buf += chunk
                elif time.time() - last_active > self.timeout:
                    break
                # 解析消息
                while len(buf) >= 4:
                    (mlen,) = struct.unpack(">I", buf[:4])
                    if mlen == 0:
                        buf = buf[4:]
                        continue
                    if len(buf) < 4 + mlen:
                        break
                    msg = buf[4:4 + mlen]
                    buf = buf[4 + mlen:]
                    mid = msg[0:1]
                    if mid == b"\x01":  # unchoke
                        unchoked = True
                        if current is not None:
                            self._request_blocks(sock, current)
                    elif mid == b"\x00":  # choke
                        unchoked = False
                    elif mid == b"\x07":  # piece
                        if len(msg) >= 9:
                            idx, begin = struct.unpack(">II", msg[1:9])
                            block = msg[9:]
                            if self.limiter:
                                self.limiter.acquire(len(block))
                            with self._lock:
                                self._piece_blocks.setdefault(idx, {})[begin] = block
                                complete = self._piece_complete_locked(idx)
                            if complete:
                                self._finish_piece(idx)
                                if current == idx:
                                    current = None
                    elif mid == b"\x06":  # request（我们是 leecher，忽略）
                        pass
                # 如果没被 choke，且没有当前 piece，获取下一个
                if unchoked and current is None:
                    current = self._acquire_piece()
                    if current is not None:
                        self._request_blocks(sock, current)
                    else:
                        if self._all_done():
                            self.done = True
                            return
                        time.sleep(0.05)
        except Exception:
            pass
        finally:
            try:
                if sock: sock.close()
            except Exception:
                pass
            if current is not None:
                with self._lock:
                    self._started.discard(current)
                    self._piece_blocks.pop(current, None)

    @staticmethod
    def _recv_exact(sock, n):
        return _recv_exact(sock, n)

    @staticmethod
    def _send_msg(sock, mid, payload):
        _send_frame(sock, mid, payload)

    def _request_blocks(self, sock, piece):
        size = self.torrent.piece_size(piece)
        for begin in range(0, size, BLOCK):
            length = min(BLOCK, size - begin)
            self._send_msg(sock, 6, struct.pack(">III", piece, begin, length))

    def _acquire_piece(self) -> Optional[int]:
        with self._lock:
            for i in range(self.torrent.num_pieces):
                if i not in self._done_pieces and i not in self._started:
                    self._started.add(i)
                    return i
        return None

    def _piece_complete_locked(self, idx) -> bool:
        blocks = self._piece_blocks.get(idx)
        if not blocks:
            return False
        size = self.torrent.piece_size(idx)
        need = (size + BLOCK - 1) // BLOCK
        return len(blocks) >= need

    def _finish_piece(self, idx):
        if idx in self._done_pieces:
            return
        with self._lock:
            blocks = self._piece_blocks.get(idx, {})
        size = self.torrent.piece_size(idx)
        data = bytearray()
        for begin in range(0, size, BLOCK):
            length = min(BLOCK, size - begin)
            b = blocks.get(begin)
            if b is None or len(b) != length:
                return
            data += b
        if hashlib.sha1(bytes(data)).digest() != self.torrent.pieces[idx]:
            # 校验失败：丢弃缓存并释放该 piece，允许其他 peer 重试
            with self._lock:
                self._piece_blocks.pop(idx, None)
                self._started.discard(idx)
            return
        try:
            self._write_block(idx, 0, bytes(data))
        except Exception:
            with self._lock:
                self._piece_blocks.pop(idx, None)
                self._started.discard(idx)
            return
        with self._lock:
            self._done_pieces.add(idx)
            self._piece_blocks.pop(idx, None)
            self._started.discard(idx)
        self.downloaded_bytes = len(self._done_pieces) * self.torrent.piece_length
        if self._all_done():
            self.done = True

    def _all_done(self) -> bool:
        return len(self._done_pieces) >= self.torrent.num_pieces

    def _refresh_progress(self):
        self.downloaded_bytes = len(self._done_pieces) * self.torrent.piece_length
        if self.progress_cb:
            self.progress_cb(len(self._done_pieces), self.torrent.num_pieces, self.downloaded_bytes)

    # ---------- 主流程 ----------
    def run(self):
        self._setup_files()
        self._check_existing()
        if self._all_done():
            self.done = True
            self._refresh_progress()
            return True
        self._announce("started")
        peers, interval = self._announce()
        random.shuffle(peers)
        peer_q = list(peers)
        idx = 0
        last_announce = time.time()
        start = time.time()
        while not self.stop_event.is_set() and not self.done:
            # 清理死线程
            self.threads = [t for t in self.threads if t.is_alive()]
            # 补充连接
            while len(self.threads) < min(self.max_peers, 8) and idx < len(peer_q):
                ip, port = peer_q[idx]; idx += 1
                if port == 0 or ip.startswith("0."):
                    continue
                t = threading.Thread(target=self._peer_worker, args=(ip, port), daemon=True)
                t.start()
                self.threads.append(t)
            if len(self.threads) == 0:
                # 无可用 peer：重新 announce
                if time.time() - last_announce > 5:
                    peers, interval = self._announce()
                    random.shuffle(peers)
                    peer_q = list(peers); idx = 0
                    last_announce = time.time()
                    if not peer_q:
                        time.sleep(2)
            # 完全无数据且超时：避免无限空等
            if self.downloaded_bytes == 0 and time.time() - start > self.idle_timeout:
                break
            time.sleep(0.3)
            self._refresh_progress()
        if self.done:
            try:
                self._announce("completed")
            except Exception:
                pass
            self.announced_stopped = True
        else:
            try:
                self._announce("stopped")
            except Exception:
                pass
        for t in self.threads:
            t.join(timeout=2)
        return self.done

    @property
    def result_files(self) -> List[Path]:
        return [self.save_dir / rel for rel, _ in self.torrent.files]
