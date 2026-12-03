# -*- coding: utf-8 -*-
"""Windows 单实例与受 ACL 保护的本机命名管道。"""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
import struct
import threading
import time
from ctypes import wintypes
from typing import Any, Callable, Dict, Optional

PROTOCOL_VERSION = 1
MAX_MESSAGE_BYTES = 1024 * 1024
PIPE_PREFIX = r"\\.\pipe\EasyDownloadManager."
MUTEX_PREFIX = r"Local\EasyDownloadManager."

if os.name == "nt":
    _kernel32 = ctypes.windll.kernel32
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.CloseHandle.restype = wintypes.BOOL
    _kernel32.ConnectNamedPipe.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
    _kernel32.ConnectNamedPipe.restype = wintypes.BOOL
    _kernel32.ReleaseMutex.argtypes = [wintypes.HANDLE]
    _kernel32.ReleaseMutex.restype = wintypes.BOOL
    _kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    _kernel32.LocalFree.restype = ctypes.c_void_p


class IPCError(RuntimeError):
    pass


class MessageTooLarge(IPCError):
    pass


def _identity() -> str:
    if os.name != "nt":
        user = os.environ.get("USER") or os.environ.get("USERNAME") or "local"
        return hashlib.sha256(user.encode()).hexdigest()[:20]
    advapi32 = ctypes.windll.advapi32
    kernel32 = ctypes.windll.kernel32
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD,
                                          ctypes.POINTER(wintypes.HANDLE)]
    advapi32.OpenProcessToken.restype = wintypes.BOOL
    token = wintypes.HANDLE()
    if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), 0x0008, ctypes.byref(token)):
        raise IPCError(ctypes.WinError())
    try:
        needed = wintypes.DWORD()
        advapi32.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int,
            ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
        advapi32.GetTokenInformation.restype = wintypes.BOOL
        advapi32.GetTokenInformation(token, 1, None, 0, ctypes.byref(needed))
        if not needed.value:
            raise IPCError("无法读取当前用户 SID")
        buf = ctypes.create_string_buffer(needed.value)
        if not advapi32.GetTokenInformation(token, 1, buf, needed.value, ctypes.byref(needed)):
            raise IPCError(ctypes.WinError())

        class SID_AND_ATTRIBUTES(ctypes.Structure):
            _fields_ = [("Sid", ctypes.c_void_p), ("Attributes", wintypes.DWORD)]

        class TOKEN_USER(ctypes.Structure):
            _fields_ = [("User", SID_AND_ATTRIBUTES)]

        user = ctypes.cast(buf, ctypes.POINTER(TOKEN_USER)).contents.User
        sid_text = ctypes.c_wchar_p()
        advapi32.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p,
                                                     ctypes.POINTER(ctypes.c_wchar_p)]
        advapi32.ConvertSidToStringSidW.restype = wintypes.BOOL
        if not advapi32.ConvertSidToStringSidW(ctypes.c_void_p(user.Sid), ctypes.byref(sid_text)):
            raise IPCError(ctypes.WinError())
        try:
            return sid_text.value or "local"
        finally:
            kernel32.LocalFree(sid_text)
    finally:
        kernel32.CloseHandle(token)


def _identity_hash() -> str:
    return hashlib.sha256(_identity().encode("utf-8")).hexdigest()[:20]


def default_pipe_name() -> str:
    return PIPE_PREFIX + _identity_hash()


def default_mutex_name() -> str:
    return MUTEX_PREFIX + _identity_hash()


class SingleInstanceMutex:
    def __init__(self, name: Optional[str] = None):
        self.name = name or default_mutex_name()
        self.handle = None
        self.acquired = False

    def acquire(self) -> bool:
        if os.name != "nt":
            self.acquired = True
            return True
        kernel32 = ctypes.windll.kernel32
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        handle = kernel32.CreateMutexW(None, True, self.name)
        if not handle:
            raise IPCError(ctypes.WinError())
        if ctypes.GetLastError() == 183:
            kernel32.CloseHandle(handle)
            self.acquired = False
            return False
        self.handle = handle
        self.acquired = True
        return True

    def release(self):
        if self.handle:
            ctypes.windll.kernel32.ReleaseMutex(self.handle)
            ctypes.windll.kernel32.CloseHandle(self.handle)
        self.handle = None
        self.acquired = False

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, exc_type, exc, tb):
        self.release()


def encode_message(message: dict) -> bytes:
    raw = json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(raw) > MAX_MESSAGE_BYTES:
        raise MessageTooLarge(f"消息超过 {MAX_MESSAGE_BYTES} 字节")
    return struct.pack("<I", len(raw)) + raw


def _read_exact(read: Callable[[int], bytes], size: int) -> bytes:
    data = bytearray()
    while len(data) < size:
        chunk = read(size - len(data))
        if not chunk:
            raise EOFError("连接已关闭")
        data.extend(chunk)
    return bytes(data)


def decode_frame(read: Callable[[int], bytes], max_bytes: int = MAX_MESSAGE_BYTES) -> dict:
    head = _read_exact(read, 4)
    length = struct.unpack("<I", head)[0]
    if length > max_bytes:
        raise MessageTooLarge(f"消息长度 {length} 超过 {max_bytes} 字节")
    if length == 0:
        raise ValueError("消息不能为空")
    raw = _read_exact(read, length)
    obj = json.loads(raw.decode("utf-8"))
    if not isinstance(obj, dict):
        raise ValueError("消息必须是 JSON 对象")
    return obj


class FramedPipeConnection:
    def __init__(self, handle):
        self.handle = handle
        self._write_lock = threading.Lock()
        self._closed = False

    def _read(self, size: int) -> bytes:
        kernel32 = ctypes.windll.kernel32
        buf = ctypes.create_string_buffer(size)
        count = wintypes.DWORD()
        kernel32.ReadFile.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
                                      ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
        kernel32.ReadFile.restype = wintypes.BOOL
        if not kernel32.ReadFile(self.handle, buf, size, ctypes.byref(count), None):
            code = ctypes.GetLastError()
            if code in (109, 232):
                return b""
            raise IPCError(ctypes.WinError(code))
        return buf.raw[:count.value]

    def _write(self, data: bytes):
        kernel32 = ctypes.windll.kernel32
        kernel32.WriteFile.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
                                       ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
        kernel32.WriteFile.restype = wintypes.BOOL
        view = memoryview(data)
        offset = 0
        while offset < len(view):
            part = bytes(view[offset:offset + 65536])
            buf = ctypes.create_string_buffer(part)
            count = wintypes.DWORD()
            if not kernel32.WriteFile(self.handle, buf, len(part), ctypes.byref(count), None):
                raise IPCError(ctypes.WinError())
            if count.value <= 0:
                raise IPCError("命名管道写入没有进展")
            offset += count.value

    def read_message(self) -> dict:
        return decode_frame(self._read)

    def write_message(self, message: dict):
        frame = encode_message(message)
        with self._write_lock:
            if self._closed:
                raise IPCError("命名管道已关闭")
            self._write(frame)

    def close(self):
        if self._closed:
            return
        self._closed = True
        if self.handle:
            kernel32 = ctypes.windll.kernel32
            try:
                kernel32.CancelIoEx.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
                kernel32.CancelIoEx(self.handle, None)
            except Exception:
                pass
            kernel32.CloseHandle(self.handle)
        self.handle = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()


class NamedPipeClient(FramedPipeConnection):
    def subscribe(self):
        self.write_message({"v": PROTOCOL_VERSION, "type": "__edm_subscribe__"})

    @classmethod
    def connect(cls, name: Optional[str] = None, timeout: float = 5.0):
        if os.name != "nt":
            raise IPCError("此版本仅支持 Windows 命名管道")
        name = name or default_pipe_name()
        kernel32 = ctypes.windll.kernel32
        kernel32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
            ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        kernel32.CreateFileW.restype = wintypes.HANDLE
        kernel32.WaitNamedPipeW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD]
        deadline = time.monotonic() + max(0, timeout)
        invalid = wintypes.HANDLE(-1).value
        while True:
            handle = kernel32.CreateFileW(name, 0xC0000000, 0, None, 3, 0, None)
            if handle != invalid:
                return cls(handle)
            code = ctypes.GetLastError()
            if code == 231:
                kernel32.WaitNamedPipeW(name, 100)
            elif code not in (2, 231):
                raise IPCError(ctypes.WinError(code))
            if time.monotonic() >= deadline:
                raise IPCError(f"无法连接 EDM 命名管道: {name}")
            time.sleep(0.03)


class _SECURITY_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("nLength", wintypes.DWORD), ("lpSecurityDescriptor", ctypes.c_void_p),
                ("bInheritHandle", wintypes.BOOL)]


def _security_attributes():
    advapi32 = ctypes.windll.advapi32
    kernel32 = ctypes.windll.kernel32
    descriptor = ctypes.c_void_p()
    size = wintypes.DWORD()
    sddl = f"D:P(A;;GA;;;SY)(A;;GA;;;{_identity()})"
    advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(wintypes.DWORD)]
    if not advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW(
            sddl, 1, ctypes.byref(descriptor), ctypes.byref(size)):
        raise IPCError(ctypes.WinError())
    attrs = _SECURITY_ATTRIBUTES(ctypes.sizeof(_SECURITY_ATTRIBUTES), descriptor, False)
    return attrs, descriptor, kernel32.LocalFree


class AppPipeServer:
    def __init__(self, handler: Callable[[dict, FramedPipeConnection], Optional[dict]],
                 name: Optional[str] = None):
        self.handler = handler
        self.name = name or default_pipe_name()
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._clients = set()
        self._subscribers = set()
        self._lock = threading.Lock()
        self._thread = None
        self.error = ""
        self.client_count = 0
        self.last_client_at = 0.0

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive() and not self._stop.is_set())

    def start(self):
        if self.running:
            return
        self._stop.clear()
        self._ready.clear()
        self._thread = threading.Thread(target=self._accept_loop, name="edm-pipe", daemon=True)
        self._thread.start()
        if not self._ready.wait(3) or self.error:
            raise IPCError(self.error or "命名管道启动失败")

    def _create_pipe(self, first: bool):
        kernel32 = ctypes.windll.kernel32
        attrs, descriptor, local_free = _security_attributes()
        try:
            flags = 0x00000003
            if first:
                flags |= 0x00080000
            kernel32.CreateNamedPipeW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD,
                wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                wintypes.DWORD, ctypes.POINTER(_SECURITY_ATTRIBUTES)]
            kernel32.CreateNamedPipeW.restype = wintypes.HANDLE
            handle = kernel32.CreateNamedPipeW(
                self.name, flags, 0x00000008, 255,
                1024 * 1024, 1024 * 1024, 0, ctypes.byref(attrs))
            invalid = wintypes.HANDLE(-1).value
            if handle == invalid:
                raise IPCError(ctypes.WinError())
            return handle
        finally:
            local_free(descriptor)

    def _accept_loop(self):
        first = True
        while not self._stop.is_set():
            try:
                handle = self._create_pipe(first)
                first = False
                self._ready.set()
                kernel32 = ctypes.windll.kernel32
                connected = kernel32.ConnectNamedPipe(handle, None)
                if not connected and ctypes.GetLastError() != 535:
                    ctypes.windll.kernel32.CloseHandle(handle)
                    continue
                if self._stop.is_set():
                    ctypes.windll.kernel32.CloseHandle(handle)
                    break
                connection = FramedPipeConnection(handle)
                with self._lock:
                    self._clients.add(connection)
                    self.client_count = len(self._clients)
                    self.last_client_at = time.time()
                threading.Thread(target=self._client_loop, args=(connection,), daemon=True).start()
            except Exception as exc:
                if not self._stop.is_set():
                    self.error = str(exc)
                    self._ready.set()
                    break

    def _client_loop(self, connection: FramedPipeConnection):
        try:
            while not self._stop.is_set():
                request = connection.read_message()
                if request.get("type") == "__edm_subscribe__":
                    with self._lock:
                        self._subscribers.add(connection)
                    while not self._stop.is_set() and not connection._closed:
                        time.sleep(0.1)
                    break
                response = self.handler(request, connection)
                if response is not None:
                    connection.write_message(response)
        except (EOFError, OSError, IPCError, ValueError):
            pass
        finally:
            with self._lock:
                self._clients.discard(connection)
                self._subscribers.discard(connection)
                self.client_count = len(self._clients)
            connection.close()

    def broadcast(self, event: str, payload: dict):
        message = {"v": PROTOCOL_VERSION, "event": event, "payload": payload or {}}
        with self._lock:
            clients = list(self._subscribers)
        for client in clients:
            try:
                client.write_message(message)
            except Exception:
                pass

    def stop(self):
        if self._stop.is_set():
            return
        self._stop.set()
        try:
            NamedPipeClient.connect(self.name, timeout=0.2).close()
        except Exception:
            pass
        with self._lock:
            clients = list(self._clients)
        for client in clients:
            client.close()
        if self._thread:
            self._thread.join(timeout=2)
        self._thread = None
