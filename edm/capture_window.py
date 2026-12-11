# -*- coding: utf-8 -*-
"""State API for the compact browser-capture confirmation window."""
from __future__ import annotations

import threading
from typing import Any, Callable, Optional


def format_download_started(payload: dict | None = None) -> tuple[str, str]:
    data = dict(payload or {})
    count = max(1, int(data.get("count") or 1))
    filename = str(data.get("filename") or "").strip()
    title = "已加入下载队列" if data.get("paused") else "下载已开始"
    return title, f"{count} 个文件" if count > 1 else filename


class CaptureWindowAPI:
    def __init__(self, service, on_finish: Optional[Callable[[str], Any]] = None,
                 initial_capture_id: str = ""):
        self.service = service
        self._on_finish = on_finish
        self._initial_capture_id = str(initial_capture_id or "").strip()
        self._finished = False
        self._finish_lock = threading.Lock()

    def capture_state(self) -> dict:
        try:
            pending = self.service.pending()
            return {
                "ok": True,
                "pending": pending,
                "count": len(pending),
                "initial_capture_id": self._initial_capture_id,
                "theme": str(self.service.engine.config.get("theme", "dark") or "dark"),
            }
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def capture_decide(self, payload: Optional[dict] = None) -> dict:
        data = dict(payload or {})
        capture_id = str(data.get("capture_id") or "").strip()
        if not capture_id:
            return {"ok": False, "error": "缺少待确认任务"}
        scope = str(data.get("remember_scope") or "").strip().lower()
        remember_all = scope == "all"
        clean = dict(data)
        clean["remember"] = bool(data.get("remember")) and not remember_all
        if remember_all:
            clean.pop("remember_scope", None)
            clean.pop("remember_key", None)
        try:
            result = self.service.decide(clean)
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

        default_mode = ""
        if remember_all:
            default_mode = "edm" if bool(data.get("accept")) else "browser"
            self.service.engine.config.set("browser_default_mode", default_mode)
            self.service.engine.events.emit("config_changed")
            self.service._emit("browser_rules_changed", self.service.rules.public())
        return {"ok": True, "result": result, "default_mode": default_mode}

    def capture_finish(self) -> dict:
        return self._finish("completed")

    def capture_close(self) -> dict:
        return self._dismiss_pending("dismissed")

    def capture_abort(self) -> dict:
        return self._dismiss_pending("dismissed")

    def dismiss_pending(self) -> dict:
        return self._dismiss_pending("dismissed")

    def _dismiss_pending(self, reason: str) -> dict:
        if self._finished:
            return {"ok": True, "already_finished": True}
        try:
            if hasattr(self.service, "return_all_pending"):
                result = self.service.return_all_pending()
                count = int(result.get("count") or 0)
            else:
                pending = self.service.pending()
                count = 0
                for item in pending:
                    capture_id = str((item or {}).get("capture_id") or "")
                    if not capture_id:
                        continue
                    self.service.decide({"capture_id": capture_id, "accept": False})
                    count += 1
                if self.service.pending():
                    return {"ok": False, "error": "仍有新的待确认下载，请重试关闭"}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
        self._finish(reason)
        return {"ok": True, "count": count}

    def _finish(self, reason: str) -> dict:
        with self._finish_lock:
            if self._finished:
                return {"ok": True, "already_finished": True}
            self._finished = True
        if self._on_finish:
            try:
                self._on_finish(reason)
            except Exception:
                pass
        return {"ok": True}


class CaptureWindowController:
    """Own at most one compact capture window and its pending queue."""

    def __init__(self, service, window_factory: Callable[[CaptureWindowAPI, dict], Any]):
        self.service = service
        self._window_factory = window_factory
        self._window = None
        self._api: Optional[CaptureWindowAPI] = None
        self._lock = threading.RLock()

    @property
    def has_window(self) -> bool:
        with self._lock:
            return self._window is not None

    def show_capture(self, capture: dict) -> bool:
        item = dict(capture or {})
        with self._lock:
            if self._window is not None and self._refresh_locked():
                return True
            self._window = None
            self._api = None
            api = CaptureWindowAPI(
                self.service,
                on_finish=self._on_window_finished,
                initial_capture_id=str(item.get("capture_id") or ""),
            )
            try:
                window = self._window_factory(api, item)
            except Exception:
                return False
            if window is None:
                return False
            self._window = window
            self._api = api
            self._bind_closed(window, api)
            return True

    def _refresh_locked(self) -> bool:
        window = self._window
        if window is None:
            return False
        try:
            window.evaluate_js(
                "window.EDM_CAPTURE_REFRESH && window.EDM_CAPTURE_REFRESH()")
            try:
                window.show()
            except Exception:
                pass
            return True
        except Exception:
            return False

    def _bind_closed(self, window, api: CaptureWindowAPI) -> None:
        try:
            window.events.closed += lambda: self._on_window_closed(api)
        except Exception:
            pass

    def _on_window_closed(self, api: CaptureWindowAPI) -> None:
        with self._lock:
            if self._api is not api:
                return
            self._window = None
            self._api = None
        api.dismiss_pending()

    def _on_window_finished(self, _reason: str) -> None:
        with self._lock:
            window = self._window
            self._window = None
            self._api = None
        if window is not None:
            try:
                window.destroy()
            except Exception:
                pass
        try:
            pending = self.service.pending()
            if pending:
                self.show_capture(pending[0])
        except Exception:
            pass
