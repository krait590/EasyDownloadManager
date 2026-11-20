"""EasyDownloadManager Web UI 入口：pywebview 窗口 + pystray 托盘。"""
import os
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
        return dev
    index = Path(__file__).resolve().parent / "edm" / "ui" / "dist" / "index.html"
    if index.exists():
        return index.as_uri()
    return "data:text/html," + urllib.parse.quote(_NO_UI_HTML)


def make_tray_image():
    """托盘图标：靛蓝圆角方块 + 白色向下箭头。"""
    from PIL import Image, ImageDraw
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([2, 2, 61, 61], radius=14, fill=(79, 70, 229, 255))
    draw.rectangle([28, 18, 36, 34], fill=(255, 255, 255, 255))
    draw.polygon([(20, 34), (44, 34), (32, 48)], fill=(255, 255, 255, 255))
    return img


def create_tray(window, on_quit, link_manager=None):
    """在系统托盘创建图标（独立线程运行）。"""
    import pystray
    items = [pystray.MenuItem("显示主窗口", lambda: window.show())]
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


def run():
    from edm.config import Config
    from edm.database import Database
    from edm.engine import DownloadManager
    from edm.bridge.api import BridgeAPI
    from edm.link.manager import LinkManager

    db = Database()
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
        width=1200, height=800, min_size=(960, 640))
    holder["window"] = window

    # 文件关联：前端加载完成后导入命令行传入的 .edmtask / .edmchain
    if any(a.lower().endswith((".edmtask", ".edmchain")) and os.path.isfile(a)
           for a in sys.argv[1:]):
        window.events.loaded += lambda: threading.Thread(
            target=_import_assoc_files, args=(engine,), daemon=True).start()

    # 右键“发送到手机”冷启动：主实例未运行时带 --send-to 参数进来
    if "--send-to" in sys.argv:
        sendto_paths = []
        for a in sys.argv[1:]:
            if a.startswith("--") or not os.path.exists(a):
                continue
            if os.path.isdir(a):
                for root, _dirs, files in os.walk(a):
                    sendto_paths.extend(os.path.join(root, f) for f in files)
            else:
                sendto_paths.append(a)
        if sendto_paths:
            window.events.loaded += lambda: threading.Thread(
                target=_handle_sendto, args=(link, engine, sendto_paths),
                daemon=True).start()

    tray = None
    if not config.get("tray_icon_hidden", False):
        tray = create_tray(window, lambda icon: (icon.stop(), window.destroy()),
                           link_manager=link)

    def on_closing():
        # 有托盘时关闭按钮只隐藏窗口，退出由托盘菜单触发
        if tray is not None:
            window.hide()
            return False
        return True

    window.events.closing += on_closing

    engine.start()
    try:
        webview.start(debug=bool(os.environ.get("EDM_DEBUG")))
    finally:
        link.stop()
        engine.shutdown()


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    run()
