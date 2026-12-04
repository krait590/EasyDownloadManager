# -*- coding: utf-8 -*-
"""Native Messaging host end-to-end named-pipe round trip."""
import io
import json
import struct
import threading
import uuid

from edm.config import CHROME_EXTENSION_ORIGIN
from edm.ipc import AppPipeServer, IPCError
from edm.native_host import NativeMessagingHost


def _decode_one(blob):
    size = struct.unpack("<I", blob[:4])[0]
    return json.loads(blob[4:4 + size])


def test_native_host_round_trip_does_not_deadlock(monkeypatch):
    pipe_name = rf"\\.\pipe\EasyDownloadManager.test.{uuid.uuid4().hex}"
    monkeypatch.setenv("EDM_NATIVE_NO_LAUNCH", "1")

    def handler(request, _connection):
        return {
            "v": 1,
            "id": request["id"],
            "ok": True,
            "result": {"app": "EasyDownloadManager"},
        }

    server = AppPipeServer(handler, name=pipe_name)
    server.start()
    try:
        request = {"v": 1, "id": "hello-1", "type": "hello", "payload": {}}
        body = json.dumps(request, separators=(",", ":")).encode()
        output = io.BytesIO()
        host = NativeMessagingHost(
            io.BytesIO(struct.pack("<I", len(body)) + body),
            output,
            [CHROME_EXTENSION_ORIGIN],
            pipe_name=pipe_name,
        )
        result = {}

        thread = threading.Thread(
            target=lambda: result.setdefault("rc", host.run()), daemon=True)
        thread.start()
        thread.join(3)

        assert not thread.is_alive(), "Native Messaging host deadlocked on the named pipe"
        assert result["rc"] == 0
        response = _decode_one(output.getvalue())
        assert response["id"] == "hello-1"
        assert response["ok"] is True
        assert response["result"]["app"] == "EasyDownloadManager"
    finally:
        server.stop()


def test_probe_hello_does_not_launch_the_app_when_edm_is_not_running(monkeypatch):
    pipe_name = rf"\\.\pipe\EasyDownloadManager.missing.{uuid.uuid4().hex}"
    launched = []

    def refuse_launch():
        launched.append(True)
        raise IPCError("launch should not be attempted")

    monkeypatch.setattr("edm.native_host._launch_app", refuse_launch)
    request = {
        "v": 1,
        "id": "probe-1",
        "type": "hello",
        "payload": {"launch_if_missing": False},
    }
    body = json.dumps(request, separators=(",", ":")).encode()
    output = io.BytesIO()
    host = NativeMessagingHost(
        io.BytesIO(struct.pack("<I", len(body)) + body),
        output,
        [CHROME_EXTENSION_ORIGIN],
        pipe_name=pipe_name,
    )

    assert host.run() == 2
    assert launched == []
    event = _decode_one(output.getvalue())
    assert event["event"] == "host_unavailable"
