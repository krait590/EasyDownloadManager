"""Windows 剪贴板监听与读写（ctypes，无第三方依赖）。

AddClipboardFormatListener + 隐藏窗口消息循环；CF_HDROP 读复制的文件列表。
"""
from __future__ import annotations

import base64
import ctypes
import logging
import threading
import time
from ctypes import wintypes

from .protocol import ClipboardMsg, content_hash

log = logging.getLogger(__name__)

WM_CLIPBOARDUPDATE = 0x031D
WM_DESTROY = 0x0002
CF_UNICODETEXT = 13
CF_HDROP = 15
CF_DIB = 8

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
shell32 = ctypes.windll.shell32

WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_long, wintypes.HWND, ctypes.c_uint,
                             wintypes.WPARAM, wintypes.LPARAM)


class WNDCLASS(ctypes.Structure):
    _fields_ = [("style", ctypes.c_uint), ("lpfnWndProc", WNDPROC),
                ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HANDLE),
                ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HANDLE),
                ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR)]


# Explicit argtypes/restypes: default ctypes int marshalling truncates 64-bit
# handles and overflows on LPARAM values with the high bit set.
user32.DefWindowProcW.argtypes = [wintypes.HWND, ctypes.c_uint, wintypes.WPARAM, wintypes.LPARAM]
user32.DefWindowProcW.restype = ctypes.c_long
user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR,
                                   wintypes.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                   ctypes.c_int, wintypes.HWND, wintypes.HMENU,
                                   wintypes.HINSTANCE, wintypes.LPVOID]
user32.CreateWindowExW.restype = wintypes.HWND
user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASS)]
user32.RegisterClassW.restype = wintypes.ATOM
user32.AddClipboardFormatListener.argtypes = [wintypes.HWND]
user32.RemoveClipboardFormatListener.argtypes = [wintypes.HWND]
user32.PostMessageW.argtypes = [wintypes.HWND, ctypes.c_uint, wintypes.WPARAM, wintypes.LPARAM]
user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, ctypes.c_uint, ctypes.c_uint]
user32.OpenClipboard.argtypes = [wintypes.HWND]
user32.GetClipboardData.argtypes = [ctypes.c_uint]
user32.GetClipboardData.restype = wintypes.HANDLE
user32.SetClipboardData.argtypes = [ctypes.c_uint, wintypes.HANDLE]
user32.SetClipboardData.restype = wintypes.HANDLE
kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
kernel32.GlobalAlloc.restype = wintypes.HANDLE
kernel32.GlobalLock.argtypes = [wintypes.HANDLE]
kernel32.GlobalLock.restype = wintypes.LPVOID
kernel32.GlobalUnlock.argtypes = [wintypes.HANDLE]
kernel32.GlobalFree.argtypes = [wintypes.HANDLE]
shell32.DragQueryFileW.argtypes = [wintypes.HANDLE, ctypes.c_uint, wintypes.LPWSTR, ctypes.c_uint]
shell32.DragQueryFileW.restype = ctypes.c_uint


def _open_clipboard(retries=10):
    for _ in range(retries):
        if user32.OpenClipboard(None):
            return True
        time.sleep(0.02)
    return False


def _read_hdrop() -> list[str]:
    handle = user32.GetClipboardData(CF_HDROP)
    if not handle:
        return []
    count = shell32.DragQueryFileW(handle, 0xFFFFFFFF, None, 0)
    files = []
    for i in range(count):
        length = shell32.DragQueryFileW(handle, i, None, 0)
        buf = ctypes.create_unicode_buffer(length + 1)
        shell32.DragQueryFileW(handle, i, buf, length + 1)
        files.append(buf.value)
    return files


def _read_text() -> str | None:
    handle = user32.GetClipboardData(CF_UNICODETEXT)
    if not handle:
        return None
    ptr = kernel32.GlobalLock(handle)
    if not ptr:
        return None
    try:
        return ctypes.wstring_at(ptr)
    finally:
        kernel32.GlobalUnlock(handle)


def read_clipboard() -> tuple[ClipboardMsg | None, list[str] | None]:
    """返回 (文本消息, 文件列表)；两者互斥，都为空表示无可用内容。"""
    if not _open_clipboard():
        return None, None
    try:
        files = _read_hdrop()
        if files:
            return None, files
        text = _read_text()
        if text:
            return ClipboardMsg(kind="text", text=text, hash=content_hash(text),
                                origin="", ts=time.time()), None
        return None, None
    finally:
        user32.CloseClipboard()


GMEM_MOVEABLE = 0x0002


def _set_text(text: str):
    data = text.encode("utf-16-le") + b"\x00\x00"
    handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
    ptr = kernel32.GlobalLock(handle)
    ctypes.memmove(ptr, data, len(data))
    kernel32.GlobalUnlock(handle)
    if not user32.SetClipboardData(CF_UNICODETEXT, handle):
        kernel32.GlobalFree(handle)
        raise OSError("SetClipboardData failed")


def write_clipboard(msg: ClipboardMsg):
    if not _open_clipboard():
        raise OSError("cannot open clipboard")
    try:
        user32.EmptyClipboard()
        if msg.kind == "text" and msg.text is not None:
            _set_text(msg.text)
        elif msg.kind == "image" and msg.image_b64:
            _write_dib(base64.b64decode(msg.image_b64))
        else:
            raise ValueError("unsupported clipboard payload")
    finally:
        user32.CloseClipboard()


def _write_dib(dib_bytes: bytes):
    handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(dib_bytes))
    ptr = kernel32.GlobalLock(handle)
    ctypes.memmove(ptr, dib_bytes, len(dib_bytes))
    kernel32.GlobalUnlock(handle)
    if not user32.SetClipboardData(CF_DIB, handle):
        kernel32.GlobalFree(handle)
        raise OSError("SetClipboardData(CF_DIB) failed")


class ClipboardWatcher:
    """隐藏窗口 + 消息循环线程；on_change(msg, files) 在消息线程回调。"""

    def __init__(self, on_change):
        self.on_change = on_change
        self._thread = None
        self._hwnd = None
        self._ready = threading.Event()

    def start(self):
        self._thread = threading.Thread(target=self._run, daemon=True,
                                        name="adm-link-clipboard")
        self._thread.start()
        self._ready.wait(3.0)

    def stop(self):
        if self._hwnd:
            user32.PostMessageW(self._hwnd, WM_DESTROY, 0, 0)

    def _run(self):
        hinstance = kernel32.GetModuleHandleW(None)
        class_name = "EDMClipboardWatcher"

        def wndproc(hwnd, msg, wparam, lparam):
            if msg == WM_CLIPBOARDUPDATE:
                try:
                    payload, files = read_clipboard()
                    self.on_change(payload, files)
                except Exception:
                    log.exception("clipboard change handler failed")
                return 0
            if msg == WM_DESTROY:
                user32.RemoveClipboardFormatListener(hwnd)
                user32.PostQuitMessage(0)
                return 0
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        self._proc = WNDPROC(wndproc)
        wc = WNDCLASS()
        wc.lpfnWndProc = self._proc
        wc.hInstance = hinstance
        wc.lpszClassName = class_name
        if not user32.RegisterClassW(ctypes.byref(wc)):
            err = kernel32.GetLastError()
            if err != 1410:  # class already exists
                log.error("RegisterClass failed: %s", err)
                self._ready.set()
                return
        HWND_MESSAGE = wintypes.HWND(-3)
        self._hwnd = user32.CreateWindowExW(0, class_name, "EDM Clipboard", 0,
                                            0, 0, 0, 0, HWND_MESSAGE, None,
                                            hinstance, None)
        if not self._hwnd:
            log.error("CreateWindowEx failed: %s", kernel32.GetLastError())
            self._ready.set()
            return
        if not user32.AddClipboardFormatListener(self._hwnd):
            log.error("AddClipboardFormatListener failed")
        self._ready.set()
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
