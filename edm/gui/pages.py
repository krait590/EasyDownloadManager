"""功能页面：回收站、隐私空间、动作链、设置。"""
import os, time, json
from pathlib import Path
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
                               QListWidget, QListWidgetItem, QLineEdit, QComboBox,
                               QFormLayout, QMessageBox, QFileDialog, QCheckBox,
                               QDialog, QDialogButtonBox, QTextEdit, QMenu,
                               QSpinBox, QTableWidget, QTableWidgetItem, QSplitter,
                               QScrollArea, QFrame, QHeaderView)
from PySide6.QtCore import Qt, Signal, QRegularExpression
from PySide6.QtGui import QColor, QCursor, QRegularExpressionValidator
from ..models import ActionChain
from .. import collab, categorizer
from ..sniffer import KIND_LABELS as sniffer_labels
from .theme import format_size, color, repolish, THEME_LABELS
from .vault_list import vault_header, VaultRow


def page_title(text: str) -> QLabel:
    l = QLabel(text); l.setObjectName("pageTitle"); return l


def card_frame() -> QFrame:
    f = QFrame(); f.setObjectName("card"); return f


def scroll_body(parent: QWidget):
    """把页面内容放进可滚动容器，返回 (scroll, body_layout)。"""
    scroll = QScrollArea(parent)
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.NoFrame)
    body = QWidget()
    lay = QVBoxLayout(body)
    lay.setContentsMargins(0, 0, 10, 0)
    lay.setSpacing(14)
    scroll.setWidget(body)
    return scroll, lay


def form_in_card():
    """创建卡片 + 表单，返回 (card, form)。"""
    c = card_frame()
    outer = QVBoxLayout(c)
    outer.setContentsMargins(18, 16, 18, 16)
    form = QFormLayout()
    form.setSpacing(12)
    form.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
    outer.addLayout(form)
    return c, form


def page_header(title: str, subtitle: str = "", actions=None) -> tuple:
    """统一的页面头部：标题 + 说明文字 + 右侧操作按钮。"""
    box = QWidget()
    v = QVBoxLayout(box)
    v.setContentsMargins(0, 0, 0, 0)
    v.setSpacing(4)
    row = QHBoxLayout()
    row.setSpacing(10)
    row.addWidget(page_title(title))
    row.addStretch(1)
    for a in (actions or []):
        row.addWidget(a)
    v.addLayout(row)
    sub = QLabel(subtitle)
    sub.setObjectName("pageSub")
    sub.setWordWrap(True)
    sub.setVisible(bool(subtitle))
    v.addWidget(sub)
    return box, sub


def empty_hint(text: str) -> QListWidgetItem:
    """列表空状态：居中、浅色、不可选中。"""
    it = QListWidgetItem(text)
    it.setTextAlignment(Qt.AlignCenter)
    it.setForeground(QColor(color("FG_FAINT")))
    it.setFlags(Qt.NoItemFlags)
    return it


class RecyclePage(QWidget):
    redownload_requested = Signal(int)
    view_file_requested = Signal(int)

    def __init__(self, db, parent=None):
        super().__init__(parent)
        self.db = db
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        self.filter = QComboBox()
        self.filter.addItems(["全部", "今天", "本周", "本月"])
        self.filter.setFixedWidth(110)
        self.filter.currentIndexChanged.connect(self.refresh)
        head, self.hint = page_header(
            "回收站与历史",
            "已删除或已完成的任务会保留快照记录，右键可查看详情或一键重新下载。",
            [self.filter])
        lay.addWidget(head)

        self.listw = QListWidget()
        self.listw.setContextMenuPolicy(Qt.CustomContextMenu)
        self.listw.customContextMenuRequested.connect(self._menu)
        self.listw.itemDoubleClicked.connect(lambda it: self._show_detail(it.data(Qt.UserRole)))
        lay.addWidget(self.listw, 1)
        self.refresh()

    def refresh(self):
        self.listw.clear()
        rows = self.db.list_snapshots()
        now = time.time()
        f = self.filter.currentIndex()
        shown = 0
        for r in rows:
            t = r["downloaded_at"]
            if f == 1 and time.strftime("%Y-%m-%d", time.localtime(t)) != time.strftime("%Y-%m-%d"): continue
            if f == 2 and t < now - 7 * 86400: continue
            if f == 3 and t < now - 30 * 86400: continue
            src = "历史" if r["source"] == "completed" else "回收站"
            item = QListWidgetItem(f"{src}   {r['filename']}   ·   {format_size(r['total_size'])}   ·   "
                                   f"{time.strftime('%Y-%m-%d %H:%M', time.localtime(t))}")
            item.setData(Qt.UserRole, r["id"])
            if r["source"] == "deleted":
                item.setForeground(QColor(color("WARN")))
            self.listw.addItem(item)
            shown += 1
        if not shown:
            self.listw.addItem(empty_hint("暂无历史记录"))

    def _menu(self, pos):
        item = self.listw.itemAt(pos)
        if not item or item.data(Qt.UserRole) is None: return
        sid = item.data(Qt.UserRole)
        menu = QMenu(self)
        a1 = menu.addAction("查看快照详情")
        a2 = menu.addAction("一键重新下载")
        a3 = menu.addAction("删除快照记录")
        act = menu.exec(self.listw.mapToGlobal(pos))
        if act == a1:
            self._show_detail(sid)
        elif act == a2:
            self.redownload_requested.emit(sid)
        elif act == a3:
            self.db.delete_snapshot(sid)
            self.refresh()

    def _show_detail(self, sid):
        if sid is None: return
        r = self.db.get_snapshot(sid)
        if not r: return
        d = QDialog(self); d.setWindowTitle("快照详情"); d.resize(560, 460)
        lay = QVBoxLayout(d)
        txt = QTextEdit(); txt.setReadOnly(True)
        hdrs = "\n".join(f"{k}: {v}" for k, v in (r.get("response_headers") or {}).items())
        extra = json.dumps(r.get("extra") or {}, ensure_ascii=False, indent=2)
        txt.setPlainText(
            f"URL: {r['url']}\n文件名: {r['filename']}\n保存路径: {r['save_path']}\n"
            f"大小: {format_size(r['total_size'])}\n下载时间: {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(r['downloaded_at']))}\n"
            f"用时: {r['duration']:.1f}s\n线程数: {r['threads']}\n备注: {r['note']}\n\n"
            f"SHA256: {r['sha256'] or '-'}\nMD5: {r['md5'] or '-'}\n\nHTTP 响应头:\n{hdrs or '-'}\n\n扩展信息:\n{extra}")
        lay.addWidget(txt)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(d.reject)
        lay.addWidget(bb)
        d.exec()

class VaultPage(QWidget):
    vault_changed = Signal()

    def __init__(self, engine, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.vault = engine.vault
        self.category = None          # None=全部，否则为分类名
        self.session_unlocked = False  # 是否处于本次“已解锁”会话（离开即失效）
        self.root = QVBoxLayout(self)
        self.root.setContentsMargins(0, 0, 0, 0)
        self.root.setSpacing(0)
        self._build()
        self.refresh()

    def set_category(self, name):
        self.category = name

    def on_leave(self):
        """离开隐私空间：立即失效本次会话，下次进入需重新输入密码。"""
        self.session_unlocked = False
        if not self._has_active_vault_tasks():
            self.vault.lock()
        self._build()

    def _has_active_vault_tasks(self) -> bool:
        for t in list(self.engine.tasks.values()):
            if t.get("to_vault") and t.get("status") in (
                    "queued", "running", "paused", "mirroring"):
                return True
        return False

    def _hide_check(self) -> QCheckBox:
        """隐私空间内的“隐藏入口”开关（隐藏后可从设置页最下方重新打开）。"""
        chk = QCheckBox("隐藏左侧“隐私空间”入口")
        chk.setChecked(bool(self.engine.config.get("vault_entry_hidden", False)))
        chk.setToolTip("隐藏后可从 设置 → 页面最下方“隐私空间”重新打开")
        chk.toggled.connect(self._set_entry_hidden)
        return chk

    def _set_entry_hidden(self, on: bool):
        self.engine.config.set("vault_entry_hidden", bool(on))
        self.engine.config_changed.emit()

    @staticmethod
    def _tool_button(glyph: str, tip: str, slot, text: str, primary: bool = False) -> QPushButton:
        """工具条按钮：图标 + 文字（与下载列表同一套 IDM 风格）。"""
        b = QPushButton(f"{glyph}  {text}" if text else glyph)
        b.setObjectName("toolBtnPrimary" if primary else "toolBtn")
        b.setCursor(Qt.PointingHandCursor)
        b.setToolTip(tip)
        b.setMinimumHeight(32)
        b.clicked.connect(slot)
        return b

    @staticmethod
    def _vdivider() -> QFrame:
        line = QFrame()
        line.setObjectName("divider")
        line.setFixedWidth(1)
        line.setFixedHeight(22)
        return line

    def _clear(self):
        while self.root.count():
            it = self.root.takeAt(0)
            w = it.widget()
            if w:
                w.setParent(None)
                w.deleteLater()

    def _build(self):
        self._clear()
        v = self.vault
        if not v.exists():
            self._build_create()
        elif not self.session_unlocked or not v.is_mounted():
            self._build_unlock()
        else:
            self._build_list()

    def _build_create(self):
        scroll, body = scroll_body(self)
        head, _sub = page_header(
            "隐私空间",
            "在 EDM 内部创建受密码保护的隐藏存储区。下载时可勾选“保存到隐私空间”，文件将直接加密写入，不经明文落盘。")
        body.addWidget(head)
        body.addStretch(1)

        card = QFrame(); card.setObjectName("lockCard"); card.setMaximumWidth(460)
        v = QVBoxLayout(card); v.setContentsMargins(26, 24, 26, 22); v.setSpacing(10)
        ico = QLabel("🔒"); ico.setObjectName("lockIcon"); ico.setAlignment(Qt.AlignCenter)
        v.addWidget(ico)
        title = QLabel("创建隐私空间"); title.setObjectName("lockTitle")
        title.setAlignment(Qt.AlignCenter)
        v.addWidget(title)
        sub = QLabel("设置一个密码或 6 位 PIN 码；忘记密码将无法找回，空间内文件也无法解密。")
        sub.setObjectName("faint"); sub.setAlignment(Qt.AlignCenter); sub.setWordWrap(True)
        v.addWidget(sub)

        self.pwd1 = QLineEdit(); self.pwd1.setEchoMode(QLineEdit.Password)
        self.pwd1.setPlaceholderText("至少 4 位"); self.pwd1.setMinimumHeight(32)
        self.pwd2 = QLineEdit(); self.pwd2.setEchoMode(QLineEdit.Password)
        self.pwd2.setPlaceholderText("再次输入密码"); self.pwd2.setMinimumHeight(32)
        self.pwd2.returnPressed.connect(self._create)
        v.addWidget(self.pwd1); v.addWidget(self.pwd2)

        self.pin_chk = QCheckBox("使用 6 位数字 PIN 码（更好记，安全性略低于长密码）")
        self.pin_chk.setToolTip("勾选后密码固定为 6 位数字，像手机解锁一样输入")
        self.pin_chk.toggled.connect(self._toggle_pin_mode)
        v.addWidget(self.pin_chk)

        note = QLabel("统一使用 AES-128-GCM（PBKDF2 派生密钥）加密，无需手动选择加密方式。")
        note.setObjectName("faint"); note.setWordWrap(True)
        v.addWidget(note)

        v.addWidget(self._hide_check())

        btn = QPushButton("创建隐私空间"); btn.setObjectName("primary"); btn.setMinimumHeight(34)
        btn.clicked.connect(self._create)
        v.addWidget(btn)

        wrap = QHBoxLayout()
        wrap.addStretch(1); wrap.addWidget(card); wrap.addStretch(1)
        body.addLayout(wrap)
        body.addStretch(2)
        self.root.addWidget(scroll)

    def _toggle_pin_mode(self, on: bool):
        """切换 6 位数字 PIN 模式：限制输入为数字并固定长度。"""
        rx = QRegularExpression(r"\d{0,6}" if on else r".{0,64}")
        val = QRegularExpressionValidator(rx, self)
        for e, base in ((self.pwd1, "至少 4 位"), (self.pwd2, "再次输入密码")):
            e.setValidator(val)
            e.setMaxLength(6 if on else 64)
            e.setPlaceholderText("6 位数字" if on else base)
            e.clear()

    def _create(self):
        p1, p2 = self.pwd1.text(), self.pwd2.text()
        is_pin = self.pin_chk.isChecked()
        if is_pin and (len(p1) != 6 or not p1.isdigit()):
            QMessageBox.warning(self, "提示", "PIN 码必须是 6 位数字"); return
        if not p1 or p1 != p2:
            QMessageBox.warning(self, "提示", "密码为空或两次输入不一致"); return
        if not is_pin and len(p1) < 4:
            QMessageBox.warning(self, "提示", "密码至少 4 位"); return
        lvl = "aes128"          # 固定使用一种较稳妥的加密方式，不再让用户选择
        try:
            self.vault.create(p1, lvl, pin=is_pin)
            self.engine.config.set("vault_level", lvl)
            self.engine.config.set("vault_enabled", True)
        except Exception as e:
            QMessageBox.critical(self, "创建失败", str(e))
            return
        self.session_unlocked = True
        QMessageBox.information(self, "成功", "隐私空间已创建并挂载")
        self._build(); self.vault_changed.emit()

    def _build_unlock(self):
        scroll, body = scroll_body(self)
        lvl = {"aes128": "AES-128-GCM", "aes256": "AES-256-GCM", "xor": "XOR"}.get(self.vault.level, "")
        is_pin = bool(self.vault.pin)
        head, _sub = page_header(
            "隐私空间", "隐私空间相当于一个需要密码才能打开的下载器：每次进入都必须重新输入密码。")
        body.addWidget(head)
        body.addStretch(1)

        card = QFrame(); card.setObjectName("lockCard"); card.setMaximumWidth(470)
        v = QVBoxLayout(card); v.setContentsMargins(26, 24, 26, 22); v.setSpacing(10)
        ico = QLabel("🔒"); ico.setObjectName("lockIcon"); ico.setAlignment(Qt.AlignCenter)
        v.addWidget(ico)
        title = QLabel("隐私空间已锁定"); title.setObjectName("lockTitle")
        title.setAlignment(Qt.AlignCenter)
        v.addWidget(title)
        sub = QLabel(f"加密级别 {lvl}　·　{'输入 6 位 PIN 码' if is_pin else '输入密码'}后即可查看内部文件")
        sub.setObjectName("faint"); sub.setAlignment(Qt.AlignCenter); sub.setWordWrap(True)
        v.addWidget(sub)

        self.unlock_pwd = QLineEdit(); self.unlock_pwd.setEchoMode(QLineEdit.Password)
        if is_pin:
            self.unlock_pwd.setMaxLength(6)
            self.unlock_pwd.setValidator(QRegularExpressionValidator(QRegularExpression(r"\d{0,6}"), self))
        self.unlock_pwd.setPlaceholderText("请输入 6 位 PIN 码" if is_pin else "输入密码")
        self.unlock_pwd.setMinimumHeight(34)
        self.unlock_pwd.returnPressed.connect(self._unlock)
        v.addWidget(self.unlock_pwd)

        btn = QPushButton("解锁"); btn.setObjectName("primary"); btn.setMinimumHeight(34)
        btn.clicked.connect(self._unlock)
        v.addWidget(btn)
        v.addWidget(self._hide_check())

        row = QHBoxLayout()
        row.addStretch(1)
        dbtn = QPushButton("销毁隐私空间…"); dbtn.setObjectName("link")
        dbtn.setCursor(Qt.PointingHandCursor)
        dbtn.setToolTip("安全擦除全部加密文件，无法恢复")
        dbtn.clicked.connect(self._destroy)
        row.addWidget(dbtn); row.addStretch(1)
        v.addLayout(row)

        wrap = QHBoxLayout()
        wrap.addStretch(1); wrap.addWidget(card); wrap.addStretch(1)
        body.addLayout(wrap)
        body.addStretch(2)
        self.root.addWidget(scroll)
        self.unlock_pwd.setFocus()

    def _unlock(self):
        try:
            self.vault.mount(self.unlock_pwd.text())
        except Exception as e:
            QMessageBox.warning(self, "解锁失败", str(e)); return
        self.session_unlocked = True
        self._build(); self.vault_changed.emit()

    def _destroy(self):
        if QMessageBox.question(self, "确认", "销毁将安全擦除所有加密文件且无法恢复，确定继续？") != QMessageBox.Yes:
            return
        self.vault.destroy()
        self._build(); self.vault_changed.emit()

    def _build_list(self):
        lay = QVBoxLayout()
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        badge = QLabel("已解锁")
        badge.setObjectName("badgeOk")
        btn_lock = QPushButton("锁定")
        btn_lock.setCursor(Qt.PointingHandCursor)
        btn_lock.setToolTip("立即锁定隐私空间，再次进入需重新输入密码")
        btn_lock.clicked.connect(self._lock_now)
        btn_pwd = QPushButton("更改密码")
        btn_pwd.setCursor(Qt.PointingHandCursor)
        btn_pwd.setToolTip("修改隐私空间的密码或 PIN 码")
        btn_pwd.clicked.connect(self._change_pwd)
        self.btn_more = QPushButton("⋯")
        self.btn_more.setObjectName("iconBtn")
        self.btn_more.setFixedSize(30, 30)
        self.btn_more.setCursor(Qt.PointingHandCursor)
        self.btn_more.setToolTip("更多操作（隐藏入口 / 解密临时目录 / 销毁隐私空间）")
        self.btn_more.clicked.connect(lambda: self._more_menu(self.btn_more))
        head, self.vault_sub = page_header(
            "隐私空间",
            "双击文件即可打开；离开本页、切换左侧入口或最小化到托盘都会自动锁定，再次进入需重新输入密码。",
            [badge, btn_lock, btn_pwd, self.btn_more])
        lay.addWidget(head)

        bar = QFrame(); bar.setObjectName("toolbar")
        h = QHBoxLayout(bar); h.setContentsMargins(8, 6, 8, 6); h.setSpacing(2)
        self.btn_import = self._tool_button(
            "🔒", "把一个本地文件加密存入隐私空间", self._import_file, "加密导入", primary=True)
        h.addWidget(self.btn_import)
        h.addWidget(self._vdivider())
        self.btn_open = self._tool_button("📂", "解密到临时目录并打开", self._open_selected, "打开")
        self.btn_export = self._tool_button("⤓", "解密导出到指定文件夹", self._export_selected, "导出")
        self.btn_rename = self._tool_button("✎", "重命名条目（仅改显示名，密文不变）", self._rename_selected, "重命名")
        self.btn_delete = self._tool_button("🗑", "从隐私空间删除（不可恢复）", self._delete_selected, "删除")
        self.btn_props = self._tool_button("ⓘ", "查看条目属性", self._props_selected, "属性")
        for b in (self.btn_open, self.btn_export, self.btn_rename, self.btn_delete, self.btn_props):
            h.addWidget(b)
        h.addStretch(1)

        self.entry_search = QLineEdit()
        self.entry_search.setPlaceholderText("搜索文件名 / 备注")
        self.entry_search.setClearButtonEnabled(True)
        self.entry_search.setFixedWidth(200)
        self.entry_search.textChanged.connect(lambda _t: self._reload_entries())
        h.addWidget(self.entry_search)
        self.vault_stat = QLabel("")
        self.vault_stat.setObjectName("faint")
        h.addWidget(self.vault_stat)
        lay.addWidget(bar)

        self.vault_header = vault_header()
        lay.addWidget(self.vault_header)

        self.entry_list = QListWidget()
        self.entry_list.setObjectName("vaultList")
        self.entry_list.setSpacing(0)
        self.entry_list.setAlternatingRowColors(True)
        self.entry_list.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.entry_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.entry_list.setSelectionMode(QListWidget.ExtendedSelection)
        self.entry_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.entry_list.customContextMenuRequested.connect(self._entry_menu)
        self.entry_list.itemDoubleClicked.connect(self._open_row)
        self.entry_list.itemSelectionChanged.connect(self._sync_row_selection)
        self.entry_list.verticalScrollBar().rangeChanged.connect(self._sync_vault_header_width)
        lay.addWidget(self.entry_list, 1)

        self.vault_empty = QFrame()
        self.vault_empty.setObjectName("emptyState")
        ev = QVBoxLayout(self.vault_empty)
        ev.setContentsMargins(0, 0, 0, 0)
        ev.setSpacing(8)
        ev.addStretch(1)
        ico = QLabel("🔒"); ico.setAlignment(Qt.AlignCenter)
        ico.setStyleSheet("font-size: 38px;")
        ev.addWidget(ico)
        self._empty_title = QLabel("隐私空间为空")
        self._empty_title.setObjectName("heroTitle")
        self._empty_title.setAlignment(Qt.AlignCenter)
        ev.addWidget(self._empty_title)
        self._empty_sub = QLabel("点击左上角「🔒 加密导入」，把本地文件加密保存进来")
        self._empty_sub.setObjectName("heroSub")
        self._empty_sub.setAlignment(Qt.AlignCenter)
        ev.addWidget(self._empty_sub)
        ev.addStretch(1)
        lay.addWidget(self.vault_empty, 1)
        self.vault_empty.setVisible(False)

        w = QWidget(); w.setLayout(lay)
        self.root.addWidget(w)
        self._rows = {}
        self._reload_entries()

    def _reload_entries(self):
        if not hasattr(self, "entry_list"): return
        self.entry_list.clear()
        self._rows = {}
        entries = self.vault.list_entries()
        if self.category:
            entries = [e for e in entries if (e.get("category") or "其它") == self.category]
        kw = self.entry_search.text().strip().lower() if hasattr(self, "entry_search") else ""
        if kw:
            entries = [e for e in entries
                       if kw in (e.get("display_name") or "").lower()
                       or kw in (e.get("note") or "").lower()]
        total = 0
        for e in entries:
            item = QListWidgetItem()
            item.setData(Qt.UserRole, e["id"])
            row = VaultRow(e)
            row.action_requested.connect(self._on_row_action)
            hint = row.sizeHint()
            row.setMinimumHeight(hint.height())
            item.setSizeHint(hint)
            self.entry_list.addItem(item)
            self.entry_list.setItemWidget(item, row)
            self._rows[e["id"]] = item
            total += e.get("size", 0)
        if hasattr(self, "vault_empty"):
            self.vault_empty.setVisible(not entries)
            self.vault_header.setVisible(bool(entries))
            self.entry_list.setVisible(bool(entries))
            if not entries:
                if kw:
                    self._empty_title.setText("没有匹配的文件")
                    self._empty_sub.setText("换个关键词试试，或清空右上角搜索框")
                elif self.category:
                    self._empty_title.setText(f"“{self.category}”分类下暂无文件")
                    self._empty_sub.setText("点击左上角「🔒 加密导入」添加，或切换左侧其它分类")
                else:
                    self._empty_title.setText("隐私空间为空")
                    self._empty_sub.setText("点击左上角「🔒 加密导入」，把本地文件加密保存进来")
        if hasattr(self, "vault_stat"):
            self.vault_stat.setText(f"共 {len(entries)} 个文件 · {format_size(total)}")
        self._sync_row_selection()

    # ---------- 选中态与工具条 ----------
    def _selected_ids(self):
        return [i.data(Qt.UserRole) for i in self.entry_list.selectedItems()
                if i.data(Qt.UserRole) is not None]

    def _current_id(self):
        item = self.entry_list.currentItem()
        if item is not None and item.data(Qt.UserRole) is not None:
            return item.data(Qt.UserRole)
        ids = self._selected_ids()
        return ids[0] if ids else None

    def _sync_row_selection(self):
        """行内高亮 + 按选中数量启用 / 禁用工具条按钮。"""
        selected = set(self._selected_ids())
        for eid, item in getattr(self, "_rows", {}).items():
            w = self.entry_list.itemWidget(item)
            if w is not None:
                w.setProperty("selected", "1" if eid in selected else "0")
                repolish(w)
        self._update_actions()

    def _update_actions(self):
        n = len(self._selected_ids())
        for b in (getattr(self, "btn_open", None), getattr(self, "btn_export", None),
                  getattr(self, "btn_delete", None), getattr(self, "btn_props", None)):
            if b is not None:
                b.setEnabled(n > 0)
        if getattr(self, "btn_rename", None) is not None:
            self.btn_rename.setEnabled(n == 1)

    def _sync_vault_header_width(self, *_args):
        """表头右侧预留滚动条宽度，保证与数据行列对齐。"""
        try:
            sb = self.entry_list.verticalScrollBar()
            extra = sb.sizeHint().width() if sb.isVisible() else 0
            lay = self.vault_header.layout()
            m = lay.contentsMargins()
            lay.setContentsMargins(m.left(), m.top(), 10 + extra, m.bottom())
        except Exception:
            pass

    # ---------- 行内操作 ----------
    def _open_row(self, item):
        """双击条目：解密到临时目录并打开（与下载列表的双击行为一致）。"""
        if item is not None:
            self._open_entry(item.data(Qt.UserRole))

    def _on_row_action(self, eid, action):
        if action == "open":
            self._open_entry(eid)
        elif action == "export":
            self._export(eid)
        elif action == "delete":
            self._delete_entries([eid])

    def _more_menu(self, btn=None):
        """页面右上角“⋯”：收纳不常用与危险操作，避免界面拥挤。"""
        menu = QMenu(self)
        a_hide = menu.addAction("隐藏左侧“隐私空间”入口")
        a_hide.setCheckable(True)
        a_hide.setChecked(bool(self.engine.config.get("vault_entry_hidden", False)))
        menu.addSeparator()
        a_temp = menu.addAction("打开解密临时目录")
        menu.addSeparator()
        a_destroy = menu.addAction("销毁隐私空间…")
        pos = btn.mapToGlobal(btn.rect().bottomLeft()) if btn is not None else QCursor.pos()
        act = menu.exec(pos)
        if act == a_hide:
            self._set_entry_hidden(a_hide.isChecked())
        elif act == a_temp:
            self._open_temp_dir()
        elif act == a_destroy:
            self._destroy()

    def _open_temp_dir(self):
        from .task_menu import reveal_local
        reveal_local(str(self._entry_open_dir()))

    def _set_category(self, key):
        self.category = None if key == "__all__" else key
        for k, b in getattr(self, "_cat_btns", {}).items():
            b.setChecked(k == key)
        self._reload_entries()

    def _lock_now(self):
        self.vault.lock()
        self._build(); self.vault_changed.emit()

    def _entry_menu(self, pos):
        item = self.entry_list.itemAt(pos)
        if not item or item.data(Qt.UserRole) is None:
            return
        if not item.isSelected():
            self.entry_list.setCurrentItem(item)
        eid = item.data(Qt.UserRole)
        ids = self._selected_ids() or [eid]
        many = len(ids) > 1
        name = self._entry_name(eid)
        menu = QMenu(self)
        a_open = menu.addAction("打开")
        a_export = menu.addAction(f"导出（解密）{len(ids)} 个文件到…" if many else "导出（解密）到…")
        a_folder = menu.addAction("打开解密临时目录")
        menu.addSeparator()
        a_rename = menu.addAction("重命名…")
        a_del = menu.addAction(f"删除 {len(ids)} 个文件" if many else "删除")
        menu.addSeparator()
        a_copy = menu.addAction("复制文件名")
        a_props = menu.addAction("属性")
        act = menu.exec(self.entry_list.mapToGlobal(pos))
        if act == a_open:
            self._open_entry(eid)
        elif act == a_export:
            self._export_many(ids)
        elif act == a_folder:
            self._open_temp_dir()
        elif act == a_rename:
            self._rename_entry(eid, name)
        elif act == a_del:
            self._delete_entries(ids)
        elif act == a_copy:
            from .task_menu import copy_text
            copy_text(name)
        elif act == a_props:
            self._entry_props(eid, name)

    def _entry_name(self, eid) -> str:
        for e in self.vault.list_entries():
            if e["id"] == eid:
                return e.get("display_name") or ""
        return ""

    def _entry_open_dir(self) -> Path:
        d = Path(self.engine.data_dir) / "vault_open"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _open_entry(self, eid):
        try:
            p = self.vault.extract(eid, self._entry_open_dir())
            from .task_menu import open_local
            if not open_local(str(p)):
                QMessageBox.information(self, "提示", "无法打开文件")
        except Exception as e:
            QMessageBox.critical(self, "打开失败", str(e))

    def _open_entry_folder(self, eid):
        try:
            p = self.vault.extract(eid, self._entry_open_dir())
            from .task_menu import reveal_local
            reveal_local(str(p))
        except Exception as e:
            QMessageBox.critical(self, "失败", str(e))

    def _rename_entry(self, eid, name):
        from PySide6.QtWidgets import QInputDialog
        new_name, ok = QInputDialog.getText(self, "重命名", "新名称：", text=name)
        if not ok or not new_name.strip():
            return
        try:
            self.vault.rename_entry(eid, new_name.strip())
            self._reload_entries(); self.vault_changed.emit()
        except Exception as e:
            QMessageBox.critical(self, "重命名失败", str(e))

    def _entry_props(self, eid, name):
        row = self.vault.db.get_vault_entry(eid) or {}
        level_label = {"aes128": "AES-128-GCM", "aes256": "AES-256-GCM",
                       "xor": "XOR"}.get(row.get("level"), "-")
        d = QDialog(self); d.setWindowTitle("属性"); d.resize(480, 340)
        lay = QVBoxLayout(d)
        txt = QTextEdit(); txt.setReadOnly(True)
        txt.setPlainText(
            f"名称：{name or '-'}\n"
            f"分类：{row.get('category') or '其它'}\n"
            f"大小：{format_size(row.get('size') or 0)}\n"
            f"加密方式：{level_label}\n"
            f"加密文件名：{row.get('enc_name') or '-'}\n"
            f"存入时间：{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(row.get('created_at') or 0))}\n"
            f"备注：{row.get('note') or '-'}")
        lay.addWidget(txt)
        bb = QDialogButtonBox(QDialogButtonBox.Close); bb.rejected.connect(d.reject)
        lay.addWidget(bb)
        d.exec()

    def _export_selected(self):
        ids = self._selected_ids()
        if not ids:
            QMessageBox.information(self, "提示", "请先选择要导出的文件"); return
        self._export_many(ids)

    def _export_many(self, ids):
        """把选中的一个或多个条目解密导出到同一个目录。"""
        ids = [i for i in (ids or []) if i is not None]
        if not ids:
            return
        d = QFileDialog.getExistingDirectory(self, "选择导出目录")
        if not d:
            return
        done = 0
        for eid in ids:
            try:
                self.vault.extract(eid, Path(d))
                done += 1
            except Exception as e:
                QMessageBox.critical(self, "导出失败", str(e)); return
        QMessageBox.information(
            self, "完成",
            f"已导出 {done} 个文件到：{d}" if done > 1 else f"已导出到：{d}")

    def _open_selected(self):
        eid = self._current_id()
        if eid is None:
            QMessageBox.information(self, "提示", "请先选择要打开的文件"); return
        self._open_entry(eid)

    def _rename_selected(self):
        eid = self._current_id()
        if eid is None:
            QMessageBox.information(self, "提示", "请先选择要重命名的文件"); return
        self._rename_entry(eid, self._entry_name(eid))

    def _delete_selected(self):
        ids = self._selected_ids()
        if not ids:
            QMessageBox.information(self, "提示", "请先选择要删除的文件"); return
        self._delete_entries(ids)

    def _delete_entries(self, ids):
        ids = [i for i in (ids or []) if i is not None]
        if not ids:
            return
        tip = ("删除后无法恢复，确定删除该文件？" if len(ids) == 1
               else f"删除后无法恢复，确定删除选中的 {len(ids)} 个文件？")
        if QMessageBox.question(self, "确认", tip) != QMessageBox.Yes:
            return
        for eid in ids:
            self.vault.delete_entry(eid)
        self._reload_entries(); self.vault_changed.emit()

    def _props_selected(self):
        eid = self._current_id()
        if eid is None:
            QMessageBox.information(self, "提示", "请先选择文件"); return
        self._entry_props(eid, self._entry_name(eid))

    def _export(self, eid):
        """单个条目导出（行内图标 / 右键菜单用）。"""
        self._export_many([eid])

    def _import_file(self):
        f, _ = QFileDialog.getOpenFileName(self, "选择要加密的文件")
        if not f: return
        try:
            entry = self.vault.encrypt_file(Path(f))
            self._reload_entries(); self.vault_changed.emit()
            QMessageBox.information(self, "完成", f"已加密存入：{entry.get('display_name') or Path(f).name}")
        except Exception as e:
            QMessageBox.critical(self, "加密失败", str(e))

    def _change_pwd(self):
        d = QDialog(self); d.setWindowTitle("更改密码 / PIN 码"); d.resize(400, 250)
        lay = QVBoxLayout(d)
        f = QFormLayout()
        p1 = QLineEdit(); p1.setEchoMode(QLineEdit.Password)
        p2 = QLineEdit(); p2.setEchoMode(QLineEdit.Password)
        pin_chk = QCheckBox("使用 6 位数字 PIN 码")
        pin_chk.setChecked(bool(self.vault.pin))
        val = QRegularExpressionValidator(QRegularExpression(r".{0,64}"), d)
        p1.setValidator(val); p2.setValidator(val)
        f.addRow("新密码：", p1); f.addRow("确认：", p2); f.addRow("", pin_chk)
        lay.addLayout(f)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        lay.addWidget(bb)

        def toggle(on: bool):
            rx = QRegularExpression(r"\d{0,6}" if on else r".{0,64}")
            v = QRegularExpressionValidator(rx, d)
            for e, base in ((p1, "至少 4 位"), (p2, "再次输入")):
                e.setValidator(v)
                e.setMaxLength(6 if on else 64)
                e.setPlaceholderText("6 位数字" if on else base)
                e.clear()
        pin_chk.toggled.connect(toggle)
        toggle(pin_chk.isChecked())

        def ok():
            is_pin = pin_chk.isChecked()
            if is_pin and (len(p1.text()) != 6 or not p1.text().isdigit()):
                QMessageBox.warning(d, "提示", "PIN 码必须是 6 位数字"); return
            if p1.text() != p2.text() or not p1.text():
                QMessageBox.warning(d, "提示", "密码为空或不一致"); return
            if not is_pin and len(p1.text()) < 4:
                QMessageBox.warning(d, "提示", "密码至少 4 位"); return
            try:
                self.vault.pin = is_pin
                self.vault.change_password(p1.text())
                d.accept(); QMessageBox.information(self, "完成", "PIN 码已设置" if is_pin else "密码已更改")
            except Exception as e:
                QMessageBox.critical(d, "失败", str(e))
        bb.accepted.connect(ok); bb.rejected.connect(d.reject)
        d.exec()

    def refresh(self):
        self._build()

class ChainsPage(QWidget):
    def __init__(self, engine, parent=None):
        super().__init__(parent)
        self.engine = engine
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        btn_add = QPushButton("新建"); btn_add.setObjectName("primary"); btn_add.clicked.connect(self._add)
        btn_imp = QPushButton("导入 .edmchain"); btn_imp.clicked.connect(self._import)
        head, _sub = page_header(
            "动作链",
            "下载完成后按条件自动处理文件：条件（扩展名 / 大小 / 正则）→ 动作（移动 / 重命名 / 解压 / 运行脚本）。",
            [btn_add, btn_imp])
        lay.addWidget(head)

        self.listw = QListWidget()
        self.listw.itemDoubleClicked.connect(lambda it: self._edit(it.data(Qt.UserRole)))
        self.listw.setContextMenuPolicy(Qt.CustomContextMenu)
        self.listw.customContextMenuRequested.connect(self._menu)
        lay.addWidget(self.listw, 1)

        self.refresh()

    def refresh(self):
        self.listw.clear()
        rows = self.engine.db.list_chains()
        for c in rows:
            flag = "启用" if c["enabled"] else "停用"
            item = QListWidgetItem(f"[{flag}]  {c['name']}   ·   触发：下载完成   ·   "
                                   f"{len(c['conditions'])} 个条件 / {len(c['actions'])} 个动作")
            item.setData(Qt.UserRole, c["id"])
            if not c["enabled"]:
                item.setForeground(QColor(color("FG_DIM")))
            self.listw.addItem(item)
        if not rows:
            self.listw.addItem(empty_hint("还没有动作链，点击右上角“新建”创建第一条"))

    def _menu(self, pos):
        item = self.listw.itemAt(pos)
        if not item or item.data(Qt.UserRole) is None: return
        cid = item.data(Qt.UserRole)
        c = self.engine.db.get_chain(cid)
        menu = QMenu(self)
        a1 = menu.addAction("编辑")
        a2 = menu.addAction("启用 / 停用")
        a3 = menu.addAction("导出 .edmchain")
        a4 = menu.addAction("删除")
        act = menu.exec(self.listw.mapToGlobal(pos))
        if act == a1:
            self._edit(cid)
        elif act == a2:
            self.engine.db.execute("UPDATE chains SET enabled=? WHERE id=?", (0 if c["enabled"] else 1, cid))
            self.refresh()
        elif act == a3:
            f, _ = QFileDialog.getSaveFileName(self, "导出动作链", c["name"] + ".edmchain", "*.edmchain")
            if f:
                collab.export_chain(ActionChain.from_dict(c), Path(f))
        elif act == a4:
            self.engine.db.delete_chain(cid)
            self.refresh()

    def _add(self):
        d = ChainEditorDialog(None, self.engine.db)
        if d.exec():
            self.refresh()

    def _edit(self, cid):
        c = self.engine.db.get_chain(cid)
        d = ChainEditorDialog(ActionChain.from_dict(c), self.engine.db)
        if d.exec():
            self.refresh()

    def _import(self, path: str = ""):
        f = path if isinstance(path, str) else ""
        if not f:
            f, _ = QFileDialog.getOpenFileName(self, "导入动作链", "", "*.edmchain")
            if not f: return
        try:
            c = collab.import_chain(Path(f))
            self.engine.db.save_chain({"name": c.name, "trigger": c.trigger,
                                       "conditions": c.conditions, "actions": c.actions})
            self.refresh()
        except Exception as e:
            QMessageBox.critical(self, "导入失败", str(e))


class ChainEditorDialog(QDialog):
    def __init__(self, chain, db, parent=None):
        super().__init__(parent)
        self.db = db
        self.chain = chain or ActionChain()
        self.setWindowTitle("动作链编辑器")
        self.resize(720, 580)
        lay = QVBoxLayout(self)
        lay.setSpacing(12)
        f = QFormLayout()
        self.name_edit = QLineEdit(self.chain.name)
        self.name_edit.setPlaceholderText("例如：电视剧下载后整理")
        f.addRow("名称：", self.name_edit)
        lay.addLayout(f)

        split = QSplitter(Qt.Horizontal)
        lc = QWidget(); lcl = QVBoxLayout(lc); lcl.setSpacing(8)
        lcl.addWidget(QLabel("条件（全部满足才执行）："))
        self.cond_list = QListWidget(); lcl.addWidget(self.cond_list)
        cb = QHBoxLayout()
        b_add_c = QPushButton("+ 条件"); b_add_c.clicked.connect(self._add_cond); cb.addWidget(b_add_c)
        b_del_c = QPushButton("删除"); b_del_c.clicked.connect(lambda: self._del_item(self.cond_list, "cond")); cb.addWidget(b_del_c)
        cb.addStretch(1)
        lcl.addLayout(cb)
        split.addWidget(lc)

        ra = QWidget(); ral = QVBoxLayout(ra); ral.setSpacing(8)
        ral.addWidget(QLabel("动作（按顺序执行）："))
        self.act_list = QListWidget(); ral.addWidget(self.act_list)
        ab = QHBoxLayout()
        b_add_a = QPushButton("+ 动作"); b_add_a.clicked.connect(self._add_act); ab.addWidget(b_add_a)
        b_del_a = QPushButton("删除"); b_del_a.clicked.connect(lambda: self._del_item(self.act_list, "act")); ab.addWidget(b_del_a)
        b_up = QPushButton("↑"); b_up.setFixedWidth(38); b_up.clicked.connect(lambda: self._move(self.act_list, -1)); ab.addWidget(b_up)
        b_dn = QPushButton("↓"); b_dn.setFixedWidth(38); b_dn.clicked.connect(lambda: self._move(self.act_list, 1)); ab.addWidget(b_dn)
        ab.addStretch(1)
        ral.addLayout(ab)
        split.addWidget(ra)
        split.setSizes([300, 400])
        lay.addWidget(split, 1)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("保存")
        bb.button(QDialogButtonBox.Cancel).setText("取消")
        bb.accepted.connect(self._save); bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self._load_items()

    def _load_items(self):
        for c in self.chain.conditions:
            self.cond_list.addItem(self._cond_text(c))
        for a in self.chain.actions:
            self.act_list.addItem(self._act_text(a))

    def _cond_text(self, c):
        t = c.get("type")
        if t == "file_extension": return f"扩展名 ∈ {', '.join(c.get('match', []))}"
        if t == "size_range": return f"大小 {c.get('min', 0)} ~ {c.get('max', 0)} B"
        if t == "regex": return f"文件名正则: {c.get('pattern', '')}"
        if t == "url_match": return f"URL 正则: {c.get('pattern', '')}"
        return str(c)

    def _act_text(self, a):
        t = a.get("type")
        if t == "move": return f"移动 → {a.get('destination', '')}"
        if t == "rename": return f"重命名: {a.get('pattern', '')}"
        if t == "unzip": return f"解压 → {a.get('destination', '')}"
        if t == "run_script": return f"运行脚本: {a.get('path', '')} {a.get('args', '')}"
        if t == "delete": return "删除文件"
        return str(a)

    def _add_cond(self):
        d = QDialog(self); d.setWindowTitle("添加条件"); d.resize(440, 240)
        lay = QVBoxLayout(d)
        cb = QComboBox(); cb.addItems(["扩展名匹配", "大小范围", "文件名正则", "URL 匹配"])
        lay.addWidget(cb)
        e1 = QLineEdit(); e1.setPlaceholderText("扩展名，逗号分隔，如 .mp4,.mkv")
        lay.addWidget(e1)
        e2 = QLineEdit(); e2.setPlaceholderText("最小值 / 最大值（字节）")
        lay.addWidget(e2)
        def on_type(i):
            e1.setPlaceholderText(["扩展名，逗号分隔，如 .mp4,.mkv", "最小字节", "正则表达式", "URL 正则"][i])
            e2.setPlaceholderText("" if i != 1 else "最大字节（0=不限）")
        cb.currentIndexChanged.connect(on_type)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel); lay.addWidget(bb)
        result = {}
        def ok():
            t = ["file_extension", "size_range", "regex", "url_match"][cb.currentIndex()]
            if t == "file_extension":
                result["c"] = {"type": t, "match": [x.strip() for x in e1.text().split(",") if x.strip()]}
            elif t == "size_range":
                try:
                    result["c"] = {"type": t, "min": int(e1.text() or 0), "max": int(e2.text() or 0)}
                except ValueError:
                    QMessageBox.warning(d, "提示", "大小需为整数（字节）"); return
            else:
                result["c"] = {"type": t, "pattern": e1.text()}
            d.accept()
        bb.accepted.connect(ok); bb.rejected.connect(d.reject)
        if d.exec():
            self.chain.conditions.append(result["c"])
            self.cond_list.addItem(self._cond_text(result["c"]))

    def _add_act(self):
        d = QDialog(self); d.setWindowTitle("添加动作"); d.resize(480, 320)
        lay = QVBoxLayout(d)
        cb = QComboBox(); cb.addItems(["移动", "重命名", "解压", "运行脚本", "删除文件"])
        lay.addWidget(cb)
        e1 = QLineEdit(); e1.setPlaceholderText("目标路径 / 重命名模板 / 脚本路径")
        lay.addWidget(e1)
        e2 = QLineEdit(); e2.setPlaceholderText("命令行参数 / 解压密码（可选）")
        lay.addWidget(e2)
        tip = QLabel("重命名模板可用变量：{filename_no_ext} {filename} {ext} {index} {date}")
        tip.setObjectName("dim"); lay.addWidget(tip)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel); lay.addWidget(bb)
        result = {}
        def ok():
            t = ["move", "rename", "unzip", "run_script", "delete"][cb.currentIndex()]
            if t == "move": result["a"] = {"type": t, "destination": e1.text()}
            elif t == "rename": result["a"] = {"type": t, "pattern": e1.text() or "{filename_no_ext}"}
            elif t == "unzip": result["a"] = {"type": t, "destination": e1.text(), "password": e2.text()}
            elif t == "run_script": result["a"] = {"type": t, "path": e1.text(), "args": e2.text()}
            else: result["a"] = {"type": t}
            d.accept()
        bb.accepted.connect(ok); bb.rejected.connect(d.reject)
        if d.exec():
            self.chain.actions.append(result["a"])
            self.act_list.addItem(self._act_text(result["a"]))

    def _del_item(self, lw, kind):
        row = lw.currentRow()
        if row < 0: return
        lw.takeItem(row)
        (self.chain.conditions if kind == "cond" else self.chain.actions).pop(row)

    def _move(self, lw, delta):
        row = lw.currentRow()
        if row < 0: return
        new = row + delta
        if new < 0 or new >= lw.count(): return
        lst = self.chain.actions
        lst[row], lst[new] = lst[new], lst[row]
        item = lw.takeItem(row); lw.insertItem(new, item); lw.setCurrentRow(new)

    def _save(self):
        self.chain.name = self.name_edit.text().strip() or "未命名"
        self.db.save_chain({"name": self.chain.name, "trigger": "download_complete",
                            "conditions": self.chain.conditions, "actions": self.chain.actions})
        self.accept()

class SettingsPage(QWidget):
    open_vault_requested = Signal()

    def __init__(self, engine, parent=None):
        super().__init__(parent)
        self.engine = engine
        cfg = engine.config

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(12)
        head, _sub = page_header("设置", "调整下载、分类与网络等选项；修改后点击右下角「保存设置」生效。")
        root.addWidget(head)

        scroll, body = scroll_body(self)

        # 两列卡片布局：下载 / 网络在左，内容处理 / 系统在右
        cols = QHBoxLayout()
        cols.setSpacing(14)
        left = QVBoxLayout(); left.setSpacing(14)
        right_col = QVBoxLayout(); right_col.setSpacing(14)
        cols.addLayout(left, 1); cols.addLayout(right_col, 1)

        c1, f1 = form_in_card()
        f1.addRow(self._section_label("下载"))
        self.save_dir = QLineEdit(cfg.get("save_dir"))
        b_dir = QPushButton("浏览…"); b_dir.clicked.connect(self._browse_save)
        h = QHBoxLayout(); h.setSpacing(8); h.addWidget(self.save_dir, 1); h.addWidget(b_dir)
        f1.addRow("默认保存目录：", h)
        self.threads = QSpinBox(); self.threads.setRange(1, 32)
        self.threads.setValue(int(cfg.get("default_threads", 8))); self.threads.setFixedWidth(120)
        f1.addRow("默认线程数：", self.threads)
        self.max_conc = QSpinBox(); self.max_conc.setRange(1, 20)
        self.max_conc.setValue(int(cfg.get("max_concurrent", 3))); self.max_conc.setFixedWidth(120)
        f1.addRow("同时下载任务数：", self.max_conc)
        self.global_limit = QSpinBox(); self.global_limit.setRange(0, 1000000)
        self.global_limit.setValue(int(cfg.get("global_speed_limit", 0)))
        self.global_limit.setSuffix(" KB/s"); self.global_limit.setSpecialValueText("不限速")
        self.global_limit.setFixedWidth(160)
        f1.addRow("全局限速：", self.global_limit)
        left.addWidget(c1)

        c_app, f_app = form_in_card()
        f_app.addRow(self._section_label("外观"))
        self.theme_box = QComboBox()
        self.theme_box.addItems([label for _k, label in THEME_LABELS])
        self.theme_box.setFixedWidth(200)
        f_app.addRow("界面主题：", self.theme_box)
        self.detail_chk = QCheckBox("在列表下方显示任务详情面板")
        f_app.addRow("详情面板：", self.detail_chk)
        left.addWidget(c_app)

        c2, f2 = form_in_card()
        f2.addRow(self._section_label("内容处理"))
        self.clip_chk = QCheckBox("监控剪贴板中的下载链接")
        self.clip_chk.setChecked(bool(cfg.get("clipboard_monitor")))
        f2.addRow("剪贴板监控：", self.clip_chk)
        self.snapshot_chk = QCheckBox("保存任务快照到历史（可在回收站回溯）")
        self.snapshot_chk.setChecked(bool(cfg.get("snapshot_enabled")))
        f2.addRow("快照与回溯：", self.snapshot_chk)
        self.predict_chk = QCheckBox("记录本地下载规律（智能预缓存提示）")
        self.predict_chk.setChecked(bool(cfg.get("predict_enabled")))
        f2.addRow("智能预测：", self.predict_chk)
        self.sort_chk = QCheckBox("下载完成后自动分类归档")
        self.sort_chk.setChecked(bool(cfg.get("category_auto_sort")))
        f2.addRow("自动分类：", self.sort_chk)
        self.cat_root = QLineEdit(cfg.get("categories_root"))
        b_cat = QPushButton("浏览…"); b_cat.clicked.connect(self._browse_cat)
        h2 = QHBoxLayout(); h2.setSpacing(8); h2.addWidget(self.cat_root, 1); h2.addWidget(b_cat)
        f2.addRow("分类根目录：", h2)
        self.av_chk = QCheckBox("下载完成后调用杀毒扫描")
        self.av_chk.setChecked(bool(cfg.get("antivirus_scan")))
        f2.addRow("杀毒联动：", self.av_chk)
        self.av_engine = QComboBox(); self.av_engine.addItems(["自动检测", "Windows Defender", "ClamAV"])
        self.av_engine.setCurrentIndex({"auto": 0, "defender": 1, "clamav": 2}.get(cfg.get("antivirus_engine", "auto"), 0))
        self.av_engine.setFixedWidth(200)
        f2.addRow("杀毒引擎：", self.av_engine)
        right_col.addWidget(c2)

        c3, f3 = form_in_card()
        f3.addRow(self._section_label("网络"))
        self.proxy = QLineEdit(cfg.get("proxy", ""))
        self.proxy.setPlaceholderText("http://host:port 或 socks5://host:port")
        f3.addRow("代理：", self.proxy)
        self.ua = QLineEdit(cfg.get("user_agent", ""))
        f3.addRow("User-Agent：", self.ua)
        left.addWidget(c3)

        c4, f4 = form_in_card()
        f4.addRow(self._section_label("系统"))
        self.power = QComboBox(); self.power.addItems(["不执行", "完成后关机", "完成后睡眠", "完成后休眠"])
        self.power.setCurrentIndex({"none": 0, "shutdown": 1, "sleep": 2, "hibernate": 3}.get(cfg.get("after_all_complete", "none"), 0))
        self.power.setFixedWidth(200)
        f4.addRow("全部任务完成后：", self.power)
        self.stealth_default = QCheckBox("新任务默认隐身（不记录历史）")
        self.stealth_default.setChecked(bool(cfg.get("stealth_mode")))
        f4.addRow("隐身模式：", self.stealth_default)
        right_col.addWidget(c4)
        left.addStretch(1); right_col.addStretch(1)
        body.addLayout(cols)

        c5 = card_frame()
        v5 = QVBoxLayout(c5); v5.setContentsMargins(18, 16, 18, 16); v5.setSpacing(10)
        v5.addWidget(self._section_label("分类规则"))
        hint5 = QLabel("按扩展名匹配，下载完成后移动到“分类根目录 / 分类名 / 日期 /”下。")
        hint5.setObjectName("faint")
        v5.addWidget(hint5)
        self.cat_table = QTableWidget(0, 3)
        self.cat_table.setHorizontalHeaderLabels(["分类名", "扩展名（逗号分隔）", "保存目录（留空=分类根目录/分类名）"])
        self.cat_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.cat_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.cat_table.horizontalHeader().setStretchLastSection(True)
        self.cat_table.verticalHeader().setVisible(False)
        self.cat_table.setMinimumHeight(220)
        save_dirs = cfg.get("category_save_dirs", {}) or {}
        for r in cfg.get("category_rules", []):
            row = self.cat_table.rowCount()
            self.cat_table.insertRow(row)
            self.cat_table.setItem(row, 0, QTableWidgetItem(r.get("name", "")))
            self.cat_table.setItem(row, 1, QTableWidgetItem(",".join(r.get("extensions", []))))
            self.cat_table.setItem(row, 2, QTableWidgetItem(save_dirs.get(r.get("name", ""), "")))
        v5.addWidget(self.cat_table)
        r5 = QHBoxLayout()
        b_add = QPushButton("+ 添加分类"); b_add.clicked.connect(self._add_rule_row); r5.addWidget(b_add)
        b_del = QPushButton("删除选中"); b_del.clicked.connect(self._del_rule_row); r5.addWidget(b_del)
        r5.addStretch(1)
        v5.addLayout(r5)
        body.addWidget(c5)

        adv_row = QHBoxLayout()
        adv_row.addStretch(1)
        self.btn_adv = QPushButton("高级选项")
        self.btn_adv.setObjectName("link")
        self.btn_adv.setToolTip("显示隐藏的高级设置")
        self.btn_adv.clicked.connect(self._toggle_advanced)
        adv_row.addWidget(self.btn_adv)
        body.addLayout(adv_row)

        self.adv_card = card_frame()
        v6 = QVBoxLayout(self.adv_card); v6.setContentsMargins(18, 16, 18, 16); v6.setSpacing(10)
        v6.addWidget(self._section_label("高级选项"))
        hint6 = QLabel("以下为进阶功能，普通使用无需修改。")
        hint6.setObjectName("faint")
        v6.addWidget(hint6)
        f6 = QFormLayout(); f6.setSpacing(12)
        f6.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        self.vault_hidden_chk = QCheckBox("隐藏左侧“隐私空间”入口")
        self.vault_hidden_chk.setChecked(bool(cfg.get("vault_entry_hidden", False)))
        self.vault_default = QCheckBox("新任务默认存入隐私空间")
        self.vault_default.setChecked(bool(cfg.get("default_to_vault")))
        f6.addRow("", self.vault_default)
        self.tray_hide = QCheckBox("隐藏系统托盘图标")
        self.tray_hide.setChecked(bool(cfg.get("tray_icon_hidden")))
        f6.addRow("托盘：", self.tray_hide)
        v6.addLayout(f6)
        self.adv_card.setVisible(bool(cfg.get("advanced_options_visible", False)))
        body.addWidget(self.adv_card)
        body.addStretch(1)

        # 隐私空间入口：放在设置页最下方（隐藏左侧入口后可从这里打开）
        c7 = card_frame()
        v7 = QVBoxLayout(c7); v7.setContentsMargins(18, 16, 18, 16); v7.setSpacing(10)
        v7.addWidget(self._section_label("隐私空间"))
        self.vault_hidden_chk.setToolTip("隐藏后可在本页最下方“打开隐私空间”重新进入")
        v7.addWidget(self.vault_hidden_chk)
        row7 = QHBoxLayout()
        btn_open_vault = QPushButton("打开隐私空间")
        btn_open_vault.setObjectName("primary")
        btn_open_vault.clicked.connect(self.open_vault_requested.emit)
        row7.addWidget(btn_open_vault)
        row7.addStretch(1)
        v7.addLayout(row7)
        body.addWidget(c7)
        root.addWidget(scroll, 1)

        footer = QHBoxLayout()
        self.status_lbl = QLabel("")
        self.status_lbl.setObjectName("faint")
        footer.addWidget(self.status_lbl)
        footer.addStretch(1)
        btn = QPushButton("保存设置"); btn.setObjectName("primary")
        btn.setMinimumWidth(120)
        btn.clicked.connect(self._save)
        footer.addWidget(btn)
        root.addLayout(footer)

    def _section_label(self, text: str) -> QLabel:
        l = QLabel(text); l.setObjectName("sectionTitle"); return l

    def _toggle_advanced(self):
        vis = not self.adv_card.isVisible()
        self.adv_card.setVisible(vis)
        self.engine.config.set("advanced_options_visible", vis)
        self.btn_adv.setText("隐藏高级选项" if vis else "高级选项")

    def _browse_save(self):
        d = QFileDialog.getExistingDirectory(self, "选择目录", self.save_dir.text())
        if d: self.save_dir.setText(d)

    def _browse_cat(self):
        d = QFileDialog.getExistingDirectory(self, "选择分类根目录", self.cat_root.text())
        if d: self.cat_root.setText(d)

    def _add_rule_row(self):
        row = self.cat_table.rowCount()
        self.cat_table.insertRow(row)
        self.cat_table.setItem(row, 0, QTableWidgetItem("新分类"))
        self.cat_table.setItem(row, 1, QTableWidgetItem(""))
        self.cat_table.setItem(row, 2, QTableWidgetItem(""))

    def _del_rule_row(self):
        row = self.cat_table.currentRow()
        if row >= 0:
            self.cat_table.removeRow(row)

    def refresh(self):
        cfg = self.engine.config
        self.vault_hidden_chk.setChecked(bool(cfg.get("vault_entry_hidden", False)))
        self.vault_default.setChecked(bool(cfg.get("default_to_vault")))
        self.tray_hide.setChecked(bool(cfg.get("tray_icon_hidden")))
        self.stealth_default.setChecked(bool(cfg.get("stealth_mode")))
        self.global_limit.setValue(int(cfg.get("global_speed_limit", 0)))
        self.theme_box.setCurrentIndex(0 if cfg.get("theme", "dark") == "dark" else 1)
        self.detail_chk.setChecked(bool(cfg.get("detail_panel_visible", False)))

    def _save(self):
        cfg = self.engine.config
        cfg.set("save_dir", self.save_dir.text())
        cfg.set("default_threads", self.threads.value())
        cfg.set("max_concurrent", self.max_conc.value())
        cfg.set("global_speed_limit", self.global_limit.value())
        self.engine._global_limiter.set_limit(self.global_limit.value())
        cfg.set("clipboard_monitor", self.clip_chk.isChecked())
        cfg.set("snapshot_enabled", self.snapshot_chk.isChecked())
        cfg.set("predict_enabled", self.predict_chk.isChecked())
        cfg.set("category_auto_sort", self.sort_chk.isChecked())
        cfg.set("categories_root", self.cat_root.text())
        cfg.set("antivirus_scan", self.av_chk.isChecked())
        cfg.set("antivirus_engine", ["auto", "defender", "clamav"][self.av_engine.currentIndex()])
        cfg.set("proxy", self.proxy.text())
        cfg.set("user_agent", self.ua.text())
        cfg.set("after_all_complete", ["none", "shutdown", "sleep", "hibernate"][self.power.currentIndex()])
        cfg.set("tray_icon_hidden", self.tray_hide.isChecked())
        cfg.set("stealth_mode", self.stealth_default.isChecked())
        cfg.set("default_to_vault", self.vault_default.isChecked())
        cfg.set("vault_entry_hidden", self.vault_hidden_chk.isChecked())
        cfg.set("theme", THEME_LABELS[self.theme_box.currentIndex()][0])
        cfg.set("detail_panel_visible", self.detail_chk.isChecked())
        rules = []
        save_dirs = {}
        for i in range(self.cat_table.rowCount()):
            name = self.cat_table.item(i, 0).text().strip() if self.cat_table.item(i, 0) else ""
            exts = self.cat_table.item(i, 1).text().strip() if self.cat_table.item(i, 1) else ""
            save = self.cat_table.item(i, 2).text().strip() if self.cat_table.item(i, 2) else ""
            if name:
                rules.append({"name": name,
                              "extensions": [x.strip().lower() for x in exts.split(",") if x.strip()],
                              "regex": ""})
                if save:
                    save_dirs[name] = save
        cfg.set("category_rules", rules)
        cfg.set("category_save_dirs", save_dirs)
        self.status_lbl.setText(f"已保存 · {time.strftime('%H:%M:%S')}")
        QMessageBox.information(self, "完成", "设置已保存")
        self.engine.config_changed.emit()


class SnifferPage(QWidget):
    """资源嗅探：展示浏览器扩展上报的媒体资源，一键嗅探并下载。"""
    download_requested = Signal(list, object, bool)   # (items, category, to_vault)

    def __init__(self, engine, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.filter_kind = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        self.status_lbl = QLabel("")
        self.status_lbl.setObjectName("dim")
        self.btn_server = QPushButton("启动服务")
        self.btn_server.clicked.connect(self._toggle_server)
        btn_clear = QPushButton("清空")
        btn_clear.clicked.connect(self._clear)
        btn_ext = QPushButton("打开扩展目录")
        btn_ext.setToolTip("打开浏览器扩展所在文件夹，用于“加载已解压的扩展程序”")
        btn_ext.clicked.connect(self._open_extension_dir)
        head, _sub = page_header(
            "资源嗅探",
            "安装浏览器扩展（extension/ 目录）后，浏览网页时即可一键嗅探并下载媒体资源；"
            ".m3u8 等流媒体会自动转封装为 MP4。",
            [self.status_lbl, self.btn_server, btn_clear, btn_ext])
        lay.addWidget(head)

        chips = QHBoxLayout(); chips.setSpacing(6)
        self._kind_btns = {}
        for key, label in [(None, "全部"), ("video", "视频"), ("audio", "音频"),
                           ("image", "图片"), ("stream", "流媒体")]:
            b = QPushButton(label)
            b.setObjectName("chip"); b.setCheckable(True); b.setCursor(Qt.PointingHandCursor)
            b.setChecked(key is None)
            b.clicked.connect(lambda _=False, k=key: self._set_kind(k))
            chips.addWidget(b); self._kind_btns[str(key)] = b
        chips.addStretch(1)
        lay.addLayout(chips)

        self.listw = QListWidget()
        lay.addWidget(self.listw, 1)

        opt = QHBoxLayout(); opt.setSpacing(8)
        self.to_vault_chk = QCheckBox("下载到隐私空间")
        self.to_vault_chk.setEnabled(self.engine.vault.exists())
        opt.addWidget(self.to_vault_chk)
        opt.addWidget(QLabel("保存位置："))
        self.save_combo = QComboBox()
        self._reload_save_options()
        opt.addWidget(self.save_combo)
        opt.addStretch(1)
        lay.addLayout(opt)

        btns = QHBoxLayout(); btns.setSpacing(8)
        b_sel = QPushButton("一键下载选中"); b_sel.setObjectName("primary")
        b_sel.clicked.connect(lambda: self._download(selected_only=True))
        btns.addWidget(b_sel)
        b_all = QPushButton("全部下载")
        b_all.clicked.connect(lambda: self._download(selected_only=False))
        btns.addWidget(b_all)
        btns.addStretch(1)
        self.count_lbl = QLabel("")
        self.count_lbl.setObjectName("dim")
        btns.addWidget(self.count_lbl)
        lay.addLayout(btns)
        self.refresh()

    # ---------- 选项 ----------
    def _reload_save_options(self):
        if not hasattr(self, "save_combo"):
            return
        cur = self.save_combo.currentText() if self.save_combo.count() else ""
        self.save_combo.clear()
        self.save_combo.addItem("自动（按类型）", None)
        for name in categorizer.category_names(self.engine.config.get("category_rules", []) or []):
            self.save_combo.addItem(name, name)
        if cur:
            idx = self.save_combo.findText(cur)
            if idx >= 0:
                self.save_combo.setCurrentIndex(idx)

    def _set_kind(self, key):
        self.filter_kind = key
        for k, b in self._kind_btns.items():
            b.setChecked(k == str(key))
        self.refresh()

    def _toggle_server(self):
        if self.engine.sniff_running():
            self.engine.config.set("sniff_enabled", False)
            self.engine.stop_sniffer()
        else:
            self.engine.config.set("sniff_enabled", True)
            self.engine.start_sniffer()
        self.refresh()

    def _clear(self):
        self.engine.sniffer.clear()
        self.refresh()

    def _open_extension_dir(self):
        from ..config import ensure_extension_dir
        from .task_menu import reveal_local, copy_text
        path = ensure_extension_dir()
        if not path.exists() or not any(path.iterdir()):
            QMessageBox.information(self, "提示", "未找到随程序分发的扩展文件")
            return
        copy_text(str(path))
        reveal_local(str(path))
        QMessageBox.information(self, "扩展目录",
                                f"已打开扩展目录（路径已复制到剪贴板）：\n{path}\n\n"
                                "在浏览器 chrome://extensions 打开“开发者模式”，"
                                "选择“加载已解压的扩展程序”并选中该文件夹。")

    def _download(self, selected_only: bool):
        items = []
        for i in range(self.listw.count()):
            it = self.listw.item(i)
            data = it.data(Qt.UserRole)
            if data is None:
                continue
            if selected_only and it.checkState() != Qt.Checked:
                continue
            items.append(data)
        if not items:
            QMessageBox.information(self, "提示", "没有可下载的资源，请先勾选或等待扩展嗅探")
            return
        self.download_requested.emit(items, self.save_combo.currentData(),
                                     self.to_vault_chk.isChecked())

    # ---------- 渲染 ----------
    def refresh(self):
        running = self.engine.sniff_running()
        self.btn_server.setText("停止服务" if running else "启动服务")
        self.status_lbl.setText(
            f"● 服务运行中：{self.engine.sniff_url}" if running
            else "○ 服务未启动（点击“启动服务”）")
        self.status_lbl.setStyleSheet(f"color: {color('OK')};" if running else f"color: {color('WARN')};")
        self.to_vault_chk.setEnabled(self.engine.vault.exists())

        prev_known = getattr(self, "_known_ids", None)
        prev_checked = getattr(self, "_checked_ids", set())
        self.listw.clear()
        items = self.engine.sniffer.list(self.filter_kind)
        new_checked = set()
        for item in items:
            label = f"[{sniffer_labels.get(item.kind, '文件')}]  {item.filename}   ·   {item.url}"
            it = QListWidgetItem(self._elide(label, 120))
            it.setToolTip(f"{item.url}\n来源页面：{item.page_url or '-'}")
            it.setData(Qt.UserRole, item)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            if prev_known is None or item.id not in prev_known:
                state = Qt.Checked          # 新资源默认勾选
            else:
                state = Qt.Checked if item.id in prev_checked else Qt.Unchecked
            it.setCheckState(state)
            if state == Qt.Checked:
                new_checked.add(item.id)
            self.listw.addItem(it)
        self._known_ids = {it.id for it in items}
        self._checked_ids = new_checked
        if not items:
            self.listw.addItem(empty_hint("暂无嗅探到的资源，请在浏览器中播放 / 浏览媒体后重试"))
        self.count_lbl.setText(f"共 {len(items)} 个资源")

    @staticmethod
    def _elide(text: str, limit: int) -> str:
        text = str(text or "")
        return text if len(text) <= limit else text[:limit - 1] + "…"
