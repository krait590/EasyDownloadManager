"""动作链引擎：触发条件 → 条件判断 → 动作节点（移动/重命名/解压/运行脚本）。"""
import os, re, shutil, subprocess, zipfile, time
from pathlib import Path
from typing import List, Dict, Any, Optional, Callable

from .models import ActionChain

ACTION_TYPES = {
    "move": "移动文件",
    "rename": "重命名",
    "unzip": "解压",
    "run_script": "运行脚本/命令",
    "delete": "删除文件",
    "open_folder": "打开所在目录",
}

CONDITION_TYPES = {
    "file_extension": "扩展名匹配",
    "size_range": "大小范围",
    "regex": "文件名正则",
    "url_match": "URL 匹配",
}

def format_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return f"{n:.1f}{unit}" if unit != "B" else f"{n}B"
        n /= 1024
    return f"{n:.1f}PB"

def evaluate_conditions(conditions: List[Dict], file_path: Path, task: Dict) -> bool:
    """所有条件都满足才通过（AND）。"""
    if not conditions:
        return True
    name = file_path.name
    size = file_path.stat().st_size if file_path.exists() else 0
    for c in conditions:
        t = c.get("type")
        if t == "file_extension":
            matches = [m.lower() for m in (c.get("match") or [])]
            if not any(name.lower().endswith(m) for m in matches):
                return False
        elif t == "size_range":
            mn = int(c.get("min") or 0); mx = int(c.get("max") or 0)
            if mx and not (mn <= size <= mx):
                return False
            if mx == 0 and size < mn:
                return False
        elif t == "regex":
            try:
                if not re.search(c.get("pattern", ""), name, re.I):
                    return False
            except re.error:
                return False
        elif t == "url_match":
            if c.get("pattern") and not re.search(c.get("pattern", ""), task.get("url", ""), re.I):
                return False
    return True

def run_actions(actions: List[Dict], file_path: Path, task: Dict,
                log_cb: Optional[Callable[[str], None]] = None) -> Dict[str, Any]:
    """依次执行动作，返回结果信息。"""
    results = {"ok": True, "messages": [], "final_path": str(file_path)}
    path = file_path
    index = 0
    for i, act in enumerate(actions):
        t = act.get("type")
        try:
            if t == "move":
                dest = Path(act.get("destination") or ".")
                dest.mkdir(parents=True, exist_ok=True)
                target = dest / path.name
                if target.exists():
                    target = dest / f"{path.stem}_{int(time.time())}{path.suffix}"
                shutil.move(str(path), str(target))
                path = target
                results["messages"].append(f"移动到 {target}")
            elif t == "rename":
                pattern = act.get("pattern") or "{filename_no_ext}"
                new_name = pattern.format(
                    filename_no_ext=path.stem,
                    filename=path.name,
                    ext=path.suffix,
                    index=index,
                    date=time.strftime("%Y-%m-%d"),
                )
                if not new_name.endswith(path.suffix):
                    new_name += path.suffix
                new_path = path.with_name(new_name)
                if new_path.exists():
                    new_path = path.with_name(f"{path.stem}_dup{path.suffix}")
                shutil.move(str(path), str(new_path))
                path = new_path
                index += 1
                results["messages"].append(f"重命名为 {new_name}")
            elif t == "unzip":
                dest = Path(act.get("destination") or path.parent / (path.stem + "_解压"))
                dest.mkdir(parents=True, exist_ok=True)
                pwd = act.get("password") or None
                if path.suffix.lower() == ".zip":
                    with zipfile.ZipFile(path) as zf:
                        if pwd:
                            try:
                                zf.extractall(dest, pwd=pwd.encode())
                            except (RuntimeError, NotImplementedError):
                                results["messages"].append("ZIP 密码错误或加密方式不受支持")
                        else:
                            zf.extractall(dest)
                else:
                    seven_zip = shutil.which("7z")
                    if seven_zip:
                        cmd = [seven_zip, "x", "-y", "-o" + str(dest), str(path)]
                        if pwd: cmd.append("-p" + pwd)
                        subprocess.run(cmd, capture_output=True, timeout=600)
                    else:
                        results["messages"].append("非 ZIP 压缩包需要 7-Zip")
                results["messages"].append(f"解压到 {dest}")
            elif t == "run_script":
                script = act.get("path") or ""
                args = act.get("args") or ""
                if script.lower().endswith(".py") and not os.access(script, os.X_OK):
                    cmd = ["python", script]
                else:
                    cmd = [script]
                if args:
                    cmd.extend(args.split())
                try:
                    r = subprocess.run(cmd, capture_output=True, timeout=int(act.get("timeout") or 300),
                                       cwd=str(path.parent))
                    results["messages"].append(f"脚本执行完成 (code={r.returncode})")
                except subprocess.TimeoutExpired:
                    results["messages"].append("脚本执行超时")
            elif t == "delete":
                path.unlink(missing_ok=True)
                results["messages"].append(f"已删除 {path.name}")
            elif t == "open_folder":
                results["messages"].append(f"目录: {path.parent}")
        except Exception as e:
            results["ok"] = False
            results["messages"].append(f"动作 {i + 1} 失败: {e}")
            if log_cb: log_cb(f"[动作链] 动作 {i+1} 失败: {e}")
    results["final_path"] = str(path)
    return results

def apply_chain(chain: ActionChain, file_path: Path, task: Dict,
                log_cb: Optional[Callable[[str], None]] = None) -> Dict[str, Any]:
    """对完成任务应用动作链（触发类型 download_complete）。"""
    if chain.trigger != "download_complete":
        return {"ok": True, "messages": ["跳过：非下载完成触发器"]}
    path = Path(file_path)
    if not evaluate_conditions(chain.conditions, path, task):
        return {"ok": True, "messages": ["条件不满足，跳过"]}
    return run_actions(chain.actions, path, task, log_cb)
