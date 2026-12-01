# -*- coding: utf-8 -*-
"""Optional media component management (yt-dlp / FFmpeg)."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
import uuid
import zipfile
from pathlib import Path, PurePosixPath
from typing import Callable, Dict, Optional
from urllib.parse import urljoin

from .fsutil import is_path_within
from .httpclient import open_http

COMPONENTS: Dict[str, dict] = {
    "yt-dlp": {
        "version": "2026.10.21",
        "url": "https://github.com/yt-dlp/yt-dlp/releases/download/2026.10.21/yt-dlp.exe",
        "sha256": "33121d192d706e62f684a06f80918e3f3a8ba52ac3a65213b6951c39c7d9f555",
        "size": 17880111,
        "license": "Unlicense",
        "source": "https://github.com/yt-dlp/yt-dlp",
        "kind": "file",
    },
    "ffmpeg": {
        "version": "8.1.3-24-g92611900bb",
        "url": "https://github.com/BtbN/FFmpeg-Builds/releases/download/autobuild-2026-10-25-13-00/ffmpeg-n8.1.3-24-g92611900bb-win64-lgpl-8.1.zip",
        "sha256": "ed8b8dfe088ff978d657834cf96fe40d7dcbb011b37ff374005b66d5272448c9",
        "size": 170541297,
        "license": "LGPL-2.1-or-later",
        "source": "https://github.com/BtbN/FFmpeg-Builds",
        "kind": "zip",
        "binary": "ffmpeg.exe",
        "binary_sha256": "",
    },
}

MAX_ARCHIVE_ENTRIES = 2000
MAX_EXTRACTED_BYTES = 1024 * 1024 * 1024


class ComponentError(RuntimeError):
    pass


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_zip_members(archive: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    members = archive.infolist()
    if len(members) > MAX_ARCHIVE_ENTRIES:
        raise ComponentError("Component archive contains too many files")
    total = 0
    safe = []
    for info in members:
        name = info.filename.replace(chr(92), "/")
        pure = PurePosixPath(name)
        if (not name or pure.is_absolute() or ".." in pure.parts or
                (len(name) > 1 and name[1] == ":") or any(":" in part for part in pure.parts)):
            raise ComponentError(f"Unsafe archive path: {name}")
        mode = (info.external_attr >> 16) & 0xFFFF
        if mode and (mode & 0o170000) == 0o120000:
            raise ComponentError(f"Archive symlink rejected: {name}")
        total += max(0, int(info.file_size))
        if total > MAX_EXTRACTED_BYTES:
            raise ComponentError("Component archive expands beyond the size limit")
        safe.append(info)
    return safe


def safe_extract_zip(path: Path, destination: Path):
    try:
        with zipfile.ZipFile(path) as archive:
            members = _safe_zip_members(archive)
            destination.mkdir(parents=True, exist_ok=True)
            for info in members:
                target = destination.joinpath(*PurePosixPath(info.filename).parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                with archive.open(info) as src, open(target, "xb") as dst:
                    shutil.copyfileobj(src, dst, 1024 * 1024)
    except ComponentError:
        raise
    except Exception as exc:
        raise ComponentError(f"Component archive is invalid: {exc}") from exc


class ComponentManager:
    def __init__(self, config, root: Optional[Path] = None):
        self.config = config
        configured = str(config.get("component_dir", "") or "").strip()
        from .config import data_dir
        self.root = Path(configured) if configured else (Path(root) if root else data_dir() / "components")
        self.root.mkdir(parents=True, exist_ok=True)

    def _meta_path(self, name: str) -> Path:
        return self.root / name / "component.json"

    def _read_meta(self, name: str) -> dict:
        try:
            data = json.loads(self._meta_path(name).read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _write_meta(self, name: str, meta: dict):
        path = self._meta_path(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)

    def ytdlp_path(self) -> str:
        path = self.root / "yt-dlp" / "yt-dlp.exe"
        return str(path) if path.is_file() and self._integrity("yt-dlp") else ""

    def ffmpeg_path(self) -> str:
        path = self.root / "ffmpeg" / "bin" / "ffmpeg.exe"
        return str(path) if path.is_file() and self._integrity("ffmpeg") else ""

    def ffprobe_path(self) -> str:
        path = self.root / "ffmpeg" / "bin" / "ffprobe.exe"
        return str(path) if path.is_file() else ""

    def path_for(self, name: str) -> str:
        if name == "yt-dlp":
            return self.ytdlp_path()
        if name == "ffmpeg":
            return self.ffmpeg_path()
        return ""

    def _integrity(self, name: str) -> bool:
        manifest = COMPONENTS.get(name)
        if not manifest:
            return False
        meta = self._read_meta(name)
        if not meta or meta.get("version") != manifest["version"]:
            return False
        path = self.root / ("yt-dlp/yt-dlp.exe" if name == "yt-dlp" else "ffmpeg/bin/ffmpeg.exe")
        if name == "yt-dlp":
            expected = manifest["sha256"]
        else:
            expected = manifest.get("binary_sha256") or meta.get("binary_sha256", "")
        expected = str(expected or "").lower()
        if not path.is_file() or not expected:
            return False
        return _sha256_file(path) == expected

    def status(self) -> Dict[str, dict]:
        result = {}
        for name, manifest in COMPONENTS.items():
            path = self.path_for(name)
            meta = self._read_meta(name)
            result[name] = {
                "name": name,
                "installed": bool(path),
                "path": path,
                "version": meta.get("version", ""),
                "available_version": manifest["version"],
                "size": manifest["size"],
                "license": manifest["license"],
                "source": manifest["source"],
                "url": manifest["url"],
                "sha256": manifest.get("binary_sha256") or manifest["sha256"],
                "error": "" if path else meta.get("error", ""),
            }
        return result

    def download(self, name: str, progress_cb: Optional[Callable[[str, int, int], None]] = None,
                 stop_event=None) -> dict:
        manifest = COMPONENTS.get(name)
        if not manifest:
            raise ComponentError("Unknown component")
        if os.name != "nt" or os.environ.get("PROCESSOR_ARCHITECTURE", "AMD64").lower() not in {"amd64", "x86_64"}:
            raise ComponentError("This component build supports Windows x64 only")
        if stop_event is not None and stop_event.is_set():
            raise ComponentError("Installation cancelled")
        tmp = self.root / f".download-{name}-{uuid.uuid4().hex}.part"
        try:
            self._download_to(manifest["url"], tmp, manifest, progress_cb, stop_event)
            actual = _sha256_file(tmp)
            if actual.lower() != manifest["sha256"].lower():
                raise ComponentError("Component SHA256 mismatch; download was rejected")
            self._install_archive(name, tmp, manifest)
            return self.status()[name]
        finally:
            try:
                tmp.unlink()
            except OSError:
                pass

    def _download_to(self, url: str, destination: Path, manifest: dict,
                     progress_cb=None, stop_event=None):
        current = url
        proxy = str(self.config.get("proxy", "") or "")
        proxy_user = str(self.config.get("proxy_user", "") or "")
        proxy_pass = str(self.config.get("proxy_pass", "") or "")
        for _ in range(6):
            if stop_event is not None and stop_event.is_set():
                raise ComponentError("Installation cancelled")
            resp = open_http(current, headers={"Accept": "application/octet-stream"},
                             timeout=60, proxy=proxy, proxy_user=proxy_user,
                             proxy_pass=proxy_pass)
            try:
                if resp.status in (301, 302, 303, 307, 308):
                    headers = {k.lower(): v for k, v in resp.getheaders()}
                    location = headers.get("location")
                    if not location:
                        raise ComponentError("Component redirect has no destination")
                    current = urljoin(current, location)
                    continue
                if resp.status != 200:
                    raise ComponentError(f"Component download failed with HTTP {resp.status}")
                headers = {k.lower(): v for k, v in resp.getheaders()}
                total = int(headers.get("content-length") or manifest.get("size") or 0)
                if total and total > int(manifest["size"]) + 1024:
                    raise ComponentError("Component download is larger than its declared size")
                done = 0
                with open(destination, "xb") as handle:
                    while True:
                        if stop_event is not None and stop_event.is_set():
                            raise ComponentError("Installation cancelled")
                        chunk = resp.read(256 * 1024)
                        if not chunk:
                            break
                        handle.write(chunk)
                        done += len(chunk)
                        if done > int(manifest["size"]) + 1024:
                            raise ComponentError("Component download exceeded its declared size")
                        if progress_cb:
                            progress_cb("download", done, total or int(manifest["size"]))
                if total and done != total:
                    raise ComponentError("Component download ended early")
                return
            finally:
                resp.close()
        raise ComponentError("Too many component redirects")

    def _install_archive(self, name: str, archive_path: Path, manifest: dict):
        staging = self.root / f".staging-{name}-{uuid.uuid4().hex}"
        staging.mkdir(parents=True, exist_ok=False)
        try:
            if manifest["kind"] == "file":
                source = staging / "payload"
                shutil.copy2(archive_path, source)
                if _sha256_file(source).lower() != manifest["sha256"].lower():
                    raise ComponentError("Component payload changed during installation")
                target = self.root / name
                target.mkdir(parents=True, exist_ok=True)
                final = target / "yt-dlp.exe"
                os.replace(source, final)
                binary_hash = _sha256_file(final)
            else:
                raw = staging / "raw"
                safe_extract_zip(archive_path, raw)
                binary_name = manifest.get("binary") or "ffmpeg.exe"
                matches = [p for p in raw.rglob(binary_name) if p.is_file()]
                if len(matches) != 1:
                    raise ComponentError("FFmpeg archive does not contain exactly one ffmpeg.exe")
                ffmpeg = matches[0]
                root = ffmpeg.parent.parent
                binary_hash = _sha256_file(ffmpeg)
                expected_binary = (manifest.get("binary_sha256") or "").lower()
                if expected_binary and binary_hash.lower() != expected_binary:
                    raise ComponentError("Extracted executable SHA256 mismatch")
                target = self.root / name
                backup = self.root / f".backup-{name}-{uuid.uuid4().hex}"
                if target.exists():
                    os.replace(target, backup)
                try:
                    os.replace(root, target)
                except Exception:
                    if backup.exists() and not target.exists():
                        os.replace(backup, target)
                    raise
                shutil.rmtree(backup, ignore_errors=True)
            self._write_meta(name, {
                "name": name,
                "version": manifest["version"],
                "sha256": manifest["sha256"],
                "binary_sha256": binary_hash,
                "license": manifest["license"],
                "source": manifest["source"],
                "installed_at": time.time(),
            })
        finally:
            shutil.rmtree(staging, ignore_errors=True)

    def import_package(self, path: Path) -> dict:
        """Import an offline package whose component.json pins the trusted payload hash."""
        path = Path(path)
        if not path.is_file() or path.suffix.lower() != ".zip":
            raise ComponentError("Select an offline component .zip package")
        staging = self.root / f".import-{uuid.uuid4().hex}"
        staging.mkdir(parents=True, exist_ok=False)
        try:
            safe_extract_zip(path, staging)
            meta_file = staging / "component.json"
            if not meta_file.is_file():
                raise ComponentError("Offline package is missing component.json")
            package = json.loads(meta_file.read_text(encoding="utf-8"))
            name = str(package.get("name") or "")
            manifest = COMPONENTS.get(name)
            if not manifest or package.get("version") != manifest["version"]:
                raise ComponentError("Offline package version is not supported")
            payload = staging / str(package.get("file") or "")
            if not payload.is_file() or not is_path_within(payload, staging):
                raise ComponentError("Offline package payload is missing")
            if _sha256_file(payload).lower() != manifest["sha256"].lower():
                raise ComponentError("Offline package SHA256 mismatch")
            if manifest["kind"] == "zip":
                self._install_archive(name, payload, manifest)
            else:
                self._install_archive(name, payload, manifest)
            return self.status()[name]
        finally:
            shutil.rmtree(staging, ignore_errors=True)
