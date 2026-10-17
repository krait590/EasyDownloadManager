# -*- coding: utf-8 -*-
"""GUI 回归测试（离屏）：导航树、状态/分类筛选、任务卡片高度、隐私空间 PIN、内联新建面板。"""
import os, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt
app = QApplication.instance() or QApplication([])

from edm.config import Config
from edm.database import Database
from edm.engine import DownloadManager
from edm.gui.main_window import MainWindow
from edm.gui.new_task_dialog import NewTaskPanel, extract_links


class _NoBox:
    """离屏测试用的 QMessageBox 替身：避免模态弹窗阻塞测试。"""
    Yes = No = 1
    calls = []

    @classmethod
    def _log(cls, kind, *a, **k):
        cls.calls.append((kind, a[2] if len(a) > 2 else ""))
        return 0

    warning = classmethod(lambda cls, *a, **k: cls._log("warning", *a, **k))
    information = classmethod(lambda cls, *a, **k: cls._log("information", *a, **k))
    critical = classmethod(lambda cls, *a, **k: cls._log("critical", *a, **k))
    question = classmethod(lambda cls, *a, **k: cls._log("question", *a, **k))


def _stub_boxes():
    import edm.gui.pages as pages
    import edm.gui.main_window as mw
    pages.QMessageBox = _NoBox
    mw.QMessageBox = _NoBox


_stub_boxes()


def _make(tmp):
    db = Database(tmp / "g.db")
    engine = DownloadManager(db, Config(db))
    engine.data_dir = tmp / "appdata"
    win = MainWindow(engine)
    engine.start()
    return engine, win


def _keys(win):
    """展平导航树：顶层项 + 其子项。"""
    out = []
    for i in range(win.nav.topLevelItemCount()):
        top = win.nav.topLevelItem(i)
        out.append(top.data(0, Qt.UserRole))
        for j in range(top.childCount()):
            out.append(top.child(j).data(0, Qt.UserRole))
    return out


def _fake(tid, name, status, size=1000, done=1000):
    return {"id": tid, "filename": name, "url": "https://x.example/" + name,
            "status": status, "task_type": "file", "threads": 8,
            "total_size": size, "downloaded": done, "speed": 0, "eta": 0,
            "save_path": "", "result_path": "", "error": "", "note": ""}


def test_nav_tree_and_pages():
    tmp = Path(tempfile.mkdtemp())
    engine, win = _make(tmp)
    try:
        # 「全部下载」为根节点，下挂状态分组 + 类型分类，隐私空间在最下方
        keys = _keys(win)
        assert keys[0] == "all", keys
        cats = [k for k in keys if k.startswith("cat:")]
        assert cats, keys
        root = win.nav.topLevelItem(0)
        assert root.text(0) == "全部下载"
        assert root.isExpanded()
        assert root.child(root.childCount() - 1).data(0, Qt.UserRole) == "vault", keys
        assert keys[1:] == (["st:running", "st:done", "st:failed"] + cats
                            + ["vault", "sniff", "recycle", "chains", "settings"]), keys
        assert win.nav.topLevelItemCount() == 5
        # 状态分组点击后等价于状态筛选
        win._select_nav("st:done"); app.processEvents()
        assert win.status_filter == "done" and win.stack.currentIndex() == 0
        win._select_nav("st:running"); app.processEvents()
        assert win.status_filter == "running"
        win._select_nav("st:failed"); app.processEvents()
        assert win.status_filter == "failed"

        # 点击顶层功能页
        for key, expect in (("recycle", "RecyclePage"), ("chains", "ChainsPage"),
                            ("settings", "SettingsPage"), ("vault", "VaultPage"),
                            ("sniff", "SnifferPage")):
            win._select_nav(key); app.processEvents()
            assert type(win.stack.currentWidget()).__name__ == expect, key

        # 点击「全部」回到任务列表
        win._select_nav("all"); app.processEvents()
        assert win.stack.currentIndex() == 0 and win.category is None

        # 点击分类 → 任务列表 + 分类过滤生效
        win._select_nav("cat:" + cats[0][4:]); app.processEvents()
        assert win.stack.currentIndex() == 0
        assert win.category == cats[0][4:]

        # 设置中隐藏入口后，隐私空间从导航消失
        engine.config.set("vault_entry_hidden", True)
        engine.config_changed.emit(); app.processEvents()
        assert "vault" not in _keys(win)
        engine.config.set("vault_entry_hidden", False)
        engine.config_changed.emit(); app.processEvents()
        assert "vault" in _keys(win)
    finally:
        engine.shutdown()


def test_filters():
    from edm.models import TaskStatus
    tmp = Path(tempfile.mkdtemp())
    engine, win = _make(tmp)
    try:
        engine.tasks.clear()
        engine.tasks.update({
            "a": _fake("a", "电影.mp4", TaskStatus.COMPLETED.value),
            "b": _fake("b", "资料.zip", TaskStatus.RUNNING.value, 1000, 400),
            "c": _fake("c", "坏文件.exe", TaskStatus.FAILED.value, 1000, 0),
            "d": _fake("d", "说明.pdf", TaskStatus.COMPLETED.value),
        })
        win._select_nav("all"); win._set_status_filter("all")
        assert len(list(win._visible_tasks())) == 4
        win._set_status_filter("done")
        assert {t["filename"] for _, t in win._visible_tasks()} == {"电影.mp4", "说明.pdf"}
        win._set_status_filter("running")
        assert [t["filename"] for _, t in win._visible_tasks()] == ["资料.zip"]
        win._set_status_filter("failed")
        assert [t["filename"] for _, t in win._visible_tasks()] == ["坏文件.exe"]
        win._set_status_filter("all")

        # 分类筛选：视频 / 压缩包 / 程序
        assert win._task_category(engine.tasks["a"]) == "视频"
        assert win._task_category(engine.tasks["b"]) == "压缩包"
        assert win._task_category(engine.tasks["c"]) == "程序"
        assert win._task_category(engine.tasks["d"]) == "文档"
        assert win._task_category({"filename": "x.unknownext"}) == "其它"
        win._select_nav("cat:视频"); app.processEvents()
        assert [t["filename"] for _, t in win._visible_tasks()] == ["电影.mp4"]
        # 分类 + 状态叠加
        win._set_status_filter("failed")
        assert list(win._visible_tasks()) == []
        assert "没有任务" in win._empty_lbl.text() or win.scope_lbl.text().startswith("分类：视频")

        # 列表渲染：4 个任务都能建行
        win._select_nav("all"); win._set_status_filter("all")
        win._refresh_task_list(); app.processEvents()
        assert win.task_list.count() == 4
    finally:
        engine.shutdown()

def test_task_card_not_clipped():
    """回归：列表项内边距曾把卡片压扁，导致文件名/状态文字上下被裁切。"""
    from edm.models import TaskStatus
    tmp = Path(tempfile.mkdtemp())
    engine, win = _make(tmp)
    try:
        engine.tasks.clear()
        engine.tasks["a"] = _fake("a", "一个比较长的文件名用于测试文字是否被裁切.mp4",
                                  TaskStatus.COMPLETED.value, 3 * 1024 * 1024)
        win._refresh_task_list(); app.processEvents()
        item = win.task_list.item(0)
        w = win.task_list.itemWidget(item)
        assert w is not None
        need = w.sizeHint().height()
        have = win.task_list.visualItemRect(item).height()
        assert have >= need, f"卡片被裁切：可视高度 {have} < 需要 {need}"
        # 关键：列表曾把卡片控件压得比自身需要更矮，导致文字上下被裁切
        assert w.height() >= need, f"卡片控件被压扁：实际 {w.height()} < 需要 {need}"
        # 隐身模式会改写列表样式，同样不能压扁卡片
        engine.config.set("stealth_mode", True)
        win._update_stealth_ui(); win._refresh_task_list(); app.processEvents()
        item = win.task_list.item(0); w = win.task_list.itemWidget(item)
        assert w.height() >= w.sizeHint().height(), f"隐身模式卡片被压扁：{w.height()}"
    finally:
        engine.shutdown()


def test_vault_pin_and_hidden():
    """隐私空间支持 6 位数字 PIN，且入口可在设置中隐藏。"""
    tmp = Path(tempfile.mkdtemp())
    db = Database(tmp / "g.db")
    engine = DownloadManager(db, Config(db))
    engine.data_dir = tmp / "appdata"
    engine.vault.root = tmp / "vr"; engine.vault.root.mkdir(parents=True, exist_ok=True)
    engine.vault.meta_path = engine.vault.root / "vault_meta.json"
    engine.vault.create("135790", "aes128", pin=True)
    assert engine.vault.pin is True
    import json
    assert json.loads(engine.vault.meta_path.read_text(encoding="utf-8"))["pin"] is True
    engine.vault.mount("135790")
    win = MainWindow(engine)
    engine.start()
    try:
        win._select_nav("vault"); app.processEvents()
        page = win.vault_page
        assert type(win.stack.currentWidget()).__name__ == "VaultPage"
        page._lock_now(); app.processEvents()
        assert "PIN" in page.unlock_pwd.placeholderText()
        assert page.unlock_pwd.maxLength() == 6
        # 错误 PIN 不能解锁，正确 PIN 可以
        page.unlock_pwd.setText("000000"); page._unlock()
        assert not engine.vault.is_mounted()
        page.unlock_pwd.setText("135790"); page._unlock()
        assert engine.vault.is_mounted()

        # 入口隐藏后导航中不再出现
        engine.config.set("vault_entry_hidden", True)
        engine.config_changed.emit(); app.processEvents()
        assert "vault" not in _keys(win)
    finally:
        engine.shutdown()


def test_panel_and_links():
    tmp = Path(tempfile.mkdtemp())
    engine, win = _make(tmp)
    try:
        win.new_task_panel.show_panel(urls="https://a.example/1.zip\nhttps://b.example/2.mp4")
        tasks = win.new_task_panel.collect_tasks()
        assert len(tasks) == 2 and tasks[0].task_type == "file"
        win.new_task_panel.type_combo.setCurrentIndex(5)
        win.new_task_panel.url_edit.setPlainText("magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567")
        assert win.new_task_panel.collect_tasks()[0].task_type == "bt"
        links = extract_links("见 https://x.com/a.zip 和 magnet:?xt=urn:btih:ab")
        assert any(l.startswith("https://x.com/a.zip") for l in links)
        assert any(l.startswith("magnet:") for l in links)
        assert extract_links("普通文本无链接") == []
    finally:
        engine.shutdown()


if __name__ == "__main__":
    test_nav_tree_and_pages(); print("nav tree OK")
    test_filters(); print("filters OK")
    test_task_card_not_clipped(); print("card OK")
    test_vault_pin_and_hidden(); print("vault pin OK")
    test_panel_and_links(); print("panel OK")
    print("ALL GUI TESTS PASSED")
