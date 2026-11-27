"""LinkManager：发现/服务/剪贴板/策略的编排中心（桌面端）。"""
from __future__ import annotations

import logging
import mimetypes
import os
import secrets
import threading
import time
import uuid
from pathlib import Path

from .protocol import (
    Announcement, ClipboardMsg, Offer, FileMeta, content_hash, sanitize_filename,
    validate_clipboard, PayloadTooLarge, HTTP_PORT,
)
from .policy import default_policy, load_devices, save_device, remove_device, new_token
from .client import LinkClient
from .server import LinkServer
from .discovery import Discovery

log = logging.getLogger(__name__)

PAIR_WAIT_SECONDS = 60.0


class _Identity:
    def __init__(self, device_id, name, os_name, fp):
        self.device_id = device_id
        self.name = name
        self.os = os_name
        self.fp = fp


class LinkManager:
    def __init__(self, engine, config, emit=None, start_network=True):
        self.engine = engine
        self.config = config
        self.emit = emit or (lambda *a, **k: None)
        self._lock = threading.RLock()
        self._last_applied_hash = ""
        self._pending_offers: dict[str, dict] = {}
        self._pending_pairs: dict[str, dict] = {}
        self._awaiting_confirm: dict[str, float] = {}
        self._pair_results: dict[str, dict | None] = {}
        self._pair_events: dict[str, threading.Event] = {}
        self._outgoing: dict[str, list[str]] = {}
        self.clipboard_writer = None      # 注入：写系统剪贴板
        self._server = None
        self._discovery = None
        self._watcher = None
        if not self.config.get("link_device_id"):
            self.config.set("link_device_id", str(uuid.uuid4()))
        if not self.config.get("link_fp"):
            self.config.set("link_fp", new_token()[:16])
        if start_network and self.config.get("link_enabled", True):
            self.start()

    # ---------- 身份与设备 ----------
    @property
    def device_id(self):
        return self.config.get("link_device_id")

    def identity(self):
        return _Identity(self.device_id, self.config.get("link_name", "我的电脑"),
                         "windows", self.config.get("link_fp", ""))

    def devices(self) -> dict:
        return load_devices(self.config)

    def register_device(self, device: dict):
        save_device(self.config, device)
        self.emit("link_devices_changed")

    def set_policy(self, device_id: str, **kw):
        devices = self.devices()
        if device_id not in devices:
            return {"ok": False, "error": "unknown device"}
        allowed = {"clipboard_send", "clipboard_receive", "file_receive_mode", "save_dir", "name"}
        update = {k: v for k, v in kw.items() if k in allowed}
        self.register_device({"device_id": device_id, **update})
        return {"ok": True}

    def remove(self, device_id: str):
        remove_device(self.config, device_id)
        self.emit("link_devices_changed")
        return {"ok": True}

    def peers(self) -> list[dict]:
        if not self._discovery:
            return []
        devices = self.devices()
        out = []
        for p in self._discovery.peers():
            p["paired"] = p["deviceId"] in devices
            out.append(p)
        return out

    def _tokens(self):
        return {did: d.get("token", "") for did, d in self.devices().items()}

    def _peer_host(self, device_id):
        dev = self.devices().get(device_id) or {}
        host, port = dev.get("host"), dev.get("port")
        for p in (self._discovery.peers() if self._discovery else []):
            if p["deviceId"] == device_id:
                host, port = p["host"], p["port"]
        return host, port

    # ---------- 生命周期 ----------
    def start(self):
        if self._server:
            return
        ident = self.identity()
        self._server = LinkServer(
            port=int(self.config.get("link_port", HTTP_PORT) or 0),
            identity=ident, tokens=self._tokens,
            on_clipboard=self.handle_incoming_clipboard,
            on_offer=self.handle_incoming_offer,
            read_file=self.read_outgoing_file,
            on_pair=self._on_pair_http)
        self._server.start()
        ann = Announcement(device_id=ident.device_id, name=ident.name, os="windows",
                           port=self._server.actual_port, fp=ident.fp)
        self._discovery = Discovery(ann, on_peers_changed=lambda: self.emit("link_peers_changed"))
        self._discovery.start()
        self._start_watcher()

    def stop(self):
        if self._watcher:
            self._watcher.stop()
            self._watcher = None
        if self._discovery:
            self._discovery.stop()
            self._discovery = None
        if self._server:
            self._server.stop()
            self._server = None

    def restart(self):
        self.stop()
        if self.config.get("link_enabled", True):
            self.start()

    def status(self):
        return {"enabled": bool(self.config.get("link_enabled", True)),
                "running": self._server is not None,
                "deviceId": self.device_id,
                "name": self.config.get("link_name", "我的电脑"),
                "port": self._server.actual_port if self._server else None}

    def _start_watcher(self):
        try:
            from .clipboard import ClipboardWatcher, write_clipboard
            self.clipboard_writer = self.clipboard_writer or write_clipboard
            self._watcher = ClipboardWatcher(self._on_system_clipboard_change)
            self._watcher.start()
        except Exception:
            log.exception("clipboard watcher unavailable")

    # ---------- 剪贴板 ----------
    def _on_system_clipboard_change(self, msg: ClipboardMsg | None, files: list[str] | None):
        if files:
            self.send_files(files)
            return
        if msg is not None:
            msg.origin = self.device_id
            self.handle_local_clipboard_change(msg)

    def handle_local_clipboard_change(self, msg: ClipboardMsg):
        with self._lock:
            if msg.hash and msg.hash == self._last_applied_hash:
                return
        try:
            validate_clipboard(msg)
        except PayloadTooLarge:
            return
        self._broadcast_clipboard(msg)

    def _broadcast_clipboard(self, msg: ClipboardMsg):
        for did, dev in self.devices().items():
            if not dev.get("clipboard_send", True):
                continue
            host, port = self._peer_host(did)
            if not host:
                continue
            client = LinkClient(host, port, dev.get("token"))
            result = client.send_clipboard(msg)
            if not result.get("ok"):
                log.debug("clipboard push to %s failed: %s", did, result.get("error"))

    def send_clipboard_now(self):
        """手动触发：读当前剪贴板并推送（托盘菜单/按钮）。"""
        try:
            from .clipboard import read_clipboard
            msg, files = read_clipboard()
        except Exception as e:
            return {"ok": False, "error": str(e)}
        if files:
            return self.send_files(files)
        if msg is None:
            return {"ok": False, "error": "剪贴板为空"}
        msg.origin = self.device_id
        self._broadcast_clipboard(msg)
        return {"ok": True}

    def handle_incoming_clipboard(self, msg: ClipboardMsg, peer_id: str) -> bool:
        dev = self.devices().get(peer_id)
        if not dev or not dev.get("clipboard_receive", True):
            return False
        try:
            validate_clipboard(msg)
        except (PayloadTooLarge, ValueError):
            return False
        with self._lock:
            self._last_applied_hash = msg.hash
        writer = self.clipboard_writer
        if writer is None:
            return False
        try:
            writer(msg)
        except Exception:
            log.exception("write clipboard failed")
            return False
        self.emit("link_clipboard_received", {"origin": peer_id, "kind": msg.kind})
        return True

    # ---------- 文件：接收 ----------
    def handle_incoming_offer(self, offer: Offer, peer_id: str, remote_host=None) -> bool:
        dev = self.devices().get(peer_id)
        if not dev:
            return False
        mode = dev.get("file_receive_mode", "ask")
        if mode == "off":
            return False
        host, port = self._peer_host(peer_id)
        host = host or remote_host
        port = port or 42990
        entry = {"transferId": offer.transfer_id, "peerId": peer_id,
                 "host": host, "port": port,
                 "files": [{"name": sanitize_filename(f.name), "size": f.size, "mime": f.mime}
                           for f in offer.files],
                 "totalSize": offer.total_size, "ts": time.time()}
        if mode == "auto":
            self._download_offer(entry, dev.get("save_dir") or "")
            return True
        with self._lock:
            self._pending_offers[offer.transfer_id] = entry
        self.emit("link_offer", entry)
        return True

    def pending_offers(self) -> list[dict]:
        with self._lock:
            return list(self._pending_offers.values())

    def respond_offer(self, transfer_id: str, accept: bool, save_dir: str | None = None):
        with self._lock:
            entry = self._pending_offers.pop(transfer_id, None)
        if entry is None:
            return {"ok": False, "error": "offer expired"}
        if not accept:
            self.emit("link_offers_changed")
            return {"ok": True, "accepted": False}
        dev = self.devices().get(entry["peerId"]) or {}
        self._download_offer(entry, save_dir or dev.get("save_dir") or "")
        self.emit("link_offers_changed")
        return {"ok": True, "accepted": True}

    def _download_offer(self, entry: dict, save_dir: str):
        from ..models import DownloadTask
        dev = self.devices().get(entry["peerId"]) or {}
        target = save_dir or str(Path(self.config.get("save_dir")) / "ADM")
        Path(target).mkdir(parents=True, exist_ok=True)
        for idx, f in enumerate(entry["files"]):
            url = f"http://{entry['host']}:{entry['port']}/file/{entry['transferId']}/{idx}"
            task = DownloadTask(
                url=url, filename=f["name"], save_path=target, threads=1,
                extra={"link": True, "link_peer": entry["peerId"],
                       "headers": {"Authorization": "Bearer " + dev.get("token", "")}})
            self.engine.add_task(task)

    # ---------- 文件：发送 ----------
    def send_files(self, paths: list[str], device_id: str | None = None):
        files = [p for p in paths if os.path.isfile(p)]
        if not files:
            return {"ok": False, "error": "没有可发送的文件"}
        targets = ([device_id] if device_id
                   else [d for d, v in self.devices().items() if v.get("clipboard_send", True)])
        targets = [d for d in targets if d in self.devices()]
        if not targets:
            return {"ok": False, "error": "没有已连接的设备"}
        metas = [FileMeta(name=sanitize_filename(os.path.basename(p)),
                          size=os.path.getsize(p),
                          mime=mimetypes.guess_type(p)[0] or "application/octet-stream")
                 for p in files]
        offer = Offer(transfer_id=uuid.uuid4().hex, files=metas, origin=self.device_id,
                      total_size=sum(m.size for m in metas))
        with self._lock:
            self._outgoing[offer.transfer_id] = files
        results = {}
        for did in targets:
            results[did] = self._send_offer_to(did, offer)
        ok = any(r.get("ok") and r.get("accept") for r in results.values())
        return {"ok": ok, "results": results, "transferId": offer.transfer_id}

    def _send_offer_to(self, device_id: str, offer: Offer):
        dev = self.devices()[device_id]
        host, port = self._peer_host(device_id)
        if not host:
            return {"ok": False, "error": "device offline"}
        return LinkClient(host, port, dev.get("token")).send_offer(offer)

    def read_outgoing_file(self, transfer_id: str, index: int):
        with self._lock:
            files = self._outgoing.get(transfer_id)
        if not files or index < 0 or index >= len(files):
            return None
        path = files[index]
        if not os.path.isfile(path):
            return None
        return path, mimetypes.guess_type(path)[0] or "application/octet-stream"

    # ---------- 配对 ----------
    def handle_pair_request(self, req: dict, host=None, port=None):
        req_id = uuid.uuid4().hex
        entry = {"reqId": req_id, "deviceId": req.get("deviceId", ""),
                 "name": req.get("name", "未知设备"), "os": req.get("os", ""),
                 "pin": req.get("pin", ""), "host": host, "port": port, "ts": time.time()}
        ev = threading.Event()
        with self._lock:
            self._pending_pairs[req_id] = entry
            self._pair_events[req_id] = ev
            self._pair_results[req_id] = None
        self.emit("link_pair_request", entry)
        return req_id

    def _on_pair_http(self, req: dict):
        if req.get("confirm"):
            # 对端回推它的 token（我们是发起方时）
            did = req.get("deviceId")
            token = req.get("token")
            now = time.time()
            with self._lock:
                issued = self._awaiting_confirm.pop(did, None) if did else None
            if not did or not token or issued is None or now - issued > PAIR_WAIT_SECONDS:
                return {"ok": False, "error": "unexpected confirm"}
            self.register_device({"device_id": did, "token": token})
            return {"ok": True}
        req_id = self.handle_pair_request(req, host=req.get("host"), port=req.get("port"))
        ev = self._pair_events[req_id]
        if not ev.wait(PAIR_WAIT_SECONDS):
            self._cleanup_pair(req_id)
            return None
        result = self._pair_results.get(req_id)
        self._cleanup_pair(req_id)
        return result

    def pending_pairs(self) -> list[dict]:
        with self._lock:
            return [e for e in self._pending_pairs.values()
                    if time.time() - e["ts"] < PAIR_WAIT_SECONDS]

    def respond_pair(self, req_id: str, allow: bool):
        with self._lock:
            entry = self._pending_pairs.get(req_id)
            ev = self._pair_events.get(req_id)
            if entry is None or ev is None:
                return {"ok": False, "error": "request expired"}
            if allow:
                token = new_token()
                ident = self.identity()
                self._pair_results[req_id] = {
                    "token": token, "deviceId": ident.device_id,
                    "name": ident.name, "fp": ident.fp}
                self.register_device({
                    "device_id": entry["deviceId"], "name": entry["name"],
                    "token": token, "fp": "", "host": entry["host"],
                    "port": entry["port"], **default_policy()})
            else:
                self._pair_results[req_id] = None
        ev.set()
        return {"ok": True, "allowed": allow}

    def _cleanup_pair(self, req_id):
        with self._lock:
            self._pending_pairs.pop(req_id, None)
            self._pair_events.pop(req_id, None)
            self._pair_results.pop(req_id, None)
        self.emit("link_pairs_changed")

    def pair_start(self, device_id: str):
        """本机作为发起方，向在线设备发起配对。"""
        peer = next((p for p in self.peers() if p["deviceId"] == device_id), None)
        if peer is None:
            return {"ok": False, "error": "设备不在线"}
        pin = f"{secrets.randbelow(1000000):06d}"
        ident = self.identity()
        client = LinkClient(peer["host"], peer["port"], timeout=PAIR_WAIT_SECONDS + 5)
        result = client.pair(ident.device_id, ident.name, "windows", pin,
                             port=self._server.actual_port if self._server else HTTP_PORT)
        if not result.get("ok") or not result.get("token"):
            return {"ok": False, "error": result.get("error", "对方未允许"), "pin": pin}
        self.register_device({
            "device_id": device_id, "name": peer["name"], "token": result["token"],
            "fp": result.get("fp", ""), "host": peer["host"], "port": peer["port"],
            **default_policy()})
        self._awaiting_confirm[device_id] = time.time()
        # 回推同一 token：对方 /pair/confirm 用它记住我们，双方共享一个令牌
        LinkClient(peer["host"], peer["port"], result["token"]).pair_confirm(
            ident.device_id, result["token"])
        return {"ok": True, "pin": pin}
