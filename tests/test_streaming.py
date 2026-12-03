# -*- coding: utf-8 -*-
"""HLS and DASH parser/download integration tests."""
import http.server
import io
import os
import socketserver
import tempfile
import threading
from pathlib import Path

import pytest

from edm.httpclient import DownloadError

MASTER = """#EXTM3U
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="aud",NAME="Chinese",LANGUAGE="zh",DEFAULT=YES,URI="audio.m3u8"
#EXT-X-MEDIA:TYPE=SUBTITLES,GROUP-ID="subs",NAME="Chinese",LANGUAGE="zh",DEFAULT=NO,URI="subs.m3u8"
#EXT-X-STREAM-INF:BANDWIDTH=800000,RESOLUTION=1280x720,SUBTITLES="subs"
high.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=300000,RESOLUTION=640x360
low.m3u8
"""

MPD = """<?xml version="1.0"?>
<MPD xmlns="urn:mpeg:dash:schema:mpd:2011" type="static" mediaPresentationDuration="PT4S">
  <Period>
    <AdaptationSet contentType="video" mimeType="video/mp4">
      <Representation id="v" bandwidth="2000000" width="1920" height="1080">
        <SegmentTemplate timescale="1" duration="2" startNumber="1"
          initialization="$RepresentationID$/init.mp4" media="$RepresentationID$/$Number$.m4s"/>
      </Representation>
    </AdaptationSet>
    <AdaptationSet contentType="audio" mimeType="audio/mp4" lang="zh">
      <Representation id="a" bandwidth="128000">
        <SegmentTemplate timescale="1" duration="2" initialization="$RepresentationID$/init.mp4"
          media="$RepresentationID$/$Number$.m4s"/>
      </Representation>
    </AdaptationSet>
    <AdaptationSet contentType="text" mimeType="text/vtt" lang="zh">
      <Representation id="s" bandwidth="1000">
        <SegmentTemplate media="$RepresentationID$/$Number$.vtt" startNumber="1" duration="2" timescale="1"/>
      </Representation>
    </AdaptationSet>
  </Period>
</MPD>
"""


class Handler(http.server.BaseHTTPRequestHandler):
    routes = {}

    def log_message(self, *args):
        pass

    def do_GET(self):
        body = self.routes.get(self.path)
        if body is None:
            self.send_response(404)
            self.end_headers()
            return
        if isinstance(body, str):
            body = body.encode("utf-8")
        start = 0
        end = len(body) - 1
        status = 200
        value = self.headers.get("Range", "")
        if value.startswith("bytes="):
            try:
                first, last = value[6:].split("-", 1)
                start = int(first)
                end = min(len(body) - 1, int(last or end))
                status = 206
            except ValueError:
                self.send_response(416)
                self.end_headers()
                return
        payload = body[start:end + 1]
        self.send_response(status)
        self.send_header("Content-Length", str(len(payload)))
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{len(body)}")
        self.end_headers()
        self.wfile.write(payload)


@pytest.fixture()
def server():
    routes = dict(Handler.routes)
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler)
    Handler.routes = routes
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}", Handler.routes
    finally:
        server.shutdown()
        server.server_close()


def encrypt_segment(data: bytes, key: bytes, iv: bytes) -> bytes:
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    padding = 16 - (len(data) % 16)
    padded = data + bytes([padding]) * padding
    encryptor = Cipher(algorithms.AES(key), modes.CBC(iv)).encryptor()
    return encryptor.update(padded) + encryptor.finalize()


def test_hls_aes_map_byterange_and_variant_selection(server):
    base, routes = server
    init = b"INITDATA"
    first = b"first-segment-" * 2
    second = b"second-segment" * 2
    key = bytes(range(16))
    iv = bytes(range(16, 32))
    encrypted_first = encrypt_segment(first, key, iv)
    encrypted_second = encrypt_segment(second, key, iv)
    pack = init + encrypted_first + encrypted_second
    media = (f"#EXTM3U\n#EXT-X-VERSION:7\n#EXT-X-TARGETDURATION:2\n"
             f"#EXT-X-MEDIA-SEQUENCE:2\n#EXT-X-MAP:URI=\"init.bin\"\n"
             f"#EXT-X-KEY:METHOD=AES-128,URI=\"key.bin\",IV=0x{iv.hex()}\n"
             f"#EXTINF:2,\n#EXT-X-BYTERANGE:{len(encrypted_first)}@{len(init)}\npack.bin\n"
             f"#EXTINF:2,\n#EXT-X-BYTERANGE:{len(encrypted_second)}\npack.bin\n#EXT-X-ENDLIST\n")
    routes.update({
        "/master.m3u8": MASTER,
        "/high.m3u8": media,
        "/low.m3u8": media.replace("pack.bin", "missing.bin"),
        "/audio.m3u8": media.replace("pack.bin", "missing.bin"),
        "/subs.m3u8": "#EXTM3U\n#EXTINF:2,\nsub.vtt\n#EXT-X-ENDLIST\n",
        "/pack.bin": pack,
        "/init.bin": init,
        "/key.bin": key,
    })
    from edm.hls import download_hls
    output = Path(tempfile.mkdtemp()) / "movie.mp4"
    result = download_hls(base + "/master.m3u8", output, quality="1080p", subtitles=False,
                          timeout=10, ffmpeg_path="")
    assert result.suffix == ".mp4"
    assert result.read_bytes() == init + first + second


def test_hls_rejects_live_and_drm(server):
    base, routes = server
    routes.update({
        "/live.m3u8": "#EXTM3U\n#EXTINF:2,\na.ts\n",
        "/drm.m3u8": ("#EXTM3U\n#EXT-X-KEY:METHOD=SAMPLE-AES,URI=\"key\"\n"
                      "#EXTINF:2,\na.ts\n#EXT-X-ENDLIST\n"),
    })
    from edm.hls import download_hls
    output = Path(tempfile.mkdtemp()) / "x"
    with pytest.raises(DownloadError, match="live"):
        download_hls(base + "/live.m3u8", output, timeout=10, ffmpeg_path="")
    with pytest.raises(DownloadError, match="not supported"):
        download_hls(base + "/drm.m3u8", output, timeout=10, ffmpeg_path="")


def test_hls_requires_ffmpeg_for_separate_audio(server):
    base, routes = server
    routes.update({
        "/master.m3u8": MASTER.replace('RESOLUTION=1280x720', 'RESOLUTION=1280x720,AUDIO="aud"'),
        "/high.m3u8": ("#EXTM3U\n#EXTINF:2,\na.ts\n#EXT-X-ENDLIST\n"),
        "/audio.m3u8": ("#EXTM3U\n#EXTINF:2,\na.aac\n#EXT-X-ENDLIST\n"),
    })
    from edm.hls import download_hls
    with pytest.raises(DownloadError, match="FFmpeg"):
        download_hls(base + "/master.m3u8", Path(tempfile.mkdtemp()) / "x",
                     timeout=10, ffmpeg_path="")


def test_hls_separate_audio_and_subtitles_merge(server, monkeypatch):
    base, routes = server
    routes.update({
        "/master.m3u8": MASTER.replace('RESOLUTION=1280x720', 'RESOLUTION=1280x720,AUDIO="aud"'),
        "/high.m3u8": ("#EXTM3U\n#EXTINF:2,\nv1.ts\n#EXTINF:2,\nv2.ts\n#EXT-X-ENDLIST\n"),
        "/audio.m3u8": ("#EXTM3U\n#EXTINF:2,\na1.aac\n#EXTINF:2,\na2.aac\n#EXT-X-ENDLIST\n"),
        "/subs.m3u8": ("#EXTM3U\n#EXTINF:2,\nzh.vtt\n#EXT-X-ENDLIST\n"),
        "/v1.ts": b"VIDEO1", "/v2.ts": b"VIDEO2",
        "/a1.aac": b"AUDIO1", "/a2.aac": b"AUDIO2",
        "/zh.vtt": "WEBVTT\n\n00:00.000 --> 00:02.000\nhello\n",
    })
    import edm.hls as hls

    def fake_mux(ffmpeg, video, audio, output):
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(video.read_bytes() + audio.read_bytes())
        return output

    monkeypatch.setattr(hls, "_mux", fake_mux)
    output = Path(tempfile.mkdtemp()) / "movie.mp4"
    result = hls.download_hls(base + "/master.m3u8", output, timeout=10,
                              ffmpeg_path="fake-ffmpeg", subtitles=True)
    assert result.read_bytes() == b"VIDEO1VIDEO2AUDIO1AUDIO2"
    assert any(path.suffix == ".vtt" for path in output.parent.iterdir())


def test_dash_parser_and_rejections():
    from edm.dash import parse_mpd
    plan = parse_mpd(MPD, "https://cdn.test/dash/manifest.mpd", subtitles=True)
    assert plan.video and plan.video.height == 1080
    assert [segment.url for segment in plan.video.segments] == [
        "https://cdn.test/dash/v/1.m4s", "https://cdn.test/dash/v/2.m4s"]
    assert plan.audio and plan.audio.language == "zh"
    assert plan.subtitles and len(plan.subtitles) == 1
    with pytest.raises(DownloadError, match="dynamic"):
        parse_mpd(MPD.replace('type="static"', 'type="dynamic"'), "https://x.test/a.mpd")
    with pytest.raises(DownloadError, match="DRM"):
        parse_mpd(MPD.replace("<Period>", '<Period><ContentProtection schemeIdUri="urn:mpeg:dash:mp4protection:2011"/>'),
                  "https://x.test/a.mpd")
    with pytest.raises(DownloadError, match="update"):
        parse_mpd(MPD.replace("type=\"static\"", "type=\"static\" minimumUpdatePeriod=\"PT1S\""),
                  "https://x.test/a.mpd")


def test_dash_download_segments_and_mux(server, monkeypatch):
    base, routes = server
    routes.update({
        "/manifest.mpd": MPD,
        "/v/init.mp4": b"VINIT",
        "/v/1.m4s": b"V1",
        "/v/2.m4s": b"V2",
        "/a/init.mp4": b"AINIT",
        "/a/1.m4s": b"A1",
        "/a/2.m4s": b"A2",
        "/s/1.vtt": "WEBVTT\n\n00:00.000 --> 00:02.000\nhello\n",
        "/s/2.vtt": "WEBVTT\n\n00:02.000 --> 00:04.000\nworld\n",
    })
    import edm.dash as dash

    def fake_mux(ffmpeg, video, audio, output):
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(video.read_bytes() + audio.read_bytes())
        return output

    monkeypatch.setattr(dash, "_mux", fake_mux)
    output = Path(tempfile.mkdtemp()) / "movie.mp4"
    result = dash.download_dash(base + "/manifest.mpd", output, timeout=10,
                                ffmpeg_path="fake-ffmpeg", subtitles=True)
    assert result.read_bytes() == b"VINITV1V2AINITA1A2"
    assert any(path.suffix == ".vtt" for path in output.parent.iterdir())


def _private_stream_engine(path: Path):
    from edm.config import Config
    from edm.database import Database
    from edm.engine import DownloadManager
    from edm.models import DownloadTask
    from edm.vault import Vault

    db = Database(path / "private.db")
    config = Config(db)
    config.set("aria2_enabled", False)
    engine = DownloadManager(db, config)
    engine.data_dir = path / "appdata"
    engine.data_dir.mkdir(parents=True, exist_ok=True)
    engine.vault = Vault(db, root=path / "vault")
    engine.vault.create("pw", "aes256")
    engine.vault.mount("pw")
    return engine, DownloadTask


def _wait_private(engine, task_id: str, timeout: float = 30):
    import time
    deadline = time.time() + timeout
    while time.time() < deadline:
        current = engine.get_task(task_id)
        if current is None or current["status"] in ("failed", "cancelled"):
            return current
        time.sleep(0.1)
    return engine.get_task(task_id)


def test_private_hls_outputs_and_temp_are_encrypted(server, monkeypatch):
    base, routes = server
    routes.update({
        "/private.m3u8": "#EXTM3U\n#EXTINF:2,\nprivate.ts\n#EXT-X-ENDLIST\n",
        "/private.ts": b"PRIVATE-HLS",
    })
    engine, DownloadTask = _private_stream_engine(Path(tempfile.mkdtemp()))
    monkeypatch.setattr(engine.components, "ffmpeg_path", lambda: None)
    monkeypatch.setattr("edm.hls.find_ffmpeg", lambda: None)
    engine.start()
    try:
        save_path = engine.data_dir.parent / "user-output"
        task = DownloadTask(url=base + "/private.m3u8", filename="movie.mp4",
                            save_path=str(save_path), to_vault=True)
        task.task_type = "hls"
        tid = engine.add_task(task)
        current = _wait_private(engine, tid)
        assert current is None
        index = {row["id"]: row for row in engine.private_index.load(refresh=True)}
        assert index[tid]["status"] == "completed", index[tid].get("error")
        entries = engine.vault.list_entries()
        assert len(entries) == 1
        assert entries[0]["display_name"].startswith("movie.")
        output = engine.vault.extract(entries[0]["id"], save_path.parent / "extract")
        assert output.read_bytes() == b"PRIVATE-HLS"
        assert not save_path.exists()
        assert not (engine.data_dir / "temp" / tid).exists()
    finally:
        engine.shutdown()


def test_private_dash_outputs_and_temp_are_encrypted(server, monkeypatch):
    base, routes = server
    routes.update({
        "/manifest.mpd": MPD,
        "/v/init.mp4": b"VINIT",
        "/v/1.m4s": b"V1",
        "/v/2.m4s": b"V2",
        "/a/init.mp4": b"AINIT",
        "/a/1.m4s": b"A1",
        "/a/2.m4s": b"A2",
    })
    import edm.dash as dash

    def fake_mux(ffmpeg, video, audio, output):
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(video.read_bytes() + audio.read_bytes())
        return output

    monkeypatch.setattr(dash, "_mux", fake_mux)
    engine, DownloadTask = _private_stream_engine(Path(tempfile.mkdtemp()))
    monkeypatch.setattr(engine.components, "ffmpeg_path", lambda: "fake-ffmpeg")
    engine.start()
    try:
        save_path = engine.data_dir.parent / "user-output"
        task = DownloadTask(url=base + "/manifest.mpd", filename="movie.mp4",
                            save_path=str(save_path), to_vault=True)
        task.task_type = "dash"
        tid = engine.add_task(task)
        current = _wait_private(engine, tid)
        assert current is None
        index = {row["id"]: row for row in engine.private_index.load(refresh=True)}
        assert index[tid]["status"] == "completed", index[tid].get("error")
        entries = engine.vault.list_entries()
        assert len(entries) == 1
        output = engine.vault.extract(entries[0]["id"], save_path.parent / "extract-dash")
        assert output.read_bytes() == b"VINITV1V2AINITA1A2"
        assert not save_path.exists()
        assert not (engine.data_dir / "temp" / tid).exists()
    finally:
        engine.shutdown()


def test_private_ytdlp_cookie_and_output_are_encrypted(monkeypatch):
    engine, DownloadTask = _private_stream_engine(Path(tempfile.mkdtemp()))
    monkeypatch.setattr(engine.components, "ytdlp_path", lambda: "fake-yt-dlp")
    monkeypatch.setattr(engine.components, "ffmpeg_path", lambda: "fake-ffmpeg")

    class FakeProcess:
        def __init__(self, cmd, **kwargs):
            output_template = Path(cmd[cmd.index("-o") + 1])
            output = Path(str(output_template).replace("%(ext)s", "mp4"))
            output.write_bytes(b"PRIVATE-YTDLP")
            self.stdout = io.StringIO("")
            self.returncode = 0

        def poll(self):
            return 0

        def wait(self, timeout=None):
            return 0

        def terminate(self):
            return None

        def kill(self):
            return None

    monkeypatch.setattr("edm.engine.subprocess.Popen", FakeProcess)
    from edm.downloader import DownloadHandle

    save_path = engine.data_dir.parent / "user-output"
    task = DownloadTask(url="https://example.test/video", filename="movie.mp4",
                        save_path=str(save_path), to_vault=True, cookie="sid=secret")
    task.task_type = "ytdlp"
    tid = "private-ytdlp"
    task_dict = task.to_dict()
    task_dict["id"] = tid
    engine.tasks[tid] = task_dict
    part_dir = engine.data_dir / "temp" / tid
    part_dir.mkdir(parents=True)
    handle = DownloadHandle(task_dict, progress_cb=lambda: None)
    handle.request_resume()
    try:
        engine._run_ytdlp(tid, handle, part_dir)
        entries = engine.vault.list_entries()
        assert len(entries) == 1
        assert entries[0]["display_name"] == "movie.mp4"
        output = engine.vault.extract(entries[0]["id"], save_path.parent / "extract-ytdlp")
        assert output.read_bytes() == b"PRIVATE-YTDLP"
        assert not save_path.exists()
        assert not (part_dir / "ytdlp-cookies.txt").exists()
    finally:
        engine._secure_cleanup_dir(part_dir)
