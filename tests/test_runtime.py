# -*- coding: utf-8 -*-
"""Named pipe, single-instance, and browser host routing tests."""
import os
import tempfile
import uuid
from pathlib import Path

import pytest

from edm.config import Config
from edm.database import Database
from edm.engine import DownloadManager
from edm.ipc import AppPipeServer, MessageTooLarge, NamedPipeClient, SingleInstanceMutex
from edm.native_host import validate_request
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
