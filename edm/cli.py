# -*- coding: utf-8 -*-
"""EasyDownloadManager 无界面命令行入口。

面向脚本和 agent：下载任务落在本机 SQLite，支持断点续传、失败自动重试、
可选的 SHA256/MD5 校验，结果以 JSON 输出到 stdout。

用法：
  python -m edm.cli download URL -o DIR [--name FILE] [--threads 8] \
      [--proxy http://127.0.0.1:7897] [--hash sha256:...] [--timeout 3600]
  python -m edm.cli list|status ID|resume ID|probe URL
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import time
from pathlib import Path
from typing import Any, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from edm.config import Config, data_dir  # noqa: E402
from edm.database import Database  # noqa: E402
from edm.engine import DownloadManager  # noqa: E402
from edm.httpclient import probe_download  # noqa: E402
from edm.models import DownloadTask  # noqa: E402

_TERMINAL = ("completed", "failed", "cancelled")


def _state_dir(path: str = "") -> Path:
    p = Path(path) if path else (data_dir() / "cli")
    p.mkdir(parents=True, exist_ok=True)
    return p


def _engine(state: Path, *, internal: bool = False, proxy: str = ""):
    db = Database(state / "state.db")
    cfg = Config(db)
    # CLI 的设置只作用于本次进程，不持久化到共享配置，避免影响桌面界面。
    cfg._cache["sniff_enabled"] = False
    cfg._cache["aria2_enabled"] = not internal
    cfg._cache["clipboard_monitor"] = False
    cfg._cache["update_auto_check"] = False
    if proxy:
        cfg._cache["proxy"] = proxy
    engine = DownloadManager(db, cfg)
    engine.data_dir = state
    return engine


def _wait(engine: DownloadManager, task_id: str, *, timeout: int,
          quiet: bool = False) -> dict:
    deadline = time.time() + timeout if timeout > 0 else 0
    last_report = 0.0
    while True:
        t = engine.get_task(task_id) or {}
        status = t.get("status", "unknown")
        if time.time() - last_report >= 0.5 and not quiet:
            last_report = time.time()
            done = int(t.get("downloaded") or 0)
            total = int(t.get("total_size") or 0)
            pct = f"{done * 100 / total:.1f}%" if total else f"{done}B"
            print(f"\r{pct}  {done}/{total}  {t.get('error', '')}", file=sys.stderr, end="",
                  flush=True)
        if status in _TERMINAL:
            if not quiet:
                print(file=sys.stderr, flush=True)
            return t
        # 让其他进程通过 `list`/`status` 也能看到实时进度
        engine.update_task(task_id)
        if deadline and time.time() > deadline:
            engine.pause(task_id)
            return {"status": "timeout", "error": f"等待超时（{timeout}s）", "id": task_id}
        time.sleep(0.2)


def _result(t: dict) -> dict:
    return {
        "ok": t.get("status") == "completed" and not t.get("error"),
        "id": t.get("id", ""),
        "status": t.get("status", ""),
        "path": t.get("result_path", ""),
        "filename": t.get("filename", ""),
        "size": int(t.get("total_size") or 0),
        "downloaded": int(t.get("downloaded") or 0),
        "engine": t.get("engine", ""),
        "error": t.get("error", ""),
    }


def cmd_download(args) -> int:
    state = _state_dir(args.state_dir)
    engine = _engine(state, internal=(args.engine == "internal"), proxy=args.proxy)
    engine.start()
    try:
        filename = args.name or args.url.rstrip("/").split("/")[-1].split("?")[0] or "download"
        task = DownloadTask(
            url=args.url, filename=filename, save_path=str(Path(args.out).resolve()),
            threads=max(1, min(32, args.threads)), proxy=args.proxy,
            expected_hash=args.hash or "", user_agent="EasyDownloadManager-CLI/2.4",
            engine="internal" if args.engine == "internal" else "auto",
            extra={"timeout": args.timeout},
        )
        tid = engine.add_task(task)
        t = _wait(engine, tid, timeout=args.wait, quiet=args.quiet)
        print(json.dumps(_result(t), ensure_ascii=False))
        return 0 if _result(t)["ok"] else 1
    finally:
        engine.shutdown()


def cmd_resume(args) -> int:
    state = _state_dir(args.state_dir)
    stored = Database(state / "state.db").get_task(args.id) or {}
    internal = str(stored.get("engine") or "") == "internal" or args.engine == "internal"
    engine = _engine(state, internal=internal)
    engine.start()
    try:
        if args.id not in engine.tasks:
            print(json.dumps({"ok": False, "error": "任务不存在", "id": args.id}, ensure_ascii=False))
            return 1
        engine.resume(args.id)
        t = _wait(engine, args.id, timeout=args.wait, quiet=args.quiet)
        print(json.dumps(_result(t), ensure_ascii=False))
        return 0 if _result(t)["ok"] else 1
    finally:
        engine.shutdown()


def cmd_list(args) -> int:
    db = Database(_state_dir(args.state_dir) / "state.db")
    rows = [{"id": r["id"], "status": r["status"], "url": r["url"],
             "filename": r["filename"], "save_path": r["save_path"],
             "downloaded": r["downloaded"], "total_size": r["total_size"],
             "error": r.get("error", "")} for r in db.load_tasks()]
    if args.status:
        rows = [r for r in rows if r["status"] == args.status]
    print(json.dumps({"ok": True, "tasks": rows}, ensure_ascii=False))
    return 0


def cmd_probe(args) -> int:
    try:
        headers, code, final = probe_download(args.url, timeout=args.timeout,
                                              proxy=args.proxy)
        total = int(headers.get("content-length") or 0)
        print(json.dumps({"ok": code < 400, "status": code, "final_url": final,
                          "size": total, "range": "bytes" in headers.get("accept-ranges", "").lower(),
                          "filename": headers.get("content-disposition", ""),
                          "etag": headers.get("etag", "")}, ensure_ascii=False))
        return 0 if code < 400 else 1
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="edm", description="EasyDownloadManager 命令行下载器")
    sub = parser.add_subparsers(dest="command", required=True)

    def state_arg(p):
        p.add_argument("--state-dir", default="", help="任务数据库目录（默认 APPDATA/EDM/cli）")

    d = sub.add_parser("download", help="下载一个 URL 并等待完成")
    state_arg(d)
    d.add_argument("url")
    d.add_argument("-o", "--out", required=True, help="保存目录")
    d.add_argument("--name", default="", help="保存文件名")
    d.add_argument("--threads", type=int, default=8)
    d.add_argument("--proxy", default="", help="代理地址，如 http://127.0.0.1:7897")
    d.add_argument("--hash", default="", help="校验值 sha256:... 或 md5:...")
    d.add_argument("--engine", choices=("auto", "internal"), default="auto")
    d.add_argument("--timeout", type=int, default=30, help="单次连接超时（秒）")
    d.add_argument("--wait", type=int, default=0, help="最长等待秒数，0 表示不限")
    d.add_argument("--quiet", action="store_true")
    d.set_defaults(func=cmd_download)

    r = sub.add_parser("resume", help="续传一个已存在的任务")
    state_arg(r)
    r.add_argument("id")
    r.add_argument("--engine", choices=("auto", "internal"), default="auto")
    r.add_argument("--wait", type=int, default=0)
    r.add_argument("--quiet", action="store_true")
    r.set_defaults(func=cmd_resume)

    l = sub.add_parser("list", help="列出任务")
    state_arg(l)
    l.add_argument("--status", default="", help="按状态过滤")
    l.set_defaults(func=cmd_list)

    p = sub.add_parser("probe", help="探测 URL 大小和 Range 支持")
    state_arg(p)
    p.add_argument("url")
    p.add_argument("--proxy", default="")
    p.add_argument("--timeout", type=int, default=30)
    p.set_defaults(func=cmd_probe)
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except KeyboardInterrupt:
        print(json.dumps({"ok": False, "error": "已取消"}, ensure_ascii=False))
        return 130


if __name__ == "__main__":
    sys.exit(main())
