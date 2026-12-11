# -*- coding: utf-8 -*-
"""Browser interception and media task selection tests."""
import tempfile
from pathlib import Path

import pytest

from edm.browser import (BrowserRules, BrowserService, CaptureError,
                         PENDING_TTL_SECONDS)
from edm.config import Config
from edm.database import Database
from edm.engine import DownloadManager


@pytest.fixture(autouse=True)
def _isolated_secret_storage(tmp_path, monkeypatch):
    """强制走 DPAPI 不可用时的本地 AES 回退，密钥写入临时目录，避免污染 APPDATA。"""
    from edm import security
    monkeypatch.setenv("EDM_SECRET_KEY_PATH", str(tmp_path / ".secret.key"))

    def _unavailable(_data):
        raise security.SecretProtectionError("DPAPI unavailable in test")

    monkeypatch.setattr(security, "_dpapi_protect", _unavailable)


class FakeComponents:
    def __init__(self, ytdlp="", ffmpeg=""):
        self._ytdlp = ytdlp
        self._ffmpeg = ffmpeg
    def ytdlp_path(self):
        return self._ytdlp
    def ffmpeg_path(self):
        return self._ffmpeg


def _service(components=None):
    tmp = Path(tempfile.mkdtemp())
    db = Database(tmp / "b.db")
    cfg = Config(db)
    engine = DownloadManager(db, cfg)
    engine.data_dir = tmp / "data"
    return engine, BrowserService(engine, components or FakeComponents())


def test_browser_threshold_rules_and_wildcards():
    engine, service = _service()
    engine.config.set("browser_site_rules", {"*.example.com": "browser", "files.test": "edm"})
    engine.config.set("browser_type_rules", {"bin": "edm"})
    small = service.capture({"url": "https://files.test/a.bin", "size": 1024,
                             "page_url": "https://files.test/"})
    assert small["action"] == "browser" and small["reason"] == "small_file"
    unknown = service.capture({"url": "https://unknown.test/a.dat", "size": 0,
                               "page_url": "https://unknown.test/"})
    assert unknown["action"] == "confirm"
    site_wins = service.capture({"url": "https://cdn.example.com/a.bin", "size": 2000000,
                                 "page_url": "https://cdn.example.com/page"})
    assert site_wins["action"] == "browser" and site_wins["rule"]["scope"] == "site"
    type_rule = service.capture({"url": "https://files.test/a.bin", "size": 2000000,
                                 "page_url": "https://files.test/page"})
    assert type_rule["action"] == "accepted"
    assert type_rule["rule"]["scope"] == "site"  # site rule still wins
    type_only = service.capture({"url": "https://other.test/a.bin", "size": 2000000,
                                 "page_url": "https://other.test/page"})
    assert type_only["action"] == "accepted" and type_only["rule"]["scope"] == "type"


def test_browser_decision_is_idempotent_and_sanitized():
    engine, service = _service()
    started = []
    engine.events.on("download_started", started.append)
    result = service.capture({
        "capture_id": "cap-1", "url": "https://x.test/file.zip", "page_url": "https://x.test/",
        "filename": "../../bad/name.zip", "size": 5000000,
        "cookie": "session=secret", "request_headers": {"Authorization": "token", "Host": "x.test"},
    })
    assert result["action"] == "confirm"
    public = result["capture"]
    assert "secret" not in str(public)
    assert public["cookie_present"] is True
    assert public["request_header_names"] == ["Authorization"]
    accepted = service.decide({"capture_id": "cap-1", "accept": True})
    assert accepted["accepted"] is True
    again = service.decide({"capture_id": "cap-1", "accept": False})
    assert again["id"] == accepted["id"] and again["accepted"] is True
    task = engine.get_task(accepted["id"])
    assert task["filename"].endswith("name.zip")
    assert task["cookie"] == "session=secret"
    assert task["extra"]["request_headers"] == {"Authorization": "token"}
    assert service.pending() == []
    assert started[0]["id"] == accepted["id"]
    assert started[0]["filename"].endswith("name.zip")
    assert started[0]["source"] == "browser"


def test_browser_reject_remember_and_invalid_url():
    engine, service = _service()
    first = service.capture({"capture_id": "cap-2", "url": "https://site.test/a.bin",
                             "page_url": "https://site.test/", "size": 9999999,
                             "remember": True, "remember_scope": "site", "remember_key": "site.test"})
    assert first["action"] == "confirm"
    rejected = service.decide({"capture_id": "cap-2", "accept": False, "remember": True,
                               "remember_scope": "site", "remember_key": "site.test"})
    assert rejected["fallback_to_browser"] is True
    assert engine.config.get("browser_site_rules")["site.test"] == "browser"
    second = service.capture({"url": "https://site.test/next.bin", "page_url": "https://site.test/",
                              "size": 9999999})
    assert second["action"] == "browser" and second["rule"]["scope"] == "site"
    for bad in ("javascript:alert(1)", "file:///C:/x", "ftp://x/a"):
        with pytest.raises(CaptureError):
            service.capture({"url": bad, "size": 9999999})


def test_browser_capture_collapses_equivalent_pending_downloads():
    engine, service = _service()
    emitted = []
    engine.events.on("browser_capture", emitted.append)
    payload = {
        "url": "https://xmsky2-my.sharepoint.com/personal/xm_aoe_top/_layouts/15/download.aspx?e=1",
        "page_url": "https://pan.aoe.top/share/abc",
        "filename": "Release 2.8.3.zip",
        "size": 2149020,
    }

    first = service.capture({**payload, "capture_id": "dl-1"})
    duplicate = service.capture({**payload, "capture_id": "dl-2", "size": 0})

    assert first["action"] == duplicate["action"] == "confirm"
    assert duplicate["capture_id"] == "dl-1"
    assert duplicate["capture"]["capture_id"] == "dl-1"
    assert len(service.pending()) == 1
    assert len(emitted) == 1


def test_browser_capture_collapses_browser_uniquify_filename_variants():
    engine, service = _service()
    payload = {
        "url": "https://download.test/WorkBuddy.exe",
        "page_url": "https://www.workbuddy.cn/",
        "size": 5000000,
    }

    first = service.capture({**payload, "capture_id": "dl-1", "filename": "WorkBuddy.exe"})
    duplicate = service.capture({
        **payload,
        "capture_id": "dl-2",
        "filename": "WorkBuddy (1).exe",
    })

    assert first["action"] == duplicate["action"] == "confirm"
    assert duplicate["capture_id"] == "dl-1"
    assert len(service.pending()) == 1


def test_ask_capture_delegates_without_showing_main_window():
    engine, _ = _service()
    shown = []
    delegated = []
    service = BrowserService(
        engine,
        show_window=lambda: shown.append(True),
        show_capture=lambda capture: delegated.append(capture) or True,
    )

    result = service.capture({
        "capture_id": "dl-compact",
        "url": "https://download.test/tool.exe",
        "page_url": "https://download.test/page",
        "filename": "tool.exe",
        "size": 5_000_000,
    })

    assert result["action"] == "confirm"
    assert shown == []
    assert delegated[0]["capture_id"] == "dl-compact"
    assert service.pending()[0]["capture_id"] == "dl-compact"


def test_ask_capture_falls_back_to_main_window_when_compact_window_fails():
    engine, _ = _service()
    shown = []
    emitted = []
    engine.events.on("browser_capture", emitted.append)
    service = BrowserService(
        engine,
        show_window=lambda: shown.append(True),
        show_capture=lambda capture: False,
    )

    result = service.capture({
        "capture_id": "dl-fallback",
        "url": "https://download.test/tool.exe",
        "filename": "tool.exe",
        "size": 5_000_000,
    })

    assert result["action"] == "confirm"
    assert shown == [True]
    assert emitted[0]["capture"]["capture_id"] == "dl-fallback"


def test_browser_cancel_all_discards_queue_and_notifies_extension():
    engine, service = _service()
    cleared = []
    engine.events.on("browser_pending_cleared", cleared.append)
    service.capture({
        "capture_id": "dl-1",
        "url": "https://download.test/one.exe",
        "filename": "one.exe",
        "size": 5000000,
    })
    service.capture({
        "capture_id": "dl-2",
        "url": "https://download.test/two.exe",
        "filename": "two.exe",
        "size": 5000000,
    })

    result = service.cancel_all()

    assert result["count"] == 2
    assert set(result["capture_ids"]) == {"dl-1", "dl-2"}
    assert service.pending() == []
    assert cleared == [{"capture_ids": result["capture_ids"], "count": 2}]


def test_expired_pending_notifies_extension_for_browser_restore(monkeypatch):
    engine, service = _service()
    cleared = []
    engine.events.on("browser_pending_cleared", cleared.append)
    now = [1000.0]
    monkeypatch.setattr("edm.browser.time.time", lambda: now[0])

    service.capture({
        "capture_id": "dl-old",
        "url": "https://download.test/old.bin",
        "filename": "old.bin",
        "size": 5_000_000,
    })
    now[0] += PENDING_TTL_SECONDS + 1

    assert service.pending() == []
    assert cleared == [{
        "capture_ids": ["dl-old"],
        "count": 1,
        "reason": "expired",
    }]


def test_media_selection_requires_explicit_cookie_and_ffmpeg_for_dash():
    engine, service = _service(FakeComponents())
    hls = service.media_download({"url": "https://cdn.test/v.m3u8", "filename": "v.m3u8",
                                  "page_url": "https://cdn.test/page", "cookie": "secret=1"})
    assert hls["task_type"] == "hls"
    task = engine.get_task(hls["id"])
    assert task["cookie"] == ""  # cookie only crosses the boundary on an explicit click flag
    with pytest.raises(CaptureError):
        service.media_download({"url": "https://cdn.test/v.mpd", "filename": "v.mpd"})
    engine2, service2 = _service(FakeComponents(ffmpeg="C:/ffmpeg.exe"))
    dash = service2.media_download({"url": "https://cdn.test/v.mpd", "filename": "v.mpd",
                                    "explicit_cookie": True, "cookie": "secret=1"})
    assert dash["task_type"] == "dash"
    assert engine2.get_task(dash["id"])["cookie"] == "secret=1"
    engine3, service3 = _service(FakeComponents(ytdlp="C:/yt-dlp.exe", ffmpeg="C:/ffmpeg.exe"))
    yt = service3.media_download({"url": "https://video.test/watch", "page_url": "https://video.test/",
                                  "prefer_ytdlp": True, "quality": "1080p"})
    assert yt["task_type"] == "ytdlp"
    engine4, service4 = _service(FakeComponents(ytdlp="C:/yt-dlp.exe"))
    with pytest.raises(CaptureError, match="FFmpeg"):
        service4.media_download({"url": "https://video.test/watch", "page_url": "https://video.test/",
                                 "prefer_ytdlp": True})
