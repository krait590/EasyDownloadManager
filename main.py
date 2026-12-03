"""EasyDownloadManager 桌面端入口。"""
import sys, os
from pathlib import Path

# 保证以源码方式运行时模块可导入
sys.path.insert(0, str(Path(__file__).resolve().parent))

from edm.config import CHROME_EXTENSION_ORIGIN  # noqa: E402


def is_native_host_invocation(argv: list[str]) -> bool:
    if "--native-host" in argv:
        return True
    return any(arg == CHROME_EXTENSION_ORIGIN for arg in argv[1:])

def selftest() -> int:
    """无界面自检：验证冻结产物中的关键组件（数据库/加密/下载引擎）可用。

    供打包后 QA 使用：EasyDownloadManager.exe --selftest
    """
    import tempfile, threading, os, json, http.server, socketserver
    from pathlib import Path
    try:
        from edm.database import Database
        from edm.config import Config
        from edm.vault import Vault
        from edm.downloader import download_file, DownloadHandle
        tmp = Path(tempfile.mkdtemp())
        # 数据库与配置
        db = Database(tmp / "t.db")
        cfg = Config(db)
        # 加密空间往返
        v = Vault(db, root=tmp / "v")
        v.create("pw", "aes256"); v.mount("pw")
        data = os.urandom(300 * 1024)
        src = tmp / "s.bin"; src.write_bytes(data)
        e = v.encrypt_file(src, display_name="t.bin")
        out = v.extract(e["id"], tmp / "o")
        assert out.read_bytes() == data, "vault roundtrip failed"
        # 本地 HTTP 服务器 + 分段下载
        class _H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_HEAD(self):
                self.send_response(200); self.send_header("Content-Length", str(len(data)))
                self.send_header("Accept-Ranges", "bytes"); self.end_headers()
            def do_GET(self):
                self.send_response(200); self.send_header("Content-Length", str(len(data)))
                self.end_headers(); self.wfile.write(data)
        srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{srv.server_address[1]}/t.bin"
        task = {"url": url, "filename": "t.bin", "save_path": str(tmp / "dl"), "threads": 4,
                "speed_limit": 0, "referer": "", "cookie": "", "user_agent": "edm-selftest",
                "proxy": "", "proxy_user": "", "proxy_pass": "", "to_vault": False,
                "expected_hash": "", "extra": {}}
        h = DownloadHandle(task)
        p = download_file(task, h, tmp / "parts")
        assert p.stat().st_size == len(data), "download size mismatch"
        # 三级加密强度往返
        from edm.vault import Vault as _V
        for level in ("xor", "aes128", "aes256"):
            v2 = _V(db, root=tmp / f"v_{level}")
            v2.create("pw", level); v2.mount("pw")
            e2 = v2.encrypt_file(src, display_name="t.bin")
            assert v2.extract(e2["id"], tmp / f"o_{level}").read_bytes() == data, f"vault {level} failed"
        # 协作模式：.edmtask 导出/导入往返
        from edm import collab, categorizer, actionchain, torrent as _tor, hls as _hls
        from edm import aria2 as _aria2, dash as _dash
        from edm.models import ActionChain
        tf = collab.export_tasks([{"url": url, "filename": "t.bin", "save_path": str(tmp / "dl"),
                                   "threads": 4, "created_at": 0}], tmp / "x.edmtask")
        imp = collab.import_tasks(tf)
        assert len(imp) == 1 and imp[0].url == url, "collab roundtrip failed"
        # 自动分类：扩展名与正则
        rules = [{"name": "视频", "extensions": [".mp4"], "regex": ""},
                 {"name": "资料", "extensions": [], "regex": r"^doc-"}]
        assert categorizer.match_category(rules, "a.mp4") == "视频"
        assert categorizer.match_category(rules, "doc-x.bin") == "资料"
        # 动作链：条件匹配（扩展名）→ 移动文件
        chain = ActionChain()
        chain.name = "st"
        chain.conditions = [{"type": "file_extension", "match": [".bin"]}]
        chain.actions = [{"type": "move", "destination": str(tmp / "mv")}]
        r = actionchain.apply_chain(chain, p, {"url": url})
        assert r["ok"] and (tmp / "mv" / p.name).exists(), "actionchain failed"
        # BT：bencode 往返、.torrent 解析、磁力解析
        info = {b"name": b"x", b"piece length": 16384, b"length": 5, b"pieces": b"0" * 20}
        top = {b"announce": b"http://t/announce", b"info": info}
        tp = tmp / "x.torrent"; tp.write_bytes(_tor.bencode(top))
        tor = _tor.Torrent(tp)
        assert tor.name == "x" and tor.total == 5, "torrent parse failed"
        mg = _tor.parse_magnet("magnet:?xt=urn:btih:" + tor.info_hash.hex())
        assert mg["info_hash"] == tor.info_hash, "magnet parse failed"
        assert _tor.bdecode(_tor.bencode({b"a": [1, b"b"]}))[0] == {b"a": [1, b"b"]}, "bencode failed"
        # HLS：本地 m3u8 + 两个 TS 分片下载合并
        seg = os.urandom(64 * 1024)
        class _HLS(_H):
            def do_GET(self):
                if self.path.endswith(".m3u8"):
                    body = ("#EXTM3U\n#EXT-X-TARGETDURATION:4\n"
                            "#EXTINF:4.0,\nseg0.ts\n#EXTINF:4.0,\nseg1.ts\n#EXT-X-ENDLIST\n").encode()
                    self.send_response(200); self.send_header("Content-Length", str(len(body)))
                    self.end_headers(); self.wfile.write(body)
                else:
                    self.send_response(200); self.send_header("Content-Length", str(len(seg)))
                    self.end_headers(); self.wfile.write(seg)
        srv2 = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _HLS)
        threading.Thread(target=srv2.serve_forever, daemon=True).start()
        m3u8_url = f"http://127.0.0.1:{srv2.server_address[1]}/v.m3u8"
        (tmp / "hls_out").mkdir(parents=True, exist_ok=True)
        out_ts = _hls.download_hls(m3u8_url, tmp / "hls_out" / "v", stop_event=threading.Event())
        assert Path(out_ts).stat().st_size == len(seg) * 2, "hls merge size mismatch"
        aria_path = Path(_aria2.bundled_path())
        assert aria_path.is_file(), "aria2c.exe is missing from the bundle"
        import hashlib
        assert hashlib.sha256(aria_path.read_bytes()).hexdigest().upper() == _aria2.ARIA2_SHA256
        aria_client = _aria2.Aria2Client(cfg, fallback_dir=tmp / "aria_rpc")
        try:
            aria_task = {"url": url, "filename": "aria2.bin", "save_path": str(tmp / "aria_dl"),
                         "threads": 2, "task_type": "file", "cookie": "", "referer": "",
                         "user_agent": "edm-selftest", "proxy": "", "proxy_user": "",
                         "proxy_pass": "", "speed_limit": 0, "extra": {}}
            aria_out = _aria2.download(aria_task, DownloadHandle(aria_task), cfg, aria_client,
                                       tmp / "aria_parts")
            assert Path(aria_out).stat().st_size == len(data), "aria2 download size mismatch"
            assert aria_task["engine"] == "aria2"
        finally:
            aria_client.shutdown()
        from edm.config import extension_dir, EXTENSION_ID, CHROME_EXTENSION_ORIGIN, NATIVE_HOST_NAME
        ext = extension_dir()
        ext_manifest = json.loads((ext / "manifest.json").read_text(encoding="utf-8"))
        assert ext_manifest.get("background", {}).get("service_worker") == "background.js"
        assert (ext / "popup.html").is_file() and (ext / "popup.js").is_file()
        assert (ext / "download-queue.js").is_file() and (ext / "window-state.js").is_file()
        assert CHROME_EXTENSION_ORIGIN == f"chrome-extension://{EXTENSION_ID}/"
        native_manifest = Path(sys.executable).with_name(f"{NATIVE_HOST_NAME}.json")
        if native_manifest.is_file():
            native_host = json.loads(native_manifest.read_text(encoding="utf-8"))
            assert Path(str(native_host.get("path") or "")).resolve() == Path(sys.executable).resolve(), \
                "native host manifest path mismatch"
            assert CHROME_EXTENSION_ORIGIN in (native_host.get("allowed_origins") or []), \
                "native host origin mismatch"
        from main_web import ui_url
        assert "edm/ui/dist/index.html" in ui_url().replace(chr(92), "/"), "Web UI assets are missing"
        dash_manifest = ('<MPD type="static" mediaPresentationDuration="PT2S"><Period>'
                         '<AdaptationSet contentType="video" mimeType="video/mp4">'
                         '<Representation id="v" width="1280" height="720">'
                         '<SegmentTemplate duration="2" initialization="init.mp4" media="$Number$.m4s"/>'
                         '</Representation></AdaptationSet></Period></MPD>')
        assert _dash.parse_mpd(dash_manifest, url).video is not None, "DASH parser failed"
        msg = "SELFTEST OK"
    except Exception as exc:
        msg = f"SELFTEST FAILED: {exc}"
    result_path = Path(os.environ.get("TEMP", ".")) / "edm_selftest_result.txt"
    result_path.write_text(msg, encoding="utf-8")
    print(msg, flush=True)
    return 0 if msg == "SELFTEST OK" else 1


def main():
    from main_web import run
    run()


def _send_to_main(argv):
    """右键“发送到手机”入口：转交给已运行的主实例（127.0.0.1 嗅探端口）。"""
    import json
    import urllib.request
    paths = []
    for a in argv:
        if a.startswith("--") or not os.path.exists(a):
            continue
        if os.path.isdir(a):
            for root, _dirs, files in os.walk(a):
                paths.extend(os.path.join(root, f) for f in files)
        else:
            paths.append(a)
    if not paths:
        return 1
    port = 8765
    try:
        from edm.config import Config
        from edm.database import Database
        port = int(Config(Database()).get("sniff_port", 8765) or 8765)
    except Exception:
        pass
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/send-to",
        data=json.dumps({"paths": paths}).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            body = json.loads(resp.read() or b"{}")
            return 0 if body.get("ok") else 1
    except Exception:
        # 主实例未运行：正常启动并带上参数，由启动流程处理
        from main_web import run
        run()
        return 0


if __name__ == "__main__":
    if is_native_host_invocation(sys.argv):
        from edm.native_host import run_native_host
        sys.exit(run_native_host(sys.argv))
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    if "--send-to" in sys.argv:
        sys.exit(_send_to_main(sys.argv[1:]))
    main()
