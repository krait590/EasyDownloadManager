"""EasyDownloadManager Web UI 入口：pywebview 窗口 + pystray 托盘。"""
import os
import queue
import sys
import threading
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from main import selftest  # noqa: E402  （--selftest 与 main.py 行为一致）

import webview  # noqa: E402

_NO_UI_HTML = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>EasyDownloadManager</title></head>
<body style="font-family:'Microsoft YaHei UI',sans-serif;background:#111827;color:#e5e7eb;
display:flex;align-items:center;justify-content:center;height:100vh;margin:0">
<div style="text-align:center;line-height:1.8">
<h2>前端未构建</h2>
<p>请先执行 <code style="background:#1f2937;padding:4px 8px;border-radius:4px">cd edm/ui &amp;&amp; npm run build</code></p>
</div></body></html>"""


def ui_url() -> str:
    """前端地址：开发服务器 > 构建产物 > 内联提示页。"""
    dev = os.environ.get("EDM_UI_DEV")
    if dev:
        separator = "&" if "?" in dev else "?"
        return f"{dev}{separator}edm_desktop=1"
    index = Path(__file__).resolve().parent / "edm" / "ui" / "dist" / "index.html"
    if index.exists():
        return index.as_uri()
    return "data:text/html," + urllib.parse.quote(_NO_UI_HTML)


def ui_capture_url(capture_id: str) -> str:
    base = ui_url()
    separator = "&" if "?" in base else "?"
    encoded = urllib.parse.quote(str(capture_id or ""), safe="")
    return f"{base}{separator}capture=1&capture_id={encoded}"


def make_tray_image():
    """Load the packaged ICO instead of drawing a tray image at runtime."""
    from PIL import Image
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    path = base / "assets" / "app.ico"
    if not path.is_file():
        path = Path(__file__).resolve().parent / "assets" / "app.ico"
    with Image.open(path) as image:
        return image.convert("RGBA").copy()


def _fatal_dialog(message: str):
    """启动期致命错误：用系统对话框呈现，避免 PyInstaller 原始 traceback 弹窗。"""
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, str(message), "EasyDownloadManager 启动失败", 0x10)
    except Exception:
        try:
            print(message)
        except Exception:
            pass


def create_tray(window, on_quit, link_manager=None, on_show=None):
    """在系统托盘创建图标（独立线程运行）。"""
    import pystray

    def show_main():
        try:
            window.show()
        finally:
            if on_show:
                on_show()

    # default=True：Windows 下双击托盘图标触发此项，直接拉起主窗口
    items = [pystray.MenuItem("显示主窗口", show_main, default=True)]
    if link_manager is not None:
        def send_clipboard():
            result = link_manager.send_clipboard_now()
            title = "已发送剪贴板" if result.get("ok") else "发送失败"
            try:
                icon.notify(result.get("error", "内容已推送到手机"), title)
            except Exception:
                pass
        items.append(pystray.MenuItem("发送剪贴板到手机", send_clipboard))
    items.append(pystray.MenuItem("退出", lambda: on_quit(icon)))
    icon = pystray.Icon(
        "EasyDownloadManager", make_tray_image(), "EasyDownloadManager",
        menu=pystray.Menu(*items))
    threading.Thread(target=icon.run, daemon=True).start()
    return icon


def _import_assoc_files(engine):
    """文件关联：双击 .edmtask / .edmchain 打开时自动导入，结果以 toast 通知前端。"""
    from edm import collab
    for arg in sys.argv[1:]:
        low = arg.lower()
        if not (low.endswith((".edmtask", ".edmchain")) and os.path.isfile(arg)):
            continue
        try:
            if low.endswith(".edmtask"):
                tasks = collab.import_tasks(Path(arg))
                for t in tasks:
                    engine.add_task(t)
                engine.events.emit("notification", "导入完成", f"已从文件导入 {len(tasks)} 个任务")
            else:
                c = collab.import_chain(Path(arg))
                engine.db.save_chain({"name": c.name, "trigger": c.trigger,
                                      "conditions": c.conditions, "actions": c.actions})
                engine.events.emit("notification", "导入完成", f"已导入动作链「{c.name}」")
        except Exception as e:
            engine.events.emit("notification", "导入失败", str(e))


def _sendto_paths_from_argv(argv):
    """收集右键「发送到手机」传入的文件/目录参数（目录展开为文件列表）。"""
    paths = []
    for a in argv:
        if a.startswith("--") or not os.path.exists(a):
            continue
        if os.path.isdir(a):
            for root, _dirs, files in os.walk(a):
                paths.extend(os.path.join(root, f) for f in files)
        else:
            paths.append(a)
    return paths


def run():
    from edm.capture_window import CaptureWindowController, format_download_started
    from edm.config import Config
    from edm.database import Database
    from edm.engine import DownloadManager
    from edm.bridge.api import BridgeAPI
    from edm.ipc import IPCError, NamedPipeClient, SingleInstanceMutex
    from edm.runtime import DesktopRuntime
    from edm.link.manager import LinkManager

    mutex = SingleInstanceMutex()
    if not mutex.acquire():
        forward_type = "open_app"
        payload = {}
        if "--send-to" in sys.argv:
            paths = _sendto_paths_from_argv(sys.argv[1:])
            if paths:
                forward_type = "send_to"
                payload = {"paths": paths}
        try:
            client = NamedPipeClient.connect(timeout=3)
            try:
                client.write_message({"v": 1, "id": "instance-forward",
                                      "type": forward_type, "payload": payload})
                client.read_message()
            finally:
                client.close()
        except IPCError:
            pass
        return

    try:
        db = Database()
    except Exception as exc:
        _fatal_dialog(str(exc))
        mutex.release()
        return
    config = Config(db)
    engine = DownloadManager(db, config)

    holder = {}

    def window_getter():
        return holder.get("window")

    api = BridgeAPI(engine, window_getter)
    api.bind_events()

    # 设备互联：剪贴板同步 + 文件互传（右键“发送到手机”经 /send-to 转交到这里）
    link = LinkManager(engine, config, emit=engine.events.emit)
    engine.link_manager = link
    engine.link_sendto_handler = lambda paths: _handle_sendto(link, engine, paths)
    if engine.sniff_running():
        engine.stop_sniffer()
        engine.start_sniffer()

    def _handle_sendto(mgr, eng, paths):
        files = [p for p in paths if os.path.isfile(p)]
        if not files:
            return {"ok": False, "error": "没有可发送的文件"}
        paired = mgr.devices()
        if len(paired) == 1:
            return mgr.send_files(files, next(iter(paired)))
        # 多设备/未配对：进主窗口让用户选设备
        eng.events.emit("link_sendto_request", {"paths": files})
        try:
            win = holder.get("window")
            if win:
                win.show()
        except Exception:
            pass
        return {"ok": True, "pending": True}

    window = webview.create_window(
        "EasyDownloadManager", ui_url(), js_api=api,
        width=1200, height=800, min_size=(960, 640),
        hidden="--background" in sys.argv)
    holder["window"] = window
    background = "--background" in sys.argv
    window_visible = {"value": not background}

    def set_window_visible(value):
        window_visible["value"] = bool(value)

    window.events.shown += lambda: set_window_visible(True)
    window.events.restored += lambda: set_window_visible(True)
    window.events.minimized += lambda: set_window_visible(False)

    capture_ready = threading.Event()
    capture_queue = queue.Queue()
    capture_worker_started = threading.Event()
    capture_controller = {}

    def create_capture_window(capture_api, capture):
        if not capture_ready.wait(10):
            return None
        try:
            return webview.create_window(
                "EasyDownloadManager - 下载确认",
                ui_capture_url(str(capture.get("capture_id") or "")),
                js_api=capture_api,
                width=480,
                height=430,
                min_size=(420, 360),
                resizable=False,
                on_top=True,
                background_color="#0f172a",
            )
        except Exception:
            return None

    def show_capture_fallback(capture):
        try:
            window.show()
            window.restore()
        except Exception:
            pass
        engine.events.emit("browser_capture", {"capture": dict(capture or {})})

    def capture_worker():
        while True:
            capture = capture_queue.get()
            try:
                if capture is None:
                    return
                controller = capture_controller.get("value")
                if controller is None:
                    controller = CaptureWindowController(
                        runtime.browser, create_capture_window)
                    capture_controller["value"] = controller
                if not controller.show_capture(capture):
                    show_capture_fallback(capture)
            finally:
                capture_queue.task_done()

    def show_capture(capture):
        capture_queue.put(dict(capture or {}))
        if not capture_worker_started.is_set():
            capture_worker_started.set()
            threading.Thread(target=capture_worker, name="edm-capture-window",
                             daemon=True).start()
        return True

    runtime = DesktopRuntime(
        engine, window_getter, api, show_capture=show_capture)
    window.events.loaded += lambda: capture_ready.set()

    # 文件关联：前端加载完成后导入命令行传入的 .edmtask / .edmchain
    if any(a.lower().endswith((".edmtask", ".edmchain")) and os.path.isfile(a)
           for a in sys.argv[1:]):
        window.events.loaded += lambda: threading.Thread(
            target=_import_assoc_files, args=(engine,), daemon=True).start()

    # 右键“发送到手机”冷启动：主实例未运行时带 --send-to 参数进来
    if "--send-to" in sys.argv:
        sendto_paths = _sendto_paths_from_argv(sys.argv[1:])
        if sendto_paths:
            window.events.loaded += lambda: threading.Thread(
                target=_handle_sendto, args=(link, engine, sendto_paths),
                daemon=True).start()

    tray = None
    if not config.get("tray_icon_hidden", False):
        tray = create_tray(window, lambda icon: (icon.stop(), window.destroy()),
                           link_manager=link,
                           on_show=lambda: set_window_visible(True))

    def notify_download_started(payload):
        if window_visible["value"] or tray is None:
            return
        controller = capture_controller.get("value")
        if controller is not None and controller.has_window:
            return
        title, message = format_download_started(payload or {})
        try:
            tray.notify(message, title)
        except Exception:
            pass

    engine.events.on("download_started", notify_download_started)

    def on_closing():
        # 有托盘时关闭按钮只隐藏窗口，退出由托盘菜单触发
        if tray is not None:
            set_window_visible(False)
            window.hide()
            return False
        return True

    window.events.closing += on_closing

    engine.start()
    try:
        try:
            runtime.start()
        except Exception as exc:
            engine.events.emit("notification", "浏览器桥接启动失败", str(exc))
        webview.start(debug=bool(os.environ.get("EDM_DEBUG")))
    finally:
        try:
            capture_queue.put_nowait(None)
        except Exception:
            pass
        runtime.stop()
        link.stop()
        engine.shutdown()
        mutex.release()


if __name__ == "__main__":
    from main import is_native_host_invocation
    if is_native_host_invocation(sys.argv):
        from edm.config import CHROME_EXTENSION_ORIGIN
        from edm.native_host import run_native_host
        args = list(sys.argv)
        if "--native-host" in args and CHROME_EXTENSION_ORIGIN not in args:
            args.append(CHROME_EXTENSION_ORIGIN)
        sys.exit(run_native_host(args))
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    run()
