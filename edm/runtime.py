# -*- coding: utf-8 -*-
"""Desktop runtime wiring: browser service, local IPC, and Native Messaging dispatch."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional

from . import aria2
from .browser import BrowserRules, BrowserService, CaptureError, MODES
from .components import ComponentError, ComponentManager
from .config import (APP_VERSION, CHROME_EXTENSION_ORIGIN, EXTENSION_ID,
                     NATIVE_HOST_NAME, data_dir, ensure_extension_dir)
from .ipc import AppPipeServer
from .native_host import ProtocolError, response_error, response_ok, validate_request

EXTENSION_ONLINE_TTL_SECONDS = 180


def _browser_executable(browser: str) -> str:
    name = str(browser or "").strip().lower()
    is_edge = name in {"edge", "msedge", "microsoft-edge"}
    executable = "msedge.exe" if is_edge else "chrome.exe"
    application = (r"Microsoft\Edge\Application" if is_edge
                   else r"Google\Chrome\Application")
    roots = (
        os.environ.get("ProgramFiles(x86)"),
        os.environ.get("ProgramFiles"),
        os.environ.get("LOCALAPPDATA"),
    )
    for root in roots:
        if not root:
            continue
        candidate = Path(root) / application / executable
        if candidate.is_file():
            return str(candidate)
    found = shutil.which(executable)
    return str(found) if found else ""


def open_extensions_page(browser: str = "edge") -> dict:
    name = str(browser or "").strip().lower()
    target = "edge" if name in {"edge", "msedge", "microsoft-edge"} else "chrome"
    executable = _browser_executable(target)
    if not executable:
        label = "Microsoft Edge" if target == "edge" else "Google Chrome"
        return {"ok": False, "error": f"未找到 {label}"}
    url = f"{target}://extensions/"
    if os.name != "nt":
        return {"ok": False, "error": "扩展管理页仅支持 Windows"}
    subprocess.Popen([executable, url], close_fds=True)
    return {"ok": True, "browser": target, "url": url}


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


def build_native_host_manifest(executable) -> dict:
    return {
        "name": NATIVE_HOST_NAME,
        "description": "EasyDownloadManager browser bridge",
        "path": str(Path(executable).resolve()),
        "type": "stdio",
        "allowed_origins": [CHROME_EXTENSION_ORIGIN],
    }


def register_native_host(executable=None) -> Optional[Path]:
    """Repair the per-user Chrome/Edge native-host registration when needed."""
    if os.name != "nt":
        return None
    if executable is None:
        if not getattr(sys, "frozen", False):
            return None
        executable = sys.executable
    exe = Path(executable).resolve()
    if not exe.is_file():
        raise FileNotFoundError(str(exe))

    manifest_path = data_dir() / "native-host" / f"{NATIVE_HOST_NAME}.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_text = json.dumps(
        build_native_host_manifest(exe), ensure_ascii=False, indent=2) + "\n"
    if not manifest_path.is_file() or manifest_path.read_text(
            encoding="utf-8") != manifest_text:
        manifest_path.write_text(manifest_text, encoding="utf-8")

    import winreg
    key_paths = (
        rf"Software\Google\Chrome\NativeMessagingHosts\{NATIVE_HOST_NAME}",
        rf"Software\Microsoft\Edge\NativeMessagingHosts\{NATIVE_HOST_NAME}",
    )
    for key_path in key_paths:
        with winreg.CreateKeyEx(
                winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_WRITE) as key:
            winreg.SetValueEx(key, "", 0, winreg.REG_SZ, str(manifest_path))
    return manifest_path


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
    def __init__(self, engine, window_getter: Callable[[], Any], api=None, clock=None,
                 show_capture: Optional[Callable[[dict], bool]] = None):
        self.engine = engine
        self.window_getter = window_getter
        self.api = api
        self.components: ComponentManager = engine.components
        self.pipe: Optional[AppPipeServer] = None
        self._stop = threading.Event()
        self._clock = clock or time.monotonic
        self._extension_seen_at = 0.0
        self._extension_last_seen = 0.0
        self._extension_version = ""
        self._extension_browser = ""
        self._extension_user_agent = ""
        self.host_registration_error = ""
        self.browser = BrowserService(
            engine, self.components, show_window=self.show_window,
            show_capture=show_capture, broadcast=self.broadcast)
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

    def _record_extension_hello(self, payload: dict):
        text = payload if isinstance(payload, dict) else {}
        version = str(text.get("extension_version") or text.get("version") or "").strip()[:40]
        user_agent = str(text.get("user_agent") or "")[:512]
        if "Edg/" in user_agent:
            browser = "edge"
        elif "Chrome/" in user_agent:
            browser = "chrome"
        else:
            browser = ""
        self._extension_seen_at = self._clock()
        self._extension_last_seen = time.time()
        self._extension_version = version
        self._extension_browser = browser
        self._extension_user_agent = user_agent

    def extension_status(self) -> dict:
        connected = bool(self._extension_seen_at) and (
            self._clock() - self._extension_seen_at <= EXTENSION_ONLINE_TTL_SECONDS)
        version = self._extension_version
        return {
            "connected": connected,
            "version": version,
            "browser": self._extension_browser,
            "last_seen": self._extension_last_seen if self._extension_seen_at else 0,
            "version_match": bool(version) and version == APP_VERSION,
        }

    def browser_status(self) -> dict:
        try:
            extension_dir = str(ensure_extension_dir())
        except Exception:
            extension_dir = ""
        aria = aria2.health(self.engine.config)
        aria["running"] = bool(self.engine.aria2.proc and self.engine.aria2.proc.poll() is None)
        extension = self.extension_status()
        return {
            "extension_id": EXTENSION_ID,
            "origin": CHROME_EXTENSION_ORIGIN,
            "extension_dir": extension_dir,
            "native_host": NATIVE_HOST_NAME,
            "host_chrome": native_host_registered("chrome"),
            "host_edge": native_host_registered("edge"),
            "host_registration_error": self.host_registration_error,
            "pipe_running": bool(self.pipe and self.pipe.running),
            "integration_enabled": bool(self.engine.config.get("browser_integration_enabled", True)),
            "extension_connected": extension["connected"],
            "extension_version": extension["version"],
            "extension_browser": extension["browser"],
            "extension_last_seen": extension["last_seen"],
            "extension_version_match": extension["version_match"],
            "rules": BrowserRules(self.engine.config).public(),
            "pending": len(self.browser.pending()),
            "aria2": aria,
            "components": self.components.status(),
            "version": APP_VERSION,
        }

    def _dispatch(self, kind: str, payload: dict) -> Any:
        if kind == "hello":
            self._record_extension_hello(payload)
            pending_ids = [str(item.get("capture_id")) for item in self.browser.pending()
                           if item.get("capture_id")]
            return {"app": "EasyDownloadManager", "version": APP_VERSION,
                    "app_version": APP_VERSION,
                    "host": NATIVE_HOST_NAME, "origin": CHROME_EXTENSION_ORIGIN,
                    "browser_integration": bool(self.engine.config.get("browser_integration_enabled", True)),
                    "aria2_available": bool(self.engine.aria2.available),
                    "pending_capture_ids": pending_ids}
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
        errors = []
        try:
            ensure_extension_dir()
        except Exception as exc:
            errors.append(f"扩展目录同步失败: {exc}")
        try:
            register_native_host()
        except Exception as exc:
            errors.append(f"Native Messaging 注册失败: {exc}")
        self.host_registration_error = "; ".join(errors)

    def stop(self):
        self._stop.set()
        if self.pipe:
            self.pipe.stop()
            self.pipe = None
