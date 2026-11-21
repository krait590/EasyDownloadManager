"""ADM Link HTTP 客户端（urllib，全部错误包装为 {ok:False,error}）。"""
from __future__ import annotations

import json
import urllib.request
import urllib.error

from .protocol import ClipboardMsg, Offer


class LinkClient:
    def __init__(self, host, port, token=None, timeout=5.0):
        self.base = f"http://{host}:{port}"
        self.token = token
        self.timeout = timeout

    def _post(self, path, body, with_token=True):
        headers = {"Content-Type": "application/json"}
        if with_token and self.token:
            headers["Authorization"] = "Bearer " + self.token
        req = urllib.request.Request(
            self.base + path,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return {"ok": True, **json.loads(resp.read() or b"{}")}
        except urllib.error.HTTPError as e:
            try:
                detail = json.loads(e.read() or b"{}")
            except Exception:
                detail = {}
            return {"ok": False, "status": e.code, "error": detail.get("error", str(e))}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def info(self):
        req = urllib.request.Request(self.base + "/info")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return {"ok": True, **json.loads(resp.read())}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def pair(self, device_id, name, os_name, pin, port=0):
        return self._post("/pair", {"deviceId": device_id, "name": name,
                                    "os": os_name, "pin": pin, "port": port},
                          with_token=False)

    def pair_confirm(self, device_id, token):
        return self._post("/pair/confirm", {"deviceId": device_id, "token": token})

    def send_clipboard(self, msg: ClipboardMsg):
        return self._post("/clipboard", msg.to_dict())

    def send_offer(self, offer: Offer):
        return self._post("/offer", offer.to_dict())
