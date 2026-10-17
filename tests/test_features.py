# -*- coding: utf-8 -*-
"""新功能回归测试：媒体嗅探服务、按类型保存目录、隐私空间分类与会话锁、
任务右键菜单、隐私空间任务在主列表匿名显示。"""
import os, sys, json, tempfile, urllib.request
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt
app = QApplication.instance() or QApplication([])

from edm.config import Config, CATEGORY_DEFAULTS
from edm.database import Database
from edm.engine import DownloadManager
from edm.sniffer import SniffItem, Sniffer, SniffServer, kind_from_url, is_media_url
from edm.gui.main_window import MainWindow


class _NoBox:
    Yes = No = 1

    @classmethod
    def _log(cls, *a, **k):
        return 0

    warning = classmethod(lambda cls, *a, **k: cls._log())
    information = classmethod(lambda cls, *a, **k: cls._log())
    critical = classmethod(lambda cls, *a, **k: cls._log())
    question = classmethod(lambda cls, *a, **k: cls._log())


def _stub_boxes():
    import edm.gui.pages as pages
    import edm.gui.main_window as mw
    import edm.gui.task_menu as tm
    pages.QMessageBox = _NoBox
    mw.QMessageBox = _NoBox
    tm.QMessageBox = _NoBox


_stub_boxes()


def _engine(tmp, sniff=False):
    db = Database(tmp / "f.db")
    cfg = Config(db)
    if not sniff:
        cfg.set("sniff_enabled", False)
    eng = DownloadManager(db, cfg)
    eng.data_dir = tmp / "appdata"
    eng.vault.root = tmp / "vr"
    eng.vault.root.mkdir(parents=True, exist_ok=True)
    eng.vault.meta_path = eng.vault.root / "vault_meta.json"
    return eng


def _keys(win):
    out = []
    for i in range(win.nav.topLevelItemCount()):
        top = win.nav.topLevelItem(i)
        out.append(top.data(0, Qt.UserRole))
        for j in range(top.childCount()):
            out.append(top.child(j).data(0, Qt.UserRole))
    return out


def _find_item(win, key):
    for i in range(win.nav.topLevelItemCount()):
        top = win.nav.topLevelItem(i)
        if top.data(0, Qt.UserRole) == key:
            return top
        for j in range(top.childCount()):
            ch = top.child(j)
            if ch.data(0, Qt.UserRole) == key:
                return ch
    return None


def test_categorizer_helpers():
    from edm import categorizer
    assert categorizer.category_of("movie.mp4", CATEGORY_DEFAULTS) == "视频"
    assert categorizer.category_of("song.mp3", CATEGORY_DEFAULTS) == "音频"
    assert categorizer.category_of("x.unknownext", CATEGORY_DEFAULTS) == "其它"
    names = categorizer.category_names(CATEGORY_DEFAULTS)
    assert "视频" in names and "其它" in names
    assert categorizer.default_save_dir("视频", CATEGORY_DEFAULTS, "/tmp/root").endswith("视频")
    assert categorizer.default_save_dir("视频", CATEGORY_DEFAULTS, "/tmp/root",
                                        {"视频": "/custom/v"}) == "/custom/v"


def test_sniffer_detection():
    assert kind_from_url("https://a/b.m3u8") == "stream"
    assert kind_from_url("https://a/b.mp4") == "video"
    assert kind_from_url("https://a/b.MP3?x=1") == "audio"
    assert kind_from_url("https://a/b.jpg") == "image"
    assert kind_from_url("https://a/page.html") is None
    assert kind_from_url("https://a/x", "video/mp4") == "video"
    assert is_media_url("https://a/b.png") and not is_media_url("https://a/b.html")
    it = SniffItem("https://a/b.m3u8")
    assert it.is_stream and it.filename == "b.m3u8" and it.kind == "stream"


def test_sniff_server_endpoints():
    sn = Sniffer()
    srv = SniffServer(sn, port=0)
    assert srv.start()
    base = f"http://127.0.0.1:{srv.bound_port}"
    try:
        with urllib.request.urlopen(base + "/ping", timeout=5) as r:
            assert json.load(r)["ok"]
        req = urllib.request.Request(
            base + "/sniff",
            data=json.dumps({"url": "https://x/a.mp4", "kind": "video"}).encode(),
            headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=5) as r:
            assert json.load(r)["ok"]
        with urllib.request.urlopen(base + "/items", timeout=5) as r:
            items = json.load(r)["items"]
        assert items and items[0]["url"] == "https://x/a.mp4"
        # 非媒体资源应被拒绝
        bad = urllib.request.Request(
            base + "/sniff", data=json.dumps({"url": "https://x/page.html"}).encode(),
            headers={"Content-Type": "application/json"}, method="POST")
        try:
            urllib.request.urlopen(bad, timeout=5)
            raise AssertionError("非媒体资源不应被接受")
        except urllib.error.HTTPError as e:
            assert e.code == 400
        # 下载请求进入待处理队列
        dl = urllib.request.Request(
            base + "/download", data=json.dumps({"url": "https://x/a.mp4"}).encode(),
            headers={"Content-Type": "application/json"}, method="POST")
        urllib.request.urlopen(dl, timeout=5).read()
        pend = sn.take_pending()
        assert pend and pend[0].url == "https://x/a.mp4"
    finally:
        srv.stop()


def test_engine_sniff_task_and_save_dir():
    tmp = Path(tempfile.mkdtemp())
    eng = _engine(tmp)
    try:
        t = eng.sniff_task(SniffItem("https://x/v.m3u8", page_url="https://x/p"))
        assert t.task_type == "hls" and t.filename == "v"
        assert t.save_path.endswith("视频")
        assert t.referer == "https://x/p"
        t2 = eng.sniff_task(SniffItem("https://x/a.mp3"))
        assert t2.task_type == "file" and t2.save_path.endswith("音频")
        t3 = eng.sniff_task(SniffItem("https://x/img.png"), category="图片")
        assert t3.save_path.endswith("图片")
    finally:
        eng.shutdown()


def test_vault_category_and_rename():
    tmp = Path(tempfile.mkdtemp())
    eng = _engine(tmp)
    try:
        eng.vault.create("pw1234")
        eng.vault.mount("pw1234")
        src = tmp / "pic.png"
        src.write_bytes(b"PNGDATA")
        entry = eng.vault.encrypt_file(src)
        assert entry["category"] == "图片"
        entries = eng.vault.list_entries()
        assert entries[0]["category"] == "图片"
        eng.vault.rename_entry(entries[0]["id"], "renamed.mp3")
        assert eng.vault.list_entries()[0]["category"] == "音频"
        assert eng.vault.list_entries()[0]["display_name"] == "renamed.mp3"
    finally:
        eng.shutdown()


def test_gui_nav_sniff_and_vault_node():
    tmp = Path(tempfile.mkdtemp())
    eng = _engine(tmp)
    eng.vault.create("pw1234")
    win = MainWindow(eng)
    try:
        keys = _keys(win)
        assert "sniff" in keys and "vault" in keys
        vitem = _find_item(win, "vault")
        assert vitem is not None and not vitem.isExpanded()   # 隐私空间默认折叠
        assert vitem.childCount() > 0                          # 空间存在时有分类子节点
        # 任务列表启用右键菜单
        assert win.task_list.contextMenuPolicy() == Qt.CustomContextMenu
        # 设置页可打开隐私空间
        win.settings_page.open_vault_requested.emit(); app.processEvents()
        assert type(win.stack.currentWidget()).__name__ == "VaultPage"
    finally:
        eng.shutdown()


def test_gui_vault_requires_password_each_entry():
    tmp = Path(tempfile.mkdtemp())
    eng = _engine(tmp)
    eng.vault.create("pw1234")
    eng.vault.mount("pw1234")
    win = MainWindow(eng)
    try:
        win._select_nav("vault"); app.processEvents()
        page = win.vault_page
        assert hasattr(page, "unlock_pwd")          # 进入即需密码
        page.unlock_pwd.setText("pw1234"); page._unlock()
        assert eng.vault.is_mounted()
        win._select_nav("recycle"); app.processEvents()
        assert not eng.vault.is_mounted()           # 离开自动上锁
        win._select_nav("vault"); app.processEvents()
        assert hasattr(page, "unlock_pwd")          # 再进入仍需密码
    finally:
        eng.shutdown()


def test_gui_vault_relocks_on_subnav_and_hide():
    """隐私空间内的分类入口切换、以及隐藏/最小化到托盘后，都必须重新输入密码。"""
    from PySide6.QtCore import QEvent
    tmp = Path(tempfile.mkdtemp())
    eng = _engine(tmp)
    eng.vault.create("pw1234")
    eng.vault.mount("pw1234")
    win = MainWindow(eng)
    try:
        win._select_nav("vault"); app.processEvents()
        page = win.vault_page
        page.unlock_pwd.setText("pw1234"); page._unlock()
        assert page.session_unlocked and eng.vault.is_mounted()

        # 切到隐私空间内的分类入口 → 立即失效，需重新输入
        win._select_nav("vcat:视频"); app.processEvents()
        assert not page.session_unlocked and not eng.vault.is_mounted()
        page.unlock_pwd.setText("pw1234"); page._unlock()
        assert page.session_unlocked

        # 隐藏到托盘 → 立即失效
        win.show(); app.processEvents()
        page.unlock_pwd.setText("pw1234"); page._unlock()
        assert page.session_unlocked
        win.hide(); app.processEvents()
        assert not page.session_unlocked and not eng.vault.is_mounted()

        # 最小化 → 立即失效
        win.show(); app.processEvents()
        page.unlock_pwd.setText("pw1234"); page._unlock()
        assert page.session_unlocked
        win.setWindowState(Qt.WindowMinimized)
        win.changeEvent(QEvent(QEvent.WindowStateChange))
        assert win.isMinimized() and not page.session_unlocked
    finally:
        eng.shutdown()


def test_gui_vault_task_anonymized_and_hidden():
    tmp = Path(tempfile.mkdtemp())
    eng = _engine(tmp)
    win = MainWindow(eng)
    try:
        eng.tasks["v1"] = {"id": "v1", "filename": "secret.mp4", "url": "https://x/secret",
                           "status": "running", "task_type": "file", "to_vault": True,
                           "total_size": 100, "downloaded": 50, "speed": 0, "eta": 0,
                           "save_path": "", "result_path": "", "error": "", "note": ""}
        eng.tasks["v2"] = {"id": "v2", "filename": "done.mp4", "url": "https://x/done",
                           "status": "completed", "task_type": "file", "to_vault": True,
                           "total_size": 100, "downloaded": 100, "speed": 0, "eta": 0,
                           "save_path": "", "result_path": "", "error": "", "note": ""}
        eng.tasks["n1"] = {"id": "n1", "filename": "normal.mp4", "url": "https://x/n",
                           "status": "completed", "task_type": "file", "to_vault": False,
                           "total_size": 100, "downloaded": 100, "speed": 0, "eta": 0,
                           "save_path": "", "result_path": "", "error": "", "note": ""}
        win._select_nav("all"); win._set_status_filter("all")
        visible = {tid for tid, _ in win._visible_tasks()}
        assert "v1" in visible and "v2" not in visible and "n1" in visible
        win._refresh_task_list(); app.processEvents()
        w = win.task_list.itemWidget(win._rows["v1"])
        assert "隐私空间" in w.name_lbl.text()
        assert not w.btn_pause.isVisibleTo(w)     # 隐私空间任务仅可删除
        assert not w.btn_folder.isVisibleTo(w)
        wn = win.task_list.itemWidget(win._rows["n1"])
        assert "normal.mp4" in wn.name_lbl.text()
        assert wn.btn_pause.isVisibleTo(wn)
    finally:
        eng.shutdown()


def test_panel_save_location_by_category():
    tmp = Path(tempfile.mkdtemp())
    eng = _engine(tmp)
    win = MainWindow(eng)
    try:
        panel = win.new_task_panel
        panel.show_panel(urls="https://x/movie.mp4")
        tasks = panel.collect_tasks()
        assert tasks and tasks[0].save_path.endswith("视频")
        idx = panel.cat_combo.findData("__custom__")
        panel.cat_combo.setCurrentIndex(idx)
        panel.path_edit.setText(str(tmp / "my"))
        t2 = panel.collect_tasks()
        assert t2[0].save_path == str(tmp / "my")
    finally:
        eng.shutdown()


def test_sniffer_page_lists_and_emits():
    tmp = Path(tempfile.mkdtemp())
    eng = _engine(tmp)
    win = MainWindow(eng)
    try:
        eng.sniffer.add(SniffItem("https://x/a.mp4"))
        win.sniff_page.refresh()
        assert win.sniff_page.listw.count() == 1
        got = {}
        win.sniff_page.download_requested.connect(
            lambda items, cat, vault: got.update(items=items, cat=cat, vault=vault))
        win.sniff_page._download(selected_only=False)
        assert got["items"] and got["items"][0].url == "https://x/a.mp4"
    finally:
        eng.shutdown()


def test_sniffer_page_to_mainwindow_download():
    """嗅探页信号直连主窗口：应能创建任务并透传保存位置/隐私空间选项。"""
    tmp = Path(tempfile.mkdtemp())
    eng = _engine(tmp)
    win = MainWindow(eng)
    try:
        n = len(eng.tasks)
        win.sniff_page.download_requested.emit([SniffItem("https://x/a.mp3")], "音频", False)
        app.processEvents()
        assert len(eng.tasks) == n + 1
        t = list(eng.tasks.values())[-1]
        assert t["save_path"].endswith("音频")
    finally:
        eng.shutdown()


class _FakeTray:
    """offscreen 环境没有真实系统托盘，用它记录托盘通知。"""

    def __init__(self):
        self.messages = []

    def notify(self, title, message):
        self.messages.append((title, message))


def _fake_tray(win):
    tray = _FakeTray()
    win.tray.tray = object()
    win.tray.notify = tray.notify
    return tray


def test_gui_settings_vault_entry_opens_when_hidden():
    """隐藏左侧“隐私空间”入口后，设置页最下方的入口仍能打开隐私空间。"""
    tmp = Path(tempfile.mkdtemp())
    eng = _engine(tmp)
    eng.vault.create("pw1234")
    win = MainWindow(eng)
    try:
        eng.config.set("vault_entry_hidden", True)
        win._rebuild_nav()
        app.processEvents()
        assert _find_item(win, "vault") is None           # 左侧入口已隐藏
        win.settings_page.open_vault_requested.emit()
        app.processEvents()
        assert type(win.stack.currentWidget()).__name__ == "VaultPage"
        assert hasattr(win.vault_page, "unlock_pwd")      # 进入仍需输入密码
        win._select_nav("settings"); app.processEvents()
        assert type(win.stack.currentWidget()).__name__ == "SettingsPage"
    finally:
        eng.shutdown()


def test_gui_close_and_minimize_keep_running_in_tray():
    """关闭/最小化默认缩到系统托盘继续下载，托盘“退出”才真正结束进程。"""
    from PySide6.QtCore import QEvent
    tmp = Path(tempfile.mkdtemp())
    eng = _engine(tmp)
    win = MainWindow(eng)
    try:
        tray = _fake_tray(win)
        win.show(); app.processEvents()
        assert win.close() is False                       # 关闭被拦下，缩到托盘
        assert not win.isVisible() and not eng._stop_event.is_set()
        assert tray.messages                              # 已提示仍在后台运行

        win.showNormal(); app.processEvents()
        win.setWindowState(Qt.WindowMinimized)
        win.changeEvent(QEvent(QEvent.WindowStateChange))
        assert not win.isVisible() and not eng._stop_event.is_set()

        win._quit_app()                                   # 托盘“退出”
        assert eng._stop_event.is_set()
    finally:
        eng.shutdown()


def test_gui_vault_list_view_is_a_table():
    """隐私空间解锁后：表格布局（表头 + 行）、多选批量操作、搜索 / 分类过滤、双击打开。"""
    tmp = Path(tempfile.mkdtemp())
    eng = _engine(tmp)
    eng.vault.create("pw1234")
    eng.vault.mount("pw1234")
    names = ["电影_高清版.mp4", "旅行照片.jpg", "合同扫描件.pdf", "录音备忘.mp3"]
    for n in names:
        src = tmp / n
        src.write_bytes(b"x" * 1024)
        eng.vault.encrypt_file(src, display_name=n)

    win = MainWindow(eng)
    try:
        win._select_nav("vault"); app.processEvents()
        page = win.vault_page
        page.unlock_pwd.setText("pw1234"); page._unlock(); app.processEvents()

        # 表格骨架：表头 + 列表 + 搜索框 + 统计
        assert page.entry_list.objectName() == "vaultList"
        assert page.vault_header.isVisibleTo(page)
        assert page.entry_list.count() == len(names)
        assert page.entry_search.isVisibleTo(page)
        assert str(len(names)) in page.vault_stat.text()
        w0 = page.entry_list.itemWidget(page.entry_list.item(0))
        assert w0.objectName() == "vaultRow" and w0.name_lbl.text()

        # 未选中时批量操作禁用，选中后启用
        assert not page.btn_open.isEnabled() and not page.btn_delete.isEnabled()
        page.entry_list.setCurrentRow(0)
        page.entry_list.item(0).setSelected(True)
        app.processEvents()
        assert page.btn_open.isEnabled() and page.btn_delete.isEnabled()
        assert page.btn_rename.isEnabled()

        # 多选：导出 / 删除按钮保持可用
        page.entry_list.item(1).setSelected(True)
        app.processEvents()
        assert len(page._selected_ids()) == 2
        assert page.btn_delete.isEnabled()

        # 双击 = 打开文件（与主下载列表一致）
        opened = []
        page._open_entry = lambda eid: opened.append(eid)
        page._open_row(page.entry_list.item(0))
        assert opened == [page.entry_list.item(0).data(Qt.UserRole)]

        # 搜索过滤
        page.entry_search.setText("照片"); app.processEvents()
        assert page.entry_list.count() == 1
        page.entry_search.setText("zzz"); app.processEvents()
        assert page.entry_list.count() == 0
        assert page.vault_empty.isVisibleTo(page)          # 空状态提示
        page.entry_search.setText(""); app.processEvents()
        assert page.entry_list.count() == len(names)

        # 分类过滤（左侧 vcat: 入口驱动）
        page.set_category("视频"); page._reload_entries(); app.processEvents()
        assert page.entry_list.count() == 1
        page.set_category(None); page._reload_entries()

        # 隐藏入口开关在解锁视图与空间内都可用
        page._set_entry_hidden(True)
        assert bool(eng.config.get("vault_entry_hidden")) is True
        page._set_entry_hidden(False)
        assert bool(eng.config.get("vault_entry_hidden")) is False
    finally:
        eng.shutdown()


if __name__ == "__main__":
    test_categorizer_helpers(); print("categorizer OK")
    test_sniffer_detection(); print("sniffer detect OK")
    test_sniff_server_endpoints(); print("sniff server OK")
    test_engine_sniff_task_and_save_dir(); print("engine sniff task OK")
    test_vault_category_and_rename(); print("vault category OK")
    test_gui_nav_sniff_and_vault_node(); print("nav OK")
    test_gui_vault_requires_password_each_entry(); print("vault session OK")
    test_gui_vault_relocks_on_subnav_and_hide(); print("vault relock OK")
    test_gui_vault_task_anonymized_and_hidden(); print("vault task OK")
    test_panel_save_location_by_category(); print("panel save OK")
    test_sniffer_page_lists_and_emits(); print("sniff page OK")
    test_sniffer_page_to_mainwindow_download(); print("sniff page -> main OK")
    test_gui_settings_vault_entry_opens_when_hidden(); print("settings vault entry OK")
    test_gui_vault_list_view_is_a_table(); print("vault list view OK")
    test_gui_close_and_minimize_keep_running_in_tray(); print("tray close/minimize OK")
    print("ALL FEATURE TESTS PASSED")
