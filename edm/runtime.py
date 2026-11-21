# -*- coding: utf-8 -*-
"""Desktop runtime wiring: browser service, local IPC, and Native Messaging dispatch."""
from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Any, Callable, Optional

from . import aria2
from .browser import BrowserRules, BrowserService, CaptureError, MODES
from .components import ComponentError, ComponentManager
from .config import (APP_VERSION, CHROME_EXTENSION_ORIGIN, EXTENSION_ID,
                     NATIVE_HOST_NAME, ensure_extension_dir)
from .ipc import AppPipeServer
from .native_host import ProtocolError, response_error, response_ok, validate_request


def native_host_registered(browser: str) -> bool:
    if os.name != "nt":
        return False
    try:
        import winreg
        key_path = (r"Software\Google\Chrome\NativeMessagingHosts\com.easydownloadmanager.host"
                    if browser == "chrome" else
                    r"Software\Microsoft\Edge\NativeMessagingHosts\com.easydownloadmanager.host")
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            value, _ = winreg.QueryValueEx(key, "")
            return bool(value) and Path(value).is_file()
    except Exception:
        return False


def _clean_rules(raw: Any) -> dict:
    if not isinstance(raw, dict):
        return {}
    result = {}
    for key, value in list(raw.items())[:500]:
        mode = value.get("mode") if isinstance(value, dict) else value
        name = str(key or "").strip()[:255]
        mode = str(mode or "").lower()
        if name and mode in MODES:
            result[name] = mode
    return result


class DesktopRuntime:
    def __init__(self, engine, window_getter: Callable[[], Any], api=None):
        self.engine = engine
        self.window_getter = window_getter
        self.api = api
        self.components: ComponentManager = engine.components
        self.pipe: Optional[AppPipeServer] = None
        self._stop = threading.Event()
        self.browser = BrowserService(
            engine, self.components, show_window=self.show_window,
            broadcast=self.broadcast)
        if api is not None:
            api.browser_service = self.browser
            api.components = self.components
            api.runtime = self

    def broadcast(self, event: str, payload: dict):
        server = self.pipe
        if server is not None:
            server.broadcast(event, payload or {})

    def show_window(self):
        win = self.window_getter()
        if win is None:
            return False
        try:
            win.show()
            try:
                win.restore()
            except Exception:
                pass
            return True
        except Exception:
            return False

    def browser_status(self) -> dict:
        try:
            extension_dir = str(ensure_extension_dir())
        except Exception:
            extension_dir = ""
        aria = aria2.health(self.engine.config)
        aria["running"] = bool(self.engine.aria2.proc and self.engine.aria2.proc.poll() is None)
        return {
            "extension_id": EXTENSION_ID,
            "origin": CHROME_EXTENSION_ORIGIN,
            "extension_dir": extension_dir,
            "native_host": NATIVE_HOST_NAME,
            "host_chrome": native_host_registered("chrome"),
            "host_edge": native_host_registered("edge"),
            "pipe_running": bool(self.pipe and self.pipe.running),
            "integration_enabled": bool(self.engine.config.get("browser_integration_enabled", True)),
            "rules": BrowserRules(self.engine.config).public(),
            "pending": len(self.browser.pending()),
            "aria2": aria,
            "components": self.components.status(),
            "version": APP_VERSION,
        }

    def _dispatch(self, kind: str, payload: dict) -> Any:
        if kind == "hello":
            return {"app": "EasyDownloadManager", "version": APP_VERSION,
                    "host": NATIVE_HOST_NAME, "origin": CHROME_EXTENSION_ORIGIN,
                    "browser_integration": bool(self.engine.config.get("browser_integration_enabled", True)),
                    "aria2_available": bool(self.engine.aria2.available)}
        if kind == "open_app":
            return {"opened": self.show_window()}
        if kind == "send_to":
            handler = getattr(self.engine, "link_sendto_handler", None)
            if handler is None:
                raise ProtocolError("设备互联未启用", "link_unavailable")
            paths = [p for p in (payload.get("paths") or []) if isinstance(p, str)]
            return handler(paths)
        if kind == "browser_capture":
            return self.browser.capture(payload)
        if kind == "browser_decision":
            return self.browser.decide(payload)
        if kind == "media_download":
            return self.browser.media_download(payload)
        if kind == "rules_get":
            return self.browser.rules.public()
        if kind == "rules_set":
            rules = BrowserRules(self.engine.config)
            default = str(payload.get("default") or "").lower()
            if default:
                if default not in MODES:
                    raise ProtocolError("无效的默认接管模式")
                self.engine.config.set("browser_default_mode", default)
            if "site_rules" in payload:
                self.engine.config.set("browser_site_rules", _clean_rules(payload.get("site_rules")))
            if "type_rules" in payload:
                self.engine.config.set("browser_type_rules", _clean_rules(payload.get("type_rules")))
            if payload.get("remember_scope") in {"site", "type"}:
                mode = str(payload.get("mode") or "").lower()
                if mode not in MODES:
                    raise ProtocolError("无效的规则模式")
                rules.remember(str(payload["remember_scope"]), str(payload.get("key") or ""), mode)
            if payload.get("forget_scope") in {"site", "type"}:
                rules.forget(str(payload["forget_scope"]), str(payload.get("key") or ""))
            self.engine.events.emit("config_changed")
            public = rules.public()
            self.broadcast("browser_rules_changed", public)
            return public
        if kind == "components_status":
            return {"components": self.components.status(), "aria2": aria2.health(self.engine.config),
                    "extension_id": EXTENSION_ID, "origin": CHROME_EXTENSION_ORIGIN}
        raise ProtocolError("未实现的命令", "unknown_command")

    def handle(self, request: dict, connection) -> Optional[dict]:
        request_id = ""
        try:
            message = validate_request(request)
            request_id = message["id"]
            result = self._dispatch(message["type"], message.get("payload") or {})
            return response_ok(request_id, result)
        except ProtocolError as exc:
            return response_error(request_id, str(exc), exc.code)
        except CaptureError as exc:
            return response_error(request_id, str(exc), "invalid_capture")
        except ComponentError as exc:
            return response_error(request_id, str(exc), "component_error")
        except Exception:
            return response_error(request_id, "宿主操作失败", "internal_error")

    def start(self):
        if self.pipe is None:
            self.pipe = AppPipeServer(self.handle)
        self.pipe.start()

    def stop(self):
        self._stop.set()
        if self.pipe:
            self.pipe.stop()
            self.pipe = None
