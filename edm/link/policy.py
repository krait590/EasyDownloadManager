"""每设备策略与配对凭据存储（复用 Config SQLite KV）。"""
from __future__ import annotations

import secrets

DEVICES_KEY = "link_devices"


def new_token() -> str:
    return secrets.token_hex(32)


def default_policy() -> dict:
    """smart：剪贴板双向自动，文件接收先询问。"""
    return {
        "clipboard_send": True,
        "clipboard_receive": True,
        "file_receive_mode": "ask",   # ask | auto | off
        "save_dir": "",               # 空 = 全局默认 ~/Downloads/ADM
    }


def load_devices(config) -> dict:
    return dict(config.get(DEVICES_KEY, {}) or {})


def save_device(config, device: dict) -> None:
    devices = load_devices(config)
    merged = {**default_policy(), **devices.get(device["device_id"], {}), **device}
    devices[device["device_id"]] = merged
    config.set(DEVICES_KEY, devices)


def remove_device(config, device_id: str) -> None:
    devices = load_devices(config)
    devices.pop(device_id, None)
    config.set(DEVICES_KEY, devices)
