# -*- coding: utf-8 -*-
"""Named pipe, single-instance, and browser host routing tests."""
import os
import tempfile
import uuid
from pathlib import Path

import pytest

from edm.config import APP_VERSION, Config
from edm.database import Database
from edm.engine import DownloadManager
from edm.ipc import AppPipeServer, MessageTooLarge, NamedPipeClient, SingleInstanceMutex
from edm.native_host import _launch_app, validate_request
from edm.runtime import DesktopRuntime

pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows named pipes only")


def test_single_instance_mutex_and_pipe_roundtrip():
    name = r"\\.\pipe\EasyDownloadManager.test-" + uuid.uuid4().hex
    mutex_name = r"Local\EasyDownloadManager.test-" + uuid.uuid4().hex
    first = SingleInstanceMutex(mutex_name)
    second = SingleInstanceMutex(mutex_name)
    assert first.acquire() is True
    try:
        assert second.acquire() is False
        tmp = Path(tempfile.mkdtemp())
        db = Database(tmp / "ipc.db")
        cfg = Config(db)
        engine = DownloadManager(db, cfg)
        runtime = DesktopRuntime(engine, lambda: None)
        runtime.pipe = AppPipeServer(runtime.handle, name=name)
        runtime.start()
        try:
            request = {"v": 1, "id": "hello-1", "type": "hello", "payload": {"文本": "测试"}}
            assert validate_request(request)["id"] == "hello-1"
            with NamedPipeClient.connect(name, timeout=3) as client:
                client.write_message(request)
                response = client.read_message()
            assert response["ok"] is True
            assert response["result"]["app"] == "EasyDownloadManager"
            capture = {
                "v": 1, "id": "cap-1", "type": "browser_capture",
                "payload": {"url": "https://example.com/file.bin", "page_url": "https://example.com/",
                            "filename": "file.bin", "size": 2 * 1024 * 1024,
                            "cookie": "secret=1", "request_headers": {"Authorization": "Bearer secret"}},
            }
            with NamedPipeClient.connect(name, timeout=3) as client:
                client.write_message(capture)
                response = client.read_message()
            assert response["ok"] is True and response["result"]["action"] == "confirm"
            public = response["result"]["capture"]
            assert "secret=1" not in str(public)
            assert public["cookie_present"] is True
            assert public["request_header_names"] == ["Authorization"]
            with NamedPipeClient.connect(name, timeout=3) as client:
                client.write_message({"v": 1, "id": "bad-1", "type": "run_shell", "payload": {}})
                response = client.read_message()
            assert response["ok"] is False and response["error"]["code"] == "unknown_command"
        finally:
            runtime.stop()
            engine.shutdown()
    finally:
        first.release()


def test_extension_handshake_exposes_real_connection_state():
    tmp = Path(tempfile.mkdtemp())
    db = Database(tmp / "runtime.db")
    cfg = Config(db)
    engine = DownloadManager(db, cfg)
    now = [1000.0]
    runtime = DesktopRuntime(engine, lambda: None, clock=lambda: now[0])
    try:
        hello = runtime._dispatch("hello", {
            "extension_version": APP_VERSION,
            "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                          "AppleWebKit/537.36 Chrome/158.0.0.0 Safari/537.36 "
                          "Edg/158.0.0.0",
        })
        assert hello["pending_capture_ids"] == []
        state = runtime.extension_status()
        assert state["connected"] is True
        assert state["version"] == APP_VERSION
        assert state["browser"] == "edge"
        assert state["version_match"] is True

        runtime.browser.capture({
            "capture_id": "cap-1",
            "url": "https://download.test/file.bin",
            "filename": "file.bin",
            "size": 5_000_000,
        })
        hello = runtime._dispatch("hello", {
            "extension_version": APP_VERSION,
            "user_agent": "Mozilla/5.0 Chrome/158.0.0.0 Safari/537.36 Edg/158.0.0.0",
        })
        assert hello["pending_capture_ids"] == ["cap-1"]

        now[0] += 301
        assert runtime.extension_status()["connected"] is False
    finally:
        engine.shutdown()


def test_open_extensions_page_launches_the_requested_browser(monkeypatch):
    from edm import runtime as runtime_mod

    launched = []
    monkeypatch.setattr(runtime_mod, "_browser_executable",
                        lambda browser: r"C:\Edge\msedge.exe")
    monkeypatch.setattr(runtime_mod.subprocess, "Popen",
                        lambda args, **kwargs: launched.append(args))

    result = runtime_mod.open_extensions_page("edge")

    assert result == {"ok": True, "browser": "edge", "url": "edge://extensions/"}
    assert launched == [[r"C:\Edge\msedge.exe", "edge://extensions/"]]


def test_open_extensions_page_reports_missing_browser(monkeypatch):
    from edm import runtime as runtime_mod

    monkeypatch.setattr(runtime_mod, "_browser_executable", lambda browser: "")
    result = runtime_mod.open_extensions_page("chrome")

    assert result["ok"] is False
    assert "Chrome" in result["error"]


def test_native_launch_starts_background_mode(monkeypatch):
    launched = []
    monkeypatch.delenv("EDM_NATIVE_NO_LAUNCH", raising=False)
    monkeypatch.setattr(
        "edm.native_host.subprocess.Popen",
        lambda args, **kwargs: launched.append(args),
    )

    _launch_app()

    assert launched
    assert launched[0][-1] == "--background"
