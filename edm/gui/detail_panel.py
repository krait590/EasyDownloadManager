"""任务详情面板：IDM 风格的窗口下方信息区，显示选中任务的完整信息。"""
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QVBoxLayout, QLabel,
                               QPushButton, QSizePolicy)
from PySide6.QtCore import Qt, Signal
from ..models import TaskStatus, STATUS_LABELS
from .theme import format_size, format_speed, format_eta, color

_TYPE_LABEL = {"file": "文件", "hls": "流媒体", "ytdlp": "视频站点",
               "mirror": "整站镜像", "bt": "BT 种子", "scrape": "资源抓取"}

# (key, 标题)；短字段两列并排，长字段独占一行
SHORT_FIELDS = [("filename", "文件名"), ("status", "状态"),
                ("size", "大小"), ("speed", "速度"),
                ("eta", "剩余时间"), ("type", "类型"),
                ("threads", "线程数"), ("created", "创建时间")]
LONG_FIELDS = [("path", "保存路径"), ("url", "下载链接"),
               ("note", "备注"), ("error", "错误信息")]


class DetailPanel(QFrame):
    """选中任务后展示详情；隐私空间任务只暴露状态与进度。"""

    action_requested = Signal(str, str)      # (task_id, action)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("detailPanel")
        self._task = None
        self._tid = ""

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 10, 14, 12)
        root.setSpacing(8)

        head = QHBoxLayout()
        head.setSpacing(8)
        self.title = QLabel("任务详情")
        self.title.setObjectName("detailTitle")
        head.addWidget(self.title)
        head.addStretch(1)
        self.btn_open = QPushButton("打开文件")
        self.btn_open.setObjectName("ghost")
        self.btn_open.clicked.connect(lambda: self._emit("open"))
        self.btn_folder = QPushButton("打开文件夹")
        self.btn_folder.setObjectName("ghost")
        self.btn_folder.clicked.connect(lambda: self._emit("folder"))
        self.btn_copy = QPushButton("复制链接")
        self.btn_copy.setObjectName("ghost")
        self.btn_copy.clicked.connect(lambda: self._emit("copy"))
        self.btn_del = QPushButton("删除")
        self.btn_del.setObjectName("danger")
        self.btn_del.clicked.connect(lambda: self._emit("delete"))
        for b in (self.btn_open, self.btn_folder, self.btn_copy, self.btn_del):
            head.addWidget(b)
        root.addLayout(head)

        self.grid = QGridLayout()
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(14)
        self.grid.setVerticalSpacing(6)
        self.grid.setColumnStretch(1, 1)
        self.grid.setColumnStretch(3, 1)
        root.addLayout(self.grid)

        self._values = {}
        row = 0
        for i in range(0, len(SHORT_FIELDS), 2):
            for col, (key, title) in enumerate(SHORT_FIELDS[i:i + 2]):
                base = col * 2
                self.grid.addWidget(self._key_label(title), row, base)
                lbl = self._value_label()
                self.grid.addWidget(lbl, row, base + 1)
                self._values[key] = lbl
            row += 1
        for key, title in LONG_FIELDS:
            self.grid.addWidget(self._key_label(title), row, 0)
            lbl = self._value_label()
            lbl.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            self.grid.addWidget(lbl, row, 1, 1, 3)
            self._values[key] = lbl
            row += 1

        self.hint = QLabel("在上方列表中选择一个任务即可查看详情")
        self.hint.setObjectName("faint")
        root.addWidget(self.hint)
        self.clear()

    # ---------- 构建辅助 ----------
    @staticmethod
    def _key_label(text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setObjectName("detailKey")
        lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        lbl.setMinimumWidth(56)
        return lbl

    @staticmethod
    def _value_label() -> QLabel:
        lbl = QLabel("--")
        lbl.setObjectName("detailValue")
        lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        return lbl

    # ---------- 数据 ----------
    def show_task(self, task: dict):
        """展示任务详情；task 为 None 时回到占位状态。"""
        self._task = task
        self._tid = (task or {}).get("id", "")
        self.hint.setVisible(not task)
        for lbl in self._values.values():
            lbl.setVisible(bool(task))
        if not task:
            self.clear()
            return
        vault = bool(task.get("to_vault"))
        self.title.setText("任务详情" + ("（隐私空间任务）" if vault else ""))
        self.btn_open.setEnabled(not vault)
        self.btn_folder.setEnabled(not vault)
        self.btn_copy.setEnabled(not vault)
        for key, lbl in self._values.items():
            if vault:
                lbl.setText("详情已隐藏" if key != "status" else self._status_text(task))
                lbl.setToolTip("")
                continue
            text = self._field_text(task, key)
            lbl.setText(text or "--")
            lbl.setToolTip(text)

    def clear(self):
        self._task = None
        self._tid = ""
        self.title.setText("任务详情")
        self.hint.setVisible(True)
        for lbl in self._values.values():
            lbl.setText("--")
            lbl.setToolTip("")
            lbl.setVisible(False)
        for b in (self.btn_open, self.btn_folder, self.btn_copy, self.btn_del):
            b.setEnabled(False)

    def restyle(self):
        """主题切换后重绘（颜色由 QSS 决定，这里只需刷新一次）。"""
        if self._task:
            self.show_task(self._task)

    # ---------- 取值 ----------
    def _emit(self, action: str):
        if self._tid:
            self.action_requested.emit(self._tid, action)

    @staticmethod
    def _status_text(task: dict) -> str:
        st = task.get("status", "")
        return STATUS_LABELS.get(st, st or "--")

    @staticmethod
    def _field_text(task: dict, key: str) -> str:
        st = task.get("status", "")
        total = task.get("total_size") or 0
        done = task.get("downloaded") or 0
        if key == "filename":
            return task.get("filename") or task.get("url") or ""
        if key == "status":
            return DetailPanel._status_text(task)
        if key == "size":
            if total:
                return f"{format_size(done)} / {format_size(total)}"
            return format_size(done) if done else "--"
        if key == "speed":
            speed = task.get("speed") or 0
            return format_speed(speed) if speed > 0 else "--"
        if key == "eta":
            eta = task.get("eta") or 0
            return format_eta(eta) if eta > 0 else "--"
        if key == "type":
            return _TYPE_LABEL.get(task.get("task_type", "file"), task.get("task_type", ""))
        if key == "threads":
            return str(task.get("threads") or "")
        if key == "created":
            ts = task.get("created_at") or 0
            if not ts:
                return ""
            import datetime
            try:
                return datetime.datetime.fromtimestamp(float(ts)).strftime("%Y-%m-%d %H:%M")
            except Exception:
                return ""
        if key == "path":
            return task.get("result_path") or task.get("save_path") or ""
        if key == "url":
            return task.get("url") or ""
        if key == "note":
            return task.get("note") or ""
        if key == "error":
            return (task.get("error") or "") if st == TaskStatus.FAILED.value else ""
        return ""
