"""UDP 多播设备发现：周期公告本机 + 维护在线设备表。"""
from __future__ import annotations

import logging
import socket
import struct
import threading
import time

from .protocol import Announcement, MCAST_GROUP, MCAST_PORT, ANNOUNCE_INTERVAL, PEER_TIMEOUT

log = logging.getLogger(__name__)


class Discovery:
    def __init__(self, local: Announcement, on_peers_changed=None):
        self.local = local
        self.on_peers_changed = on_peers_changed
        self._peers: dict[str, tuple[Announcement, str, float]] = {}
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []

    def peers(self) -> list[dict]:
        now = time.time()
        with self._lock:
            return [
                {"deviceId": a.device_id, "name": a.name, "os": a.os,
                 "port": a.port, "fp": a.fp, "host": host, "lastSeen": ts}
                for a, host, ts in self._peers.values() if now - ts < PEER_TIMEOUT
            ]

    def start(self):
        self._stop.clear()
        for target, name in ((self._announce_loop, "adm-link-announce"),
                             (self._listen_loop, "adm-link-listen"),
                             (self._expire_loop, "adm-link-expire")):
            t = threading.Thread(target=target, daemon=True, name=name)
            t.start()
            self._threads.append(t)

    def stop(self):
        self._stop.set()

    def _send_sock(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_LOOP, 1)
        return s

    def _announce_loop(self):
        s = self._send_sock()
        try:
            while not self._stop.is_set():
                try:
                    s.sendto(self.local.encode(), (MCAST_GROUP, MCAST_PORT))
                except OSError:
                    pass
                self._stop.wait(ANNOUNCE_INTERVAL)
        finally:
            s.close()

    def _listen_loop(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("", MCAST_PORT))
            mreq = struct.pack("4sl", socket.inet_aton(MCAST_GROUP), socket.INADDR_ANY)
            s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
            s.settimeout(1.0)
            while not self._stop.is_set():
                try:
                    raw, addr = s.recvfrom(4096)
                except socket.timeout:
                    continue
                except OSError:
                    break
                try:
                    a = Announcement.decode(raw)
                except ValueError:
                    continue
                if a.device_id == self.local.device_id:
                    continue
                changed = False
                with self._lock:
                    old = self._peers.get(a.device_id)
                    if old is None or old[0] != a or old[1] != addr[0]:
                        changed = True
                    self._peers[a.device_id] = (a, addr[0], time.time())
                if changed and self.on_peers_changed:
                    self.on_peers_changed()
        finally:
            s.close()

    def _expire_loop(self):
        while not self._stop.is_set():
            self._stop.wait(5.0)
            now = time.time()
            changed = False
            with self._lock:
                for key in list(self._peers):
                    if now - self._peers[key][2] >= PEER_TIMEOUT:
                        del self._peers[key]
                        changed = True
            if changed and self.on_peers_changed:
                self.on_peers_changed()
