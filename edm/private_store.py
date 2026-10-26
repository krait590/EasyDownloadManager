# -*- coding: utf-8 -*-
"""隐私空间的加密任务索引。未解锁时文件内容与任务存在性均不可读。"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Dict, Iterable, List, Optional

from .vault import Vault, VaultError, _secure_delete

INDEX_NAME = ".tasks.enc"
INDEX_VERSION = 1


def _runtime_safe_task(task: dict) -> dict:
    result = {}
    for key, value in (task or {}).items():
        if key.startswith("_") or key in {"vault_sink", "browser_capture"}:
            continue
        try:
            json.dumps(value, ensure_ascii=False)
        except (TypeError, ValueError):
            continue
        result[key] = value
    return result


class VaultTaskIndex:
    def __init__(self, vault: Vault):
        self.vault = vault
        self._lock = threading.RLock()
        self._cache: Optional[Dict[str, dict]] = None

    def _path(self) -> Path:
        if not self.vault.is_mounted() or self.vault.files_dir is None:
            raise VaultError("隐私空间未挂载")
        self.vault.files_dir.mkdir(parents=True, exist_ok=True)
        return self.vault.files_dir / INDEX_NAME

    def load(self, refresh: bool = False) -> List[dict]:
        with self._lock:
            if self._cache is not None and not refresh:
                return [dict(t) for t in self._cache.values()]
            path = self._path()
            tasks = []
            if path.exists():
                try:
                    raw = self.vault._decrypt_bytes(path.read_bytes())
                    payload = json.loads(raw.decode("utf-8"))
                    if payload.get("v") != INDEX_VERSION:
                        raise VaultError("隐私任务索引版本不受支持")
                    tasks = [dict(t) for t in payload.get("tasks") or [] if isinstance(t, dict)]
                except VaultError:
                    raise
                except Exception as exc:
                    raise VaultError(f"隐私任务索引损坏或无法解密: {exc}") from exc
            self._cache = {t["id"]: t for t in tasks if t.get("id")}
            return [dict(t) for t in self._cache.values()]

    def _save_cache(self):
        path = self._path()
        rows = list((self._cache or {}).values())
        payload = {"v": INDEX_VERSION, "tasks": [_runtime_safe_task(t) for t in rows]}
        raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        encrypted = self.vault._encrypt_bytes(raw)
        tmp = path.with_suffix(".tmp")
        try:
            with open(tmp, "wb") as handle:
                handle.write(encrypted)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, path)
        finally:
            if tmp.exists():
                _secure_delete(tmp, passes=1)

    def upsert(self, task: dict):
        task = _runtime_safe_task(task)
        task_id = task.get("id")
        if not task_id:
            raise VaultError("隐私任务缺少 id")
        with self._lock:
            if self._cache is None:
                self.load()
            self._cache[task_id] = task
            self._save_cache()

    def replace_all(self, tasks: Iterable[dict]):
        with self._lock:
            self._cache = {}
            for task in tasks:
                task = _runtime_safe_task(task)
                if task.get("id"):
                    self._cache[task["id"]] = task
            self._save_cache()

    def remove(self, task_id: str):
        with self._lock:
            if self._cache is None:
                self.load()
            if task_id in self._cache:
                del self._cache[task_id]
                self._save_cache()

    def clear(self):
        with self._lock:
            self._cache = {}
            self._save_cache()
