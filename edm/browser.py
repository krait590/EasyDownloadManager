# -*- coding: utf-8 -*-
"""Browser interception, confirmation, and media task creation."""
from __future__ import annotations

import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, Optional
from urllib.parse import unquote, urlsplit

from .models import DownloadTask
from .sniffer import kind_from_url

DEFAULT_MIN_BYTES = 1024 * 1024
MODES = {"ask", "edm", "browser"}
PENDING_TTL_SECONDS = 180
RESULT_TTL_SECONDS = 300
MAX_PENDING = 100
MAX_RESULTS = 200
_SENSITIVE_HEADERS_SKIP = {
    "host", "content-length", "connection", "transfer-encoding", "expect",
    "proxy-authorization", "upgrade", "te", "trailer",
}
_HEADER_NAME_RE = re.compile(r"^[A-Za-z0-9!#$%&'*+.^_`|~-]+$")
_UNSAFE_NAME_RE = re.compile(r'[\x00-\x1f<>:"/\\|?*]+')
_UNIQUIFY_SUFFIX_RE = re.compile(r"(?: \(\d+\))+(?=\.[^.]+$|$)")


class CaptureError(ValueError):
    pass


def _host(value: str) -> str:
    try:
        return (urlsplit(value or "").hostname or "").strip().lower().rstrip(".")
    except Exception:
        return ""


def _extension(filename: str, url: str = "") -> str:
    for value in (filename or "", urlsplit(url or "").path or ""):
        suffix = Path(unquote(value)).suffix.lower()
        if suffix:
            return suffix.lstrip(".")
    return ""


def _safe_filename(value: str, fallback: str = "download") -> str:
    name = Path(unquote(value or "")).name
    name = _UNSAFE_NAME_RE.sub("_", name).strip(" .")
    if not name or name in {".", ".."}:
        name = fallback
    return name[:180]


def _safe_url(value: str) -> str:
    value = (value or "").strip()
    if len(value) > 8192:
        raise CaptureError("URL is too long")
    try:
        parsed = urlsplit(value)
    except Exception as exc:
        raise CaptureError("Invalid URL") from exc
    if parsed.scheme.lower() not in {"http", "https"}:
        raise CaptureError("Only HTTP/HTTPS browser downloads are supported")
    if not parsed.hostname:
        raise CaptureError("URL has no host")
    return value


def _capture_identity(url: str, filename: str) -> tuple[str, str]:
    try:
        parsed = urlsplit(url)
        normalized_url = parsed._replace(fragment="").geturl()
    except Exception:
        normalized_url = str(url or "")
    stable_name = _UNIQUIFY_SUFFIX_RE.sub(
        "", Path(str(filename or "").strip()).name).strip().lower()
    return normalized_url, stable_name


def _safe_headers(raw: Any) -> Dict[str, str]:
    if not isinstance(raw, dict):
        return {}
    result: Dict[str, str] = {}
    for name, value in list(raw.items())[:40]:
        key = str(name or "").strip()
        text = str(value or "").strip()
        if not key or not text or len(key) > 80 or len(text) > 8192:
            continue
        if key.lower() in _SENSITIVE_HEADERS_SKIP or not _HEADER_NAME_RE.match(key):
            continue
        if key.startswith(":"):
            continue
        result[key] = text
    return result


class BrowserRules:
    """Site rules take precedence over file type rules."""

    def __init__(self, config):
        self.config = config

    @staticmethod
    def normalize_site(value: str) -> str:
        value = (value or "").strip().lower().rstrip(".")
        if value.startswith("."):
            value = "*" + value
        if not value.startswith("*."):
            value = _host(value) or value.split("/")[0]
        return value

    @staticmethod
    def normalize_type(value: str) -> str:
        value = (value or "").strip().lower()
        if "/" in value:
            return value.split(";")[0]
        return value.lstrip(".").split("?", 1)[0]

    @staticmethod
    def _site_matches(rule: str, host: str) -> bool:
        rule = rule.lower().rstrip(".")
        if rule.startswith("*."):
            suffix = rule[1:]
            return host.endswith(suffix) and host != suffix.lstrip(".")
        return host == rule

    def _sites(self) -> Dict[str, str]:
        raw = self.config.get("browser_site_rules", {}) or {}
        rows: Dict[str, str] = {}
        if isinstance(raw, dict):
            for key, value in raw.items():
                mode = value.get("mode") if isinstance(value, dict) else value
                if str(mode).lower() in MODES:
                    rows[self.normalize_site(str(key))] = str(mode).lower()
        return {k: v for k, v in rows.items() if k}

    def _types(self) -> Dict[str, str]:
        raw = self.config.get("browser_type_rules", {}) or {}
        rows: Dict[str, str] = {}
        if isinstance(raw, dict):
            for key, value in raw.items():
                mode = value.get("mode") if isinstance(value, dict) else value
                if str(mode).lower() in MODES:
                    rows[self.normalize_type(str(key))] = str(mode).lower()
        return {k: v for k, v in rows.items() if k}

    def decision(self, page_url: str, url: str, filename: str, mime: str) -> dict:
        host = _host(page_url) or _host(url)
        ext = _extension(filename, url)
        mime_key = (mime or "").split(";", 1)[0].strip().lower()
        for rule, mode in self._sites().items():
            if self._site_matches(rule, host):
                return {"mode": mode, "scope": "site", "key": host, "learn_key": rule}
        types = self._types()
        for key in (ext, mime_key):
            if key and key in types:
                return {"mode": types[key], "scope": "type", "key": key, "learn_key": key}
        default = str(self.config.get("browser_default_mode", "ask") or "ask").lower()
        if default not in MODES:
            default = "ask"
        return {"mode": default, "scope": "default", "key": "", "learn_key": ""}

    def remember(self, scope: str, key: str, mode: str) -> bool:
        mode = str(mode or "").lower()
        if mode not in MODES or scope not in {"site", "type"}:
            return False
        if scope == "site":
            site = self.normalize_site(key)
            if not site:
                return False
            rules = self._sites()
            rules[site] = mode
            self.config.set("browser_site_rules", rules)
        else:
            typ = self.normalize_type(key)
            if not typ:
                return False
            rules = self._types()
            rules[typ] = mode
            self.config.set("browser_type_rules", rules)
        return True

    def forget(self, scope: str, key: str) -> bool:
        if scope not in {"site", "type"}:
            return False
        if scope == "site":
            rules = self._sites()
            name = self.normalize_site(key)
            removed = bool(rules.pop(name, None))
            self.config.set("browser_site_rules", rules)
            return removed
        rules = self._types()
        name = self.normalize_type(key)
        removed = bool(rules.pop(name, None))
        self.config.set("browser_type_rules", rules)
        return removed

    def public(self) -> dict:
        return {
            "default": str(self.config.get("browser_default_mode", "ask") or "ask"),
            "site_rules": self._sites(),
            "type_rules": self._types(),
            "min_bytes": int(self.config.get("browser_intercept_min_bytes", DEFAULT_MIN_BYTES) or 0),
        }


class BrowserService:
    def __init__(self, engine, components=None,
                 show_window: Optional[Callable[[], Any]] = None,
                 show_capture: Optional[Callable[[dict], bool]] = None,
                 broadcast: Optional[Callable[[str, dict], Any]] = None):
        self.engine = engine
        self.components = components
        self.rules = BrowserRules(engine.config)
        self._lock = threading.RLock()
        self._pending: Dict[str, dict] = {}
        self._results: Dict[str, dict] = {}
        self._show = show_window
        self._show_capture = show_capture
        self._broadcast = broadcast

    def _emit(self, event: str, payload: dict):
        try:
            self.engine.events.emit(event, dict(payload or {}))
        except Exception:
            pass
        if self._broadcast:
            try:
                self._broadcast(event, payload)
            except Exception:
                pass

    def _show_app(self):
        if self._show:
            try:
                self._show()
            except Exception:
                pass

    def _present_capture(self, capture: dict) -> bool:
        if not self._show_capture:
            return False
        try:
            return bool(self._show_capture(dict(capture or {})))
        except Exception:
            return False

    def _remember(self, payload: dict, mode: str) -> bool:
        scope = str(payload.get("remember_scope") or "").strip().lower()
        if scope not in {"site", "type"}:
            return False
        key = str(payload.get("remember_key") or "").strip()
        if not key:
            key = str(payload.get("remember_value") or "").strip()
        if not key:
            page_url = str(payload.get("page_url") or payload.get("url") or "")
            key = _host(page_url) if scope == "site" else _extension(str(payload.get("filename") or ""), page_url)
        changed = self.rules.remember(scope, key, mode)
        if changed:
            self.engine.events.emit("config_changed")
            self._emit("browser_rules_changed", self.rules.public())
        return changed

    def _prune(self) -> list[str]:
        now = time.time()
        expired = [k for k, v in self._pending.items()
                   if now - float(v.get("created_at") or 0) > PENDING_TTL_SECONDS]
        for key in expired:
            self._pending.pop(key, None)
            self._results[key] = {
                "action": "browser",
                "capture_id": key,
                "accepted": False,
                "fallback_to_browser": True,
                "reason": "expired",
                "created_at": now,
            }
        for key in [k for k, v in self._results.items()
                    if now - float(v.get("created_at") or 0) > RESULT_TTL_SECONDS]:
            self._results.pop(key, None)
        while len(self._pending) > MAX_PENDING:
            oldest = min(self._pending, key=lambda k: self._pending[k].get("created_at", 0))
            self._pending.pop(oldest, None)
        while len(self._results) > MAX_RESULTS:
            oldest = min(self._results, key=lambda k: self._results[k].get("created_at", 0))
            self._results.pop(oldest, None)
        return expired

    def _prune_expired(self):
        with self._lock:
            expired = self._prune()
        if expired:
            self._emit("browser_pending_cleared", {
                "capture_ids": expired,
                "count": len(expired),
                "reason": "expired",
            })

    def capture(self, payload: Optional[dict] = None) -> dict:
        data = dict(payload or {})
        self._prune_expired()
        if not bool(self.engine.config.get("browser_integration_enabled", True)):
            return {"action": "browser", "reason": "integration_disabled"}
        try:
            url = _safe_url(str(data.get("url") or ""))
            page_url = str(data.get("page_url") or data.get("referer") or "")
            if page_url:
                page_url = _safe_url(page_url)
            filename = _safe_filename(str(data.get("filename") or ""), "download")
            size = int(data.get("size") or 0)
            mime = str(data.get("mime") or "")[:200]
            capture_id = str(data.get("capture_id") or data.get("download_id") or uuid.uuid4().hex)[:128]
        except (TypeError, ValueError, CaptureError) as exc:
            raise CaptureError(str(exc)) from exc
        if bool(data.get("self_origin")):
            return {"action": "browser", "reason": "extension_request"}
        identity = _capture_identity(url, filename)
        with self._lock:
            if capture_id in self._results:
                return dict(self._results[capture_id])
            if capture_id in self._pending:
                return {"action": "confirm", "capture": self._public_pending(self._pending[capture_id]),
                        "capture_id": capture_id}
            for pending_id, pending in self._pending.items():
                if _capture_identity(
                        pending.get("url", ""), pending.get("filename", "")) == identity:
                    return {
                        "action": "confirm",
                        "capture": self._public_pending(pending),
                        "capture_id": pending_id,
                        "deduplicated": True,
                    }
        threshold = max(0, int(self.engine.config.get("browser_intercept_min_bytes", DEFAULT_MIN_BYTES) or 0))
        if size > 0 and size < threshold and not data.get("force"):
            return {"action": "browser", "reason": "small_file", "capture_id": capture_id}
        rule = self.rules.decision(page_url, url, filename, mime)
        if bool(data.get("bypass_once")):
            rule["mode"] = "ask"
        if rule["mode"] == "browser":
            return {"action": "browser", "reason": "rule", "rule": rule, "capture_id": capture_id}
        if rule["mode"] == "edm":
            task_id = self._create_task(data, url, page_url, filename, capture_id)
            return {"action": "accepted", "id": task_id, "capture_id": capture_id, "rule": rule}
        pending = {
            "capture_id": capture_id,
            "url": url,
            "page_url": page_url,
            "referer": str(data.get("referer") or page_url or "")[:8192],
            "filename": filename,
            "size": max(0, size),
            "mime": mime,
            "tab_id": int(data.get("tab_id") or -1),
            "browser_download_id": data.get("browser_download_id"),
            "user_agent": str(data.get("user_agent") or "")[:2048],
            "cookie": str(data.get("cookie") or "")[:32768],
            "request_headers": _safe_headers(data.get("request_headers")),
            "to_vault": bool(data.get("to_vault")),
            "rule": rule,
            "created_at": time.time(),
        }
        with self._lock:
            self._prune()
            self._pending[capture_id] = pending
        public = self._public_pending(pending)
        if not self._present_capture(public):
            self._show_app()
            self._emit("browser_capture", {"capture": public})
        return {"action": "confirm", "capture": public, "capture_id": capture_id}

    def _create_task(self, data: dict, url: str, page_url: str, filename: str,
                     capture_id: str) -> str:
        save_path = str(data.get("save_path") or "").strip() or self.engine.save_dir_for(filename)
        task = DownloadTask(
            url=url, filename=filename, save_path=save_path,
            threads=int(data.get("threads") or self.engine.config.get("default_threads", 8)),
            referer=str(data.get("referer") or page_url or "")[:8192],
            cookie=str(data.get("cookie") or "")[:32768],
            user_agent=str(data.get("user_agent") or self.engine.config.get("user_agent", ""))[:2048],
            to_vault=bool(data.get("to_vault")),
            vault_level=str(self.engine.config.get("vault_level", "aes128")),
            media_quality=str(data.get("quality") or self.engine.config.get("media_default_quality", "auto")),
            source="browser", engine="auto",
            extra={
                "browser_capture_id": capture_id,
                "browser_tab_id": int(data.get("tab_id") or -1),
                "browser_page_url": page_url,
                "browser_download_id": data.get("browser_download_id"),
                "browser_mime": str(data.get("mime") or "")[:200],
                "request_headers": _safe_headers(data.get("request_headers")),
            },
        )
        if bool(data.get("to_vault")):
            task.engine = "internal"
        task_id = self.engine.add_task(task)
        row = self.engine.get_task(task_id) or {}
        if not (row.get("to_vault") or row.get("stealth")):
            self._emit("download_started", {
                "id": task_id,
                "ids": [task_id],
                "count": 1,
                "filename": row.get("filename") or filename,
                "source": "browser",
            })
        return task_id

    def decide(self, payload: Optional[dict] = None) -> dict:
        data = dict(payload or {})
        self._prune_expired()
        capture_id = str(data.get("capture_id") or "").strip()
        if not capture_id:
            raise CaptureError("Missing capture_id")
        with self._lock:
            if capture_id in self._results:
                return dict(self._results[capture_id])
            pending = self._pending.get(capture_id)
            if not pending:
                raise CaptureError("Download confirmation has expired")
            if not bool(data.get("accept")):
                if bool(data.get("remember")):
                    self._remember({**pending, **data}, "browser")
                result = {"action": "browser", "capture_id": capture_id,
                          "accepted": False, "fallback_to_browser": True}
                self._results[capture_id] = {**result, "created_at": time.time()}
                self._pending.pop(capture_id, None)
                self._emit("browser_decision", {"capture_id": capture_id, "action": "browser"})
                return result
            if bool(data.get("remember")):
                self._remember({**pending, **data}, "edm")
            merged = {**pending, **{k: v for k, v in data.items() if v not in (None, "")}}
            task_id = self._create_task(
                merged, pending["url"], pending["page_url"],
                _safe_filename(str(data.get("filename") or pending["filename"]), "download"),
                capture_id)
            result = {"action": "accepted", "capture_id": capture_id, "accepted": True,
                      "fallback_to_browser": False, "id": task_id}
            self._results[capture_id] = {**result, "created_at": time.time()}
            self._pending.pop(capture_id, None)
            self._emit("browser_decision", {"capture_id": capture_id, "action": "accepted", "id": task_id})
            return result

    def pending(self) -> list[dict]:
        self._prune_expired()
        with self._lock:
            rows = sorted(self._pending.values(), key=lambda x: x.get("created_at", 0), reverse=True)
            return [self._public_pending(x) for x in rows]

    def return_all_pending(self) -> dict:
        """Atomically hand every pending capture back to the browser."""
        self._prune_expired()
        with self._lock:
            capture_ids = list(self._pending)
            now = time.time()
            for capture_id in capture_ids:
                self._results[capture_id] = {
                    "action": "browser",
                    "capture_id": capture_id,
                    "accepted": False,
                    "fallback_to_browser": True,
                    "reason": "window_dismissed",
                    "created_at": now,
                }
            self._pending.clear()
        for capture_id in capture_ids:
            self._emit("browser_decision", {"capture_id": capture_id, "action": "browser"})
        return {"capture_ids": capture_ids, "count": len(capture_ids)}

    def cancel_all(self) -> dict:
        """Discard every confirmation without restarting the captured downloads."""
        self._prune_expired()
        with self._lock:
            capture_ids = list(self._pending)
            now = time.time()
            for capture_id in capture_ids:
                self._results[capture_id] = {
                    "action": "browser",
                    "capture_id": capture_id,
                    "accepted": False,
                    "fallback_to_browser": False,
                    "reason": "pending_cleared",
                    "created_at": now,
                }
            self._pending.clear()
        result = {"capture_ids": capture_ids, "count": len(capture_ids)}
        self._emit("browser_pending_cleared", result)
        return result

    def pending_one(self, capture_id: str) -> Optional[dict]:
        self._prune_expired()
        with self._lock:
            item = self._pending.get(capture_id)
            return self._public_pending(item) if item else None

    @staticmethod
    def _public_pending(value: dict) -> dict:
        safe = {k: v for k, v in value.items() if k not in {"cookie", "request_headers"}}
        safe["cookie_present"] = bool(value.get("cookie"))
        safe["request_header_names"] = sorted((value.get("request_headers") or {}).keys())
        safe["host"] = _host(value.get("page_url") or value.get("url"))
        safe["extension"] = _extension(value.get("filename") or "", value.get("url") or "")
        return safe

    def media_download(self, payload: Optional[dict] = None) -> dict:
        data = dict(payload or {})
        url = _safe_url(str(data.get("url") or ""))
        page_url = str(data.get("page_url") or data.get("referer") or "")
        if page_url:
            page_url = _safe_url(page_url)
        mime = str(data.get("mime") or "")[:200]
        filename = _safe_filename(str(data.get("filename") or ""), "media")
        kind = str(data.get("kind") or "").lower() or kind_from_url(url, mime) or "file"
        if kind == "stream":
            kind = "dash" if urlsplit(url).path.lower().endswith(".mpd") else "hls"
        prefer_ytdlp = bool(page_url) or bool(data.get("prefer_ytdlp")) or bool(data.get("page_title"))
        ytdlp = self.components.ytdlp_path() if self.components and hasattr(self.components, "ytdlp_path") else ""
        ffmpeg = self.components.ffmpeg_path() if self.components and hasattr(self.components, "ffmpeg_path") else ""
        if ytdlp and prefer_ytdlp and not ffmpeg:
            raise CaptureError("yt-dlp output requires FFmpeg; install it from the Browser Integration page")
        if ytdlp and prefer_ytdlp:
            task_type = "ytdlp"
            filename = Path(filename).stem + (".mp3" if kind == "audio" else ".mp4")
        elif kind == "dash" or urlsplit(url).path.lower().endswith(".mpd"):
            task_type = "dash"
            if not ffmpeg:
                raise CaptureError("DASH output requires FFmpeg; install it from the Browser Integration page")
            filename = Path(filename).stem + ".mp4"
        elif kind == "hls" or urlsplit(url).path.lower().endswith(".m3u8"):
            task_type = "hls"
            filename = Path(filename).stem + (".m4a" if kind == "audio" else ".mp4")
        elif kind == "audio" and ytdlp:
            task_type = "ytdlp"
            filename = Path(filename).stem + ".mp3"
        else:
            task_type = "file"
        save_path = str(data.get("save_path") or "").strip() or self.engine.save_dir_for(filename)
        subtitles = data.get("subtitles")
        if subtitles is None:
            subtitles = bool(self.engine.config.get("media_download_subtitles", False))
        task = DownloadTask(
            url=url, filename=filename, save_path=save_path,
            threads=int(data.get("threads") or self.engine.config.get("default_threads", 8)),
            referer=str(data.get("referer") or page_url or "")[:8192],
            cookie=str(data.get("cookie") or "")[:32768] if data.get("explicit_cookie") else "",
            user_agent=str(data.get("user_agent") or self.engine.config.get("user_agent", ""))[:2048],
            to_vault=bool(data.get("to_vault")),
            vault_level=str(self.engine.config.get("vault_level", "aes128")),
            media_quality=str(data.get("quality") or self.engine.config.get("media_default_quality", "auto")),
            source="browser",
            engine="internal" if (data.get("to_vault") or task_type in {"hls", "dash", "ytdlp"}) else "auto",
            extra={
                "browser_tab_id": int(data.get("tab_id") or -1),
                "browser_page_url": page_url,
                "browser_mime": mime,
                "media_kind": kind,
                "subtitles": bool(subtitles),
                "subtitles_mode": "download" if subtitles else "none",
                "subtitle_urls": list(data.get("subtitle_urls") or [])[:30],
                "audio_track": str(data.get("audio_track") or ""),
                "request_headers": _safe_headers(data.get("request_headers")),
            },
        )
        task.task_type = task_type
        task_id = self.engine.add_task(task)
        row = self.engine.get_task(task_id) or {}
        if not (row.get("to_vault") or row.get("stealth")):
            self._emit("download_started", {
                "id": task_id,
                "ids": [task_id],
                "count": 1,
                "filename": row.get("filename") or filename,
                "source": "browser",
            })
        return {"ok": True, "id": task_id, "task_type": task_type,
                "filename": filename, "subtitles": bool(subtitles)}
