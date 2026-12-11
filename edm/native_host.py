# -*- coding: utf-8 -*-
"""Chrome/Edge Native Messaging 宿主入口与协议校验。"""
from __future__ import annotations

import os
import io
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import BinaryIO, Optional

from .config import CHROME_EXTENSION_ORIGIN, EXTENSION_ID, NATIVE_HOST_NAME
from .ipc import (IPCError, MAX_MESSAGE_BYTES, MessageTooLarge, NamedPipeClient,
                  decode_frame, encode_message)

PROTOCOL_VERSION = 1
ALLOWED_TYPES = {
    "hello", "open_app", "browser_capture", "browser_decision",
    "media_download", "rules_get", "rules_set", "components_status",
    "send_to",
}


class ProtocolError(ValueError):
    def __init__(self, message: str, code: str = "invalid_request"):
        super().__init__(message)
        self.code = code


def validate_origin(argv: list[str]) -> bool:
    return any(arg == CHROME_EXTENSION_ORIGIN for arg in argv or [])


def validate_request(message: object) -> dict:
    if not isinstance(message, dict):
        raise ProtocolError("请求必须是 JSON 对象")
    if message.get("v") != PROTOCOL_VERSION:
        raise ProtocolError("协议版本不受支持", "unsupported_version")
    request_id = message.get("id")
    if not isinstance(request_id, str) or not request_id or len(request_id) > 128:
        raise ProtocolError("请求 id 无效")
    command = message.get("type")
    if command not in ALLOWED_TYPES:
        raise ProtocolError(f"未知命令: {command}", "unknown_command")
    payload = message.get("payload", {})
    if not isinstance(payload, dict):
        raise ProtocolError("payload 必须是对象")
    try:
        encoded_size = len(encode_message(message)) - 4
    except MessageTooLarge as exc:
        raise ProtocolError(str(exc), "message_too_large") from exc
    if encoded_size > MAX_MESSAGE_BYTES:
        raise ProtocolError("消息超过 1 MiB", "message_too_large")
    return message


def response_ok(request_id: str, result: object) -> dict:
    return {"v": PROTOCOL_VERSION, "id": request_id, "ok": True, "result": result}


def response_error(request_id: str, error: str, code: str = "error") -> dict:
    return {"v": PROTOCOL_VERSION, "id": request_id, "ok": False,
            "error": {"code": code, "message": error}}


def _launch_app():
    if os.environ.get("EDM_NATIVE_NO_LAUNCH") == "1":
        raise IPCError("EDM 未运行")
    if getattr(sys, "frozen", False):
        executable = sys.executable
        args = [executable, "--background"]
        cwd = str(Path(executable).resolve().parent)
    else:
        root = Path(__file__).resolve().parent.parent
        executable = sys.executable
        args = [executable, str(root / "main.py"), "--background"]
        cwd = str(root)
    flags = 0
    if os.name == "nt":
        flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    subprocess.Popen(args, cwd=cwd, close_fds=True, creationflags=flags,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL)


class NativeMessagingHost:
    def __init__(self, stdin: BinaryIO, stdout: BinaryIO, argv: Optional[list[str]] = None,
                 pipe_name: Optional[str] = None):
        self.stdin = stdin
        self.stdout = stdout
        self.argv = list(argv or [])
        self.pipe_name = pipe_name
        self._out_lock = threading.Lock()
        self.command: Optional[NamedPipeClient] = None
        self.events: Optional[NamedPipeClient] = None
        self._connected = threading.Event()
        self._fatal = threading.Event()

    def write(self, message: dict):
        frame = encode_message(message)
        with self._out_lock:
            self.stdout.write(frame)
            self.stdout.flush()

    def _read_native(self) -> Optional[dict]:
        return decode_frame(self.stdin.read, max_bytes=MAX_MESSAGE_BYTES)

    def _connect(self, timeout: float = 12.0, launch: bool = True):
        try:
            command = NamedPipeClient.connect(self.pipe_name, timeout=0.5)
        except IPCError:
            if not launch:
                raise IPCError("EDM 未运行")
            _launch_app()
            deadline = time.monotonic() + timeout
            command = None
            while time.monotonic() < deadline:
                try:
                    command = NamedPipeClient.connect(self.pipe_name, timeout=0.5)
                    break
                except IPCError:
                    time.sleep(0.15)
            if command is None:
                raise IPCError("EDM 启动超时")
        try:
            events = NamedPipeClient.connect(self.pipe_name, timeout=2.0)
            events.subscribe()
        except Exception:
            command.close()
            raise
        self.command = command
        self.events = events
        self._connected.set()
        threading.Thread(target=self._forward_events, daemon=True).start()

    def _forward_events(self):
        try:
            while True:
                self.write(self.events.read_message())
        except Exception as exc:
            self._host_lost(str(exc))

    def _host_lost(self, detail: str):
        if self._fatal.is_set():
            return
        self._fatal.set()
        try:
            self.write({"v": PROTOCOL_VERSION, "event": "host_unavailable",
                        "payload": {"error": detail}})
        except Exception:
            pass
        time.sleep(0.15)
        os._exit(2)

    def run(self) -> int:
        if not validate_origin(self.argv):
            return 2
        try:
            first_message = self._read_native()
        except EOFError:
            return 0
        except MessageTooLarge as exc:
            try:
                self.write(response_error("", str(exc), "message_too_large"))
            except Exception:
                pass
            return 0
        except Exception as exc:
            try:
                self.write(response_error("", f"消息格式错误: {exc}"))
            except Exception:
                pass
            return 0
        try:
            validate_request(first_message)
        except ProtocolError as exc:
            request_id = first_message.get("id", "") if isinstance(first_message, dict) else ""
            self.write(response_error(request_id if isinstance(request_id, str) else "",
                                     str(exc), exc.code))
            return 2
        payload = first_message.get("payload") if isinstance(first_message, dict) else {}
        launch = not (
            isinstance(payload, dict)
            and first_message.get("type") == "hello"
            and payload.get("launch_if_missing") is False
        )
        try:
            self._connect(launch=launch)
        except Exception as exc:
            try:
                self.write({"v": PROTOCOL_VERSION, "event": "host_unavailable",
                            "payload": {"error": str(exc)}})
            except Exception:
                pass
            return 2
        pending_message = first_message
        while not self._fatal.is_set():
            if pending_message is not None:
                message = pending_message
                pending_message = None
            else:
                try:
                    message = self._read_native()
                except EOFError:
                    break
                except MessageTooLarge as exc:
                    try:
                        self.write(response_error("", str(exc), "message_too_large"))
                    except Exception:
                        pass
                    break
                except Exception as exc:
                    try:
                        self.write(response_error("", f"消息格式错误: {exc}"))
                    except Exception:
                        pass
                    break
            try:
                request = validate_request(message)
            except ProtocolError as exc:
                request_id = message.get("id", "") if isinstance(message, dict) else ""
                self.write(response_error(request_id if isinstance(request_id, str) else "",
                                         str(exc), exc.code))
                continue
            try:
                self.command.write_message(request)
                response = self.command.read_message()
            except Exception as exc:
                self.write(response_error(request.get("id", ""), str(exc), "host_unavailable"))
                self._host_lost(str(exc))
                break
            self.write(response)
        self._fatal.set()
        for connection in (self.command, self.events):
            if connection:
                connection.close()
        return 0


def _binary_stdio(stdout: bool = False):
    stream = sys.stdout if stdout else sys.stdin
    buffer = getattr(stream, "buffer", None) if stream is not None else None
    if buffer is not None:
        return buffer
    if os.name != "nt":
        raise IPCError("Native Messaging requires binary standard input/output")
    import ctypes
    import msvcrt
    kernel32 = ctypes.windll.kernel32
    kernel32.GetStdHandle.argtypes = [ctypes.c_int]
    kernel32.GetStdHandle.restype = ctypes.c_void_p
    handle = kernel32.GetStdHandle(-11 if stdout else -10)
    invalid = ctypes.c_void_p(-1).value
    if not handle or handle == invalid:
        raise IPCError("Native Messaging standard pipe is unavailable")
    flags = os.O_BINARY | (os.O_WRONLY if stdout else os.O_RDONLY)
    fd = msvcrt.open_osfhandle(int(handle), flags)
    return io.open(fd, "wb" if stdout else "rb", closefd=False)


def run_native_host(argv: Optional[list[str]] = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    try:
        args = argv[1:]
    except Exception:
        args = []
    try:
        stdin = _binary_stdio(False)
        stdout = _binary_stdio(True)
    except Exception:
        return 2
    return NativeMessagingHost(stdin, stdout, args).run()
