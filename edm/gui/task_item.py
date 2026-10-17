"""任务列表行组件：IDM 风格的表格行（文件名 / 大小 / 状态 / 进度 / 速度 / 剩余时间 / 描述 / 操作）。"""
from PySide6.QtWidgets import (QWidget, QHBoxLayout, QLabel, QPushButton,
                               QProgressBar, QFrame, QSizePolicy)
from PySide6.QtCore import Qt, Signal, QSize
from ..models import TaskStatus, STATUS_LABELS
from .theme import format_size, format_speed, format_eta, repolish, color

def _status_style() -> dict:
    """状态 -> (文字色, 圆点色)；按当前主题实时取色。"""
    accent, dim, faint = color("ACCENT"), color("FG_DIM"), color("FG_FAINT")
    warn, ok, danger = color("WARN"), color("OK"), color("DANGER")
    return {
        TaskStatus.RUNNING.value:   (accent, accent),
        TaskStatus.MIRRORING.value: (accent, accent),
        TaskStatus.QUEUED.value:    (dim, faint),
        TaskStatus.PAUSED.value:    (warn, warn),
        TaskStatus.COMPLETED.value: (ok, ok),
        TaskStatus.FAILED.value:    (danger, danger),
        TaskStatus.CANCELLED.value: (dim, faint),
    }

_STATE_KEY = {
    TaskStatus.RUNNING.value: "running",
    TaskStatus.MIRRORING.value: "running",
    TaskStatus.COMPLETED.value: "done",
    TaskStatus.FAILED.value: "failed",
    TaskStatus.PAUSED.value: "paused",
}

_TYPE_LABEL = {"file": "文件", "hls": "流媒体", "ytdlp": "视频站点",
               "mirror": "整站镜像", "bt": "BT 种子", "scrape": "资源抓取"}

# 列定义：(key, 表头, 固定宽度(0=按权重拉伸), 拉伸权重, 对齐)
COLUMNS = [
    ("name",     "文件名",   0,   30,  Qt.AlignLeft),
    ("size",     "大小",     86,  0,   Qt.AlignRight),
    ("status",   "状态",     92,  0,   Qt.AlignLeft),
    ("progress", "进度",     132, 0,   Qt.AlignLeft),
    ("speed",    "速度",     94,  0,   Qt.AlignRight),
    ("eta",      "剩余时间", 84,  0,   Qt.AlignRight),
    ("desc",     "描述",     0,   14,  Qt.AlignLeft),
    ("acts",     "",         96,  0,   Qt.AlignRight),
]
ROW_MARGINS = (14, 0, 10, 0)
COL_SPACING = 10
ROW_HEIGHT = 38


def header_widget(columns=None, margins=ROW_MARGINS, spacing=COL_SPACING) -> QWidget:
    """表头：与数据行使用同一套列宽，保证列对齐。

    默认用于下载任务表；隐私空间等其它表格可传入自己的 columns / margins / spacing。
    """
    box = QWidget()
    box.setObjectName("listHeader")
    box.setFixedHeight(30)
    lay = QHBoxLayout(box)
    lay.setContentsMargins(*margins)
    lay.setSpacing(spacing)
    for _key, title, fixed, weight, align in (COLUMNS if columns is None else columns):
        lbl = QLabel(title)
        lbl.setObjectName("listHeaderCell")
        lbl.setAlignment(align | Qt.AlignVCenter)
        if fixed:
            lbl.setFixedWidth(fixed)
        lay.addWidget(lbl, weight)
    return box


class TaskItem(QFrame):
    action_requested = Signal(str, str)   # (task_id, action)

    def __init__(self, task: dict, parent=None):
        super().__init__(parent)
        self.task = task
        self.setObjectName("taskRow")
        self.setMinimumHeight(ROW_HEIGHT)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(*ROW_MARGINS)
        lay.setSpacing(COL_SPACING)

        self._cells = {}
        for key, _title, fixed, weight, align in COLUMNS:
            if key == "progress":
                cell = QWidget()
                cell.setFixedWidth(fixed)
                cl = QHBoxLayout(cell)
                cl.setContentsMargins(0, 0, 0, 0)
                cl.setSpacing(8)
                self.progress = QProgressBar()
                self.progress.setFixedHeight(6)
                self.progress.setTextVisible(False)
                self.progress.setRange(0, 1000)
                cl.addWidget(self.progress, 1)
                self.pct_lbl = QLabel("0%")
                self.pct_lbl.setFixedWidth(36)
                self.pct_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
                cl.addWidget(self.pct_lbl)
                lay.addWidget(cell, weight)
                continue
            if key == "acts":
                cell = QWidget()
                cell.setFixedWidth(fixed)
                cl = QHBoxLayout(cell)
                cl.setContentsMargins(0, 0, 0, 0)
                cl.setSpacing(2)
                cl.addStretch(1)
                self.btn_pause = self._icon_button("⏸", "暂停 / 继续", self._toggle_pause)
                cl.addWidget(self.btn_pause)
                self.btn_folder = self._icon_button(
                    "📂", "打开所在文件夹",
                    lambda: self.action_requested.emit(self.task["id"], "open"))
                cl.addWidget(self.btn_folder)
                self.btn_del = self._icon_button(
                    "🗑", "删除任务",
                    lambda: self.action_requested.emit(self.task["id"], "delete"))
                cl.addWidget(self.btn_del)
                lay.addWidget(cell, weight)
                continue
            lbl = QLabel()
            lbl.setAlignment(align | Qt.AlignVCenter)
            if fixed:
                lbl.setFixedWidth(fixed)
            else:
                lbl.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            self._cells[key] = lbl
            lay.addWidget(lbl, weight)

        self.name_lbl = self._cells["name"]
        self.size_lbl = self._cells["size"]
        self.status_lbl = self._cells["status"]
        self.speed_lbl = self._cells["speed"]
        self.eta_lbl = self._cells["eta"]
        self.desc_lbl = self._cells["desc"]
        self.sub_lbl = self.desc_lbl
        self._restyle()
        self._name_full = ""
        self._desc_full = ""


        self.refresh(self.task)

    def sizeHint(self):
        s = super().sizeHint()
        return QSize(s.width(), max(ROW_HEIGHT, s.height()))

    def _restyle(self):
        """按当前主题重设行内文字颜色（切换主题后调用）。"""
        self.name_lbl.setStyleSheet(f"font-weight: 600; color: {color('TITLE')};")
        dim = f"color: {color('FG_DIM')}; font-size: 12px;"
        self.size_lbl.setStyleSheet(dim)
        self.speed_lbl.setStyleSheet(dim)
        self.eta_lbl.setStyleSheet(dim)
        self.pct_lbl.setStyleSheet(dim)
        self.desc_lbl.setStyleSheet(f"color: {color('FG_FAINT')}; font-size: 12px;")


    @staticmethod
    def _icon_button(glyph: str, tip: str, slot) -> QPushButton:
        b = QPushButton(glyph)
        b.setObjectName("iconBtn")
        b.setFixedSize(26, 26)
        b.setCursor(Qt.PointingHandCursor)
        b.setToolTip(tip)
        b.clicked.connect(slot)
        return b

    def _toggle_pause(self):
        self.action_requested.emit(self.task["id"], "toggle")

    def _is_hls(self) -> bool:
        return self.task.get("task_type") == "hls"

    # ---------- 刷新 ----------
    def refresh(self, task: dict):
        self.task = task
        status = task.get("status", TaskStatus.QUEUED.value)
        self._restyle()
        fg, _dot = _status_style().get(status, (color("FG_DIM"), color("FG_FAINT")))
        self.setProperty("state", _STATE_KEY.get(status, ""))
        repolish(self)

        if task.get("to_vault"):
            self._refresh_vault(task, status)
            self._apply_elide()
            return

        self.btn_pause.setVisible(True)
        self.btn_folder.setVisible(True)

        name = task.get("filename") or task.get("url", "") or "未命名任务"
        if task.get("stealth"):
            name = "🕵 " + name
        self._name_full = name
        self.name_lbl.setToolTip(name)

        total, done = self._progress_values(task, status)
        self.size_lbl.setText(format_size(total) if total else "--")
        self.size_lbl.setToolTip(f"{format_size(done)} / {format_size(total)}" if total else "")

        self.status_lbl.setText(f"● {STATUS_LABELS.get(status, status)}")
        self.status_lbl.setStyleSheet(f"color: {fg}; font-weight: 600; font-size: 12px;")

        self._set_progress(status, total, done)

        speed = task.get("speed") or 0
        self.speed_lbl.setText(format_speed(speed) if speed > 0 else "--")
        eta = task.get("eta") or 0
        self.eta_lbl.setText(format_eta(eta) if (eta and speed > 0) else "--")

        desc = self._desc_text(task, status)
        self._desc_full = desc
        self.desc_lbl.setToolTip(self._sub_text(task, status, total, done))

        running = status in (TaskStatus.RUNNING.value, TaskStatus.MIRRORING.value)
        finished = status in (TaskStatus.COMPLETED.value, TaskStatus.FAILED.value,
                              TaskStatus.CANCELLED.value)
        self.btn_pause.setText("⏸" if running else "▶")
        self.btn_pause.setEnabled(not finished)
        self.btn_pause.setToolTip("暂停" if running else "继续")
        self.btn_folder.setEnabled(bool(task.get("result_path")) or status == TaskStatus.COMPLETED.value)
        self._apply_elide()

    def _refresh_vault(self, task: dict, status: str):
        """隐私空间任务：主列表只显示占位信息，不暴露链接/文件名，仅允许删除。"""
        running = status in (TaskStatus.RUNNING.value, TaskStatus.MIRRORING.value)
        queued = status in (TaskStatus.QUEUED.value, TaskStatus.PAUSED.value)
        self._name_full = "🔒 隐私空间任务正在下载" if (running or queued) else "🔒 隐私空间任务"
        self.name_lbl.setToolTip("隐私空间任务：详情已隐藏，完成后请在“隐私空间”查看")

        fg, _dot = _status_style().get(status, (color("FG_DIM"), color("FG_FAINT")))
        self.status_lbl.setText(f"● {STATUS_LABELS.get(status, status)}")
        self.status_lbl.setStyleSheet(f"color: {fg}; font-weight: 600; font-size: 12px;")

        total, done = self._progress_values(task, status)
        self._set_progress(status, total, done)

        # 不泄露任何任务信息：大小 / 速度 / 剩余时间 / 描述一律隐藏
        self.size_lbl.setText("--")
        self.size_lbl.setToolTip("")
        self.speed_lbl.setText("--")
        self.eta_lbl.setText("--")
        self._desc_full = "详情已隐藏"
        self.desc_lbl.setToolTip("任务详情已隐藏，完成后可在“隐私空间”查看或操作")
        self.btn_pause.setVisible(False)
        self.btn_folder.setVisible(False)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._apply_elide()

    def _apply_elide(self):
        """按实际列宽做像素级省略，避免长文本撑出横向滚动条。"""
        for lbl, text in ((self.name_lbl, self._name_full),
                          (self.desc_lbl, self._desc_full)):
            if not text:
                continue
            width = lbl.width() - 2
            if width < 40:   # 尚未完成布局，等 resizeEvent 再省略
                continue
            lbl.setText(lbl.fontMetrics().elidedText(text, Qt.ElideMiddle, width))

    def _set_progress(self, status: str, total: float, done: float):
        pct = min(1.0, done / total) if total > 0 else (
            1.0 if status == TaskStatus.COMPLETED.value else 0.0)
        self.progress.setValue(int(pct * 1000))
        self.progress.setProperty(
            "status",
            "done" if status == TaskStatus.COMPLETED.value
            else "fail" if status == TaskStatus.FAILED.value
            else "pause" if status == TaskStatus.PAUSED.value else "")
        repolish(self.progress)
        self.pct_lbl.setText(f"{pct * 100:.0f}%")

    # ---------- 显示辅助 ----------
    def _progress_values(self, task: dict, status: str):
        total = task.get("total_size") or 0
        done = task.get("downloaded") or 0
        if self._is_hls():
            ht = task.get("hls_total") or 0
            hd = task.get("hls_done") or 0
            if ht:
                return ht, hd
            return 100, 100 if status == TaskStatus.COMPLETED.value else hd
        return total, done

    def _desc_text(self, task: dict, status: str) -> str:
        """描述列：完成显示保存路径，失败显示原因，其余显示类型 / 备注 / 计划。"""
        if status == TaskStatus.COMPLETED.value:
            return task.get("result_path") or "已完成"
        if status == TaskStatus.FAILED.value:
            return "下载失败：" + (task.get("error") or "未知错误").strip()
        if status == TaskStatus.CANCELLED.value:
            return "已取消"
        if task.get("schedule_start") and status == TaskStatus.QUEUED.value:
            return f"⏰ 计划 {task['schedule_start']}"
        if task.get("note"):
            return task["note"]
        ttype = _TYPE_LABEL.get(task.get("task_type", "file"), "")
        threads = task.get("threads") or 0
        if status == TaskStatus.QUEUED.value:
            return "等待开始" + (f" · {ttype}" if ttype else "")
        if status == TaskStatus.PAUSED.value:
            return "已暂停" + (f" · {ttype} · {threads} 线程" if ttype else "")
        return f"{ttype} · {threads} 线程" if ttype and threads else ttype

    def _sub_text(self, task: dict, status: str, total: float, done: float) -> str:
        """悬停提示里的完整详情。"""
        ttype = task.get("task_type", "file")
        if status == TaskStatus.COMPLETED.value:
            size = format_size(total) if total else format_size(done)
            path = task.get("result_path") or ""
            return f"{size} · 已完成" + (f"\n{path}" if path else "")
        if status == TaskStatus.FAILED.value:
            err = (task.get("error") or "未知错误").strip()
            return f"下载失败：{self._elide(err, 200)}"
        if status == TaskStatus.CANCELLED.value:
            return "已取消"
        if status == TaskStatus.QUEUED.value:
            size = format_size(total) if total else "未知大小"
            return f"{size} · 等待开始"
        if status == TaskStatus.PAUSED.value:
            if total:
                pct = done * 100.0 / total
                return f"{format_size(done)} / {format_size(total)}（{pct:.0f}%） · 已暂停"
            return f"{format_size(done)} 已下载 · 已暂停"
        speed = task.get("speed") or 0
        eta = task.get("eta") or 0
        if ttype == "mirror":
            return f"已抓取 {task.get('hls_done', 0)} 个页面/文件 · {format_speed(speed)}"
        if ttype == "hls":
            ht, hd = task.get("hls_total") or 0, task.get("hls_done") or 0
            if ht:
                return f"分片 {hd}/{ht} · {format_speed(speed)} · 剩余 {format_eta(eta)}"
        if ttype == "bt":
            peers = task.get("bt_peers")
            extra = f" · {peers} 个节点" if peers else ""
            return (f"{format_size(done)} / {format_size(total) if total else '?'}"
                    f" · {format_speed(speed)} · 剩余 {format_eta(eta)}{extra}")
        if total:
            return (f"{format_size(done)} / {format_size(total)}"
                    f" · {format_speed(speed)} · 剩余 {format_eta(eta)}")
        return f"{format_size(done)} · {format_speed(speed)}"

    @staticmethod
    def _elide(text: str, limit: int) -> str:
        text = str(text or "")
        return text if len(text) <= limit else text[:limit - 1] + "…"
