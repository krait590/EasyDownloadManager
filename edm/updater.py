"""Signed application updates and offline verified installer packages."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Callable, Dict, Optional
from urllib.parse import urljoin, urlsplit

from .components import ComponentError, safe_extract_zip
from .config import APP_VERSION, data_dir
from .fsutil import is_path_within
from .httpclient import DownloadError, open_http

MANIFEST_LIMIT = 1024 * 1024
INSTALLER_LIMIT = 512 * 1024 * 1024
ALLOWED_MANIFEST_HOSTS = {"github.com", "raw.githubusercontent.com", "objects.githubusercontent.com"}
ALLOWED_ASSET_HOSTS = {
    "github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com",
    "raw.githubusercontent.com",
}


class UpdateError(RuntimeError):
    pass


def parse_version(value: str) -> tuple[int, int, int]:
    match = re.match(r"^v?(\d+)\.(\d+)\.(\d+)(?:[-+].*)?$", str(value or "").strip())
    if not match:
        raise UpdateError("Invalid semantic version")
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def canonical_manifest(manifest: Dict[str, object]) -> bytes:
    payload = {key: value for key, value in manifest.items() if key != "signature"}
    return json.dumps(payload, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")


def _public_key(value: str):
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        from cryptography.hazmat.primitives.serialization import load_pem_public_key
    except Exception as exc:
        raise UpdateError("Ed25519 support is unavailable") from exc
    text = str(value or "").strip()
    if not text:
        raise UpdateError("Update signing public key is not configured")
    try:
        if "BEGIN PUBLIC KEY" in text:
            key = load_pem_public_key(text.encode("ascii"))
            if not isinstance(key, Ed25519PublicKey):
                raise UpdateError("Update public key is not Ed25519")
            return key
        raw = base64.b64decode(text, validate=True)
        if len(raw) != 32:
            raise UpdateError("Update public key has an invalid length")
        return Ed25519PublicKey.from_public_bytes(raw)
    except UpdateError:
        raise
    except Exception as exc:
        raise UpdateError("Update public key is invalid") from exc


def bundled_public_key() -> str:
    value = str(os.environ.get("EDM_UPDATE_PUBLIC_KEY", "") or "").strip()
    if value:
        return value
    import sys
    bases = [Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent)),
             Path(__file__).resolve().parent.parent]
    for base in bases:
        path = base / "assets" / "update_public_key.txt"
        try:
            if path.is_file():
                return path.read_text(encoding="utf-8").strip()
        except OSError:
            continue
    return ""


def verify_manifest(manifest: Dict[str, object], public_key: str,
                    current_version: str = APP_VERSION, channel: str = "stable") -> dict:
    if not isinstance(manifest, dict):
        raise UpdateError("Update manifest must be a JSON object")
    signature = str(manifest.get("signature") or "").strip()
    if not signature:
        raise UpdateError("Update manifest is not signed")
    try:
        raw_signature = base64.b64decode(signature, validate=True)
    except Exception as exc:
        raise UpdateError("Update signature is not valid base64") from exc
    try:
        _public_key(public_key).verify(raw_signature, canonical_manifest(manifest))
    except UpdateError:
        raise
    except Exception as exc:
        raise UpdateError("Update signature verification failed") from exc
    if str(manifest.get("channel") or "stable") != channel:
        raise UpdateError("Update channel does not match")
    if str(manifest.get("platform") or "").lower() != "windows-x64":
        raise UpdateError("Update package is not for Windows x64")
    version = str(manifest.get("version") or "")
    newest = parse_version(version)
    current = parse_version(current_version)
    if newest <= current:
        raise UpdateError("Update would downgrade or repeat the installed version")
    minimum = str(manifest.get("min_supported_version") or current_version)
    if current < parse_version(minimum):
        raise UpdateError("This update requires a newer installed version")
    installer = manifest.get("installer")
    if not isinstance(installer, dict):
        raise UpdateError("Update manifest has no installer")
    size = int(installer.get("size") or 0)
    if size <= 0 or size > INSTALLER_LIMIT:
        raise UpdateError("Update installer size is outside the allowed range")
    digest = str(installer.get("sha256") or "").strip().lower()
    if not re.match(r"^[a-f0-9]{64}$", digest):
        raise UpdateError("Update installer SHA256 is invalid")
    url = str(installer.get("url") or "").strip()
    parsed = urlsplit(url)
    if parsed.scheme.lower() != "https" or (parsed.hostname or "").lower() not in ALLOWED_ASSET_HOSTS:
        raise UpdateError("Update installer URL is not an allowed HTTPS GitHub asset")
    filename = Path(str(installer.get("filename") or parsed.path.rsplit("/", 1)[-1])).name
    if not filename or filename in {".", ".."}:
        raise UpdateError("Update installer filename is invalid")
    verified = {key: value for key, value in manifest.items()}
    verified["installer"] = {**installer, "filename": filename,
                             "sha256": digest, "size": size, "url": url}
    verified["version"] = version
    return verified


def verify_download(path: Path, installer: dict) -> Path:
    path = Path(path)
    if not path.is_file():
        raise UpdateError("Update installer file does not exist")
    size = path.stat().st_size
    if size != int(installer.get("size") or 0):
        raise UpdateError("Update installer size does not match the signed manifest")
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    if digest.hexdigest().lower() != str(installer.get("sha256") or "").lower():
        raise UpdateError("Update installer SHA256 does not match the signed manifest")
    return path


class UpdateManager:
    def __init__(self, config, current_version: str = APP_VERSION,
                 root: Optional[Path] = None, broadcast: Optional[Callable] = None):
        self.config = config
        self.current_version = current_version
        self.root = Path(root) if root else data_dir() / "updates"
        self.root.mkdir(parents=True, exist_ok=True)
        self.broadcast = broadcast
        self._lock = threading.RLock()
        self._pending: Optional[dict] = None
        self._last_installer: Optional[Path] = None
        self.last_error = ""
        self.last_checked = 0.0

    def public_key(self) -> str:
        return bundled_public_key() or str(self.config.get("update_public_key", "") or "").strip()

    def status(self) -> dict:
        return {
            "current_version": self.current_version,
            "channel": str(self.config.get("update_channel", "stable") or "stable"),
            "public_key_configured": bool(self.public_key()),
            "pending_version": (self._pending or {}).get("version", ""),
            "installer_ready": bool(self._last_installer and self._last_installer.is_file()),
            "last_error": self.last_error,
            "last_checked": self.last_checked,
        }

    def _open(self, url: str, allowed_hosts: set[str]):
        parsed = urlsplit(url)
        if parsed.scheme.lower() != "https" or (parsed.hostname or "").lower() not in allowed_hosts:
            raise UpdateError("Update endpoint or redirect is not an allowed HTTPS host")
        proxy = str(self.config.get("proxy", "") or "")
        proxy_user = str(self.config.get("proxy_user", "") or "")
        proxy_pass = str(self.config.get("proxy_pass", "") or "")
        current = url
        for _ in range(6):
            parsed = urlsplit(current)
            if parsed.scheme.lower() != "https" or (parsed.hostname or "").lower() not in allowed_hosts:
                raise UpdateError("Update redirect is not an allowed HTTPS host")
            response = open_http(current, headers={"User-Agent": "EasyDownloadManager-Updater"},
                                 timeout=30, proxy=proxy, proxy_user=proxy_user,
                                 proxy_pass=proxy_pass)
            if response.status in (301, 302, 303, 307, 308):
                headers = {key.lower(): value for key, value in response.getheaders()}
                location = headers.get("location")
                response.close()
                if not location:
                    raise UpdateError("Update redirect has no destination")
                current = urljoin(current, location)
                continue
            if response.status != 200:
                response.close()
                raise UpdateError(f"Update server returned HTTP {response.status}")
            return response
        raise UpdateError("Too many update redirects")

    def check(self, manifest_url: Optional[str] = None) -> dict:
        url = str(manifest_url or self.config.get("update_manifest_url", "") or "").strip()
        parsed = urlsplit(url)
        if parsed.scheme.lower() != "https" or (parsed.hostname or "").lower() not in ALLOWED_MANIFEST_HOSTS:
            raise UpdateError("Update manifest URL is not an allowed HTTPS GitHub endpoint")
        if not self.public_key():
            raise UpdateError("Update signing public key is not configured")
        response = self._open(url, ALLOWED_MANIFEST_HOSTS | ALLOWED_ASSET_HOSTS)
        try:
            length = int(next((v for k, v in response.getheaders() if k.lower() == "content-length"), "0") or 0)
            if length > MANIFEST_LIMIT:
                raise UpdateError("Update manifest is too large")
            data = response.read(MANIFEST_LIMIT + 1)
            if len(data) > MANIFEST_LIMIT:
                raise UpdateError("Update manifest is too large")
        finally:
            response.close()
        try:
            manifest = json.loads(data.decode("utf-8"))
        except Exception as exc:
            raise UpdateError("Update manifest is not valid JSON") from exc
        try:
            verified = verify_manifest(
                manifest, self.public_key(), self.current_version,
                str(self.config.get("update_channel", "stable") or "stable"))
        except UpdateError as exc:
            self.last_error = str(exc)
            raise
        with self._lock:
            self._pending = verified
            self._last_installer = None
            self.last_error = ""
            self.last_checked = time.time()
        return verified

    def download(self, progress_cb: Optional[Callable[[int, int], None]] = None,
                 stop_event=None) -> Path:
        with self._lock:
            manifest = dict(self._pending or {})
        if not manifest:
            raise UpdateError("Check for an update before downloading")
        installer = manifest["installer"]
        target_dir = self.root / str(manifest["version"])
        target_dir.mkdir(parents=True, exist_ok=True)
        temp = self.root / f".download-{uuid.uuid4().hex}.part"
        response = self._open(installer["url"], ALLOWED_ASSET_HOSTS)
        try:
            done = 0
            with open(temp, "xb") as handle:
                while True:
                    if stop_event is not None and stop_event.is_set():
                        raise UpdateError("Update download cancelled")
                    chunk = response.read(256 * 1024)
                    if not chunk:
                        break
                    handle.write(chunk)
                    done += len(chunk)
                    if done > int(installer["size"]):
                        raise UpdateError("Update download exceeded the signed size")
                    if progress_cb:
                        progress_cb(done, int(installer["size"]))
        except DownloadError as exc:
            raise UpdateError(str(exc)) from exc
        finally:
            response.close()
        try:
            verify_download(temp, installer)
            final = target_dir / installer["filename"]
            os.replace(temp, final)
        except Exception:
            try: temp.unlink()
            except OSError: pass
            raise
        with self._lock:
            self._last_installer = final
        return final

    def import_offline(self, path: Path) -> Path:
        path = Path(path)
        if not path.is_file() or path.suffix.lower() != ".zip":
            raise UpdateError("Select an offline update ZIP package")
        staging = self.root / f".offline-{uuid.uuid4().hex}"
        staging.mkdir(parents=True, exist_ok=False)
        try:
            try:
                safe_extract_zip(path, staging)
            except ComponentError as exc:
                raise UpdateError(str(exc)) from exc
            manifest_path = staging / "manifest.json"
            if not manifest_path.is_file():
                raise UpdateError("Offline package is missing manifest.json")
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except Exception as exc:
                raise UpdateError("Offline manifest is not valid JSON") from exc
            verified = verify_manifest(
                manifest, self.public_key(), self.current_version,
                str(self.config.get("update_channel", "stable") or "stable"))
            installer = verified["installer"]
            payload = staging / Path(installer["filename"]).name
            if not payload.is_file() or not is_path_within(payload, staging):
                raise UpdateError("Offline installer is missing")
            verify_download(payload, installer)
            target_dir = self.root / str(verified["version"])
            target_dir.mkdir(parents=True, exist_ok=True)
            final = target_dir / installer["filename"]
            if final.exists():
                verify_download(final, installer)
                payload.unlink(missing_ok=True)
            else:
                os.replace(payload, final)
            with self._lock:
                self._pending = verified
                self._last_installer = final
                self.last_error = ""
                self.last_checked = time.time()
            return final
        finally:
            shutil.rmtree(staging, ignore_errors=True)

    def install(self, installer_path: Optional[Path] = None) -> dict:
        path = Path(installer_path or self._last_installer or "")
        with self._lock:
            manifest = dict(self._pending or {})
        if not path.is_file() or not manifest:
            raise UpdateError("No verified update installer is ready")
        try:
            resolved = path.resolve()
            root = self.root.resolve()
            if root not in resolved.parents:
                raise UpdateError("Update installer is outside the verified update directory")
        except UpdateError:
            raise
        verify_download(resolved, manifest["installer"])
        args = [str(resolved), "/SILENT", "/CLOSEAPPLICATIONS", "/NORESTART"]
        try:
            process = subprocess.Popen(args, close_fds=True,
                                       creationflags=0x08000000 if os.name == "nt" else 0)
        except Exception as exc:
            raise UpdateError(f"Unable to launch the verified installer: {exc}") from exc
        return {"started": True, "pid": process.pid, "version": manifest["version"]}
