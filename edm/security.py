# -*- coding: utf-8 -*-
"""本机敏感数据处理：Windows DPAPI 优先，其他平台使用用户专属 AES-GCM 密钥。

数据库中只保存 ``dpapi:v1:`` / ``local:v1:`` 前缀的密文。任何调用方都不应把
明文 Cookie、代理密码或浏览器请求头直接写入 SQLite、日志或快照。
"""
from __future__ import annotations

import base64
import ctypes
import json
import os
import secrets
import sys
from ctypes import wintypes
from pathlib import Path
from typing import Any

DPAPI_PREFIX = "dpapi:v1:"
LOCAL_PREFIX = "local:v1:"
ENTROPY = b"EasyDownloadManager/secrets/v1"


class SecretProtectionError(RuntimeError):
    pass


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _blob(data: bytes):
    buf = ctypes.create_string_buffer(data)
    return _DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf


def _is_windows() -> bool:
    return os.name == "nt" and sys.platform.startswith("win")


def _dpapi_protect(data: bytes) -> bytes:
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_blob, _in_buf = _blob(data)
    entropy, _entropy_buf = _blob(ENTROPY)
    out_blob = _DATA_BLOB()
    crypt32.CryptProtectData.argtypes = [ctypes.POINTER(_DATA_BLOB), wintypes.LPCWSTR,
        ctypes.POINTER(_DATA_BLOB), ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD,
        ctypes.POINTER(_DATA_BLOB)]
    crypt32.CryptProtectData.restype = wintypes.BOOL
    if not crypt32.CryptProtectData(ctypes.byref(in_blob), None, ctypes.byref(entropy),
                                    None, None, 0x1, ctypes.byref(out_blob)):
        raise SecretProtectionError(ctypes.WinError())
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _dpapi_unprotect(data: bytes) -> bytes:
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_blob, _in_buf = _blob(data)
    entropy, _entropy_buf = _blob(ENTROPY)
    out_blob = _DATA_BLOB()
    crypt32.CryptUnprotectData.argtypes = [ctypes.POINTER(_DATA_BLOB), ctypes.c_void_p,
        ctypes.POINTER(_DATA_BLOB), ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD,
        ctypes.POINTER(_DATA_BLOB)]
    crypt32.CryptUnprotectData.restype = wintypes.BOOL
    if not crypt32.CryptUnprotectData(ctypes.byref(in_blob), None, ctypes.byref(entropy),
                                      None, None, 0x1, ctypes.byref(out_blob)):
        raise SecretProtectionError(ctypes.WinError())
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _local_key_path() -> Path:
    override = os.environ.get("EDM_SECRET_KEY_PATH")
    if override:
        return Path(override)
    from .config import data_dir
    return data_dir() / ".secret.key"


def _local_key() -> bytes:
    path = _local_key_path()
    try:
        raw = path.read_bytes()
        if len(raw) == 32:
            return raw
    except OSError:
        pass
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        key = secrets.token_bytes(32)
        path.write_bytes(key)
        os.chmod(path, 0o600)
        return key
    except OSError as exc:
        raise SecretProtectionError(f"无法创建本地密钥文件 {path}: {exc}") from exc


def _local_protect(data: bytes) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    nonce = secrets.token_bytes(12)
    return nonce + AESGCM(_local_key()).encrypt(nonce, data, ENTROPY)


def _local_unprotect(data: bytes) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    if len(data) < 13:
        raise SecretProtectionError("本地密文长度无效")
    return AESGCM(_local_key()).decrypt(data[:12], data[12:], ENTROPY)


def protect_bytes(data: bytes) -> str:
    if not data:
        return ""
    if _is_windows():
        try:
            return DPAPI_PREFIX + base64.urlsafe_b64encode(_dpapi_protect(data)).decode("ascii")
        except SecretProtectionError:
            # 受限上下文/无用户配置时降级到本地 AES-GCM，明文不落库
            pass
    return LOCAL_PREFIX + base64.urlsafe_b64encode(_local_protect(data)).decode("ascii")


def unprotect_bytes(token: str) -> bytes:
    token = token or ""
    if not token:
        return b""
    if token.startswith(DPAPI_PREFIX):
        if not _is_windows():
            raise SecretProtectionError("此密文只能由原 Windows 用户解密")
        return _dpapi_unprotect(base64.urlsafe_b64decode(token[len(DPAPI_PREFIX):].encode("ascii")))
    if token.startswith(LOCAL_PREFIX):
        return _local_unprotect(base64.urlsafe_b64decode(token[len(LOCAL_PREFIX):].encode("ascii")))
    raise SecretProtectionError("不支持的密文格式")


def is_protected(value: Any) -> bool:
    return isinstance(value, str) and value.startswith((DPAPI_PREFIX, LOCAL_PREFIX))


def protect_text(text: str) -> str:
    return protect_bytes((text or "").encode("utf-8"))


def unprotect_text(token: str) -> str:
    return unprotect_bytes(token).decode("utf-8")


def protect_json(value: Any) -> str:
    return protect_bytes(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def unprotect_json(token: str) -> Any:
    raw = unprotect_bytes(token)
    return json.loads(raw.decode("utf-8")) if raw else {}


def ensure_secret_text(value: str) -> str:
    if not value or is_protected(value):
        return value or ""
    return protect_text(value)


def reveal_secret_text(value: str) -> str:
    if not value:
        return ""
    return unprotect_text(value) if is_protected(value) else value
