"""EasyDownloadManager 桌面端入口。"""
import sys, os, platform
from pathlib import Path

# 保证以源码方式运行时模块可导入
sys.path.insert(0, str(Path(__file__).resolve().parent))

def selftest() -> int:
    """无界面自检：验证冻结产物中的关键组件（数据库/加密/下载引擎）可用。

    供打包后 QA 使用：EasyDownloadManager.exe --selftest
    """
    import tempfile, threading, os, http.server, socketserver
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
        msg = "SELFTEST OK"
    except Exception as exc:
        msg = f"SELFTEST FAILED: {exc}"
    result_path = Path(os.environ.get("TEMP", ".")) / "edm_selftest_result.txt"
    result_path.write_text(msg, encoding="utf-8")
    print(msg, flush=True)
    return 0 if msg == "SELFTEST OK" else 1


def smoke() -> int:
    """离屏 GUI 冒烟测试：验证冻结产物能构建完整界面、导航树与任务卡片渲染正常。

    供打包后 QA 使用：EasyDownloadManager.exe --smoke
    """
    import tempfile
    from pathlib import Path
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    try:
        from PySide6.QtWidgets import QApplication
        from PySide6.QtGui import QFont
        app = QApplication.instance() or QApplication([])
        app.setFont(QFont("Microsoft YaHei UI", 9))
        from edm.config import Config
        from edm.database import Database
        from edm.engine import DownloadManager
        from edm.gui.theme import apply_theme
        from edm.gui.main_window import MainWindow
        apply_theme(app, "dark")

        tmp = Path(tempfile.mkdtemp())
        db = Database(tmp / "smoke.db")
        engine = DownloadManager(db, Config(db))
        engine.data_dir = tmp / "appdata"
        win = MainWindow(engine)
        engine.tasks["s1"] = {
            "id": "s1", "url": "https://example.com/a.zip", "filename": "离线安装包.zip",
            "status": "completed", "task_type": "file", "threads": 8,
            "total_size": 104857600, "downloaded": 104857600, "speed": 0, "eta": 0,
            "result_path": r"C:\Users\me\Downloads\离线安装包.zip"}
        win._refresh_task_list()
        app.processEvents()

        assert win.nav.topLevelItemCount() == 5, "导航根节点数量异常"
        assert win.nav.topLevelItem(0).text(0) == "全部下载"
        item = win.task_list.item(0)
        widget = win.task_list.itemWidget(item)
        assert widget is not None, "任务卡片未创建"
        # 卡片高度必须容得下内容，否则文字会被上下裁切
        assert win.task_list.visualItemRect(item).height() >= widget.sizeHint().height(), "任务卡片被裁切"
        for key in ("recycle", "chains", "settings", "vault", "all",
                    "st:running", "st:done", "st:failed"):
            win._select_nav(key)
            app.processEvents()
        assert win.stack.currentIndex() == 0
        win.grab().save(str(tmp / "smoke.png"))
        msg = "SMOKE OK"
    except Exception as exc:
        msg = f"SMOKE FAILED: {exc}"
    result_path = Path(os.environ.get("TEMP", ".")) / "edm_smoke_result.txt"
    result_path.write_text(msg, encoding="utf-8")
    print(msg, flush=True)
    return 0 if msg == "SMOKE OK" else 1


def main():
    # 高 DPI 支持
    os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")
    from PySide6.QtWidgets import QApplication
    from PySide6.QtGui import QFont

    app = QApplication(sys.argv)
    app.setApplicationName("EasyDownloadManager")
    app.setOrganizationName("EDM")
    if platform.system() == "Windows":
        f = QFont("Microsoft YaHei UI", 9)
        f.setFamilies(["Microsoft YaHei UI", "Segoe UI Emoji", "Segoe UI Symbol"])
        app.setFont(f)
    else:
        app.setFont(QFont("Sans Serif", 9))

    from edm.config import Config
    from edm.database import Database
    from edm.engine import DownloadManager
    from edm.gui.theme import apply_theme, make_app_icon
    from edm.gui.main_window import MainWindow

    app.setWindowIcon(make_app_icon())

    db = Database()
    config = Config(db)
    apply_theme(app, config.get("theme", "dark"))
    engine = DownloadManager(db, config)
    win = MainWindow(engine)
    engine.start()
    win.show()

    # 文件关联：双击 .edmtask / .edmchain 打开时自动导入
    for arg in sys.argv[1:]:
        if arg.lower().endswith((".edmtask", ".edmchain")) and os.path.isfile(arg):
            from PySide6.QtCore import QTimer
            QTimer.singleShot(300, lambda a=arg: win.open_file(a))
            break

    code = app.exec()
    engine.shutdown()
    sys.exit(code)

if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    if "--smoke" in sys.argv:
        sys.exit(smoke())
    main()
