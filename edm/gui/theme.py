"""GUI 主题与公共工具：配色、样式表、程序化图标与格式化函数。

内置深色 / 浅色两套主题：`apply_theme(app, "light")` 切换；
需要运行时取色的控件请调用 `color("FG_DIM")`，不要在其它模块引用调色板常量。
"""
import re
import tempfile
from pathlib import Path
from PySide6.QtGui import (QColor, QIcon, QPixmap, QPainter, QPen, QBrush, QLinearGradient,
                           QGuiApplication)
from PySide6.QtCore import Qt, QRectF
from PySide6.QtWidgets import QWidget

# ---------- 调色板 ----------
DARK = {
    "ACCENT": "#4f8cf7",
    "ACCENT_DARK": "#3a6fd8",
    "ACCENT_SOFT": "#1c2b45",
    "BG": "#0e0f13",
    "BG_2": "#14161c",
    "BG_3": "#1b1e26",
    "SIDEBAR": "#0a0b0f",
    "CARD": "#16181f",
    "CARD_HOVER": "#1b1e27",
    "BORDER": "#262a34",
    "BORDER_SOFT": "#1e2129",
    "FG": "#e9ecf2",
    "FG_DIM": "#9aa3b2",
    "FG_FAINT": "#6a7280",
    "DANGER": "#ff6b6b",
    "OK": "#3ddc84",
    "WARN": "#ffb454",
    "TITLE": "#ffffff",
    "SEL_FG": "#ffffff",
    "INPUT_HOVER": "#343a48",
    "INPUT_FOCUS_BG": "#171a22",
    "BTN_BG": "#1d212b",
    "BTN_BORDER": "#2b3040",
    "BTN_HOVER_BG": "#242938",
    "BTN_HOVER_BORDER": "#3a4152",
    "BTN_PRESSED_BG": "#171a22",
    "BTN_OFF_FG": "#5b616c",
    "BTN_OFF_BG": "#161922",
    "PRIMARY_OFF_BG": "#26364f",
    "PRIMARY_OFF_FG": "#7d8899",
    "PRIMARY_PRESSED": "#3269bd",
    "DANGER_FG": "#ff8f8f",
    "DANGER_BORDER": "#4a2a2e",
    "DANGER_BG": "#1f171a",
    "DANGER_HOVER_BG": "#2b1d21",
    "DANGER_HOVER_BORDER": "#7d3a3a",
    "LINK_HOVER": "#8fbcff",
    "ICONBTN_OFF": "#4b515c",
    "STEALTH_CHECKED_BG": "#2a2010",
    "TRACK": "#101218",
    "MENUBAR_BG": "#14161c",
    "MENUBAR_FG": "#c6cdd8",
    "TOOLBTN_FG": "#c6cdd8",
    "TOOLBTN_HOVER_BG": "#1d212b",
    "TOOLBTN_HOVER_BORDER": "#2b3040",
    "TOOLBTN_OFF": "#545b66",
    "NAV_FG": "#a7b0bd",
    "NAV_HOVER_BG": "#14171e",
    "ROW_ALT": "#13151b",
    "SCROLL": "#2a2f3b",
    "SCROLL_HOVER": "#39404f",
    "MENU_BG": "#1b1e26",
    "CHIP_FG": "#9aa3b2",
    "SHADOW_LINE": "#171a21",
}

LIGHT = {
    "ACCENT": "#2f6fed",
    "ACCENT_DARK": "#2a63d4",
    "ACCENT_SOFT": "#dbe7fd",
    "BG": "#f4f5f8",
    "BG_2": "#ffffff",
    "BG_3": "#ffffff",
    "SIDEBAR": "#eceef3",
    "CARD": "#ffffff",
    "CARD_HOVER": "#f6f8fc",
    "BORDER": "#d7dbe4",
    "BORDER_SOFT": "#e4e7ee",
    "FG": "#1f2430",
    "FG_DIM": "#5c6577",
    "FG_FAINT": "#8b93a4",
    "DANGER": "#d9453f",
    "OK": "#1e9e57",
    "WARN": "#b8790f",
    "TITLE": "#12161f",
    "SEL_FG": "#12233f",
    "INPUT_HOVER": "#c3c9d6",
    "INPUT_FOCUS_BG": "#ffffff",
    "BTN_BG": "#ffffff",
    "BTN_BORDER": "#d7dbe4",
    "BTN_HOVER_BG": "#f0f3f9",
    "BTN_HOVER_BORDER": "#b9c1d1",
    "BTN_PRESSED_BG": "#e6eaf2",
    "BTN_OFF_FG": "#a8afbc",
    "BTN_OFF_BG": "#f1f2f5",
    "PRIMARY_OFF_BG": "#c3d3f7",
    "PRIMARY_OFF_FG": "#7d8899",
    "PRIMARY_PRESSED": "#2456bb",
    "DANGER_FG": "#c0392b",
    "DANGER_BORDER": "#f0c9c5",
    "DANGER_BG": "#fdf2f1",
    "DANGER_HOVER_BG": "#fbe6e4",
    "DANGER_HOVER_BORDER": "#dda9a3",
    "LINK_HOVER": "#1b4fbf",
    "ICONBTN_OFF": "#b3b9c6",
    "STEALTH_CHECKED_BG": "#fdf1d8",
    "TRACK": "#e8ebf1",
    "MENUBAR_BG": "#eceef3",
    "MENUBAR_FG": "#3b4354",
    "TOOLBTN_FG": "#3b4354",
    "TOOLBTN_HOVER_BG": "#dfe4ee",
    "TOOLBTN_HOVER_BORDER": "#c9d0de",
    "TOOLBTN_OFF": "#adb4c2",
    "NAV_FG": "#4a5265",
    "NAV_HOVER_BG": "#e2e6ee",
    "ROW_ALT": "#f7f9fc",
    "SCROLL": "#c6ccd8",
    "SCROLL_HOVER": "#aab2c2",
    "MENU_BG": "#ffffff",
    "CHIP_FG": "#5c6577",
    "SHADOW_LINE": "#dfe3ea",
}

PALETTES = {"dark": DARK, "light": LIGHT}
# 供菜单 / 设置页渲染的选项顺序
THEME_LABELS = [("dark", "深色"), ("light", "浅色")]
_ACTIVE = "dark"


def palette(name: str = None) -> dict:
    """取指定（默认当前）主题的调色板。"""
    return PALETTES.get(name or _ACTIVE, DARK)


def color(key: str, default: str = "") -> str:
    """取当前主题下的颜色，供运行时内联样式使用。"""
    return palette().get(key, default)


# ---------- 程序化图标 ----------
def make_app_icon() -> QIcon:
    """程序化绘制下载箭头图标，避免二进制资源。"""
    pm = QPixmap(64, 64)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    g = QLinearGradient(0, 0, 64, 64)
    g.setColorAt(0, QColor("#5b9dff")); g.setColorAt(1, QColor("#3a6fd8"))
    p.setBrush(QBrush(g)); p.setPen(Qt.NoPen)
    p.drawRoundedRect(QRectF(4, 4, 56, 56), 16, 16)
    p.setPen(QPen(QColor("#ffffff"), 5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawLine(32, 14, 32, 40)
    p.drawLine(20, 30, 32, 42)
    p.drawLine(44, 30, 32, 42)
    p.drawLine(16, 50, 48, 50)
    p.end()
    return QIcon(pm)


def _check_icon_path() -> str:
    """生成复选框对勾图标（QSS 的 image: url() 需要真实文件）。"""
    try:
        # 没有 QGuiApplication 时不能创建 QPixmap（会直接终止进程）
        if QGuiApplication.instance() is None:
            return ""
        path = Path(tempfile.gettempdir()) / "edm_ui" / "check.png"
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            pm = QPixmap(20, 20)
            pm.fill(Qt.transparent)
            p = QPainter(pm)
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(QPen(QColor("#ffffff"), 2.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawLine(4, 10, 8, 15)
            p.drawLine(8, 15, 16, 5)
            p.end()
            pm.save(str(path), "PNG")
        return path.as_posix()
    except Exception:
        return ""


_QSS_TEMPLATE = """
* { outline: none; }
QWidget { background: transparent; color: {FG}; font-size: 13px; }
QMainWindow, QDialog { background: {BG}; }
QToolTip {
    background: {MENU_BG}; color: {FG}; border: 1px solid {BORDER};
    border-radius: 6px; padding: 5px 8px; }

/* ---------- 输入控件 ---------- */
QLineEdit, QTextEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {
    background: {BG_2}; border: 1px solid {BORDER}; border-radius: 8px;
    padding: 6px 10px; color: {FG}; selection-background-color: {ACCENT_DARK};
    selection-color: #ffffff; min-height: 20px; }
QLineEdit:hover, QTextEdit:hover, QPlainTextEdit:hover, QSpinBox:hover, QComboBox:hover {
    border-color: {INPUT_HOVER}; }
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QSpinBox:focus,
QDoubleSpinBox:focus, QComboBox:focus { border-color: {ACCENT}; background: {INPUT_FOCUS_BG}; }
QLineEdit:disabled, QSpinBox:disabled, QComboBox:disabled, QPlainTextEdit:disabled {
    color: {FG_FAINT}; background: {BG_2}; border-color: {BORDER_SOFT}; }
QComboBox::drop-down { border: none; width: 22px; }
QComboBox::down-arrow {
    image: none; border-left: 4px solid transparent; border-right: 4px solid transparent;
    border-top: 5px solid {FG_DIM}; margin-right: 8px; }
QComboBox QAbstractItemView {
    background: {MENU_BG}; border: 1px solid {BORDER}; border-radius: 8px;
    padding: 4px; selection-background-color: {ACCENT_SOFT}; outline: none; }
QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button,
QDoubleSpinBox::down-button { width: 18px; background: {BG_3}; border: none; }
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {
    image: none; border-left: 4px solid transparent; border-right: 4px solid transparent;
    border-bottom: 5px solid {FG_DIM}; }
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {
    image: none; border-left: 4px solid transparent; border-right: 4px solid transparent;
    border-top: 5px solid {FG_DIM}; }

/* ---------- 按钮 ---------- */
QPushButton {
    background: {BTN_BG}; border: 1px solid {BTN_BORDER}; border-radius: 8px;
    padding: 7px 14px; color: {FG}; min-height: 20px; }
QPushButton:hover { background: {BTN_HOVER_BG}; border-color: {BTN_HOVER_BORDER}; }
QPushButton:pressed { background: {BTN_PRESSED_BG}; }
QPushButton:disabled { color: {BTN_OFF_FG}; background: {BTN_OFF_BG}; border-color: {BORDER_SOFT}; }
QPushButton#primary { background: {ACCENT_DARK}; border: 1px solid {ACCENT_DARK};
    color: #ffffff; font-weight: 600; }
QPushButton#primary:hover { background: {ACCENT}; border-color: {ACCENT}; }
QPushButton#primary:pressed { background: {PRIMARY_PRESSED}; }
QPushButton#primary:disabled { background: {PRIMARY_OFF_BG}; border-color: {PRIMARY_OFF_BG}; color: {PRIMARY_OFF_FG}; }
QPushButton#danger { color: {DANGER_FG}; border-color: {DANGER_BORDER}; background: {DANGER_BG}; }
QPushButton#danger:hover { background: {DANGER_HOVER_BG}; border-color: {DANGER_HOVER_BORDER}; }
QPushButton#ghost { background: transparent; border: 1px solid transparent;
    color: {FG_DIM}; padding: 6px 10px; }
QPushButton#ghost:hover { color: {FG}; background: {BTN_BG}; }
QPushButton#ghost:pressed { background: {BTN_PRESSED_BG}; }
QPushButton#link { background: transparent; border: none; color: {ACCENT}; padding: 2px 4px; }
QPushButton#link:hover { color: {LINK_HOVER}; }
QPushButton#iconBtn { background: transparent; border: 1px solid transparent;
    border-radius: 8px; padding: 0px; color: {FG_DIM}; font-size: 14px; }
QPushButton#iconBtn:hover { background: {BTN_BG}; color: {FG}; border-color: {BTN_BORDER}; }
QPushButton#iconBtn:pressed { background: {BTN_PRESSED_BG}; }
QPushButton#iconBtn:disabled { color: {ICONBTN_OFF}; background: transparent; border-color: transparent; }
QPushButton#stealth { background: {BTN_BG}; border: 1px solid {BTN_BORDER}; border-radius: 16px;
    padding: 6px 14px; color: {FG_DIM}; }
QPushButton#stealth:hover { color: {FG}; border-color: {BTN_HOVER_BORDER}; }
QPushButton#stealth:checked { background: {STEALTH_CHECKED_BG}; border-color: {WARN}; color: {WARN};
    font-weight: 600; }

/* ---------- 进度条 ---------- */
QProgressBar {
    background: {TRACK}; border: none; border-radius: 4px; height: 6px;
    text-align: center; color: transparent; }
QProgressBar::chunk { background: {ACCENT_DARK}; border-radius: 4px; }
QProgressBar[status="done"]::chunk { background: {OK}; }
QProgressBar[status="fail"]::chunk { background: {DANGER}; }
QProgressBar[status="pause"]::chunk { background: {WARN}; }

/* ---------- 列表 / 表格 ---------- */
QListWidget, QTableWidget, QTreeWidget {
    background: {CARD}; border: 1px solid {BORDER_SOFT}; border-radius: 10px; outline: none;
    padding: 6px; }
QListWidget::item { padding: 8px 10px; border-radius: 8px; margin: 1px 2px; }
QListWidget::item:selected { background: {ACCENT_SOFT}; color: {SEL_FG}; }
QListWidget::item:hover { background: {BG_3}; }
/* 任务表格（IDM 风格：表头 + 斑马纹行） */
QListWidget#taskList, QListWidget#vaultList {
    background: {CARD}; border: 1px solid {BORDER_SOFT}; border-top: none;
    border-top-left-radius: 0; border-top-right-radius: 0;
    border-bottom-left-radius: 10px; border-bottom-right-radius: 10px;
    padding: 0; alternate-background-color: {ROW_ALT}; }
QListWidget#taskList::item, QListWidget#vaultList::item {
    padding: 0px; margin: 0px; border: none; background: transparent; }
QListWidget#taskList::item:selected, QListWidget#taskList::item:hover,
QListWidget#vaultList::item:selected, QListWidget#vaultList::item:hover {
    background: transparent; }
QWidget#listHeader {
    background: {BG_2}; border: 1px solid {BORDER_SOFT}; border-bottom: 1px solid {BORDER};
    border-left: 3px solid {BG_2};
    border-top-left-radius: 10px; border-top-right-radius: 10px; }
QLabel#listHeaderCell { color: {FG_FAINT}; font-size: 12px; font-weight: 600; }
QFrame#taskRow, QFrame#vaultRow {
    background: transparent; border: none;
    border-bottom: 1px solid {BORDER_SOFT}; border-left: 3px solid transparent; }
QFrame#taskRow:hover, QFrame#vaultRow:hover { background: {BG_3}; }
QFrame#vaultRow[selected="1"] { background: {ACCENT_SOFT}; border-left-color: {ACCENT}; }
QFrame#taskRow[state="running"] { border-left-color: {ACCENT}; }
QFrame#taskRow[state="done"] { border-left-color: {OK}; }
QFrame#taskRow[state="failed"] { border-left-color: {DANGER}; }
QFrame#taskRow[state="paused"] { border-left-color: {WARN}; }
QTableWidget { gridline-color: {BORDER_SOFT}; }
QTableWidget::item { padding: 6px; }
QTableWidget::item:selected { background: {ACCENT_SOFT}; }
QHeaderView::section {
    background: {BG_2}; color: {FG_DIM}; border: none;
    border-bottom: 1px solid {BORDER_SOFT}; padding: 8px 10px; font-weight: 600; }
QHeaderView::section:first { border-top-left-radius: 10px; }
QHeaderView::section:last { border-top-right-radius: 10px; }

/* ---------- 详情面板 ---------- */
QFrame#detailPanel { background: {CARD}; border: 1px solid {BORDER_SOFT}; border-radius: 10px; }
QLabel#detailTitle { color: {TITLE}; font-size: 13px; font-weight: 600; }
QLabel#detailKey { color: {FG_FAINT}; font-size: 12px; }
QLabel#detailValue { color: {FG}; font-size: 12px; }
QSplitter::handle:vertical { background: {BORDER_SOFT}; height: 4px; margin: 2px 0; }
QSplitter::handle:vertical:hover { background: {ACCENT_SOFT}; }

/* ---------- 分组框 ---------- */
QGroupBox {
    border: 1px solid {BORDER_SOFT}; border-radius: 10px; margin-top: 14px;
    padding: 12px 12px 8px 12px; background: {CARD}; font-weight: 600; }
QGroupBox::title { subcontrol-origin: margin; left: 12px; padding: 0 6px; color: {FG_DIM}; }

/* ---------- 复选 / 单选 ---------- */
QCheckBox, QRadioButton { spacing: 8px; color: {FG}; }
QCheckBox::indicator, QRadioButton::indicator { width: 16px; height: 16px; }
QCheckBox::indicator:unchecked, QRadioButton::indicator:unchecked {
    border: 1px solid {BTN_HOVER_BORDER}; border-radius: 5px; background: {BG_2}; }
QCheckBox::indicator:unchecked:hover { border-color: {ACCENT}; }
QCheckBox::indicator:checked {
    border: 1px solid {ACCENT_DARK}; border-radius: 5px; background: {ACCENT_DARK};
    {CHECK_RULE} }
QRadioButton::indicator:unchecked { border-radius: 8px; }
QRadioButton::indicator:checked {
    border: 5px solid {ACCENT_DARK}; border-radius: 8px; background: #ffffff; }

/* ---------- 滚动条 ---------- */
QScrollArea { border: none; background: transparent; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: {SCROLL}; border-radius: 4px; min-height: 30px; }
QScrollBar::handle:vertical:hover { background: {SCROLL_HOVER}; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: {SCROLL}; border-radius: 4px; min-width: 30px; }
QScrollBar::handle:horizontal:hover { background: {SCROLL_HOVER}; }

/* ---------- 菜单栏（IDM 风格） ---------- */
QMenuBar { background: {MENUBAR_BG}; color: {MENUBAR_FG}; border-bottom: 1px solid {BORDER_SOFT};
    padding: 1px 6px; font-size: 13px; }
QMenuBar::item { background: transparent; padding: 6px 12px; border-radius: 6px; margin: 1px; }
QMenuBar::item:selected { background: {ACCENT_SOFT}; color: {TITLE}; }
QMenuBar::item:pressed { background: {ACCENT_DARK}; color: #ffffff; }

/* ---------- 菜单 / 对话框 ---------- */
QMenu { background: {MENU_BG}; border: 1px solid {BORDER}; border-radius: 10px; padding: 6px; }
QMenu::item { padding: 7px 26px 7px 12px; border-radius: 6px; color: {FG}; }
QMenu::item:selected { background: {ACCENT_SOFT}; color: {TITLE}; }
QMenu::item:disabled { color: {FG_FAINT}; }
QMenu::separator { height: 1px; background: {BORDER}; margin: 4px 8px; }
QMessageBox, QInputDialog { background: {BG_3}; }
QMessageBox QLabel { color: {FG}; }
QSplitter::handle { background: {BORDER_SOFT}; }

/* ---------- 文本样式 ---------- */
QLabel#pageTitle { font-size: 20px; font-weight: 700; color: {TITLE}; }
QLabel#pageSub { color: {FG_DIM}; font-size: 12px; }
QLabel#sectionTitle { font-size: 13px; font-weight: 600; color: {TITLE}; }
QLabel#cardTitle { font-size: 14px; font-weight: 600; color: {TITLE}; }
QLabel#dim { color: {FG_DIM}; }
QLabel#faint { color: {FG_FAINT}; font-size: 12px; }
QLabel#statusText { color: {FG_DIM}; font-size: 12px; }
QLabel#statValue { color: {TITLE}; font-weight: 600; }
QLabel#heroTitle { color: {TITLE}; font-size: 15px; font-weight: 600; }
QLabel#heroSub { color: {FG_FAINT}; font-size: 12px; }

/* ---------- 左侧导航 ---------- */
QFrame#sidebar { background: {SIDEBAR}; border-right: 1px solid {SHADOW_LINE}; }
QLabel#brandTitle { color: {TITLE}; font-size: 13px; font-weight: 700; }
QLabel#brandSub { color: {FG_FAINT}; font-size: 11px; }
QTreeWidget#navTree {
    background: transparent; border: none; padding: 4px 6px; font-size: 13px; outline: none; }
QTreeWidget#navTree::item {
    padding: 7px 8px; border-radius: 8px; margin: 1px 2px; color: {NAV_FG}; }
QTreeWidget#navTree::item:selected {
    background: {ACCENT_SOFT}; color: {TITLE}; font-weight: 600; }
QTreeWidget#navTree::item:hover { background: {NAV_HOVER_BG}; color: {FG}; }
QTreeWidget#navTree::branch { background: transparent; }

/* ---------- 工具栏 / 卡片 ---------- */
QFrame#toolbar { background: transparent; border: none;
    border-bottom: 1px solid {BORDER_SOFT}; border-radius: 0; }
QPushButton#toolBtn { background: transparent; border: 1px solid transparent;
    border-radius: 6px; padding: 6px 11px; color: {TOOLBTN_FG}; font-size: 12px; }
QPushButton#toolBtn:hover { background: {TOOLBTN_HOVER_BG}; border-color: {TOOLBTN_HOVER_BORDER}; color: {TITLE}; }
QPushButton#toolBtn:pressed { background: {BTN_PRESSED_BG}; }
QPushButton#toolBtn:disabled { color: {TOOLBTN_OFF}; }
QPushButton#toolBtnPrimary { background: {ACCENT_DARK}; border: 1px solid {ACCENT_DARK};
    border-radius: 6px; padding: 6px 13px; color: #ffffff; font-weight: 600; font-size: 12px; }
QPushButton#toolBtnPrimary:hover { background: {ACCENT}; border-color: {ACCENT}; }
QPushButton#toolBtnPrimary:pressed { background: {PRIMARY_PRESSED}; }
QFrame#divider { background: {BORDER}; }
QFrame#card { background: {CARD}; border: 1px solid {BORDER_SOFT}; border-radius: 10px; }
QFrame#taskItem { background: {CARD}; border: 1px solid {BORDER_SOFT}; border-radius: 10px; }
QFrame#taskItem:hover { background: {CARD_HOVER}; border-color: {BTN_HOVER_BORDER}; }
QFrame#taskItem[state="running"] { border-color: {ACCENT}; }
QFrame#taskItem[state="done"] { border-color: {OK}; }
QFrame#taskItem[state="failed"] { border-color: {DANGER}; }
QFrame#taskItem[state="paused"] { border-color: {WARN}; }
QFrame#footer { background: {BG_2}; border: 1px solid {BORDER_SOFT}; border-radius: 8px; }
QFrame#statPill { background: {CARD}; border: 1px solid {BORDER_SOFT}; border-radius: 8px; }
QFrame#lockCard { background: {CARD}; border: 1px solid {BORDER_SOFT}; border-radius: 12px; }
QLabel#lockIcon { font-size: 34px; }
QLabel#lockTitle { font-size: 16px; font-weight: 700; color: {TITLE}; }
QLabel#badgeOk { color: {OK}; border: 1px solid {OK}; border-radius: 9px;
    padding: 1px 9px; font-size: 11px; font-weight: 600; }
QLabel#badgeWarn { color: {WARN}; border: 1px solid {WARN}; border-radius: 9px;
    padding: 1px 9px; font-size: 11px; font-weight: 600; }
QFrame#emptyState { background: transparent; }

/* ---------- 筛选芯片 ---------- */
QPushButton#chip {
    background: {CARD}; border: 1px solid {BORDER}; border-radius: 15px;
    padding: 5px 15px; color: {CHIP_FG}; font-size: 12px; }
QPushButton#chip:hover { border-color: {BTN_HOVER_BORDER}; color: {FG}; }
QPushButton#chip:checked {
    background: {ACCENT_SOFT}; border-color: {ACCENT}; color: {TITLE}; font-weight: 600; }
"""

_TOKEN = re.compile(r"\{([A-Z][A-Z0-9_]*)\}")


def build_qss(name: str = None) -> str:
    """按指定（默认当前）主题生成样式表。"""
    pal = palette(name)
    check = _check_icon_path()
    tpl = _QSS_TEMPLATE.replace("{CHECK_RULE}", f"image: url({check});" if check else "")
    return _TOKEN.sub(lambda m: pal.get(m.group(1), m.group(0)), tpl)


def set_active(name: str) -> str:
    """设置当前主题名（非法值回退到 dark），返回生效的主题名。"""
    global _ACTIVE
    _ACTIVE = name if name in PALETTES else "dark"
    return _ACTIVE


def apply_theme(app, name: str = "dark") -> str:
    """切换主题：更新激活调色板并应用到 QApplication。"""
    name = set_active(name)
    if app is not None:
        app.setStyleSheet(build_qss(name))
    return name


def repolish(widget: QWidget):
    """动态属性（如 status/state）变更后刷新样式。"""
    try:
        widget.style().unpolish(widget)
        widget.style().polish(widget)
        widget.update()
    except Exception:
        pass


def format_size(n: float) -> str:
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return f"{n:.1f}{unit}" if unit != "B" else f"{int(n)}B"
        n /= 1024
    return f"{n:.1f}PB"


def format_speed(n: float) -> str:
    return format_size(n) + "/s"


def format_eta(sec: float) -> str:
    if sec <= 0: return "--:--"
    m, s = divmod(int(sec), 60)
    h, m = divmod(m, 60)
    if h: return f"{h}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


# ---------- 兼容旧引用 ----------
# 这些常量固定为深色值；新代码请改用 color("KEY")，否则浅色主题下会取错颜色。
ACCENT = DARK["ACCENT"]
ACCENT_DARK = DARK["ACCENT_DARK"]
ACCENT_SOFT = DARK["ACCENT_SOFT"]
BG = DARK["BG"]
BG_2 = DARK["BG_2"]
BG_3 = DARK["BG_3"]
SIDEBAR = DARK["SIDEBAR"]
CARD = DARK["CARD"]
CARD_HOVER = DARK["CARD_HOVER"]
BORDER = DARK["BORDER"]
BORDER_SOFT = DARK["BORDER_SOFT"]
FG = DARK["FG"]
FG_DIM = DARK["FG_DIM"]
FG_FAINT = DARK["FG_FAINT"]
DANGER = DARK["DANGER"]
OK = DARK["OK"]
WARN = DARK["WARN"]

QSS = build_qss("dark")
