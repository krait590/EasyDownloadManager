# -*- coding: utf-8 -*-
"""媒体功能测试：HLS 流媒体、站点资源抓取、整站镜像。"""
import os, sys, threading, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import http.server, socketserver

SEG_A = b"\x47" * 1000 + b"AAA"
SEG_B = b"\x47" * 1000 + b"BBB"
MASTER = """#EXTM3U
#EXT-X-STREAM-INF:BANDWIDTH=800000,RESOLUTION=1280x720
720p.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=2000000,RESOLUTION=1920x1080
1080p.m3u8
"""
MEDIA = """#EXTM3U
#EXT-X-VERSION:3
#EXT-X-TARGETDURATION:2
#EXTINF:1.0,
seg0.ts
#EXTINF:1.0,
seg1.ts
#EXT-X-ENDLIST
"""
PAGE = """<html><body>
<a href="photo.jpg">p</a><a href="video.mp4">v</a><a href="doc.pdf">d</a>
<a href="archive.zip">z</a><img src="logo.png"><a href="page2.html">2</a>
</body></html>"""
PAGE2 = """<html><body><a href="sub/file.txt">t</a></body></html>"""

ROUTES = {"/master.m3u8": MASTER, "/1080p.m3u8": MEDIA, "/720p.m3u8": MEDIA,
          "/seg0.ts": SEG_A, "/seg1.ts": SEG_B,
          "/index.html": PAGE, "/page2.html": PAGE2, "/sub/file.txt": b"txt",
          "/photo.jpg": b"JPG", "/logo.png": b"PNG", "/video.mp4": b"MP4",
          "/doc.pdf": b"PDF", "/archive.zip": b"ZIP"}

class _H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        if self.path not in ROUTES:
            self.send_response(404); self.end_headers(); return
        body = ROUTES[self.path]
        if isinstance(body, str): body = body.encode()
        self.send_response(200); self.send_header("Content-Length", str(len(body)))
        self.end_headers(); self.wfile.write(body)

_srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _H)
threading.Thread(target=_srv.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{_srv.server_address[1]}"

def test_hls():
    from edm.hls import download_hls
    tmp = Path(tempfile.mkdtemp())
    out = download_hls(BASE + "/master.m3u8", tmp / "m" / "movie", quality="1080p",
                       timeout=10, ffmpeg_path="")
    assert out.exists() and out.stat().st_size == len(SEG_A) + len(SEG_B)

def test_scraper():
    from edm.scraper import scrape_resources
    res = scrape_resources(BASE + "/index.html", timeout=10)
    kinds = {r["kind"] for r in res}
    assert {"图片", "视频", "文档", "压缩包"} <= kinds

def test_mirror():
    from edm.mirror import MirrorTask
    tmp = Path(tempfile.mkdtemp())
    dest = tmp / "mirror"
    mt = MirrorTask(BASE + "/index.html", dest, depth=2, timeout=10)
    mt.run()
    idx = dest / "index.html"
    assert idx.exists()
    html = idx.read_text(encoding="utf-8")
    assert "photo.jpg" in html and "page2.html" in html
    assert (dest / "page2.html").exists() and (dest / "photo.jpg").exists()

if __name__ == "__main__":
    test_hls(); print("HLS OK")
    test_scraper(); print("scraper OK")
    test_mirror(); print("mirror OK")
    print("ALL MEDIA TESTS PASSED")
