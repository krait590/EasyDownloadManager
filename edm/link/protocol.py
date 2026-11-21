"""ADM Link v1 协议模型与常量（与 Android core/link 保持一致）。"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, asdict

PROTOCOL_VERSION = 1
MCAST_GROUP = "239.255.42.99"
MCAST_PORT = 42999
HTTP_PORT = 42990
ANNOUNCE_INTERVAL = 5.0
PEER_TIMEOUT = 15.0
TEXT_LIMIT = 1 * 1024 * 1024
IMAGE_LIMIT = 8 * 1024 * 1024


class PayloadTooLarge(ValueError):
    pass


def content_hash(data) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def sanitize_filename(name: str) -> str:
    """去掉路径成分与非法字符，防目录穿越。"""
    name = (name or "").replace("\\", "/").rsplit("/", 1)[-1]
    name = _ILLEGAL.sub("_", name).strip().strip(".")
    return name or "file"


@dataclass
class Announcement:
    device_id: str
    name: str
    os: str
    port: int
    fp: str
    v: int = PROTOCOL_VERSION

    def encode(self) -> bytes:
        return json.dumps(asdict(self), ensure_ascii=False).encode("utf-8")

    @classmethod
    def decode(cls, raw: bytes) -> "Announcement":
        try:
            d = json.loads(raw.decode("utf-8"))
        except Exception as e:
            raise ValueError(f"bad announcement: {e}") from e
        if not isinstance(d, dict) or d.get("v") != PROTOCOL_VERSION:
            raise ValueError("unsupported protocol version")
        try:
            return cls(device_id=str(d["device_id"]), name=str(d["name"]),
                       os=str(d["os"]), port=int(d["port"]), fp=str(d["fp"]))
        except KeyError as e:
            raise ValueError(f"missing field: {e}") from e


@dataclass
class ClipboardMsg:
    kind: str                      # text | image
    hash: str
    origin: str
    text: str | None = None
    image_b64: str | None = None
    mime: str | None = None
    ts: float = 0.0

    def to_dict(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v is not None}

    @classmethod
    def from_dict(cls, d: dict) -> "ClipboardMsg":
        return cls(kind=d["kind"], hash=d["hash"], origin=d["origin"],
                   text=d.get("text"), image_b64=d.get("image_b64"),
                   mime=d.get("mime"), ts=float(d.get("ts", 0)))


def validate_clipboard(msg: ClipboardMsg) -> None:
    if msg.kind == "text":
        if msg.text is None or len(msg.text.encode("utf-8")) > TEXT_LIMIT:
            raise PayloadTooLarge("text exceeds 1MB; use file transfer")
    elif msg.kind == "image":
        if msg.image_b64 is None or len(msg.image_b64) > IMAGE_LIMIT:
            raise PayloadTooLarge("image exceeds 8MB; use file transfer")
    else:
        raise ValueError(f"unknown clipboard kind: {msg.kind}")


@dataclass
class FileMeta:
    name: str
    size: int
    mime: str = "application/octet-stream"


@dataclass
class Offer:
    transfer_id: str
    files: list[FileMeta]
    origin: str
    total_size: int

    def to_dict(self) -> dict:
        return {"transferId": self.transfer_id,
                "files": [asdict(f) for f in self.files],
                "origin": self.origin, "totalSize": self.total_size}

    @classmethod
    def from_dict(cls, d: dict) -> "Offer":
        return cls(transfer_id=d["transferId"],
                   files=[FileMeta(**f) for f in d["files"]],
                   origin=d["origin"], total_size=int(d["totalSize"]))
