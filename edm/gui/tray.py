"""系统托盘。"""
from PySide6.QtWidgets import QSystemTrayIcon, QMenu
from PySide6.QtGui import QIcon
from PySide6.QtCore import Signal, QObject

class TrayManager(QObject):
    show_main = Signal()
    toggle_float = Signal()
    new_task = Signal()
    quit_app = Signal()

    def __init__(self, icon: QIcon, parent=None):
        super().__init__(parent)
        self.icon = icon
        self.tray = None
        self._hidden = False

    def start(self, hidden: bool = False):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return False
        self.tray = QSystemTrayIcon(self.icon, self.parent())
        self.tray.setToolTip("EasyDownloadManager")
        menu = QMenu()
        menu.addAction("显示/隐藏主窗口", self.show_main.emit)
        menu.addAction("新建任务", self.new_task.emit)
        menu.addAction("显示/隐藏悬浮窗", self.toggle_float.emit)
        menu.addSeparator()
        menu.addAction("退出", self.quit_app.emit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._activated)
        self.set_hidden(hidden)
        self.tray.show()
        return True

    def _activated(self, reason):
        if reason in (QSystemTrayIcon.DoubleClick, QSystemTrayIcon.Trigger):
            self.toggle_float.emit()

    def set_hidden(self, hidden: bool):
        self._hidden = hidden
        if self.tray:
            self.tray.setVisible(not hidden)

    def notify(self, title: str, message: str):
        if self.tray and not self._hidden:
            self.tray.showMessage(title, message, self.icon, 4000)
