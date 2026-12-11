# -*- coding: utf-8 -*-
"""Compact browser capture window API tests."""
import tempfile
from pathlib import Path

import pytest

from edm.browser import BrowserService
from edm.config import Config
from edm.database import Database
from edm.engine import DownloadManager


@pytest.fixture(autouse=True)
def _isolated_secret_storage(tmp_path, monkeypatch):
    from edm import security
    monkeypatch.setenv("EDM_SECRET_KEY_PATH", str(tmp_path / ".secret.key"))

    def _unavailable(_data):
        raise security.SecretProtectionError("DPAPI unavailable in test")

    monkeypatch.setattr(security, "_dpapi_protect", _unavailable)


def _service():
    tmp = Path(tempfile.mkdtemp())
    db = Database(tmp / "b.db")
    cfg = Config(db)
    engine = DownloadManager(db, cfg)
    engine.data_dir = tmp / "data"
    return engine, BrowserService(engine)


def _capture(service, capture_id="cap-1", url="https://x.test/file.zip"):
    return service.capture({
        "capture_id": capture_id,
        "url": url,
        "page_url": "https://x.test/",
        "filename": Path(url).name,
        "size": 5_000_000,
        "cookie": "session=secret",
    })


def test_capture_window_state_excludes_credentials_and_counts_queue():
    from edm.capture_window import CaptureWindowAPI

    engine, service = _service()
    _capture(service, "cap-1")
    _capture(service, "cap-2", "https://x.test/other.bin")
    api = CaptureWindowAPI(service)

    state = api.capture_state()

    assert state["ok"] is True
    assert state["count"] == 2
    assert "session=secret" not in str(state)
    assert all(item["cookie_present"] for item in state["pending"])


def test_capture_window_all_scope_remembers_edm_direction():
    from edm.capture_window import CaptureWindowAPI

    engine, service = _service()
    _capture(service)
    api = CaptureWindowAPI(service)

    result = api.capture_decide({
        "capture_id": "cap-1",
        "accept": True,
        "remember_scope": "all",
    })

    assert result["ok"] is True
    assert result["default_mode"] == "edm"
    assert engine.config.get("browser_default_mode") == "edm"
    assert service.pending() == []


def test_capture_window_all_scope_remembers_browser_direction():
    from edm.capture_window import CaptureWindowAPI

    engine, service = _service()
    _capture(service)
    api = CaptureWindowAPI(service)

    result = api.capture_decide({
        "capture_id": "cap-1",
        "accept": False,
        "remember_scope": "all",
    })

    assert result["ok"] is True
    assert result["default_mode"] == "browser"
    assert engine.config.get("browser_default_mode") == "browser"


def test_capture_window_dismiss_returns_every_pending_download_to_browser():
    from edm.capture_window import CaptureWindowAPI

    engine, service = _service()
    _capture(service, "cap-1")
    _capture(service, "cap-2", "https://x.test/other.bin")
    decisions = []
    engine.events.on("browser_decision", decisions.append)
    finished = []
    api = CaptureWindowAPI(service, on_finish=finished.append)

    result = api.dismiss_pending()

    assert result["ok"] is True
    assert result["count"] == 2
    assert service.pending() == []
    assert {item["action"] for item in decisions} == {"browser"}
    assert finished == ["dismissed"]


def test_capture_window_finish_reports_completion_once():
    from edm.capture_window import CaptureWindowAPI

    engine, service = _service()
    _capture(service)
    finished = []
    api = CaptureWindowAPI(service, on_finish=finished.append)

    assert api.capture_finish()["ok"] is True
    assert api.capture_finish()["ok"] is True

    assert finished == ["completed"]
