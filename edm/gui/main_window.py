"""EDM 主窗口。"""
import re, os, sys, time, shutil, subprocess, threading
from pathlib import Path
from PySide6.QtWidgets import (QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
                               QPushButton, QListWidget, QListWidgetItem, QLineEdit,
                               QStackedWidget, QSplitter, QMessageBox, QFileDialog,
                               QDialog, QDialogButtonBox, QTableWidget, QTableWidgetItem,
                               QCheckBox, QApplication, QStatusBar)
from PySide6.QtWidgets import QFrame, QTreeWidget, QTreeWidgetItem
from PySide6.QtCore import Qt, QTimer, QUrl, QEvent
from PySide6.QtGui import QAction, QKeySequence, QColor, QDesktopServices

from ..models import DownloadTask, TaskStatus, STATUS_LABELS
from ..engine import DownloadManager, human_size
from .. import collab
from ..config import APP_VERSION
from .theme import (make_app_icon, format_speed, format_size, color,
                    apply_theme, THEME_LABELS)
from .task_item import TaskItem, header_widget
from .detail_panel import DetailPanel
from .new_task_dialog import NewTaskPanel
from .pages import RecyclePage, VaultPage, ChainsPage, SettingsPage, SnifferPage
from .task_menu import show_task_menu, copy_text, reveal_local
from .floating_window import FloatingWindow
from .tray import TrayManager

VIEW_ALL, VIEW_RUNNING, VIEW_DONE = 0, 1, 2

# 左侧导航：“全部下载”为可展开根节点，下挂状态分组 / 类型分类 / 隐私空间（默认折叠）
NAV_TOP = [("sniff", "🔎  资源嗅探"), ("recycle", "🗑  回收站"),
           ("chains", "⚙  动作链"), ("settings", "⚙️  设置")]
# “全部下载”下的状态分组（IDM 风格）：key -> (文案, 状态筛选值)
STATUS_NAV = [("st:running", "⏬  正在下载", "running"),
              ("st:done", "✅  已完成", "done"),
              ("st:failed", "⚠️  未完成", "failed")]
NAV_STACK = {"recycle": 1, "vault": 2, "chains": 3, "settings": 4, "sniff": 5}
# 下载页状态筛选
FILTERS = [("all", "全部"), ("running", "正在下载"), ("done", "已完成"), ("failed", "下载失败")]

class MainWindow(QMainWindow):
    def __init__(self, engine: DownloadManager):
        super().__init__()
        self.engine = engine
        self.setWindowTitle(f"EasyDownloadManager v{APP_VERSION}")
        self.setMinimumSize(1080, 700)
        self.resize(1200, 780)
        self.setWindowIcon(make_app_icon())
        self.status_filter = "all"      # all / running / done / failed
        self.category = None            # None=全部分类，否则为分类名
        self.search = ""
        self._clip_last = ""
        self._nav_prev = ""
        self._sniff_seq = -1
        self._force_quit = False
        self._theme_now = engine.config.get("theme", "dark")
        self._detail_visible = bool(engine.config.get("detail_panel_visible", False))
        self._build_menubar()

        central = QWidget()
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # 左侧边栏：品牌区 + 导航树（“全部”为根节点，下挂分类与隐私空间）
        side = QFrame()
        side.setObjectName("sidebar")
        side.setFixedWidth(232)
        side_lay = QVBoxLayout(side)
        side_lay.setContentsMargins(0, 0, 0, 0)
        side_lay.setSpacing(0)
        side_lay.addWidget(self._build_brand())

        self.nav = QTreeWidget()
        self.nav.setObjectName("navTree")
        self.nav.setHeaderHidden(True)
        self.nav.setIndentation(14)
        self.nav.setAnimated(True)
        self.nav.setExpandsOnDoubleClick(False)
        self.nav.setFrameShape(QFrame.NoFrame)
        self.nav.setVerticalScrollMode(QTreeWidget.ScrollPerPixel)
        self.nav.currentItemChanged.connect(self._nav_changed)
        side_lay.addWidget(self.nav, 1)
        root.addWidget(side)

        # 右侧主体
        right = QVBoxLayout()
        right.setContentsMargins(14, 8, 14, 8)
        right.setSpacing(10)
        right.addWidget(self._build_toolbar())

        # 内联新建任务面板（默认隐藏，不弹窗）
        self.new_task_panel = NewTaskPanel(engine.config, bool(engine.config.get("vault_enabled")))
        self.new_task_panel.added.connect(self._panel_added)
        self.new_task_panel.collapsed.connect(lambda: self.new_task_panel.hide())
        self.new_task_panel.hide()
        right.addWidget(self.new_task_panel)

        self.stack = QStackedWidget()
        self.download_page = QWidget()
        self._build_download_page()
        # 注意：同一 widget 不能多次 addWidget（会被重新父化导致索引错位），
        # 下载页只放一次，用 view 过滤区分“全部/进行中/已完成”。
        self.stack.addWidget(self.download_page)        # 0 全部/进行中/已完成
        self.recycle_page = RecyclePage(engine.db)
        self.stack.addWidget(self.recycle_page)         # 1
        self.vault_page = VaultPage(engine)
        self.stack.addWidget(self.vault_page)           # 2
        self.chains_page = ChainsPage(engine)
        self.stack.addWidget(self.chains_page)          # 3
        self.settings_page = SettingsPage(engine)
        self.stack.addWidget(self.settings_page)        # 4
        self.sniff_page = SnifferPage(engine)
        self.sniff_page.download_requested.connect(self._sniff_download)
        self.stack.addWidget(self.sniff_page)           # 5
        right.addWidget(self.stack, 1)

        # 底部状态栏
        self._build_statusbar()
        right.addWidget(self.status_widget)
        root.addLayout(right, 1)

        # 悬浮窗与托盘
        self.float_win = FloatingWindow()
        self.float_win.url_dropped.connect(self._on_dropped_url)
        self.float_win.to_vault_requested.connect(self._on_quick_vault)
        self.float_win.show_main_requested.connect(self._toggle_float)
        self.float_win.new_task_requested.connect(self._new_task_from_float)
        self.float_win.quit_requested.connect(self._quit_app)
        self.float_win.set_vault_enabled(bool(engine.config.get("vault_enabled")))
        self.tray = TrayManager(make_app_icon(), self)
        self.tray.start(hidden=bool(engine.config.get("tray_icon_hidden")))
        self.tray.show_main.connect(self._toggle_show)
        self.tray.toggle_float.connect(self._toggle_float)
        self.tray.new_task.connect(self._new_task)
        self.tray.quit_app.connect(self._quit_app)

        # 引擎信号
        engine.task_added.connect(self._on_task_added)
        engine.task_updated.connect(self._on_task_updated)
        engine.task_removed.connect(self._on_task_removed)
        engine.task_finished.connect(self._on_task_finished)
        engine.stats_updated.connect(self._on_stats)
        engine.notification.connect(self._on_notification)
        engine.error_recorded.connect(self._on_error)
        engine.vault_changed.connect(self._on_vault_changed)
        engine.config_changed.connect(self._on_config_changed)
        self.recycle_page.redownload_requested.connect(engine.redownload)
        self.settings_page.open_vault_requested.connect(self._open_vault_page)

        # 定时器
        self.stats_timer = QTimer(self)
        self.stats_timer.timeout.connect(self._tick_stats)
        self.stats_timer.start(1000)
        self.clip_timer = QTimer(self)
        self.clip_timer.timeout.connect(self._check_clipboard)
        self.clip_timer.start(int(float(engine.config.get("clipboard_interval", 1.5)) * 1000))
        self.sniff_timer = QTimer(self)
        self.sniff_timer.timeout.connect(self._poll_sniff)
        self.sniff_timer.start(800)

        self.setAcceptDrops(True)
        self._rebuild_nav()
        self._refresh_task_list()
        self._update_stealth_ui()
        if engine.config.get("clipboard_monitor"):
            self._check_clipboard()

    # ---------- 界面构建 ----------
    def _build_brand(self) -> QWidget:
        """侧栏顶部品牌区：图标 + 名称 + 版本号。"""
        box = QWidget()
        h = QHBoxLayout(box)
        h.setContentsMargins(18, 16, 14, 14)
        h.setSpacing(10)
        icon = QLabel()
        icon.setFixedSize(30, 30)
        icon.setPixmap(make_app_icon().pixmap(30, 30))
        h.addWidget(icon)
        col = QVBoxLayout()
        col.setSpacing(1)
        title = QLabel("EasyDownloadManager")
        title.setObjectName("brandTitle")
        sub = QLabel(f"v{APP_VERSION} · 本地下载管理器")
        sub.setObjectName("brandSub")
        col.addWidget(title)
        col.addWidget(sub)
        h.addLayout(col, 1)
        return box

    def _divider(self) -> QFrame:
        """工具栏里的竖向分隔线。"""
        line = QFrame()
        line.setObjectName("divider")
        line.setFixedWidth(1)
        line.setFixedHeight(22)
        return line

    def _tool_button(self, glyph: str, tip: str, slot, text: str = "",
                     primary: bool = False) -> QPushButton:
        """工具栏按钮：图标 + 文字（IDM 风格扁平工具条）。"""
        b = QPushButton(f"{glyph}  {text}" if text else glyph)
        b.setObjectName("toolBtnPrimary" if primary else "toolBtn")
        b.setCursor(Qt.PointingHandCursor)
        b.setToolTip(tip)
        b.setMinimumHeight(32)
        b.clicked.connect(slot)
        return b

    def _build_toolbar(self) -> QWidget:
        bar = QFrame()
        bar.setObjectName("toolbar")
        h = QHBoxLayout(bar)
        h.setContentsMargins(8, 6, 8, 6)
        h.setSpacing(2)

        h.addWidget(self._tool_button("＋", "新建下载任务（也可直接把链接拖进窗口）",
                                      self._new_task, "新建任务", primary=True))
        h.addWidget(self._divider())
        h.addWidget(self._tool_button("▶", "开始 / 继续选中的任务", lambda: self._bulk("resume"), "开始"))
        h.addWidget(self._tool_button("⏸", "暂停选中的任务", lambda: self._bulk("pause"), "暂停"))
        h.addWidget(self._tool_button("🗑", "删除选中的任务", lambda: self._bulk("delete"), "删除"))
        h.addWidget(self._divider())
        h.addWidget(self._tool_button("📂", "打开选中任务所在文件夹",
                                      lambda: self._selected_action("folder"), "打开文件夹"))
        h.addWidget(self._tool_button("📥", "导入 .edmtask 协作任务文件", self._import_tasks, "导入"))
        h.addWidget(self._tool_button("📤", "导出选中的任务为 .edmtask", self._export_tasks, "导出"))
        h.addWidget(self._divider())
        h.addWidget(self._tool_button("🔎", "浏览器资源嗅探", lambda: self._select_nav("sniff"), "嗅探"))
        h.addWidget(self._tool_button("⚙", "设置", lambda: self._select_nav("settings"), "设置"))
        h.addStretch(1)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("搜索文件名 / 链接 / 备注")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setFixedWidth(220)
        self.search_edit.textChanged.connect(self._on_search)
        h.addWidget(self.search_edit)
        h.addWidget(self._divider())

        self.stealth_btn = QPushButton("👁  隐身")
        self.stealth_btn.setObjectName("stealth")
        self.stealth_btn.setCheckable(True)
        self.stealth_btn.setToolTip("隐身模式：不记录任何历史，临时文件安全清理")
        self.stealth_btn.toggled.connect(self._toggle_stealth)
        h.addWidget(self.stealth_btn)
        return bar

    def _build_download_page(self):
        lay = QVBoxLayout(self.download_page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        # 状态筛选已由左侧导航的“正在下载 / 已完成 / 未完成”分组取代；
        # 这里保留空字典，兼容仍会遍历 filter_btns 的旧引用。
        self.filter_btns = {}

        # 上：表头 + 任务表；下：可折叠详情面板（分隔条可拖动）
        splitter = QSplitter(Qt.Vertical)
        splitter.setObjectName("downloadSplitter")
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(6)

        top = QWidget()
        tl = QVBoxLayout(top)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.setSpacing(6)

        sbar = QHBoxLayout()
        sbar.setContentsMargins(2, 0, 2, 0)
        sbar.addStretch(1)
        self.scope_lbl = QLabel("")
        self.scope_lbl.setObjectName("faint")
        sbar.addWidget(self.scope_lbl)
        tl.addLayout(sbar)

        self.list_header = header_widget()
        tl.addWidget(self.list_header)

        self.task_list = QListWidget()
        self.task_list.setObjectName("taskList")
        self.task_list.setSpacing(0)
        self.task_list.setAlternatingRowColors(True)
        self.task_list.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.task_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.task_list.setSelectionMode(QListWidget.ExtendedSelection)
        self.task_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.task_list.customContextMenuRequested.connect(self._task_menu)
        self.task_list.itemDoubleClicked.connect(self._open_row)
        self.task_list.itemSelectionChanged.connect(self._update_detail)
        self.task_list.verticalScrollBar().rangeChanged.connect(self._sync_header_width)
        tl.addWidget(self.task_list, 1)
        self._rows = {}
        self.empty_state = QFrame()
        self.empty_state.setObjectName("emptyState")
        ev = QVBoxLayout(self.empty_state)
        ev.setContentsMargins(0, 0, 0, 0)
        ev.setSpacing(8)
        ev.addStretch(1)
        ico = QLabel("📥")
        ico.setAlignment(Qt.AlignCenter)
        ico.setStyleSheet("font-size: 38px;")
        ev.addWidget(ico)
        self._empty_lbl = QLabel("暂无任务")
        self._empty_lbl.setObjectName("heroTitle")
        self._empty_lbl.setAlignment(Qt.AlignCenter)
        ev.addWidget(self._empty_lbl)
        empty_sub = QLabel("点击左上角「＋ 新建任务」，或把下载链接拖到窗口 / 悬浮窗")
        empty_sub.setObjectName("heroSub")
        empty_sub.setAlignment(Qt.AlignCenter)
        ev.addWidget(empty_sub)
        ev.addStretch(1)
        tl.addWidget(self.empty_state, 1)
        self.empty_state.setVisible(False)

        splitter.addWidget(top)
        self.detail_panel = DetailPanel()
        self.detail_panel.action_requested.connect(self._on_task_action)
        splitter.addWidget(self.detail_panel)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 0)
        self.download_splitter = splitter
        lay.addWidget(splitter, 1)
        self.detail_panel.setVisible(self._detail_visible)

    def _build_statusbar(self):
        self.status_widget = QFrame()
        self.status_widget.setObjectName("footer")
        h = QHBoxLayout(self.status_widget)
        h.setContentsMargins(10, 7, 12, 7)
        h.setSpacing(8)
        self.lbl_counts = QLabel("任务: 0 · 进行中 0 · 已完成 0")
        self.lbl_speed = QLabel("总速度: 0 B/s")
        self.lbl_conn = QLabel("活跃连接: 0")
        self.lbl_disk = QLabel()
        self.lbl_stealth = QLabel("普通模式")
        for w in (self.lbl_counts, self.lbl_speed, self.lbl_conn, self.lbl_disk, self.lbl_stealth):
            h.addWidget(self._stat_pill(w))
        h.addStretch(1)
        self.lbl_notify = QLabel("")
        self.lbl_notify.setObjectName("faint")
        h.addWidget(self.lbl_notify)
        self._refresh_disk()

    def _stat_pill(self, label: QLabel) -> QFrame:
        """底部状态栏里的统计胶囊。"""
        pill = QFrame()
        pill.setObjectName("statPill")
        lay = QHBoxLayout(pill)
        lay.setContentsMargins(11, 4, 12, 4)
        lay.setSpacing(0)
        label.setObjectName("statusText")
        lay.addWidget(label)
        return pill

    def _refresh_disk(self):
        try:
            total, used, free = shutil.disk_usage(self.engine.config.get("save_dir", "."))
            self.lbl_disk.setText(f"磁盘剩余: {human_size(free)}")
        except Exception:
            self.lbl_disk.setText("磁盘剩余: -")

    # ---------- 导航 ----------
    def _category_names(self) -> list:
        """侧边栏分类顺序（取自设置中的分类规则）。"""
        names = []
        for r in (self.engine.config.get("category_rules") or []):
            n = (r.get("name") or "").strip()
            if n and n not in names:
                names.append(n)
        return names

    def _task_category(self, t: dict) -> str:
        """按扩展名判断任务所属分类，未命中归入兜底分类。"""
        ext = Path(t.get("filename") or "").suffix.lower()
        catch_all = ""
        for r in (self.engine.config.get("category_rules") or []):
            name = (r.get("name") or "").strip()
            exts = [str(e).lower() for e in (r.get("extensions") or [])]
            if not exts:
                catch_all = name or catch_all
                continue
            if ext and ext in exts:
                return name
        return catch_all or "其它"

    def _rebuild_nav(self):
        """重建左侧导航：“全部”（可展开：类型分类 + 隐私空间）与其余功能页。

        隐私空间为可折叠节点，默认折叠；展开后按文件类型分类，可在隐私空间内隐藏。
        """
        show_vault = not bool(self.engine.config.get("vault_entry_hidden", False))
        cur = self._nav_key() or "all"
        self.nav.blockSignals(True)
        self.nav.clear()
        root = QTreeWidgetItem(["全部下载"])
        root.setData(0, Qt.UserRole, "all")
        self.nav.addTopLevelItem(root)
        # 状态分组（IDM 式）：正在下载 / 已完成 / 未完成
        for key, label, _flt in STATUS_NAV:
            sitem = QTreeWidgetItem([label])
            sitem.setData(0, Qt.UserRole, key)
            root.addChild(sitem)
        # 类型分类
        for name in self._category_names():
            child = QTreeWidgetItem([name])
            child.setData(0, Qt.UserRole, f"cat:{name}")
            root.addChild(child)
        if show_vault:
            vitem = QTreeWidgetItem(["🔒  隐私空间"])
            vitem.setData(0, Qt.UserRole, "vault")
            root.addChild(vitem)
            # 隐私空间同样按文件类型分类（空间创建后才展示，默认折叠）
            if self.engine.vault.exists():
                for name in self._category_names():
                    vchild = QTreeWidgetItem([name])
                    vchild.setData(0, Qt.UserRole, f"vcat:{name}")
                    vitem.addChild(vchild)
            vitem.setExpanded(False)
        for key, label in NAV_TOP:
            item = QTreeWidgetItem([label])
            item.setData(0, Qt.UserRole, key)
            self.nav.addTopLevelItem(item)
        root.setExpanded(True)
        self.nav.blockSignals(False)
        target = self._find_nav_item(cur)
        if target is None and (cur == "vault" or str(cur).startswith("vcat:")):
            # 隐私空间入口被隐藏时：保留当前页面，但不再高亮任何导航项
            self.nav.setCurrentItem(None)
            self._update_scope_label()
            return
        self.nav.setCurrentItem(target or root)
        self._update_scope_label()

    def _find_nav_item(self, key: str):
        def walk(item):
            if item.data(0, Qt.UserRole) == key:
                return item
            for j in range(item.childCount()):
                found = walk(item.child(j))
                if found is not None:
                    return found
            return None
        for i in range(self.nav.topLevelItemCount()):
            found = walk(self.nav.topLevelItem(i))
            if found is not None:
                return found
        return None

    def _select_nav(self, key: str):
        item = self._find_nav_item(key)
        if item is not None:
            self.nav.setCurrentItem(item)

    def _open_vault_page(self):
        """设置页的“打开隐私空间”入口：即使左侧入口被隐藏也必须能进入。"""
        if not self._vault_feature_on():
            QMessageBox.information(self, "隐私空间", "隐私空间尚未启用，请先在设置页创建。")
            return
        item = self._find_nav_item("vault")
        if item is not None:
            self._select_nav("vault")
            return
        # 左侧入口已隐藏：直接切到隐私空间页面（依旧要求输入密码）
        self.nav.setCurrentItem(None)
        self._nav_prev = "vault"
        self.vault_page.set_category(None)
        self.vault_page.refresh()
        self.stack.setCurrentIndex(NAV_STACK["vault"])

    def _nav_key(self) -> str:
        item = self.nav.currentItem()
        return item.data(0, Qt.UserRole) if item else ""

    def _nav_changed(self, *args):
        key = self._nav_key()
        if not key:
            return
        prev = getattr(self, "_nav_prev", "")
        # 切换页面时自动收起内联新建面板，避免挤压页面内容
        if hasattr(self, "new_task_panel") and self.new_task_panel.isVisible():
            self.new_task_panel.hide()
        # 隐私空间相当于“需要密码的下载器”：离开它、或在它的不同入口之间切换，
        # 都会立即失效本次会话，下次打开必须重新输入密码。
        prev_is_vault = prev == "vault" or str(prev).startswith("vcat:")
        key_is_vault = key == "vault" or key.startswith("vcat:")
        if prev_is_vault and (not key_is_vault or key != prev):
            self.vault_page.on_leave()
        self._nav_prev = key
        if key == "all" or key.startswith("cat:") or key.startswith("st:"):
            self.category = key[4:] if key.startswith("cat:") else None
            if key.startswith("st:"):
                self.status_filter = dict((k, f) for k, _l, f in STATUS_NAV).get(key, "all")
                self._sync_filter_buttons()
            self.stack.setCurrentIndex(0)
            self._refresh_task_list()
            self._update_scope_label()
        else:
            self.stack.setCurrentIndex(NAV_STACK.get(key, 0))
            if key == "recycle": self.recycle_page.refresh()
            elif key == "vault":
                self.vault_page.set_category(None)
                self.vault_page.refresh()
            elif key.startswith("vcat:"):
                self.vault_page.set_category(key[5:])
                self.vault_page.refresh()
            elif key == "chains": self.chains_page.refresh()
            elif key == "settings": self.settings_page.refresh()
            elif key == "sniff": self.sniff_page.refresh()

    # ---------- 任务列表 ----------
    def _sync_filter_buttons(self):
        """同步顶部筛选芯片的选中态（芯片已移除时为空操作）。"""
        for k, b in getattr(self, "filter_btns", {}).items():
            b.setChecked(k == self.status_filter)

    def _set_status_filter(self, key: str):
        self.status_filter = key
        self._sync_filter_buttons()
        self._refresh_task_list()
        self._update_scope_label()

    def _update_scope_label(self, count=None):
        if not hasattr(self, "scope_lbl"):
            return
        parts = []
        if self.category:
            parts.append(f"分类：{self.category}")
        if self.status_filter != "all":
            parts.append(dict(FILTERS).get(self.status_filter, ""))
        if count is None:
            count = sum(1 for _ in self._visible_tasks())
        prefix = " · ".join(p for p in parts if p)
        self.scope_lbl.setText(f"{prefix} · 共 {count} 个任务" if prefix else f"共 {count} 个任务")
        self._update_counts()
        self._update_detail()
        if hasattr(self, "_empty_lbl"):
            if prefix:
                self._empty_lbl.setText(f"当前筛选（{prefix}）下没有任务")
            else:
                self._empty_lbl.setText("暂无任务")

    def _visible_tasks(self):
        for tid, t in list(self.engine.tasks.items()):
            st = t.get("status")
            if t.get("to_vault") and st == TaskStatus.COMPLETED.value:
                continue          # 隐私空间任务完成后不在主空间显示
            if self.status_filter == "running" and st not in (
                    TaskStatus.RUNNING.value, TaskStatus.MIRRORING.value,
                    TaskStatus.QUEUED.value, TaskStatus.PAUSED.value):
                continue
            if self.status_filter == "done" and st != TaskStatus.COMPLETED.value:
                continue
            if self.status_filter == "failed" and st != TaskStatus.FAILED.value:
                continue
            if self.category and self._task_category(t) != self.category:
                continue
            if self.search:
                hay = f"{t.get('filename','')} {t.get('url','')} {t.get('note','')}"
                if self.search.lower() not in hay.lower():
                    continue
            yield tid, t

    def _refresh_task_list(self):
        """增量刷新：只增删变化的行，进度更新只刷新单行，避免整表重建闪烁。"""
        visible = {tid: t for tid, t in self._visible_tasks()}
        for tid in list(self._rows.keys()):
            if tid not in visible:
                item = self._rows.pop(tid)
                row = self.task_list.row(item)
                if row >= 0:
                    self.task_list.takeItem(row)
        for tid, t in visible.items():
            item = self._rows.get(tid)
            if item is None:
                item = QListWidgetItem()
                item.setData(Qt.UserRole, tid)
                w = TaskItem(t)
                w.action_requested.connect(self._on_task_action)
                hint = w.sizeHint()
                # 列表会给项留内边距，若不锁定最小高度卡片会被压扁、文字上下被裁切
                w.setMinimumHeight(hint.height())
                item.setSizeHint(hint)
                self.task_list.addItem(item)
                self.task_list.setItemWidget(item, w)
                self._rows[tid] = item
            else:
                w = self.task_list.itemWidget(item)
                if w is not None:
                    w.refresh(t)
        if hasattr(self, "empty_state"):
            self.empty_state.setVisible(not visible)
        if hasattr(self, "list_header"):
            self.list_header.setVisible(bool(visible))
        self._update_scope_label(len(visible))

    def _update_row(self, tid):
        item = self._rows.get(tid)
        t = self.engine.tasks.get(tid)
        if item is None or t is None:
            self._refresh_task_list()
            return
        w = self.task_list.itemWidget(item)
        if w is not None:
            w.refresh(t)
        if item.isSelected():
            self._update_detail()

    def _on_task_added(self, tid):
        self._refresh_task_list()

    def _on_task_updated(self, tid):
        self._update_row(tid)
        self._update_float()

    def _on_task_removed(self, tid):
        self._refresh_task_list()

    def _on_task_finished(self, tid, status):
        self._refresh_task_list()

    def _on_task_action(self, tid, action):
        if action == "toggle":
            t = self.engine.tasks.get(tid)
            if not t: return
            if t["status"] in (TaskStatus.RUNNING.value, TaskStatus.MIRRORING.value):
                self.engine.pause(tid)
            elif t["status"] in (TaskStatus.QUEUED.value, TaskStatus.PAUSED.value):
                self.engine.resume(tid)
        elif action == "delete":
            self.engine.delete(tid)
        elif action == "open":
            t = self.engine.tasks.get(tid)
            if not t: return
            p = t.get("result_path") or ""
            if p and Path(p).exists():
                target = Path(p) if Path(p).is_dir() else Path(p).parent
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))
            else:
                QMessageBox.information(self, "提示", "文件尚不存在")
        elif action == "copy":
            t = self.engine.tasks.get(tid)
            if t and t.get("url"):
                copy_text(t["url"])

    def _bulk(self, action):
        for tid in [i.data(Qt.UserRole) for i in self.task_list.selectedItems()]:
            t = self.engine.tasks.get(tid)
            if not t: continue
            if action == "pause" and t["status"] in (TaskStatus.RUNNING.value, TaskStatus.MIRRORING.value):
                self.engine.pause(tid)
            elif action == "resume" and t["status"] in (TaskStatus.QUEUED.value, TaskStatus.PAUSED.value):
                self.engine.resume(tid)
            elif action == "delete":
                self.engine.delete(tid)

    def _on_search(self, text):
        self.search = text.strip()
        self._refresh_task_list()

    # ---------- 右键菜单 / 重下选项 ----------
    def _task_menu(self, pos):
        item = self.task_list.itemAt(pos)
        if item is None:
            return
        task = self.engine.tasks.get(item.data(Qt.UserRole))
        if not task:
            return
        show_task_menu(self.task_list, self.engine, task,
                       on_redownload_options=self._open_redownload_options)

    def _open_redownload_options(self, task: dict):
        """重下选项：打开新建面板并预填该任务的链接与参数。"""
        self._new_task(urls=task.get("url", ""))
        try:
            if task.get("filename"):
                self.new_task_panel.name_edit.setText(task["filename"])
            if task.get("to_vault"):
                self.new_task_panel.to_vault_chk.setChecked(True)
            if task.get("referer"):
                self.new_task_panel.referer.setText(task["referer"])
            if task.get("cookie"):
                self.new_task_panel.cookie.setText(task["cookie"])
        except Exception:
            pass

    # ---------- 资源嗅探 ----------
    def _poll_sniff(self):
        try:
            pending = self.engine.sniffer.take_pending()
        except Exception:
            pending = []
        if pending:
            self._sniff_download(pending)
        seq = self.engine.sniffer.seq
        if seq != self._sniff_seq:
            self._sniff_seq = seq
            if hasattr(self, "sniff_page"):
                self.sniff_page.refresh()

    def _sniff_download(self, items, category=None, to_vault=None):
        if not items:
            return
        if to_vault is None:
            to_vault = bool(self.engine.config.get("default_to_vault"))
        added = 0
        for item in items:
            try:
                self.engine.add_task(self.engine.sniff_task(item, category=category, to_vault=to_vault))
                added += 1
            except Exception as e:
                QMessageBox.warning(self, "无法添加", str(e))
                break
        if added:
            self._select_nav("all")

    def _on_vault_changed(self):
        try:
            self.vault_page.refresh()
        except Exception:
            pass
        self._rebuild_nav()

    def _lock_vault_session(self):
        """隐藏/最小化主窗口时立即失效隐私空间会话。"""
        page = getattr(self, "vault_page", None)
        if page is not None:
            try:
                page.on_leave()
            except Exception:
                pass

    def hideEvent(self, e):
        self._lock_vault_session()
        super().hideEvent(e)

    def changeEvent(self, e):
        if e.type() == QEvent.WindowStateChange and self.isMinimized():
            self._lock_vault_session()
            # 最小化默认保留在系统托盘继续运行
            if not self._force_quit and self._tray_usable():
                self.hide()
        super().changeEvent(e)

    def _apply_sniff_config(self):
        want = bool(self.engine.config.get("sniff_enabled", True))
        if want and not self.engine.sniff_running():
            self.engine.start_sniffer()
        elif not want and self.engine.sniff_running():
            self.engine.stop_sniffer()
        if hasattr(self, "sniff_page"):
            self.sniff_page.refresh()

    # ---------- 新建任务（内联面板） ----------
    def _vault_feature_on(self) -> bool:
        """隐私空间是否可用：已创建过空间，或设置中开启过入口。"""
        return bool(self.engine.config.get("vault_enabled")) or self.engine.vault.exists()

    def _new_task(self, urls: str = ""):
        self.new_task_panel.set_vault_available(self._vault_feature_on(), self.engine.vault.exists())
        self.new_task_panel.show_panel(urls=urls)

    def _new_task_from_float(self):
        self.showNormal(); self.raise_(); self.activateWindow()
        self._new_task()

    def _panel_added(self, tasks):
        added = 0
        for t in tasks:
            try:
                self.engine.add_task(t)
                added += 1
            except RuntimeError as e:
                QMessageBox.warning(self, "无法添加", str(e))
                break
            except Exception as e:
                QMessageBox.critical(self, "添加失败", str(e))
                break
        if added:
            self.new_task_panel.hide()
            self._select_nav("all")

    def _on_dropped_url(self, url):
        self.new_task_panel.set_vault_available(self._vault_feature_on(), self.engine.vault.exists())
        self.new_task_panel.show_panel(urls=url)

    def _on_quick_vault(self, url):
        if not self._vault_feature_on():
            QMessageBox.information(self, "提示", "隐私空间入口未启用，请先在 设置 → 高级选项 中开启")
            return
        t = DownloadTask(url=url, save_path=self.engine.config.get("save_dir"), to_vault=True,
                         threads=int(self.engine.config.get("default_threads", 8)))
        try:
            self.engine.add_task(t)
        except RuntimeError as e:
            QMessageBox.warning(self, "无法添加", str(e))

    # ---------- 协作导入导出 ----------
    def _export_tasks(self):
        items = self.task_list.selectedItems()
        tids = [i.data(Qt.UserRole) for i in items]
        if not tids:
            QMessageBox.information(self, "提示", "请先选择要导出的任务")
            return
        f, _ = QFileDialog.getSaveFileName(self, "导出任务", "tasks.edmtask", "*.edmtask")
        if not f: return
        tasks = [self.engine.tasks[tid] for tid in tids if tid in self.engine.tasks]
        try:
            collab.export_tasks(tasks, Path(f))
            QMessageBox.information(self, "完成", f"已导出 {len(tasks)} 个任务")
        except Exception as e:
            QMessageBox.critical(self, "导出失败", str(e))

    def _import_tasks(self, path: str = ""):
        if not path:
            f, _ = QFileDialog.getOpenFileName(self, "导入任务", "", "*.edmtask")
            if not f: return
            path = f
        try:
            tasks = collab.import_tasks(Path(path))
        except Exception as e:
            QMessageBox.critical(self, "导入失败", str(e)); return
        if not tasks:
            QMessageBox.information(self, "提示", "文件中没有有效任务"); return
        dlg = QDialog(self); dlg.setWindowTitle("导入任务预览"); dlg.resize(560, 420)
        lay = QVBoxLayout(dlg)
        tbl = QTableWidget(len(tasks), 3)
        tbl.setHorizontalHeaderLabels(["文件名", "URL", "备注"])
        tbl.horizontalHeader().setStretchLastSection(True)
        for i, t in enumerate(tasks):
            tbl.setItem(i, 0, QTableWidgetItem(t.filename or Path(t.url).name))
            tbl.setItem(i, 1, QTableWidgetItem(t.url[:60]))
            tbl.setItem(i, 2, QTableWidgetItem(t.note))
        tbl.setEditTriggers(QTableWidget.NoEditTriggers)
        lay.addWidget(tbl)
        chk = QCheckBox("存入隐私空间（需已挂载）")
        lay.addWidget(chk)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("确认添加")
        lay.addWidget(bb)
        def confirm():
            for t in tasks:
                if chk.isChecked():
                    t.to_vault = True
                try:
                    self.engine.add_task(t)
                except RuntimeError as e:
                    QMessageBox.warning(dlg, "无法添加", str(e))
            dlg.accept()
        bb.accepted.connect(confirm); bb.rejected.connect(dlg.reject)
        dlg.exec()

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            for u in e.mimeData().urls():
                if u.toString().endswith(".edmtask"):
                    e.acceptProposedAction(); return

    def dropEvent(self, e):
        for u in e.mimeData().urls():
            p = u.toLocalFile()
            if p.endswith(".edmtask"):
                self._import_tasks(p)

    def open_file(self, path: str):
        """文件关联入口：双击 .edmtask / .edmchain 时导入。"""
        p = str(path)
        if p.lower().endswith(".edmtask"):
            self._import_tasks(p)
        elif p.lower().endswith(".edmchain"):
            self.chains_page._import(p)

    # ---------- 隐身模式 ----------
    def _toggle_stealth(self, on: bool):
        self.engine.config.set("stealth_mode", on)
        self._update_stealth_ui()

    def _update_stealth_ui(self):
        on = bool(self.engine.config.get("stealth_mode"))
        self.stealth_btn.setChecked(on)
        self.lbl_stealth.setText("🕵️ 隐身模式（不记录）" if on else "普通模式")
        self.lbl_stealth.setStyleSheet(
            f"color: {color('WARN')};" if on else f"color: {color('FG_DIM')};")
        self.task_list.setStyleSheet(
            f"QListWidget#taskList {{ background: {color('BG')}; border-color: {color('BORDER_SOFT')}; }}"
            if on else "")
        if hasattr(self, "act_stealth"):
            self.act_stealth.setChecked(on)

    def _on_config_changed(self):
        cfg_theme = self.engine.config.get("theme", "dark")
        if cfg_theme != getattr(self, "_theme_now", "dark"):
            self._theme_now = cfg_theme
            apply_theme(QApplication.instance(), cfg_theme)
            self._sync_theme_actions()
            self._after_theme_change()
        self._update_stealth_ui()
        self.tray.set_hidden(bool(self.engine.config.get("tray_icon_hidden")))
        self.float_win.set_vault_enabled(self._vault_feature_on())
        self.new_task_panel.set_vault_available(self._vault_feature_on(), self.engine.vault.exists())
        self._rebuild_nav()
        self._apply_sniff_config()

    # ---------- 统计与悬浮窗 ----------
    def _tick_stats(self):
        self.engine.sample_stats()
        self._refresh_disk()

    def _on_stats(self, s: dict):
        self.lbl_speed.setText(f"总速度: {format_speed(s['total_speed'])}")
        self.lbl_conn.setText(f"活跃连接: {s['active']}")
        self._update_float()

    def _update_float(self):
        total = 0; done = 0; active = 0
        for h in list(self.engine.handles.values()):
            total += h.total or 0
            done += h.downloaded
            if h.speed > 0: active += 1
        self.float_win.update_status(sum(h.speed for h in self.engine.handles.values()), done, total, active)
        if not self.engine.handles:
            self.float_win.reset()

    def _toggle_show(self):
        if self.isVisible() and not self.isMinimized():
            self.hide()
            return
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _tray_usable(self) -> bool:
        """托盘可用（未被设置为隐藏）时，关闭/最小化都只是缩到托盘。"""
        return bool(self.tray.tray) and not bool(self.engine.config.get("tray_icon_hidden"))

    def _quit_app(self):
        """托盘/悬浮窗的“退出”：真正结束进程，而不是缩到托盘。"""
        self._force_quit = True
        self.close()

    # ---------- 主题 / 详情面板 ----------
    def _apply_theme(self, name: str):
        """切换深色 / 浅色主题并持久化到配置。"""
        name = name if name in dict(THEME_LABELS) else "dark"
        if name == getattr(self, "_theme_now", "dark"):
            self._sync_theme_actions()
            return
        self._theme_now = name
        apply_theme(QApplication.instance(), name)
        self.engine.config.set("theme", name)
        self._sync_theme_actions()
        self._after_theme_change()

    def _sync_theme_actions(self):
        cur = self.engine.config.get("theme", "dark")
        for key, act in getattr(self, "_theme_actions", {}).items():
            act.setChecked(key == cur)

    def _after_theme_change(self):
        """主题切换后刷新依赖运行时取色的界面。"""
        self._refresh_task_list()
        self._update_stealth_ui()
        if hasattr(self, "detail_panel"):
            self.detail_panel.restyle()
        if hasattr(self, "float_win"):
            self.float_win._restyle()
        for page in (getattr(self, "recycle_page", None), getattr(self, "vault_page", None),
                     getattr(self, "chains_page", None), getattr(self, "settings_page", None),
                     getattr(self, "sniff_page", None)):
            if page is not None and hasattr(page, "restyle"):
                page.restyle()

    def _toggle_detail_panel(self, checked: bool):
        """显示 / 隐藏列表下方的详情面板。"""
        self._detail_visible = bool(checked)
        self.engine.config.set("detail_panel_visible", self._detail_visible)
        self.detail_panel.setVisible(self._detail_visible)
        if self._detail_visible:
            self._update_detail()

    def _update_detail(self, *_args):
        """把当前选中任务的详情同步到详情面板。"""
        if not hasattr(self, "detail_panel"):
            return
        items = self.task_list.selectedItems()
        item = items[0] if items else None
        tid = item.data(Qt.UserRole) if item is not None else None
        task = self.engine.tasks.get(tid) if tid else None
        self.detail_panel.show_task(task)

    def _update_counts(self):
        """底部状态栏左侧的任务统计。"""
        if not hasattr(self, "lbl_counts"):
            return
        tasks = list(self.engine.tasks.values())
        running = sum(1 for t in tasks if t.get("status") in (
            TaskStatus.RUNNING.value, TaskStatus.MIRRORING.value,
            TaskStatus.QUEUED.value, TaskStatus.PAUSED.value))
        done = sum(1 for t in tasks if t.get("status") == TaskStatus.COMPLETED.value)
        self.lbl_counts.setText(f"任务: {len(tasks)} · 进行中 {running} · 已完成 {done}")

    # ---------- 菜单栏（IDM 风格） ----------
    def _menu_action(self, menu, text, slot, shortcut="", checkable=False) -> QAction:
        act = QAction(text, self)
        if shortcut:
            act.setShortcut(QKeySequence(shortcut))
        act.setCheckable(checkable)
        act.triggered.connect(slot)
        menu.addAction(act)
        return act

    def _build_menubar(self):
        """顶部菜单栏：任务 / 下载 / 查看 / 选项 / 帮助。"""
        bar = self.menuBar()
        bar.setObjectName("menuBar")

        m_task = bar.addMenu("任务(&T)")
        self._menu_action(m_task, "新建任务…", lambda: self._new_task(), "Ctrl+N")
        self._menu_action(m_task, "从剪贴板导入链接", lambda: self._new_task_from_clipboard())
        m_task.addSeparator()
        self._menu_action(m_task, "导入任务文件…", lambda: self._import_tasks())
        self._menu_action(m_task, "导出选中任务…", lambda: self._export_tasks())
        m_task.addSeparator()
        self._menu_action(m_task, "退出", lambda: self._quit_app(), "Ctrl+Q")

        m_dl = bar.addMenu("下载(&D)")
        self._menu_action(m_dl, "开始 / 继续", lambda: self._bulk("resume"))
        self._menu_action(m_dl, "暂停", lambda: self._bulk("pause"))
        self._menu_action(m_dl, "删除", lambda: self._bulk("delete"))
        m_dl.addSeparator()
        self._menu_action(m_dl, "打开文件", lambda: self._selected_action("open"))
        self._menu_action(m_dl, "打开所在文件夹", lambda: self._selected_action("folder"))
        self._menu_action(m_dl, "复制下载链接", lambda: self._copy_selected_url())

        m_view = bar.addMenu("查看(&V)")
        for key, label in FILTERS:
            self._menu_action(m_view, label, lambda _k=key: self._set_status_filter(_k))
        m_view.addSeparator()
        self.act_detail = self._menu_action(
            m_view, "显示详情面板", self._toggle_detail_panel, checkable=True)
        self.act_detail.setChecked(self._detail_visible)
        m_theme = m_view.addMenu("主题")
        self._theme_actions = {}
        for key, label in THEME_LABELS:
            act = self._menu_action(
                m_theme, label,
                lambda _checked=False, _k=key: self._apply_theme(_k), checkable=True)
            self._theme_actions[key] = act
        self._sync_theme_actions()
        m_view.addSeparator()
        self._menu_action(m_view, "显示 / 隐藏悬浮窗", lambda: self._toggle_float())
        self._menu_action(m_view, "显示 / 隐藏主窗口", lambda: self._toggle_show())

        m_opt = bar.addMenu("选项(&O)")
        self._menu_action(m_opt, "设置…", lambda: self._select_nav("settings"))
        self._menu_action(m_opt, "隐私空间…", lambda: self._open_vault_page())
        self._menu_action(m_opt, "资源嗅探…", lambda: self._select_nav("sniff"))
        m_opt.addSeparator()
        self.act_stealth = self._menu_action(
            m_opt, "隐身模式（不记录历史）", self._toggle_stealth_from_menu, checkable=True)

        m_help = bar.addMenu("帮助(&H)")
        self._menu_action(m_help, "使用说明", lambda: self._open_manual(), "F1")
        self._menu_action(m_help, "关于 EasyDownloadManager", lambda: self._about())
        return bar

    def _new_task_from_clipboard(self):
        """从剪贴板识别下载链接并填入新建面板。"""
        from .new_task_dialog import extract_links
        try:
            text = QApplication.clipboard().text() or ""
        except Exception:
            text = ""
        urls = extract_links(text)
        self._new_task(urls="\n".join(urls[:30]) if urls else "")
        if not urls:
            self.lbl_notify.setText("剪贴板中没有可用的下载链接")

    def _selected_task(self):
        items = self.task_list.selectedItems()
        if not items:
            return None
        return self.engine.tasks.get(items[0].data(Qt.UserRole))

    def _selected_action(self, action: str):
        t = self._selected_task()
        if not t:
            QMessageBox.information(self, "提示", "请先在下载列表中选择一个任务")
            return
        if action == "folder":
            p = t.get("result_path") or ""
            if p and Path(p).exists():
                reveal_local(p)
            else:
                QMessageBox.information(self, "提示", "文件尚不存在")
        else:
            self._on_task_action(t["id"], action)

    def _copy_selected_url(self):
        t = self._selected_task()
        if not t:
            QMessageBox.information(self, "提示", "请先在下载列表中选择一个任务")
            return
        if t.get("to_vault"):
            QMessageBox.information(self, "提示", "隐私空间任务的下载链接已隐藏")
            return
        if not copy_text(t.get("url", "")):
            QMessageBox.information(self, "提示", "没有可复制的下载链接")

    def _toggle_stealth_from_menu(self, checked: bool):
        self.stealth_btn.setChecked(bool(checked))

    def _open_row(self, item):
        """双击任务行：打开已下载的文件。"""
        if item is not None:
            self._on_task_action(item.data(Qt.UserRole), "open")

    def _sync_header_width(self, *_args):
        """表头右侧预留滚动条宽度，保证与任务行列对齐。"""
        try:
            sb = self.task_list.verticalScrollBar()
            extra = sb.sizeHint().width() if sb.isVisible() else 0
            lay = self.list_header.layout()
            m = lay.contentsMargins()
            lay.setContentsMargins(m.left(), m.top(), 10 + extra, m.bottom())
        except Exception:
            pass

    def _open_manual(self):
        from .task_menu import open_local
        for cand in (Path(sys.executable).parent, Path(__file__).resolve().parents[2]):
            f = cand / "使用说明.md"
            if f.exists():
                open_local(str(f))
                return
        QMessageBox.information(self, "使用说明", "未找到“使用说明.md”")

    def _about(self):
        QMessageBox.about(
            self, "关于 EasyDownloadManager",
            f"<b>EasyDownloadManager v{APP_VERSION}</b><br>"
            "多线程下载 / 媒体嗅探 / 隐私空间 / BT / HLS / 动作链<br><br>"
            "下载列表布局参考 IDM（Internet Download Manager）。")

    def _toggle_float(self):
        self.float_win.setVisible(not self.float_win.isVisible())

    def _on_notification(self, title, msg):
        self.tray.notify(title, msg)
        self.lbl_notify.setText(f"{title}: {msg}")
        QTimer.singleShot(8000, lambda: self.lbl_notify.setText(""))

    def _on_error(self, e: dict):
        self.tray.notify("下载失败", f"{e.get('filename','')}: {e.get('error','')}")

    # ---------- 剪贴板监控 ----------
    def _check_clipboard(self):
        if not self.engine.config.get("clipboard_monitor"):
            return
        try:
            text = QApplication.clipboard().text() or ""
        except Exception:
            return
        if not text or text == self._clip_last:
            return
        from .new_task_dialog import extract_links
        urls = extract_links(text)
        if not urls:
            return
        self._clip_last = text
        # 自动识别并填入内联面板（不弹窗）
        self.new_task_panel.set_vault_available(self.engine.vault.exists())
        self.new_task_panel.show_panel(urls="\n".join(urls[:30]))

    def closeEvent(self, e):
        # 关闭窗口默认缩到系统托盘继续下载，不再每次弹窗询问
        if not self._force_quit and self._tray_usable():
            self.hide()
            self.tray.notify("EasyDownloadManager", "已最小化到系统托盘，下载继续在后台进行。")
            e.ignore()
            return
        self.engine.shutdown()
        e.accept()
        QApplication.instance().quit()
