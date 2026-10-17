"""隐私空间文件表：沿用下载列表的 IDM 风格表格（文件名 / 分类 / 大小 / 存入时间 / 备注 / 操作）。"""
import time
from PySide6.QtWidgets import (QWidget, QHBoxLayout, QLabel, QPushButton, QFrame, QSizePolicy)
from PySide6.QtCore import Qt, Signal, QSize
from .theme import format_size, color
from .task_item import header_widget

# 列定义：(key, 表头, 固定宽度(0=按权重拉伸), 拉伸权重, 对齐)
VAULT_COLUMNS = [
    ("name",     "文件名",   0,   30, Qt.AlignLeft),
    ("category", "分类",     86,  0,  Qt.AlignLeft),
    ("size",     "大小",     86,  0,  Qt.AlignRight),
    ("created",  "存入时间", 132, 0,  Qt.AlignLeft),
    ("note",     "备注",     0,   16, Qt.AlignLeft),
    ("acts",     "",         96,  0,  Qt.AlignRight),
]
ROW_MARGINS = (14, 0, 10, 0)
COL_SPACING = 10
ROW_HEIGHT = 38


def vault_header() -> QWidget:
    """隐私空间表头：与 VaultRow 共用同一套列宽，保证列对齐。"""
    return header_widget(VAULT_COLUMNS, ROW_MARGINS, COL_SPACING)


class VaultRow(QFrame):
    """隐私空间条目行：文件名 / 分类 / 大小 / 存入时间 / 备注 + 行内操作图标。"""

    action_requested = Signal(int, str)   # (entry_id, action)

    def __init__(self, entry: dict, parent=None):
        super().__init__(parent)
        self.entry = entry
        self.setObjectName("vaultRow")
        self.setMinimumHeight(ROW_HEIGHT)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(*ROW_MARGINS)
        lay.setSpacing(COL_SPACING)

        self._cells = {}
        for key, _title, fixed, weight, align in VAULT_COLUMNS:
            if key == "acts":
                cell = QWidget()
                cell.setFixedWidth(fixed)
                cl = QHBoxLayout(cell)
                cl.setContentsMargins(0, 0, 0, 0)
                cl.setSpacing(2)
                cl.addStretch(1)
                self.btn_open = self._icon_button(
                    "📂", "打开文件（解密到临时目录后打开）", lambda: self._emit("open"))
                cl.addWidget(self.btn_open)
                self.btn_export = self._icon_button(
                    "⤓", "导出（解密）到指定文件夹…", lambda: self._emit("export"))
                cl.addWidget(self.btn_export)
                self.btn_del = self._icon_button(
                    "🗑", "从隐私空间删除", lambda: self._emit("delete"))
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
        self.category_lbl = self._cells["category"]
        self.size_lbl = self._cells["size"]
        self.created_lbl = self._cells["created"]
        self.note_lbl = self._cells["note"]
        self._name_full = ""
        self._note_full = ""
        self.refresh(entry)

    # ---------- 交互 ----------
    def _emit(self, action: str):
        self.action_requested.emit(self.entry["id"], action)

    @staticmethod
    def _icon_button(glyph: str, tip: str, slot) -> QPushButton:
        b = QPushButton(glyph)
        b.setObjectName("iconBtn")
        b.setFixedSize(26, 26)
        b.setCursor(Qt.PointingHandCursor)
        b.setToolTip(tip)
        b.clicked.connect(slot)
        return b

    # ---------- 刷新 ----------
    def refresh(self, entry: dict):
        self.entry = entry
        name = entry.get("display_name") or "未命名"
        self._name_full = name
        self._note_full = entry.get("note") or ""
        self.name_lbl.setToolTip(name)
        self.name_lbl.setStyleSheet("font-weight: 600; color: %s;" % color("TITLE"))
        self.category_lbl.setText(entry.get("category") or "其它")
        dim = "color: %s; font-size: 12px;" % color("FG_DIM")
        self.category_lbl.setStyleSheet(dim)
        self.size_lbl.setText(format_size(entry.get("size") or 0))
        self.size_lbl.setStyleSheet(dim)
        ts = entry.get("created_at") or 0
        self.created_lbl.setText(
            time.strftime("%Y-%m-%d %H:%M", time.localtime(ts)) if ts else "--")
        self.created_lbl.setStyleSheet(dim)
        self.note_lbl.setText(self._note_full or "--")
        self.note_lbl.setStyleSheet("color: %s; font-size: 12px;" % color("FG_FAINT"))
        self._apply_elide()

    def sizeHint(self):
        s = super().sizeHint()
        return QSize(s.width(), max(ROW_HEIGHT, s.height()))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._apply_elide()

    def _apply_elide(self):
        """按实际列宽做像素级省略，避免长文件名 / 备注撑出横向滚动条。"""
        for lbl, text in ((self.name_lbl, self._name_full),
                          (self.note_lbl, self._note_full)):
            if not text:
                continue
            width = lbl.width() - 2
            if width < 40:      # 尚未完成布局，等 resizeEvent 再省略
                continue
            lbl.setText(lbl.fontMetrics().elidedText(text, Qt.ElideMiddle, width))
