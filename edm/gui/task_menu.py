"""任务 / 文件的右键菜单：打开、分享、打开文件夹、重新下载、重下选项、删除、
复制下载链接、复制/移动/重命名、属性。

主下载列表与隐私空间列表共用同一套动作实现。
"""
import os, shutil, time
from pathlib import Path

from PySide6.QtWidgets import (QMenu, QDialog, QVBoxLayout, QHBoxLayout, QLabel,
                               QPlainTextEdit, QPushButton, QMessageBox, QFileDialog,
                               QInputDialog, QTextEdit, QDialogButtonBox)
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QGuiApplication, QDesktopServices

from ..models import TaskStatus, STATUS_LABELS
from ..engine import human_size
from .theme import format_speed


def copy_text(text: str) -> bool:
    if not text:
        return False
    try:
        QGuiApplication.clipboard().setText(text)
        return True
    except Exception:
        return False


def open_local(path: str) -> bool:
    """用系统默认程序打开文件或文件夹。"""
    if not path:
        return False
    p = Path(path)
    if not p.exists():
        return False
    return QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))


def reveal_local(path: str) -> bool:
    """打开文件所在文件夹（Windows 上尽量选中该文件）。"""
    if not path:
        return False
    p = Path(path)
    folder = p if p.is_dir() else p.parent
    if not folder.exists():
        return False
    if os.name == "nt" and p.is_file():
        try:
            import subprocess
            subprocess.Popen(["explorer", "/select,", str(p)])
            return True
        except Exception:
            pass
    return QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))


class ShareDialog(QDialog):
    """分享：展示可分享的文本（文件名 + 下载链接），一键复制。"""

    def __init__(self, title: str, text: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("分享")
        self.resize(520, 300)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(title))
        self.txt = QPlainTextEdit(text)
        self.txt.setReadOnly(True)
        lay.addWidget(self.txt, 1)
        row = QHBoxLayout()
        btn_copy = QPushButton("复制到剪贴板")
        btn_copy.setObjectName("primary")
        btn_copy.clicked.connect(self._copy)
        row.addWidget(btn_copy)
        row.addStretch(1)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        row.addWidget(bb)
        lay.addLayout(row)

    def _copy(self):
        copy_text(self.txt.toPlainText())
        QMessageBox.information(self, "完成", "已复制到剪贴板")


def _properties_dialog(parent, task: dict):
    d = QDialog(parent)
    d.setWindowTitle("属性")
    d.resize(560, 460)
    lay = QVBoxLayout(d)
    txt = QTextEdit()
    txt.setReadOnly(True)
    status = STATUS_LABELS.get(task.get("status", ""), task.get("status", ""))
    lines = [
        f"文件名：{task.get('filename') or '-'}",
        f"下载链接：{task.get('url') or '-'}",
        f"状态：{status}",
        f"任务类型：{task.get('task_type', 'file')}",
        f"保存目录：{task.get('save_path') or '-'}",
        f"文件位置：{task.get('result_path') or '-'}",
        f"大小：{human_size(task.get('total_size') or 0)}",
        f"已下载：{human_size(task.get('downloaded') or 0)}",
        f"线程数：{task.get('threads') or 0}",
        f"平均速度：{format_speed(task.get('speed') or 0)}",
        f"Referer：{task.get('referer') or '-'}",
        f"备注：{task.get('note') or '-'}",
        f"创建时间：{_fmt_time(task.get('created_at'))}",
        f"开始时间：{_fmt_time(task.get('started_at'))}",
        f"完成时间：{_fmt_time(task.get('finished_at'))}",
    ]
    if task.get("error"):
        lines.append(f"错误：{task['error']}")
    txt.setPlainText("\n".join(lines))
    lay.addWidget(txt)
    bb = QDialogButtonBox(QDialogButtonBox.Close)
    bb.rejected.connect(d.reject)
    lay.addWidget(bb)
    d.exec()


def _fmt_time(ts) -> str:
    try:
        return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(float(ts)))
    except Exception:
        return "-"


def _file_ops(parent, engine, task: dict, action: str):
    """对已完成的本地文件执行 复制 / 移动 / 重命名。"""
    src = task.get("result_path") or ""
    p = Path(src)
    if not src or not p.exists():
        QMessageBox.information(parent, "提示", "文件不存在或尚未下载完成")
        return
    if action == "copy":
        dest = QFileDialog.getExistingDirectory(parent, "选择复制目标文件夹")
        if not dest:
            return
        try:
            target = Path(dest) / p.name
            if target.exists():
                target = Path(dest) / f"{p.stem}_{int(time.time())}{p.suffix}"
            shutil.copy2(p, target)
            QMessageBox.information(parent, "完成", f"已复制到：{target}")
        except Exception as e:
            QMessageBox.critical(parent, "复制失败", str(e))
    elif action == "move":
        dest = QFileDialog.getExistingDirectory(parent, "选择移动目标文件夹")
        if not dest:
            return
        try:
            target = Path(dest) / p.name
            if target.exists():
                target = Path(dest) / f"{p.stem}_{int(time.time())}{p.suffix}"
            shutil.move(str(p), str(target))
            task["result_path"] = str(target)
            engine.update_task(task["id"])
            QMessageBox.information(parent, "完成", f"已移动到：{target}")
        except Exception as e:
            QMessageBox.critical(parent, "移动失败", str(e))
    elif action == "rename":
        new_name, ok = QInputDialog.getText(parent, "重命名", "新文件名：", text=p.name)
        if not ok or not new_name.strip():
            return
        try:
            target = p.with_name(new_name.strip())
            p.rename(target)
            task["result_path"] = str(target)
            task["filename"] = target.name
            engine.update_task(task["id"])
            QMessageBox.information(parent, "完成", f"已重命名为：{target.name}")
        except Exception as e:
            QMessageBox.critical(parent, "重命名失败", str(e))


def show_task_menu(parent, engine, task: dict, on_redownload_options=None) -> QMenu:
    """为主下载列表任务弹出右键菜单，返回被执行的 QMenu（便于测试）。"""
    tid = task.get("id")
    status = task.get("status")
    completed = status == TaskStatus.COMPLETED.value
    has_file = bool(task.get("result_path")) and Path(task.get("result_path") or "").exists()

    menu = QMenu(parent)
    act_open = menu.addAction("打开")
    act_open.setEnabled(has_file)
    act_share = menu.addAction("分享")
    act_folder = menu.addAction("打开文件夹")
    act_folder.setEnabled(bool(task.get("result_path")) or bool(task.get("save_path")))
    menu.addSeparator()
    act_redl = menu.addAction("重新下载")
    act_redl_opt = menu.addAction("重下选项…")
    act_del = menu.addAction("删除")
    menu.addSeparator()
    act_copy_link = menu.addAction("复制下载链接")
    act_copy_link.setEnabled(bool(task.get("url")))
    sub = menu.addMenu("复制 / 移动 / 重命名")
    act_copy = sub.addAction("复制文件到…")
    act_move = sub.addAction("移动文件到…")
    act_rename = sub.addAction("重命名文件…")
    for a in (act_copy, act_move, act_rename):
        a.setEnabled(has_file)
    menu.addSeparator()
    act_props = menu.addAction("属性")

    act = menu.exec(parent.mapToGlobal(parent.rect().center()) if hasattr(parent, "rect") else None)
    if act is None:
        return menu
    if act == act_open:
        if not open_local(task.get("result_path") or ""):
            QMessageBox.information(parent, "提示", "无法打开文件（可能已被移动或删除）")
    elif act == act_share:
        text = f"{task.get('filename') or '文件'}\n{task.get('url') or ''}".strip()
        ShareDialog("复制下面的内容分享给他人：", text, parent).exec()
    elif act == act_folder:
        target = task.get("result_path") or task.get("save_path") or ""
        if not reveal_local(target):
            QMessageBox.information(parent, "提示", "文件夹不存在")
    elif act == act_redl:
        _redownload(parent, engine, task)
    elif act == act_redl_opt:
        if on_redownload_options:
            on_redownload_options(task)
    elif act == act_del:
        if QMessageBox.question(parent, "确认", f"删除任务“{task.get('filename') or tid}”？") == QMessageBox.Yes:
            engine.delete(tid)
    elif act == act_copy_link:
        if copy_text(task.get("url") or ""):
            QMessageBox.information(parent, "完成", "下载链接已复制")
    elif act in (act_copy, act_move, act_rename):
        _file_ops(parent, engine, task, {act_copy: "copy", act_move: "move", act_rename: "rename"}[act])
    elif act == act_props:
        _properties_dialog(parent, task)
    return menu


def _redownload(parent, engine, task: dict):
    from ..models import DownloadTask
    try:
        nt = DownloadTask(
            url=task.get("url", ""), filename=task.get("filename") or None,
            save_path=task.get("save_path") or None,
            threads=int(task.get("threads") or 8),
            speed_limit=int(task.get("speed_limit") or 0),
            referer=task.get("referer", ""), cookie=task.get("cookie", ""),
            user_agent=task.get("user_agent", ""), proxy=task.get("proxy", ""),
            proxy_user=task.get("proxy_user", ""), proxy_pass=task.get("proxy_pass", ""),
            to_vault=bool(task.get("to_vault")),
            vault_level=task.get("vault_level", "aes128"),
            media_quality=task.get("media_quality", "auto"),
            note=task.get("note", ""))
        nt.task_type = task.get("task_type", "file")
        nt.extra = dict(task.get("extra") or {})
        engine.add_task(nt)
        QMessageBox.information(parent, "完成", "已重新加入下载队列")
    except Exception as e:
        QMessageBox.warning(parent, "无法重新下载", str(e))
