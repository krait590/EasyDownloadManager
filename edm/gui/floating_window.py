"""悬浮窗：迷你进度显示 + 拖拽 URL 投放 + 右键快速存入隐私空间。"""
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QMenu,
                               QFrame, QProgressBar, QMessageBox)
from PySide6.QtCore import Qt, Signal, QMimeData, QUrl
from PySide6.QtGui import QColor, QDragEnterEvent, QDropEvent
from .theme import color

class FloatingWindow(QWidget):
    """无边框置顶迷你悬浮窗。"""
    url_dropped = Signal(str)
    to_vault_requested = Signal(str)
    show_main_requested = Signal()
    new_task_requested = Signal()
    quit_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFixedSize(280, 96)
        self.setAcceptDrops(True)
        self._drag_pos = None
        self._drop_highlight = False
        self.vault_enabled = False

        self.frame = QFrame(self)
        self.frame.setGeometry(0, 0, 280, 96)
        lay = QVBoxLayout(self.frame)
        lay.setContentsMargins(12, 8, 12, 8)
        top = QHBoxLayout()
        self.title = QLabel("EasyDownloadManager")
        top.addWidget(self.title)
        top.addStretch(1)
        self.speed_lbl = QLabel("0 B/s")
        top.addWidget(self.speed_lbl)
        lay.addLayout(top)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        lay.addWidget(self.progress)
        self.sub = QLabel("拖拽链接到这里即可下载")
        lay.addWidget(self.sub)
        self._restyle()

    def update_status(self, total_speed: float, done: int, total: int, active: int):
        from .theme import format_speed, format_size
        self.speed_lbl.setText(format_speed(total_speed))
        pct = min(100.0, done * 100.0 / total) if total > 0 else 0.0
        self.progress.setValue(int(pct))
        self.sub.setText(f"活跃连接 {active} · {format_size(done)} / {format_size(total) if total else '?'}")

    def reset(self):
        self.speed_lbl.setText("0 B/s")
        self.progress.setValue(0)
        self.sub.setText("拖拽链接到这里即可下载")

    # ---- 拖拽 ----
    def dragEnterEvent(self, e: QDragEnterEvent):
        if e.mimeData().hasUrls() or (e.mimeData().hasText() and "://" in e.mimeData().text()):
            self._drop_highlight = True
            self.frame.setStyleSheet(
                f"QFrame {{ background: {color('CARD')}; border: 2px solid {color('OK')}; border-radius: 12px; }}"
                f"QLabel {{ background: transparent; color: {color('FG')}; }}")
            e.acceptProposedAction()

    def dragLeaveEvent(self, e):
        self._drop_highlight = False
        self._restyle()

    def dropEvent(self, e: QDropEvent):
        self._drop_highlight = False
        self._restyle()
        urls = []
        md: QMimeData = e.mimeData()
        if md.hasUrls():
            for u in md.urls():
                url = u.toString()
                if url.startswith(("http://", "https://", "ftp://")):
                    urls.append(url)
        if not urls and md.hasText():
            for token in md.text().split():
                if token.startswith(("http://", "https://", "ftp://")):
                    urls.append(token)
        for u in urls:
            self.url_dropped.emit(u)
        e.acceptProposedAction()

    def _restyle(self):
        """按当前主题重绘悬浮窗（切换主题或拖拽状态变化时调用）。"""
        self.frame.setStyleSheet(
            f"QFrame {{ background: {color('BG_3')}; border: 2px solid {color('BORDER')}; border-radius: 12px; }}"
            f"QLabel {{ background: transparent; color: {color('FG')}; }}"
            f"QProgressBar {{ background: {color('TRACK')}; border: none; border-radius: 4px; height: 8px; }}"
            f"QProgressBar::chunk {{ background: {color('ACCENT')}; border-radius: 4px; }}")
        self.title.setStyleSheet(f"font-weight: 600; color: {color('TITLE')};")
        dim = f"color: {color('FG_DIM')}; font-size: 12px;"
        self.speed_lbl.setStyleSheet(dim)
        self.sub.setStyleSheet(dim)

    # ---- 拖动移动 ----
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._drag_pos = e.globalPosition().toPoint() - self.frameGeometry().topLeft()
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._drag_pos is not None and e.buttons() & Qt.LeftButton:
            self.move(e.globalPosition().toPoint() - self._drag_pos)
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        self._drag_pos = None
        super().mouseReleaseEvent(e)

    # ---- 右键菜单 ----
    def set_vault_enabled(self, enabled: bool):
        """隐私空间入口隐藏时，右键菜单不再显示“快速存入隐私空间”。"""
        self.vault_enabled = bool(enabled)

    def contextMenuEvent(self, e):
        menu = QMenu(self)
        a1 = menu.addAction("新建下载任务")
        a2 = menu.addAction("快速存入隐私空间…") if self.vault_enabled else None
        a3 = menu.addAction("显示主窗口")
        a4 = menu.addAction("退出")
        act = menu.exec(e.globalPos())
        if act == a1:
            self.new_task_requested.emit()
        elif a2 is not None and act == a2:
            self._quick_vault()
        elif act == a3:
            self.show_main_requested.emit()
        elif act == a4:
            self.quit_requested.emit()

    def _quick_vault(self):
        from PySide6.QtWidgets import QInputDialog
        url, ok = QInputDialog.getText(self, "快速存入隐私空间", "输入 URL：")
        if ok and url.strip().startswith(("http://", "https://", "ftp://")):
            self.to_vault_requested.emit(url.strip())
