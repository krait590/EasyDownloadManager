# -*- coding: utf-8 -*-
"""新建任务面板（内嵌主窗口，不弹窗）：普通文件 / HLS / 视频站点 / 镜像 / 抓取 / BT / 批量，
支持剪贴板导入链接。同时保留 NewTaskDialog 兼容旧调用。"""
import re, time
from pathlib import Path
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
                               QPlainTextEdit, QPushButton, QFileDialog, QCheckBox,
                               QSpinBox, QComboBox, QGroupBox, QGridLayout, QFormLayout,
                               QMessageBox, QDialog, QApplication, QScrollArea, QFrame)
from PySide6.QtCore import Qt, Signal
from ..models import DownloadTask
from ..engine import host_of
from .. import categorizer
from .theme import color

TYPE_FILE, TYPE_HLS, TYPE_YTDLP, TYPE_MIRROR, TYPE_SCRAPE, TYPE_BT, TYPE_BATCH = range(7)
TYPE_NAMES = ["普通文件下载", "流媒体 (m3u8/HLS)", "视频站点 (yt-dlp)", "整站镜像",
              "站点资源抓取", "BT 种子 / 磁力链接", "批量任务"]

URL_RE = re.compile(r"(?:https?|ftp|sftp)://[^\s\"'<>，。]+", re.I)
MAGNET_RE = re.compile(r"magnet:\?[^\s\"'<>，。]+", re.I)


def extract_links(text: str) -> list:
    """从文本中提取 URL 与磁力链接。"""
    out = []
    for m in MAGNET_RE.findall(text):
        out.append(m.rstrip("."))
    for m in URL_RE.findall(text):
        u = m.rstrip(".,;")
        if u not in out:
            out.append(u)
    return out


class NewTaskPanel(QWidget):
    """内嵌主窗口的新建任务面板。collect_tasks() 返回 DownloadTask 列表。"""
    added = Signal(list)      # 成功收集到的任务
    collapsed = Signal()

    def __init__(self, config, vault_available: bool, parent=None, urls: str = ""):
        super().__init__(parent)
        self.config = config
        self.vault_available = vault_available
        self.vault_feature = bool(vault_available)
        self.bt_path = ""
        self.setObjectName("newTaskPanel")
        self.setStyleSheet(
            f"QWidget#newTaskPanel {{ background: {color('CARD')}; border: 1px solid {color('BORDER_SOFT')};"
            f" border-radius: 10px; }}")
        self._build(urls)

    # ---------- 界面 ----------
    def _build(self, urls: str = ""):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(12)

        top = QHBoxLayout()
        title = QLabel("新建下载任务")
        title.setStyleSheet(f"font-size: 15px; font-weight: 700; color: {color('TITLE')};")
        top.addWidget(title)
        top.addStretch(1)
        btn_clip = QPushButton("从剪贴板导入链接")
        btn_clip.setObjectName("primary")
        btn_clip.clicked.connect(self._import_clipboard)
        top.addWidget(btn_clip)
        btn_collapse = QPushButton("收起")
        btn_collapse.clicked.connect(self._collapse)
        top.addWidget(btn_collapse)
        lay.addLayout(top)

        form = QGridLayout()
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(10)
        form.setColumnMinimumWidth(0, 88)
        form.setColumnStretch(1, 1)
        form.setColumnStretch(2, 1)
        form.addWidget(QLabel("任务类型："), 0, 0)
        self.type_combo = QComboBox()
        self.type_combo.addItems(TYPE_NAMES)
        self.type_combo.currentIndexChanged.connect(self._type_changed)
        form.addWidget(self.type_combo, 0, 1, 1, 3)

        form.addWidget(QLabel("链接 / 磁力："), 1, 0, Qt.AlignTop)
        self.url_edit = QPlainTextEdit()
        self.url_edit.setPlaceholderText("https://example.com/file.zip\n支持多行，每行一个链接")
        self.url_edit.setFixedHeight(86)
        self.url_edit.setTabChangesFocus(True)
        form.addWidget(self.url_edit, 1, 1, 1, 3)

        self.bt_row_widget = QWidget()
        bt_row = QHBoxLayout(self.bt_row_widget)
        bt_row.setContentsMargins(0, 0, 0, 0)
        self.bt_btn = QPushButton("选择 .torrent 文件…")
        self.bt_btn.clicked.connect(self._choose_torrent)
        self.bt_label = QLabel("未选择")
        self.bt_label.setObjectName("dim")
        bt_row.addWidget(self.bt_btn)
        bt_row.addWidget(self.bt_label, 1)
        form.addWidget(self.bt_row_widget, 2, 1, 1, 3)

        form.addWidget(QLabel("保存路径："), 3, 0)
        self.path_edit = QLineEdit(self.config.get("save_dir", str(Path.home() / "Downloads")))
        form.addWidget(self.path_edit, 3, 1, 1, 2)
        btn_browse = QPushButton("浏览…")
        btn_browse.clicked.connect(self._browse)
        form.addWidget(btn_browse, 3, 3)

        form.addWidget(QLabel("保存位置："), 4, 0)
        self.cat_combo = QComboBox()
        self.cat_combo.addItem("自动（按类型）", None)
        for _n in categorizer.category_names(self.config.get("category_rules", []) or []):
            self.cat_combo.addItem(_n, _n)
        self.cat_combo.addItem("自定义路径…", "__custom__")
        self.cat_combo.setToolTip("按文件类型自动选择文件夹；也可指定分类或自定义路径")
        self.cat_combo.currentIndexChanged.connect(self._on_cat_changed)
        form.addWidget(self.cat_combo, 4, 1, 1, 3)

        form.addWidget(QLabel("另存为："), 5, 0)
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("留空自动使用服务器文件名 / 种子目录名")
        form.addWidget(self.name_edit, 5, 1, 1, 3)

        self.to_vault_chk = QCheckBox("保存到隐私空间（不经明文落盘）")
        self.to_vault_chk.setChecked(bool(self.config.get("default_to_vault")))
        self.to_vault_chk.setVisible(bool(self.vault_feature))
        self.to_vault_chk.setToolTip("隐私空间未创建或未解锁，请先在“隐私空间”页面创建并解锁")
        form.addWidget(self.to_vault_chk, 6, 1, 1, 3)
        lay.addLayout(form)

        self.adv_toggle = QCheckBox("▸ 高级选项（线程 / 限速 / 质量 / 代理 / 定时 / 校验）")
        self.adv_toggle.setToolTip("展开后可按任务单独设置下载参数")
        self.adv_toggle.toggled.connect(self._on_adv_toggled)
        lay.addWidget(self.adv_toggle)

        adv = QFrame()                      # 折叠容器：仅在展开时显示
        adv.setObjectName("card")
        adv.setVisible(False)
        adv_outer = QVBoxLayout(adv)
        adv_outer.setContentsMargins(12, 10, 12, 10)
        adv_scroll = QScrollArea()
        adv_scroll.setWidgetResizable(True)
        adv_scroll.setFrameShape(QFrame.NoFrame)
        adv_scroll.setMaximumHeight(300)
        adv_inner = QWidget()
        al = QFormLayout(adv_inner)
        al.setSpacing(10)
        al.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        self.threads = QSpinBox(); self.threads.setRange(1, 32)
        self.threads.setValue(int(self.config.get("default_threads", 8)))
        al.addRow("线程数 (1~32)：", self.threads)
        self.limit = QSpinBox(); self.limit.setRange(0, 1_000_000)
        self.limit.setValue(int(self.config.get("per_task_speed_limit", 0)))
        self.limit.setSuffix(" KB/s（0=不限）")
        al.addRow("限速：", self.limit)
        self.quality = QComboBox()
        self.quality.addItems(["自动", "1080p", "720p", "480p", "音频仅"])
        al.addRow("流媒体质量：", self.quality)
        self.depth = QSpinBox(); self.depth.setRange(1, 5); self.depth.setValue(2)
        al.addRow("整站镜像深度 (1~5)：", self.depth)
        self.antivirus = QCheckBox("完成后调用杀毒软件扫描")
        self.antivirus.setChecked(bool(self.config.get("antivirus_scan")))
        al.addRow("杀毒联动：", self.antivirus)
        self.hash_edit = QLineEdit()
        self.hash_edit.setPlaceholderText("sha256:... 或 md5:...（留空跳过）")
        al.addRow("哈希校验：", self.hash_edit)
        self.referer = QLineEdit(); al.addRow("Referer：", self.referer)
        self.cookie = QLineEdit(); al.addRow("Cookie：", self.cookie)
        self.ua = QLineEdit(self.config.get("user_agent", "")); al.addRow("User-Agent：", self.ua)
        self.proxy = QLineEdit(self.config.get("proxy", ""))
        self.proxy.setPlaceholderText("http://host:port 或 socks5://host:port")
        al.addRow("代理：", self.proxy)
        self.sched_start = QLineEdit()
        self.sched_start.setPlaceholderText("YYYY-MM-DD HH:MM（留空立即）")
        al.addRow("定时开始：", self.sched_start)
        self.sched_stop = QLineEdit()
        self.sched_stop.setPlaceholderText("YYYY-MM-DD HH:MM（留空不限）")
        al.addRow("定时停止：", self.sched_stop)
        self.note = QLineEdit(); al.addRow("备注：", self.note)
        adv_scroll.setWidget(adv_inner)
        adv_outer.addWidget(adv_scroll)
        self.adv_group = adv
        self.adv_scroll = adv_scroll
        lay.addWidget(adv)

        btn_row = QHBoxLayout()
        btn_add = QPushButton("添加到下载列表")
        btn_add.setObjectName("primary")
        btn_add.clicked.connect(self._submit)
        btn_row.addWidget(btn_add)
        btn_row.addStretch(1)
        lay.addLayout(btn_row)

        if urls:
            self.url_edit.setPlainText(urls)
        self._type_changed(self.type_combo.currentIndex())
        self._on_cat_changed(self.cat_combo.currentIndex())

    def _on_cat_changed(self, idx: int):
        """选择保存位置类型：自动/分类时路径只读并自动填充，自定义时可编辑。"""
        cat = self.cat_combo.currentData()
        if cat == "__custom__":
            self.path_edit.setReadOnly(False)
            return
        self.path_edit.setReadOnly(True)
        rules = self.config.get("category_rules", []) or []
        if cat is None:
            self.path_edit.setText(self.config.get("save_dir", str(Path.home() / "Downloads")))
        else:
            self.path_edit.setText(categorizer.default_save_dir(
                cat, rules, self.config.get("categories_root", "."),
                self.config.get("category_save_dirs", {}) or {}))

    def _resolve_save_path(self, filename: str, url: str = "") -> str:
        """根据“保存位置”选择与文件名解析最终保存目录。"""
        rules = self.config.get("category_rules", []) or []
        save_dirs = self.config.get("category_save_dirs", {}) or {}
        root = self.config.get("categories_root", ".")
        cat = self.cat_combo.currentData() if hasattr(self, "cat_combo") else None
        if cat == "__custom__":
            return self.path_edit.text().strip() or self.config.get("save_dir")
        if cat:
            return categorizer.default_save_dir(cat, rules, root, save_dirs)
        name = filename or Path(url.split("?")[0]).name
        matched = categorizer.category_of(name, rules)
        return categorizer.default_save_dir(matched, rules, root, save_dirs)

    # ---------- 行为 ----------
    def _on_adv_toggled(self, on: bool):
        """展开 / 收起高级选项：收起时整块隐藏，不留空白区域。"""
        self.adv_group.setVisible(bool(on))
        self.adv_toggle.setText(("▾ 高级选项（线程 / 限速 / 质量 / 代理 / 定时 / 校验）" if on
                                 else "▸ 高级选项（线程 / 限速 / 质量 / 代理 / 定时 / 校验）"))

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "选择保存目录", self.path_edit.text())
        if d:
            self.path_edit.setText(d)

    def _choose_torrent(self):
        f, _ = QFileDialog.getOpenFileName(self, "选择种子文件", "", "Torrent (*.torrent);;所有文件 (*)")
        if f:
            self.bt_path = f
            self.bt_label.setText(f"已选择: {Path(f).name}")
            self.bt_label.setToolTip(f)

    def _import_clipboard(self):
        try:
            text = QApplication.clipboard().text() or ""
        except Exception:
            text = ""
        links = extract_links(text)
        if not links:
            QMessageBox.information(self, "剪贴板", "剪贴板中没有检测到可下载的链接")
            return
        self.url_edit.setPlainText("\n".join(links[:30]))
        if len(links) > 30:
            QMessageBox.information(self, "剪贴板", f"共检测到 {len(links)} 个链接，已导入前 30 个")
        has_magnet = any(l.lower().startswith("magnet:") for l in links)
        if has_magnet:
            self.type_combo.setCurrentIndex(TYPE_BT)
        elif len(links) > 1:
            self.type_combo.setCurrentIndex(TYPE_BATCH)
        else:
            self.type_combo.setCurrentIndex(TYPE_FILE)

    def _type_changed(self, idx):
        is_bt = idx == TYPE_BT
        is_batch = idx == TYPE_BATCH
        self.bt_row_widget.setVisible(is_bt)
        self.name_edit.setEnabled(not is_batch)
        self.hash_edit.setEnabled(not is_bt)
        self.threads.setEnabled(not is_bt and not is_batch)
        self.quality.setEnabled(idx in (TYPE_HLS, TYPE_YTDLP))
        self.depth.setEnabled(idx == TYPE_MIRROR)
        self.to_vault_chk.setEnabled(self.vault_available and idx in (TYPE_FILE, TYPE_HLS, TYPE_BATCH))
        if is_bt:
            self.url_edit.setPlaceholderText("粘贴磁力链接 magnet:?...（也可点击“选择 .torrent 文件…”）")
        elif is_batch:
            self.url_edit.setPlaceholderText("每行一个链接，将批量创建下载任务")
        else:
            self.url_edit.setPlaceholderText("https://example.com/file.zip\n支持多行，每行一个链接")

    def _collapse(self):
        self.collapsed.emit()
        self.hide()

    def set_vault_available(self, feature_on: bool, vault_ready: bool = None):
        """feature_on：隐私空间入口是否启用；vault_ready：空间是否已创建可用。"""
        self.vault_feature = bool(feature_on)
        self.vault_available = bool(feature_on) if vault_ready is None else bool(vault_ready)
        if hasattr(self, "to_vault_chk"):
            self.to_vault_chk.setVisible(self.vault_feature)
        self._type_changed(self.type_combo.currentIndex())

    def show_panel(self, urls: str = ""):
        text = (urls or "").strip()
        lines = [l.strip() for l in text.splitlines() if l.strip()]
        if lines:
            has_magnet = any(l.lower().startswith("magnet:") for l in lines)
            if has_magnet:
                self.type_combo.setCurrentIndex(TYPE_BT)
            elif len(lines) > 1:
                self.type_combo.setCurrentIndex(TYPE_BATCH)
            else:
                self.type_combo.setCurrentIndex(TYPE_FILE)
            self.url_edit.setPlainText("\n".join(lines[:30]))
        self.setVisible(True)
        self.raise_()
        self.url_edit.setFocus()

    def _submit(self):
        try:
            tasks = self.collect_tasks()
        except Exception as e:
            QMessageBox.warning(self, "参数错误", str(e))
            return
        if not tasks:
            QMessageBox.warning(self, "提示", "未识别到有效链接")
            return
        self.added.emit(tasks)

    # ---------- 任务构建 ----------
    def _common(self, url: str, name: str) -> DownloadTask:
        extra = {}
        proxy = self.proxy.text().strip()
        if proxy:
            if "://" not in proxy:
                proxy = "http://" + proxy
            m = re.match(r"^(https?)://([^:/@]+):([^@]+)@(.+)$", proxy)
            if m:
                extra["proxy_user"], extra["proxy_pass"] = m.group(2), m.group(3)
                proxy = f"{m.group(1)}://{m.group(4)}"
            extra["proxy"] = proxy
        return DownloadTask(
            url=url,
            filename=name or None,
            save_path=self._resolve_save_path(name or "", url),
            threads=self.threads.value(),
            speed_limit=self.limit.value(),
            referer=self.referer.text().strip(),
            cookie=self.cookie.text().strip(),
            user_agent=self.ua.text().strip() or self.config.get("user_agent", ""),
            proxy=extra.get("proxy", ""),
            proxy_user=extra.get("proxy_user", ""),
            proxy_pass=extra.get("proxy_pass", ""),
            expected_hash=self.hash_edit.text().strip(),
            to_vault=self.to_vault_chk.isChecked() and self.to_vault_chk.isEnabled(),
            vault_level=self.config.get("vault_level", "aes128"),
            antivirus=self.antivirus.isChecked(),
            media_quality=["auto", "1080p", "720p", "480p", "audio"][self.quality.currentIndex()],
            mirror_depth=self.depth.value(),
            note=self.note.text().strip(),
            schedule_start=self.sched_start.text().strip(),
            schedule_stop=self.sched_stop.text().strip(),
            priority=0,
            extra=extra,
        )

    def collect_tasks(self) -> list:
        ttype = self.type_combo.currentIndex()
        if ttype == TYPE_BT:
            return self._collect_bt()
        if ttype == TYPE_BATCH:
            return self._collect_normal(TYPE_FILE, batch=True)
        return self._collect_normal(ttype, batch=False)

    def _collect_bt(self) -> list:
        magnet = self.url_edit.toPlainText().strip()
        if not self.bt_path and not magnet:
            raise ValueError("请选择 .torrent 文件或粘贴磁力链接")
        if magnet and not magnet.lower().startswith("magnet:"):
            raise ValueError("请输入有效的磁力链接 (magnet:?...)，或点击“选择 .torrent 文件…”")
        if self.bt_path:
            url, extra = self.bt_path, {"torrent_path": self.bt_path}
        else:
            url, extra = magnet, {}
        t = DownloadTask(
            url=url,
            filename=self.name_edit.text().strip() or None,   # 下载后放入的子目录名
            save_path=self.path_edit.text().strip() or self.config.get("save_dir"),
            speed_limit=self.limit.value(),
            proxy=self.proxy.text().strip(),
            note=self.note.text().strip(),
            schedule_start=self.sched_start.text().strip(),
            schedule_stop=self.sched_stop.text().strip(),
            extra=extra,
        )
        t.task_type = "bt"
        return [t]

    def _collect_normal(self, ttype: int, batch: bool = False) -> list:
        text = self.url_edit.toPlainText()
        urls = [u.strip() for u in re.split(r"[\s,;]+", text)
                if u.strip().startswith(("http://", "https://", "ftp://", "sftp://"))]
        if not urls:
            # 也接受 magnet（以 BT 类型添加）
            mags = MAGNET_RE.findall(text)
            if mags:
                t = DownloadTask(url=mags[0].strip(), save_path=self.path_edit.text().strip() or self.config.get("save_dir"))
                t.task_type = "bt"
                return [t]
            return []
        tasks = []
        first = True
        for url in urls:
            name = None if (batch or not first) else self.name_edit.text().strip()
            t = self._common(url, name)
            if ttype == TYPE_HLS:
                t.task_type = "hls"
            elif ttype == TYPE_YTDLP:
                t.task_type = "ytdlp"
            elif ttype == TYPE_MIRROR:
                t.task_type = "mirror"
            elif ttype == TYPE_SCRAPE:
                t.task_type = "scrape"
            elif url.lower().endswith(".m3u8"):
                t.task_type = "hls"
            tasks.append(t)
            first = False
        return tasks


class NewTaskDialog(QDialog):
    """兼容旧调用的对话框外壳（新入口一律使用 NewTaskPanel）。"""
    def __init__(self, config, vault_available: bool, parent=None, urls: str = ""):
        super().__init__(parent)
        self.setWindowTitle("新建下载任务")
        self.resize(640, 520)
        lay = QVBoxLayout(self)
        self.panel = NewTaskPanel(config, vault_available, parent=self, urls=urls)
        lay.addWidget(self.panel)
        self.panel.added.connect(lambda tasks: self.accept())
        self.panel.collapsed.connect(self.accept)

    def build_tasks(self) -> list:
        return self.panel.collect_tasks()
