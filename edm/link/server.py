"""ADM Link HTTP 服务：配对、剪贴板接收、文件 offer 与文件流。"""
from __future__ import annotations

import json
import hmac
import logging
import os
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote

from .protocol import (
    HTTP_PORT, ClipboardMsg, Offer, PayloadTooLarge, validate_clipboard,
)

log = logging.getLogger(__name__)

_FILE_RE = re.compile(r"^/file/([A-Za-z0-9_-]+)/(\d+)$")


class LinkServer:
    """tokens() 返回 {deviceId: token}；回调均在 HTTP 线程里调用，需自行切线程做 UI。"""

    def __init__(self, port, identity, tokens, on_clipboard, on_offer, read_file, on_pair):
        # port=0 表示让系统分配随机端口，不能用 `or` 吞掉
        self._port = HTTP_PORT if port is None else int(port)
        self.identity = identity
        self.tokens = tokens
        self.on_clipboard = on_clipboard
        self.on_offer = on_offer
        self.read_file = read_file
        self.on_pair = on_pair
        self._httpd = None
        self.actual_port = None

    def start(self):
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _json(self, status, obj):
                data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _body(self):
                length = int(self.headers.get("Content-Length") or 0)
                if length > 16 * 1024 * 1024:
                    raise PayloadTooLarge("body too large")
                return json.loads(self.rfile.read(length) or b"{}")

            def _auth_peer(self):
                auth = self.headers.get("Authorization") or ""
                if not auth.startswith("Bearer "):
                    return None
                token = auth[7:]
                for device_id, tok in outer.tokens().items():
                    if tok and hmac.compare_digest(tok, token):
                        return device_id
                return None

            def do_GET(self):
                self._serve_read(send_body=True)

            def do_HEAD(self):
                # Download engines probe with HEAD before GET.
                self._serve_read(send_body=False)

            def _serve_read(self, send_body):
                path = unquote(self.path.split("?")[0])
                if path == "/info":
                    ident = outer.identity
                    self._json(200, {"v": 1, "deviceId": ident.device_id, "name": ident.name,
                                     "os": ident.os, "fp": ident.fp})
                    return
                m = _FILE_RE.match(path)
                if m:
                    peer = self._auth_peer()
                    if peer is None:
                        self._json(401, {"ok": False, "error": "unauthorized"})
                        return
                    found = outer.read_file(m.group(1), int(m.group(2)))
                    if not found:
                        self._json(404, {"ok": False, "error": "not found"})
                        return
                    file_path, mime = found
                    try:
                        size = os.path.getsize(file_path)
                        self.send_response(200)
                        self.send_header("Content-Type", mime)
                        self.send_header("Content-Length", str(size))
                        self.send_header("Accept-Ranges", "none")
                        self.end_headers()
                        if send_body:
                            with open(file_path, "rb") as f:
                                while True:
                                    chunk = f.read(256 * 1024)
                                    if not chunk:
                                        break
                                    self.wfile.write(chunk)
                    except (OSError, BrokenPipeError, ConnectionResetError):
                        pass
                    return
                self._json(404, {"ok": False, "error": "not found"})

            def do_POST(self):
                path = unquote(self.path.split("?")[0])
                try:
                    if path == "/pair":
                        body = self._body()
                        # Observed source address, never trusted from the wire body.
                        body["host"] = self.client_address[0]
                        result = outer.on_pair(body)
                        if result is None:
                            self._json(403, {"ok": False, "error": "rejected"})
                        else:
                            self._json(200, result)
                        return
                    peer = self._auth_peer()
                    if peer is None:
                        self._json(401, {"ok": False, "error": "unauthorized"})
                        return
                    if path == "/clipboard":
                        msg = ClipboardMsg.from_dict(self._body())
                        validate_clipboard(msg)
                        ok = outer.on_clipboard(msg, peer)
                        self._json(200, {"ok": bool(ok)})
                        return
                    if path == "/offer":
                        offer = Offer.from_dict(self._body())
                        accept = outer.on_offer(offer, peer, self.client_address[0])
                        self._json(200, {"ok": True, "accept": bool(accept)})
                        return
                    if path == "/pair/confirm":
                        body = self._body()
                        outer.on_pair({"confirm": True, **body})
                        self._json(200, {"ok": True})
                        return
                    self._json(404, {"ok": False, "error": "not found"})
                except PayloadTooLarge as e:
                    self._json(413, {"ok": False, "error": str(e)})
                except (ValueError, KeyError) as e:
                    self._json(400, {"ok": False, "error": str(e)})
                except Exception:
                    log.exception("link server error")
                    self._json(500, {"ok": False, "error": "internal"})

        last_err = None
        for port in range(self._port, self._port + 20):
            try:
                self._httpd = ThreadingHTTPServer(("0.0.0.0", port), Handler)
                self.actual_port = self._httpd.server_address[1]
                break
            except OSError as e:
                last_err = e
        if self._httpd is None:
            raise RuntimeError(f"no free port near {self._port}: {last_err}")
        self._httpd.daemon_threads = True
        threading.Thread(target=self._httpd.serve_forever, daemon=True,
                         name="adm-link-server").start()

    def stop(self):
        if self._httpd:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
