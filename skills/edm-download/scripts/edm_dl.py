# -*- coding: utf-8 -*-
"""EasyDownloadManager 的统一 agent 入口。

设计目标：
1. stdout 永远只有一行 JSON，便于任何 agent 直接解析；进度/诊断走 stderr。
2. 每次调用都写入共享应用日志（JSONL + 人可读文本），记录成功、失败及失败原因。
3. 对下载目标和结果给出“是否可行 / 是否可信”的判断与依据。

用法：
    python edm_dl.py doctor
    python edm_dl.py probe <URL> [--proxy http://127.0.0.1:7897]
    python edm_dl.py download <URL> -o <DIR> [--name FILE] [--hash sha256:...] [--wait 3600]
    python edm_dl.py status <ID>
    python edm_dl.py resume <ID> [--wait 3600]
    python edm_dl.py list [--failed]
    python edm_dl.py logs [--task ID] [--failed] [--limit 100]
    python edm_dl.py report [--days 7] [--save]
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional

# ---------------------------------------------------------------- 路径与环境
SKILL_ROOT = Path(__file__).resolve().parents[1]


def _resolve_edm_home(skill_root: Optional[Path] = None) -> Path:
    """Resolve the EDM source root without relying on the caller's cwd.

    Installed skills live under .agents/skills, so walking a fixed number of
    parents only works for a repository checkout. The synchronizer writes an
    edm_home.txt anchor next to SKILL.md; that anchor is the stable default for
    every agent client and every working directory.
    """
    root = Path(skill_root or SKILL_ROOT).expanduser().resolve()
    configured = str(os.environ.get("EDM_HOME") or "").strip()
    anchor = root / "edm_home.txt"
    candidates: list[tuple[str, Path]] = []
    if configured:
        candidates.append(("EDM_HOME", Path(configured)))
    if anchor.is_file():
        try:
            anchor_text = anchor.read_text(encoding="utf-8").strip()
        except OSError as exc:
            raise RuntimeError(f"无法读取 EDM 安装锚点 {anchor}: {exc}") from exc
        if anchor_text:
            candidates.append((str(anchor), Path(anchor_text)))
    # Repo checkout fallback: <repo>/skills/edm-download/scripts/edm_dl.py.
    candidates.append(("仓库布局", root.parent.parent))
    candidates.append(("当前目录", Path.cwd()))

    for label, candidate in candidates:
        try:
            resolved = candidate.expanduser().resolve()
        except OSError:
            continue
        if (resolved / "edm" / "engine.py").is_file():
            return resolved

    attempted = "；".join(f"{label}={candidate}" for label, candidate in candidates)
    raise RuntimeError(
        "未找到 EasyDownloadManager 源码目录。请先运行 "
        "scripts/sync_edm_skill.ps1 写入安装锚点，或设置 EDM_HOME。"
        f" 已检查：{attempted}"
    )


_BOOTSTRAP_ERROR = ""
try:
    EDM_HOME = _resolve_edm_home()
except Exception as exc:
    EDM_HOME = Path.cwd().resolve()
    _BOOTSTRAP_ERROR = str(exc)

APPDATA = Path(os.environ.get("APPDATA", str(Path.home() / "AppData" / "Roaming")))
LOCALAPPDATA = Path(os.environ.get(
    "LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))
TEMP_ROOT = Path(tempfile.gettempdir())


def _can_write_dir(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / f".write-test-{os.getpid()}"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        return False


LOG_DIR = next(
    (p for p in (APPDATA / "EDM" / "logs", LOCALAPPDATA / "EDM" / "logs",
                 TEMP_ROOT / "EDM" / "logs") if _can_write_dir(p)),
    APPDATA / "EDM" / "logs",
)
JSONL_LOG = LOG_DIR / "edm-agent.jsonl"
TEXT_LOG = LOG_DIR / "edm-agent.log"
DEFAULT_STATE = APPDATA / "EDM" / "cli"
LOCAL_STATE = LOCALAPPDATA / "EDM" / "cli"
TEMP_STATE = TEMP_ROOT / "EDM" / "cli"

_IMPORT_ERROR = ""
Config = Database = DownloadManager = probe_download = DownloadTask = None
if not _BOOTSTRAP_ERROR:
    sys.path.insert(0, str(EDM_HOME))
    # 某些本机 Python 缺少下载器的可选依赖；自动切换到已验证可用的解释器。
    if os.environ.get("EDM_SKILL_REEXEC") != "1":
        try:
            import edm.engine  # noqa: F401
        except Exception:
            for cand in (r"C:\Python314\python.exe",):
                exe = Path(cand)
                if exe.exists() and Path(sys.executable).resolve() != exe.resolve():
                    os.environ["EDM_SKILL_REEXEC"] = "1"
                    os.execv(str(exe), [str(exe), str(Path(__file__).resolve())] + sys.argv[1:])
    try:
        from edm.config import Config  # noqa: E402
        from edm.database import Database  # noqa: E402
        from edm.engine import DownloadManager  # noqa: E402
        from edm.httpclient import probe_download  # noqa: E402
        from edm.models import DownloadTask  # noqa: E402
    except Exception as exc:
        _IMPORT_ERROR = f"无法加载下载器模块: {type(exc).__name__}: {exc}"

_REAL_STDOUT = sys.stdout
_TERMINAL = ("completed", "failed", "cancelled")
_MAX_JSONL = 20 * 1024 * 1024
_MAX_TEXT = 5 * 1024 * 1024


class _StderrProxy:
    """防止下载器内部的 print 污染 agent 解析用的 stdout JSON。"""

    def write(self, s: str) -> int:
        sys.stderr.write(s)
        return len(s)

    def flush(self) -> None:
        sys.stderr.flush()

    def isatty(self) -> bool:
        return False


def _emit(payload: dict) -> None:
    _REAL_STDOUT.write(json.dumps(payload, ensure_ascii=False) + "\n")
    _REAL_STDOUT.flush()


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _rotate(path: Path, limit: int) -> None:
    try:
        if path.exists() and path.stat().st_size > limit:
            bak = Path(str(path) + ".1")
            if bak.exists():
                bak.unlink()
            path.replace(bak)
    except OSError:
        pass


def log_event(event: str, level: str = "INFO", **fields: Any) -> dict:
    """追加一条结构化事件；同时写人可读日志。失败事件用 WARN/ERROR 标记。"""
    rec: dict[str, Any] = {"ts": _now(), "event": event, "level": level}
    for key, value in fields.items():
        if value is not None:
            rec[key] = value
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        _rotate(JSONL_LOG, _MAX_JSONL)
        with JSONL_LOG.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        _rotate(TEXT_LOG, _MAX_TEXT)
        detail = rec.get("message") or rec.get("error") or ""
        line = (f"{rec['ts']} [{level}] {event} "
                f"task={rec.get('task_id', '-')} "
                f"file={rec.get('filename', '-')} {detail}\n")
        with TEXT_LOG.open("a", encoding="utf-8") as fh:
            fh.write(line)
    except OSError:
        pass  # 日志失败不应影响下载本身
    return rec


# ---------------------------------------------------------------- 失败分类
_CATEGORIES: dict[str, dict[str, str]] = {
    "integrity_mismatch": {
        "title": "完整性校验失败",
        "suggestion": "删除目标文件并重新下载；确认来源提供的 SHA256/MD5 是否正确，勿直接使用该文件。",
    },
    "tls_error": {
        "title": "TLS/证书错误",
        "suggestion": "先用 probe 复测；若仅对该站点失败，尝试 --proxy http://127.0.0.1:7897 或改用内部引擎。",
    },
    "connection_reset": {
        "title": "连接被重置",
        "suggestion": "进度分片已保留，直接 resume；若反复发生，把线程数降到 4 并重试。",
    },
    "timeout": {
        "title": "连接/读取超时",
        "suggestion": "resume 续传；可适当增大 --timeout，或换用代理。",
    },
    "range_unsupported": {
        "title": "断点续传不可用",
        "suggestion": "已自动回退单流下载；中断后只能重下，建议保持网络稳定。",
    },
    "disk_error": {
        "title": "磁盘空间或写入错误",
        "suggestion": "检查目标盘剩余空间与权限，清理后再 resume。",
    },
    "file_locked": {
        "title": "目标文件被占用",
        "suggestion": "关闭正在使用该文件的程序；新版下载器会自动另存为「文件名 (1).扩展名」，以结果里的 path 为准。",
    },
    "auth_required": {
        "title": "需要鉴权",
        "suggestion": "该资源需要登录态/令牌/Cookie；不要反复重试，先补齐凭证。",
    },
    "not_found": {
        "title": "资源不存在",
        "suggestion": "核对 URL 是否完整、是否已过期；重试无意义。",
    },
    "server_error": {
        "title": "服务端错误",
        "suggestion": "稍后再试；服务端故障期间重试要有限度。",
    },
    "aria2_issue": {
        "title": "aria2 不可用",
        "suggestion": "改用 --engine internal，内部引擎不依赖 aria2。",
    },
    "cancelled": {
        "title": "已取消",
        "suggestion": "任务被主动取消；分片仍保留，可用 resume 继续。",
    },
    "unknown": {
        "title": "未分类错误",
        "suggestion": "查看 logs --task <ID> 的原始错误文本，再决定重试或换源。",
    },
}


def categorize_error(error: str = "", status_code: int = 0) -> dict:
    """把原始错误映射为稳定的类别码，方便长期统计和改进。"""
    text = (error or "").lower()
    if not text and not status_code:
        return {"code": "unknown", "title": _CATEGORIES["unknown"]["title"],
                "suggestion": _CATEGORIES["unknown"]["suggestion"]}
    if "哈希校验" in (error or "") or "hash" in text or "checksum" in text:
        code = "integrity_mismatch"
    elif "ssl" in text or "certificate" in text or "证书" in (error or ""):
        code = "tls_error"
    elif "reset by peer" in text or "connection reset" in text or "连接被重置" in (error or ""):
        code = "connection_reset"
    elif "timed out" in text or "timeout" in text or "超时" in (error or ""):
        code = "timeout"
    elif "range" in text or "416" in text:
        code = "range_unsupported"
    elif any(marker in text for marker in (
            "winerror 32", "being used by another process",
            "cannot access the file", "文件正被占用")) \
            or "另一个程序" in (error or "") and "使用此文件" in (error or ""):
        code = "file_locked"
    elif "disk" in text or "space" in text or "磁盘" in (error or ""):
        code = "disk_error"
    elif status_code in (401, 403) or "401" in text or "403" in text or "拒绝访问" in (error or ""):
        code = "auth_required"
    elif status_code == 404 or "404" in text:
        code = "not_found"
    elif 500 <= status_code < 600 or any(s in text for s in ("500", "502", "503", "504")):
        code = "server_error"
    elif "aria2" in text:
        code = "aria2_issue"
    elif "cancelled" in text or "已取消" in (error or ""):
        code = "cancelled"
    else:
        code = "unknown"
    return {"code": code, "title": _CATEGORIES[code]["title"],
            "suggestion": _CATEGORIES[code]["suggestion"]}


# ---------------------------------------------------------------- 可信度评估
def assess_probe(probe: dict) -> dict:
    """基于真实响应判断这个 URL 能不能下、值不值得信。"""
    checks: list[dict] = []
    status = int(probe.get("status") or 0)
    size = int(probe.get("size") or 0)
    final = str(probe.get("final_url") or "")
    scheme_ok = final.lower().startswith("https://")

    def add(name: str, ok: bool, detail: str) -> None:
        checks.append({"item": name, "ok": bool(ok), "detail": detail})

    add("HTTP 响应", 200 <= status < 400, f"HTTP {status or '无响应'}")
    add("文件大小可知", size > 0, f"{size} 字节" if size else "服务器未给出长度")
    add("支持断点续传", bool(probe.get("range")),
        "支持 Range 请求" if probe.get("range") else "不支持，中断需重下")
    add("传输加密", scheme_ok, final.split("://")[0].upper() if scheme_ok else "非 HTTPS")

    blockers = [c["item"] for c in checks[:2] if not c["ok"]]
    warnings = [c["item"] for c in checks[2:] if not c["ok"]]
    if blockers:
        verdict = "untrusted"
    elif warnings:
        verdict = "caution"
    else:
        verdict = "trusted"

    feasible = 200 <= status < 400 and size > 0
    if not feasible:
        suggestion = "先解决探测失败或长度未知的问题，不建议直接开始大文件下载。"
    elif not probe.get("range"):
        suggestion = "可下载但不支持续传：建议网络稳定时下载，或寻找支持 Range 的镜像。"
    elif not scheme_ok:
        suggestion = "可下载但走明文 HTTP：如内容敏感，优先改用 HTTPS 源。"
    else:
        suggestion = f"可下载且可续传：建议 8 线程，并在已知校验值时使用 --hash。"
    return {"verdict": verdict, "feasible": feasible, "checks": checks,
            "blockers": blockers, "warnings": warnings, "suggestion": suggestion}


def assess_result(result: dict, expected_hash: str = "") -> dict:
    """判断下载结果能否被 agent 直接采信。"""
    status = str(result.get("status") or "")
    if status in ("queued", "running", "downloading", "paused", "timeout", "cancelled"):
        return {"verdict": "pending", "verified": False,
                "reason": f"任务仍处于 {status}，尚无最终结论",
                "error_category": "", "suggestion": "用 status <ID> 继续观察进度。"}
    if not result.get("ok"):
        cat = categorize_error(result.get("error", ""))
        return {"verdict": "untrusted", "verified": False, "reason": cat["title"],
                "error_category": cat["code"], "suggestion": cat["suggestion"]}
    size = int(result.get("size") or 0)
    done = int(result.get("downloaded") or 0)
    if expected_hash:
        return {"verdict": "trusted", "verified": True,
                "reason": "用户提供的哈希校验通过",
                "error_category": "", "suggestion": "可安全使用该文件。"}
    if size > 0 and done == size:
        return {"verdict": "probable", "verified": False,
                "reason": "字节数与服务器声明一致，但未做密码学校验",
                "error_category": "",
                "suggestion": "一般用途可直接使用；关键用途请补充 --hash sha256:..."}
    return {"verdict": "probable", "verified": False,
            "reason": "任务完成，但服务器未给出长度，无法做字节数交叉验证",
            "error_category": "", "suggestion": "关键用途请补充 --hash sha256:..."}


# ---------------------------------------------------------------- 引擎辅助
def _db_writable(path: Path) -> bool:
    if not path.exists():
        return True
    try:
        with path.open("r+b"):
            return True
    except OSError:
        return False


def _state_dir(path: str = "", candidates: Optional[list[Path]] = None) -> Path:
    """Choose a state directory that SQLite can actually write to.

    Agent sandboxes often expose the real %APPDATA%\\EDM as read-only. Falling
    back to LocalAppData or TEMP keeps one-shot agent downloads usable without
    touching the desktop app's database.
    """
    if path:
        p = Path(path).expanduser()
        if not _can_write_dir(p):
            raise RuntimeError(f"任务状态目录不可写: {p}")
        return p
    for p in candidates or [DEFAULT_STATE, LOCAL_STATE, TEMP_STATE]:
        if _can_write_dir(p) and _db_writable(p / "state.db"):
            return p
    raise RuntimeError("没有可写的任务状态目录，请用 --state-dir 指定")


def _engine(state: Path, *, internal: bool = False, proxy: str = "") -> DownloadManager:
    db = Database(str(state / "state.db"))
    cfg = Config(db)
    cfg._cache["sniff_enabled"] = False
    cfg._cache["aria2_enabled"] = not internal
    cfg._cache["clipboard_monitor"] = False
    cfg._cache["update_auto_check"] = False
    if proxy:
        cfg._cache["proxy"] = proxy
    engine = DownloadManager(db, cfg)
    engine.data_dir = state
    return engine


def _row(state: Path, task_id: str) -> dict:
    db = Database(str(state / "state.db"))
    return dict(db.get_task(task_id) or {})


def _resolved_result_path(t: dict) -> str:
    path = str(t.get("result_path") or "")
    if path:
        return path
    if t.get("status") == "completed" and t.get("save_path") and t.get("filename"):
        candidate = Path(str(t["save_path"])) / str(t["filename"])
        if candidate.is_file():
            return str(candidate)
    return ""


def _task_summary(t: dict) -> dict:
    error = str(t.get("error") or "")
    extra = t.get("extra") or {}
    if isinstance(extra, str):
        try:
            extra = json.loads(extra)
        except (TypeError, ValueError):
            extra = {}
    return {
        "id": t.get("id", ""), "status": t.get("status", ""),
        "url": t.get("url", ""), "filename": t.get("filename", ""),
        "save_path": t.get("save_path", ""),
        "size": int(t.get("total_size") or 0),
        "downloaded": int(t.get("downloaded") or 0),
        "engine": t.get("engine", ""), "error": error,
        "error_category": categorize_error(error)["code"] if error else "",
        "renamed_on_collision": bool(extra.get("renamed_on_collision"))
        if isinstance(extra, dict) else False,
        "speed_bps": int(float(t.get("speed") or 0)),
        "eta_seconds": int(float(t.get("eta") or 0)),
        "path": _resolved_result_path(t),
    }


def _wait_and_log(engine: DownloadManager, task_id: str, state: Path, *,
                  timeout: int, quiet: bool, action: str) -> dict:
    started = time.monotonic()
    last_report = 0.0
    last_print = 0.0
    last_status = ""
    last_error = ""
    logged_error = False
    row = _row(state, task_id)

    while True:
        current = engine.get_task(task_id) or {}
        engine.update_task(task_id)  # 让其他 agent 进程也能看到实时进度
        row = _row(state, task_id) or current
        status = str(row.get("status") or "unknown")
        done = int(row.get("downloaded") or 0)
        total = int(row.get("total_size") or 0)
        error = str(row.get("error") or "")

        if status != last_status or (error and error != last_error):
            log_event(f"{action}.status", "INFO" if status != "failed" else "ERROR",
                      task_id=task_id, url=row.get("url", ""),
                      filename=row.get("filename", ""), status=status,
                      downloaded=done, size=total, error=error,
                      error_category=categorize_error(error)["code"] if error else "",
                      message=f"状态 {last_status or '-'} -> {status}")
            last_status = status

        if error and error != last_error:
            cat = categorize_error(error)
            log_event(f"{action}.failure", "ERROR", task_id=task_id,
                      url=row.get("url", ""), filename=row.get("filename", ""),
                      status=status, error=error, error_category=cat["code"],
                      error_title=cat["title"], suggestion=cat["suggestion"],
                      downloaded=done, size=total,
                      message=f"{cat['title']}: {error}")
            logged_error = True
            last_error = error

        now = time.monotonic()
        if now - last_report >= 10 and status not in _TERMINAL:
            last_report = now
            log_event(f"{action}.progress", "INFO", task_id=task_id,
                      url=row.get("url", ""), filename=row.get("filename", ""),
                      status=status, downloaded=done, size=total,
                      speed_bps=int(float(row.get("speed") or 0)),
                      eta_seconds=int(float(row.get("eta") or 0)),
                      message=f"进度 {done}/{total} 字节")
        if not quiet and status not in _TERMINAL and now - last_print >= 0.5:
            last_print = now
            pct = f"{done * 100 / total:.1f}%" if total else f"{done}B"
            print(f"\r{pct}  {done}/{total}  {error}", file=sys.stderr, end="", flush=True)

        if status in _TERMINAL:
            if not quiet:
                print(file=sys.stderr, flush=True)
            elapsed = int((time.monotonic() - started) * 1000)
            if status == "failed" and not logged_error:
                cat = categorize_error(error)
                log_event(f"{action}.failure", "ERROR", task_id=task_id,
                          url=row.get("url", ""), filename=row.get("filename", ""),
                          error=error, error_category=cat["code"],
                          error_title=cat["title"], suggestion=cat["suggestion"],
                          message=f"{cat['title']}: {error}")
            log_event(f"{action}.finished", "INFO" if status == "completed" else "WARN",
                      task_id=task_id, url=row.get("url", ""),
                      filename=row.get("filename", ""), status=status,
                      downloaded=done, size=total, error=error, elapsed_ms=elapsed,
                      result_path=row.get("result_path", ""),
                      message=f"{status} ({done}/{total} 字节, {elapsed}ms)")
            return dict(row)

        if timeout > 0 and time.monotonic() - started > timeout:
            engine.pause(task_id)
            err = f"等待超时（{timeout}s）"
            log_event(f"{action}.timeout", "WARN", task_id=task_id,
                      url=row.get("url", ""), filename=row.get("filename", ""),
                      status="paused", downloaded=done, size=total, error=err,
                      message=err)
            return dict(row) | {"status": "timeout", "error": err}
        time.sleep(0.2)


# ---------------------------------------------------------------- 命令实现
def cmd_doctor(args) -> int:
    checks: list[dict] = []

    def add(name: str, ok: bool, detail: str) -> None:
        checks.append({"item": name, "ok": bool(ok), "detail": detail})

    add("下载器目录", (EDM_HOME / "edm" / "engine.py").is_file(), str(EDM_HOME))
    add("CLI 入口", (EDM_HOME / "edm_cli.py").exists(), str(EDM_HOME / "edm_cli.py"))
    add("Python 版本", sys.version_info >= (3, 9), sys.version.split()[0])
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        probe_file = LOG_DIR / ".write-test"
        probe_file.write_text("ok", encoding="utf-8")
        probe_file.unlink()
        add("日志目录可写", True, str(LOG_DIR))
    except OSError as exc:
        add("日志目录可写", False, str(exc))
    add("aria2", bool(shutil.which("aria2c")), shutil.which("aria2c") or "未安装（可用内部引擎）")
    try:
        state = _state_dir()
        db = Database(str(state / "state.db"))
        count = len(db.load_tasks())
        add("任务状态库", True, f"{state / 'state.db'}（{count} 个任务）")
    except Exception as exc:
        add("任务状态库", False, str(exc))
    ready = all(c["ok"] for c in checks[:4])
    _emit({"ok": ready, "ready": ready, "checks": checks, "edm_home": str(EDM_HOME),
           "log_jsonl": str(JSONL_LOG), "log_text": str(TEXT_LOG)})
    return 0 if ready else 1


def cmd_probe(args) -> int:
    t0 = time.monotonic()
    try:
        headers, code, final = probe_download(
            args.url, timeout=args.timeout, proxy=args.proxy)
        size = int(headers.get("content-length") or 0)
        probe = {
            "ok": 200 <= code < 400, "status": code, "final_url": final,
            "size": size, "range": "bytes" in headers.get("accept-ranges", "").lower(),
            "filename": headers.get("content-disposition", ""),
            "etag": headers.get("etag", ""),
            "last_modified": headers.get("last-modified", ""),
            "content_type": headers.get("content-type", ""),
        }
        trust = assess_probe(probe)
        log_event("probe", "INFO" if probe["ok"] else "ERROR", url=args.url,
                  status=code, size=size, range_supported=probe["range"],
                  final_url=final, trust=trust["verdict"],
                  elapsed_ms=int((time.monotonic() - t0) * 1000),
                  message=f"HTTP {code}, {size}B, range={probe['range']}, 可信度={trust['verdict']}")
        _emit({"ok": probe["ok"], "probe": probe, "trust": trust})
        return 0 if probe["ok"] else 1
    except Exception as exc:
        cat = categorize_error(str(exc))
        log_event("probe", "ERROR", url=args.url, error=str(exc),
                  error_category=cat["code"], message=f"探测失败: {exc}")
        _emit({"ok": False, "error": str(exc), "error_category": cat["code"],
               "trust": {"verdict": "untrusted", "feasible": False,
                         "reason": cat["title"], "suggestion": cat["suggestion"]}})
        return 1


def cmd_download(args) -> int:
    state = _state_dir(args.state_dir)
    engine = _engine(state, internal=(args.engine == "internal"), proxy=args.proxy)
    engine.start()
    try:
        filename = args.name or args.url.rstrip("/").split("/")[-1].split("?")[0] or "download"
        t = DownloadTask(
            url=args.url, filename=filename, save_path=str(Path(args.out).resolve()),
            threads=max(1, min(32, args.threads)), proxy=args.proxy,
            expected_hash=args.hash or "", user_agent="EasyDownloadManager-AgentSkill/1.0",
            engine="internal" if args.engine == "internal" else "auto",
            extra={"timeout": args.timeout},
        )
        tid = engine.add_task(t)
        # 长任务先在 stderr 暴露 ID，agent 可立即改用 status 轮询而不必一直阻塞。
        print(f"[edm] TASK_ID={tid}", file=sys.stderr, flush=True)
        try:
            (state / "last_task_id").write_text(tid, encoding="utf-8")
        except OSError:
            pass
        log_event("download.started", "INFO", task_id=tid, url=args.url,
                  filename=filename, save_path=str(Path(args.out).resolve()),
                  threads=t.threads, engine=t.engine, hash=args.hash or "",
                  state_dir=str(state), message=f"开始下载 {filename}")
        row = _wait_and_log(engine, tid, state, timeout=args.wait,
                            quiet=args.quiet, action="download")
        # 瞬时网络故障自动续传：分片仍在，重试比重下便宜得多。
        transient = {"tls_error", "connection_reset", "timeout", "server_error"}
        attempt = 0
        while (row.get("status") == "failed" and attempt < args.auto_resume
               and categorize_error(str(row.get("error") or ""))["code"] in transient):
            attempt += 1
            cat = categorize_error(str(row.get("error") or ""))
            log_event("download.auto_retry", "WARN", task_id=tid,
                      url=args.url, filename=filename, attempt=attempt,
                      error_category=cat["code"], error=row.get("error", ""),
                      downloaded=int(row.get("downloaded") or 0),
                      size=int(row.get("total_size") or 0),
                      message=f"第 {attempt} 次自动续传：{cat['title']}")
            try:
                engine.resume(tid)
            except Exception as exc:
                log_event("download.auto_retry", "ERROR", task_id=tid,
                          attempt=attempt, error=repr(exc),
                          message=f"自动续传启动失败: {exc}")
                break
            row = _wait_and_log(engine, tid, state, timeout=args.wait,
                                quiet=args.quiet, action=f"download.retry{attempt}")
        result = _task_summary(row)
        result["path"] = _resolved_result_path(row)
        # 终态为 completed 时，历史重试错误不应改变结果判定。
        if row.get("status") == "completed" and result.get("error") \
                and not str(result["error"]).startswith("哈希"):
            result["stale_error"] = result["error"]
            result["error"] = ""
        result["ok"] = row.get("status") == "completed" and not result.get("error")
        result["auto_resume_attempts"] = attempt
        result["trust"] = assess_result(result, args.hash or "")
        result["log_jsonl"] = str(JSONL_LOG)
        _emit(result)
        return 0 if result["ok"] else 1
    finally:
        engine.shutdown()


def cmd_resume(args) -> int:
    state = _state_dir(args.state_dir)
    stored = _row(state, args.id)
    internal = str(stored.get("engine") or "") == "internal" or args.engine == "internal"
    engine = _engine(state, internal=internal)
    engine.start()
    try:
        if args.id not in engine.tasks:
            _emit({"ok": False, "error": "任务不存在", "id": args.id})
            return 1
        log_event("resume.started", "INFO", task_id=args.id,
                  url=stored.get("url", ""), filename=stored.get("filename", ""),
                  downloaded=int(stored.get("downloaded") or 0),
                  size=int(stored.get("total_size") or 0),
                  message=f"从已有分片续传（{stored.get('downloaded', 0)} 字节）")
        engine.resume(args.id)
        row = _wait_and_log(engine, args.id, state, timeout=args.wait,
                            quiet=args.quiet, action="resume")
        result = _task_summary(row)
        result["path"] = _resolved_result_path(row)
        if row.get("status") == "completed" and result.get("error") \
                and not str(result["error"]).startswith("哈希"):
            result["stale_error"] = result["error"]
            result["error"] = ""
        result["ok"] = row.get("status") == "completed" and not result.get("error")
        result["trust"] = assess_result(result, str(stored.get("expected_hash") or ""))
        result["log_jsonl"] = str(JSONL_LOG)
        _emit(result)
        return 0 if result["ok"] else 1
    finally:
        engine.shutdown()


def _recent_speed(task_id: str) -> tuple[float, int]:
    """从进度事件估算最近速度和剩余秒数。"""
    samples: list[tuple[float, int]] = []
    try:
        with JSONL_LOG.open("r", encoding="utf-8") as fh:
            for line in fh:
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if rec.get("task_id") == task_id and isinstance(rec.get("downloaded"), int):
                    try:
                        ts = datetime.fromisoformat(rec["ts"]).timestamp()
                    except (ValueError, KeyError):
                        continue
                    samples.append((ts, rec["downloaded"]))
    except OSError:
        return 0.0, 0
    if len(samples) < 2:
        return 0.0, 0
    _, a = samples[-2]
    tb, b = samples[-1]
    dt = tb - samples[-2][0]
    if dt <= 0 or b <= a:
        return 0.0, 0
    speed = (b - a) / dt
    return speed, 0


def cmd_status(args) -> int:
    state = _state_dir(args.state_dir)
    row = _row(state, args.id)
    if not row:
        _emit({"ok": False, "error": "任务不存在", "id": args.id})
        return 1
    result = _task_summary(row)
    result["path"] = _resolved_result_path(row)
    result["progress_pct"] = round(result["downloaded"] * 100 / result["size"], 1) if result["size"] else 0.0
    if row.get("status") == "completed" and result.get("error") \
            and not str(result["error"]).startswith("哈希"):
        result["stale_error"] = result["error"]
        result["error"] = ""
    result["ok"] = row.get("status") == "completed" and not result.get("error")
    result["trust"] = assess_result(result, str(row.get("expected_hash") or ""))
    # 优先使用引擎实时速度；引擎没有值时再从日志事件推算。
    speed = float(result.get("speed_bps") or 0)
    eta = int(result.get("eta_seconds") or 0)
    if not speed:
        speed, _ = _recent_speed(args.id)
        if result["size"] and speed > 0:
            eta = int((result["size"] - result["downloaded"]) / speed)
    result["speed_bps"] = int(speed)
    result["eta_seconds"] = max(0, eta) if result["status"] not in _TERMINAL else 0
    recent: list[dict] = []
    try:
        with JSONL_LOG.open("r", encoding="utf-8") as fh:
            for line in fh:
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if rec.get("task_id") == args.id:
                    recent.append(rec)
    except OSError:
        pass
    result["recent_events"] = recent[-5:]
    _emit(result)
    return 0 if result["status"] in ("completed", "running", "downloading", "queued", "paused") else 1


def cmd_list(args) -> int:
    state = _state_dir(args.state_dir)
    db = Database(str(state / "state.db"))
    rows = [_task_summary(dict(r)) for r in db.load_tasks()]
    if args.failed:
        rows = [r for r in rows if r["status"] == "failed" or r["error"]]
    if args.status:
        rows = [r for r in rows if r["status"] == args.status]
    _emit({"ok": True, "count": len(rows), "tasks": rows, "log_jsonl": str(JSONL_LOG)})
    return 0


def cmd_logs(args) -> int:
    events: list[dict] = []
    try:
        with JSONL_LOG.open("r", encoding="utf-8") as fh:
            for line in fh:
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if args.task and rec.get("task_id") != args.task:
                    continue
                if args.failed and rec.get("level") not in ("ERROR", "WARN"):
                    continue
                if args.since:
                    try:
                        if datetime.fromisoformat(rec.get("ts", "")) < datetime.fromisoformat(args.since):
                            continue
                    except ValueError:
                        pass
                events.append(rec)
    except OSError:
        pass
    events = events[-args.limit:]
    _emit({"ok": True, "count": len(events), "events": events, "log_jsonl": str(JSONL_LOG)})
    return 0


def cmd_report(args) -> int:
    cutoff = datetime.now().astimezone() - timedelta(days=args.days)
    events: list[dict] = []
    try:
        with JSONL_LOG.open("r", encoding="utf-8") as fh:
            for line in fh:
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                try:
                    if datetime.fromisoformat(rec.get("ts", "")) < cutoff:
                        continue
                except ValueError:
                    pass
                events.append(rec)
    except OSError:
        pass

    counts: dict[str, int] = {}
    cats: dict[str, int] = {}
    hosts: dict[str, int] = {}
    trusts: dict[str, int] = {}
    failures: list[dict] = []
    durations: list[int] = []
    for rec in events:
        ev = rec.get("event", "")
        counts[ev] = counts.get(ev, 0) + 1
        if rec.get("error_category"):
            code = rec["error_category"]
            cats[code] = cats.get(code, 0) + 1
        if rec.get("trust"):
            v = rec["trust"] if isinstance(rec["trust"], str) else rec["trust"].get("verdict", "")
            if v:
                trusts[v] = trusts.get(v, 0) + 1
        if rec.get("elapsed_ms") and ev.endswith(".finished"):
            durations.append(int(rec["elapsed_ms"]))
        if rec.get("level") == "ERROR" and ev.endswith(".failure"):
            url = str(rec.get("url") or "")
            host = url.split("://")[-1].split("/")[0]
            hosts[host] = hosts.get(host, 0) + 1
            failures.append({"ts": rec.get("ts", ""), "task_id": rec.get("task_id", ""),
                             "url": url, "filename": rec.get("filename", ""),
                             "error_category": rec.get("error_category", ""),
                             "error": rec.get("error", ""),
                             "suggestion": rec.get("suggestion", "")})

    suggestions: list[str] = []
    if cats.get("tls_error"):
        suggestions.append("TLS 错误重复出现：优先使用内部引擎或固定代理，避免同一 URL 反复重试。")
    if cats.get("connection_reset"):
        suggestions.append("连接重置重复出现：确认断点续传生效，并把线程数从 8 降到 4 对比。")
    if cats.get("integrity_mismatch"):
        suggestions.append("出现哈希不一致：记录来源与哈希，核对是否镜像返回了错误内容。")
    if cats.get("range_unsupported"):
        suggestions.append("遇到不支持 Range 的源：在 SKILL.md 中补充该源的已知限制。")
    if not suggestions:
        suggestions.append("近期无重复性失败；保持现有探测 + 续传流程。")

    report = {
        "ok": True, "days": args.days, "events": len(events),
        "event_counts": counts, "failure_categories": cats,
        "failing_hosts": hosts, "trust_verdicts": trusts,
        "avg_success_ms": int(sum(durations) / len(durations)) if durations else 0,
        "failures": failures[-50:], "suggestions": suggestions,
        "log_jsonl": str(JSONL_LOG),
    }
    if args.save:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        out = LOG_DIR / f"edm-report-{datetime.now():%Y%m%d-%H%M}.md"
        lines = [f"# EDM Agent 下载报告（近 {args.days} 天）", "",
                 f"- 事件总数：{len(events)}",
                 f"- 失败分类：{json.dumps(cats, ensure_ascii=False)}",
                 f"- 失败域名：{json.dumps(hosts, ensure_ascii=False)}", "",
                 "## 失败明细", ""]
        for f in failures[-50:]:
            lines.append(f"- {f['ts']} `{f['error_category']}` {f['filename'] or f['url']} — {f['error']}")
        lines += ["", "## 改进建议", ""] + [f"- {s}" for s in suggestions]
        out.write_text("\n".join(lines) + "\n", encoding="utf-8")
        report["report_path"] = str(out)
    _emit(report)
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="edm_dl.py", description="EasyDownloadManager agent skill 入口")
    sub = p.add_subparsers(dest="command", required=True)

    def state_arg(sp):
        sp.add_argument("--state-dir", default="", help="任务库目录（默认共享的 APPDATA/EDM/cli）")

    sp = sub.add_parser("doctor", help="检查运行环境")
    sp.set_defaults(func=cmd_doctor)

    sp = sub.add_parser("probe", help="探测 URL 大小、Range 与可信度")
    sp.add_argument("url")
    sp.add_argument("--proxy", default="")
    sp.add_argument("--timeout", type=int, default=30)
    sp.set_defaults(func=cmd_probe)

    sp = sub.add_parser("download", help="下载并给出可信度结论")
    state_arg(sp)
    sp.add_argument("url")
    sp.add_argument("-o", "--out", required=True, help="保存目录")
    sp.add_argument("--name", default="")
    sp.add_argument("--threads", type=int, default=8)
    sp.add_argument("--proxy", default="")
    sp.add_argument("--hash", default="", help="sha256:... 或 md5:...")
    sp.add_argument("--engine", choices=("auto", "internal"), default="auto")
    sp.add_argument("--timeout", type=int, default=30)
    sp.add_argument("--wait", type=int, default=0, help="最长等待秒数，0 表示不限")
    sp.add_argument("--quiet", action="store_true")
    sp.add_argument("--auto-resume", type=int, default=2,
                    help="瞬时网络故障自动续传次数（默认 2）")
    sp.set_defaults(func=cmd_download)

    sp = sub.add_parser("resume", help="从已有分片续传")
    state_arg(sp)
    sp.add_argument("id")
    sp.add_argument("--engine", choices=("auto", "internal"), default="auto")
    sp.add_argument("--wait", type=int, default=0)
    sp.add_argument("--quiet", action="store_true")
    sp.set_defaults(func=cmd_resume)

    sp = sub.add_parser("status", help="查询实时进度、速度与可信度")
    state_arg(sp)
    sp.add_argument("id")
    sp.set_defaults(func=cmd_status)

    sp = sub.add_parser("list", help="列出任务")
    state_arg(sp)
    sp.add_argument("--status", default="")
    sp.add_argument("--failed", action="store_true")
    sp.set_defaults(func=cmd_list)

    sp = sub.add_parser("logs", help="读取应用日志")
    sp.add_argument("--task", default="")
    sp.add_argument("--failed", action="store_true")
    sp.add_argument("--limit", type=int, default=100)
    sp.add_argument("--since", default="")
    sp.set_defaults(func=cmd_logs)

    sp = sub.add_parser("report", help="汇总失败原因与改进建议")
    sp.add_argument("--days", type=int, default=7)
    sp.add_argument("--save", action="store_true")
    sp.set_defaults(func=cmd_report)
    return p


def main(argv: Optional[list[str]] = None) -> int:
    sys.stdout = _StderrProxy()
    if _BOOTSTRAP_ERROR:
        _emit({"ok": False, "error": _BOOTSTRAP_ERROR,
               "error_category": "edm_home_missing",
               "edm_home": str(EDM_HOME)})
        return 1
    if _IMPORT_ERROR:
        _emit({"ok": False, "error": _IMPORT_ERROR,
               "error_category": "edm_import_failed",
               "edm_home": str(EDM_HOME)})
        return 1
    args = build_parser().parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except KeyboardInterrupt:
        log_event("interrupted", "WARN", command=args.command, message="用户中断")
        _emit({"ok": False, "error": "已取消"})
        return 130
    except Exception as exc:
        log_event("skill.error", "ERROR", command=args.command, error=repr(exc),
                  message=f"技能自身异常: {exc}")
        _emit({"ok": False, "error": f"{type(exc).__name__}: {exc}",
               "log_jsonl": str(JSONL_LOG)})
        return 1


if __name__ == "__main__":
    sys.exit(main())
