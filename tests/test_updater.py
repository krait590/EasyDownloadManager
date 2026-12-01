# -*- coding: utf-8 -*-
"""Signed update manifest and offline package tests."""
import base64
import hashlib
import json
import tempfile
import zipfile
from pathlib import Path

import pytest

from edm.config import Config
from edm.database import Database
from edm.updater import (UpdateError, UpdateManager, bundled_public_key,
                         canonical_manifest, verify_manifest)
from tests.path_helpers import short_path_alias_or_skip


def _keypair():
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return private, base64.b64encode(public).decode("ascii")


def _manifest(payload: bytes, version="2.4.1"):
    return {
        "version": version,
        "channel": "stable",
        "platform": "windows-x64",
        "min_supported_version": "2.3.0",
        "notes": "signed release",
        "installer": {
            "url": "https://github.com/example/edm/releases/download/v2.4.1/EDM_Setup.exe",
            "filename": "EDM_Setup.exe",
            "size": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(),
        },
    }


def _sign(manifest, private):
    result = dict(manifest)
    result["signature"] = base64.b64encode(private.sign(canonical_manifest(manifest))).decode("ascii")
    return result


def test_signed_manifest_validation_and_downgrade_rejection():
    private, public = _keypair()
    payload = b"installer bytes"
    manifest = _sign(_manifest(payload), private)
    verified = verify_manifest(manifest, public, "2.4.0", "stable")
    assert verified["version"] == "2.4.1"
    assert verified["installer"]["filename"] == "EDM_Setup.exe"
    with pytest.raises(UpdateError, match="signature"):
        bad = dict(manifest)
        bad["notes"] = "tampered"
        verify_manifest(bad, public, "2.4.0")
    with pytest.raises(UpdateError, match="downgrade"):
        verify_manifest(manifest, public, "2.4.1")
    with pytest.raises(UpdateError, match="requires"):
        blocked_payload = _manifest(payload)
        blocked_payload["min_supported_version"] = "2.5.0"
        blocked = _sign(blocked_payload, private)
        verify_manifest(blocked, public, "2.4.0")
    with pytest.raises(UpdateError, match="configured"):
        verify_manifest(manifest, "", "2.4.0")
    with pytest.raises(UpdateError, match="HTTPS"):
        changed = _manifest(payload)
        changed["installer"]["url"] = "http://github.com/example/setup.exe"
        verify_manifest(_sign(changed, private), public, "2.4.0")


def test_public_key_injection_from_environment(monkeypatch):
    _, public = _keypair()
    monkeypatch.setenv("EDM_UPDATE_PUBLIC_KEY", public)
    assert bundled_public_key() == public


def test_offline_package_import_and_hash_rejection():
    private, public = _keypair()
    payload = b"MZ fake installer"
    manifest = _sign(_manifest(payload), private)
    tmp = Path(tempfile.mkdtemp())
    db = Database(tmp / "u.db")
    config = Config(db)
    config.set("update_public_key", public)
    manager = UpdateManager(config, "2.4.0", root=tmp / "updates")
    package = tmp / "offline.zip"
    with zipfile.ZipFile(package, "w") as archive:
        archive.writestr("manifest.json", json.dumps(manifest))
        archive.writestr("EDM_Setup.exe", payload)
    result = manager.import_offline(package)
    assert result.read_bytes() == payload
    assert manager.status()["installer_ready"] is True
    bad = tmp / "bad.zip"
    with zipfile.ZipFile(bad, "w") as archive:
        archive.writestr("manifest.json", json.dumps(manifest))
        archive.writestr("EDM_Setup.exe", b"X" * len(payload))
    with pytest.raises(UpdateError, match="SHA256"):
        UpdateManager(config, "2.4.0", root=tmp / "updates2").import_offline(bad)


def test_offline_package_import_accepts_short_path_root():
    private, public = _keypair()
    payload = b"MZ short path installer"
    manifest = _sign(_manifest(payload), private)
    tmp = Path(tempfile.mkdtemp())
    config = Config(Database(tmp / "short.db"))
    config.set("update_public_key", public)
    package = tmp / "offline.zip"
    with zipfile.ZipFile(package, "w") as archive:
        archive.writestr("manifest.json", json.dumps(manifest))
        archive.writestr("EDM_Setup.exe", payload)
    root = short_path_alias_or_skip(tmp) / "updates"
    manager = UpdateManager(config, "2.4.0", root=root)

    result = manager.import_offline(package)

    assert result.read_bytes() == payload
    assert manager.status()["installer_ready"] is True


def test_offline_package_rejects_path_traversal():
    private, public = _keypair()
    payload = b"installer"
    tmp = Path(tempfile.mkdtemp())
    config = Config(Database(tmp / "p.db"))
    config.set("update_public_key", public)
    package = tmp / "traversal.zip"
    with zipfile.ZipFile(package, "w") as archive:
        archive.writestr("../outside.txt", b"bad")
        archive.writestr("manifest.json", json.dumps(_sign(_manifest(payload), private)))
        archive.writestr("EDM_Setup.exe", payload)
    manager = UpdateManager(config, "2.4.0", root=tmp / "updates")
    with pytest.raises(UpdateError, match="Unsafe"):
        manager.import_offline(package)
    assert not (tmp / "outside.txt").exists()
    assert manager.status()["public_key_configured"] is True
