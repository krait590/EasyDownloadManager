# -*- coding: utf-8 -*-
"""下载增强：链接解析器、Metalink、自适应分片、压缩包安全解压。"""
import os
import sys
import tempfile
import threading
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import http.server
import socketserver

TINY = os.urandom(100 * 1024)
BIG = os.urandom(2 * 1024 * 1024)


class _H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _serve(self, data, send_body):
        rng = self.headers.get("Range")
        if rng:
            start, end = rng.replace("bytes=", "").split("-")
            start = int(start)
            end = int(end) if end else len(data) - 1
            end = min(end, len(data) - 1)
            body = data[start:end + 1]
            self.send_response(206)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Content-Range", f"bytes {start}-{end}/{len(data)}")
        else:
            body = data
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
        self.send_header("Accept-Ranges", "bytes")
        self.end_headers()
        if send_body:
            self.wfile.write(body)

    def do_HEAD(self):
        if self.path.startswith("/tiny.bin"):
            self._serve(TINY, False)
        elif self.path.startswith("/big.bin"):
            self._serve(BIG, False)
        else:
            self.send_response(404)
            self.end_headers()

    def do_GET(self):
        if self.path.startswith("/tiny.bin"):
            self._serve(TINY, True)
        elif self.path.startswith("/big.bin"):
            self._serve(BIG, True)
        else:
            self.send_response(404)
            self.end_headers()


_srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _H)
_srv.daemon_threads = True
threading.Thread(target=_srv.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{_srv.server_address[1]}"


def _task(url, tmp, threads=8):
    return {"url": url, "filename": "x.bin", "save_path": str(tmp / "dl"), "threads": threads,
            "speed_limit": 0, "referer": "", "cookie": "", "user_agent": "t",
            "proxy": "", "proxy_user": "", "proxy_pass": "", "to_vault": False,
            "expected_hash": "", "extra": {}}


def _run(url, tmp, threads=8):
    from edm.downloader import download_file, DownloadHandle
    task = _task(url, tmp, threads)
    h = DownloadHandle(task)
    path = download_file(task, h, tmp / "parts")
    return path, h


def test_adaptive_segmentation_on_small_file():
    tmp = Path(tempfile.mkdtemp())
    _, h = _run(BASE + "/tiny.bin", tmp, threads=8)
    assert len(h.segments) == 1


def test_adaptive_segmentation_on_large_file():
    tmp = Path(tempfile.mkdtemp())
    _, h = _run(BASE + "/big.bin", tmp, threads=8)
    assert 1 < len(h.segments) <= 8


def test_resolvers_rewrite_known_hosts():
    from edm.resolvers import resolve_url

    hf = "https://huggingface.co/a/b/resolve/main/model.bin"
    assert "hf-mirror.com" in resolve_url(hf)
    gh = "https://github.com/o/r/blob/main/dir/f.txt"
    assert resolve_url(gh) == "https://raw.githubusercontent.com/o/r/main/dir/f.txt"
    assert resolve_url("https://example.com/x.bin") == "https://example.com/x.bin"


def test_parse_metalink():
    from edm.metalink import parse_metalink

    xml = """<metalink xmlns="urn:ietf:params:xml:ns:metalink">
      <file name="a.bin">
        <hash type="sha-256">ABCDEF</hash>
        <url>https://m1.example/a.bin</url>
        <url>https://m2.example/a.bin</url>
      </file></metalink>"""
    parsed = parse_metalink(xml)
    assert parsed["urls"] == ["https://m1.example/a.bin", "https://m2.example/a.bin"]
    assert parsed["sha256"] == "abcdef"


def test_zip_extract_blocks_traversal():
    from edm.archive import extract_archive

    tmp = Path(tempfile.mkdtemp())
    archive = tmp / "a.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("ok.txt", "ok")
        zf.writestr("../evil.txt", "evil")
    dest = extract_archive(archive)
    assert (dest / "ok.txt").read_text() == "ok"
    assert not (dest.parent / "evil.txt").exists()
