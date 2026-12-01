# -*- coding: utf-8 -*-
"""Offline component integrity and archive safety tests."""
import hashlib
import json
import tempfile
import zipfile
from pathlib import Path

import pytest

import edm.components as components
from edm.components import ComponentError, ComponentManager
from edm.config import Config
from edm.database import Database
from tests.path_helpers import short_path_alias_or_skip


def _manager(tmp):
    config = Config(Database(tmp / "components.db"))
    return ComponentManager(config, root=tmp / "components")


def test_offline_file_component_and_hash_rejection(monkeypatch):
    payload = b"MZ verified yt-dlp payload"
    manifest = {
        "version": "test-1", "url": "https://github.com/example/yt-dlp.exe",
        "sha256": hashlib.sha256(payload).hexdigest(), "size": len(payload),
        "license": "Unlicense", "source": "test", "kind": "file",
    }
    monkeypatch.setitem(components.COMPONENTS, "yt-dlp", manifest)
    tmp = Path(tempfile.mkdtemp())
    manager = _manager(tmp)
    package = tmp / "component.zip"
    metadata = {"name": "yt-dlp", "version": "test-1", "file": "payload.exe"}
    with zipfile.ZipFile(package, "w") as archive:
        archive.writestr("component.json", json.dumps(metadata))
        archive.writestr("payload.exe", payload)
    result = manager.import_package(package)
    assert result["installed"] is True
    assert Path(result["path"]).read_bytes() == payload
    assert manager.ytdlp_path() == result["path"]

    bad = tmp / "bad.zip"
    with zipfile.ZipFile(bad, "w") as archive:
        archive.writestr("component.json", json.dumps(metadata))
        archive.writestr("payload.exe", b"X" * len(payload))
    with pytest.raises(ComponentError, match="SHA256"):
        _manager(tmp / "second").import_package(bad)


def test_offline_component_import_accepts_short_path_root(monkeypatch):
    payload = b"MZ short path payload"
    manifest = {
        "version": "test-short", "url": "https://github.com/example/yt-dlp.exe",
        "sha256": hashlib.sha256(payload).hexdigest(), "size": len(payload),
        "license": "Unlicense", "source": "test", "kind": "file",
    }
    monkeypatch.setitem(components.COMPONENTS, "yt-dlp", manifest)
    tmp = Path(tempfile.mkdtemp())
    manager = _manager(short_path_alias_or_skip(tmp))
    package = tmp / "component.zip"
    with zipfile.ZipFile(package, "w") as archive:
        archive.writestr("component.json", json.dumps({
            "name": "yt-dlp", "version": "test-short", "file": "payload.exe"}))
        archive.writestr("payload.exe", payload)

    result = manager.import_package(package)

    assert result["installed"] is True
    assert Path(result["path"]).read_bytes() == payload


def test_offline_ffmpeg_archive_installs_atomically(monkeypatch):
    inner = Path(tempfile.mkdtemp()) / "ffmpeg-inner.zip"
    binary = b"MZ ffmpeg"
    with zipfile.ZipFile(inner, "w") as archive:
        archive.writestr("ffmpeg-build/bin/ffmpeg.exe", binary)
        archive.writestr("ffmpeg-build/LICENSE.txt", b"LGPL")
    payload = inner.read_bytes()
    manifest = {
        "version": "test-ffmpeg", "url": "https://github.com/example/ffmpeg.zip",
        "sha256": hashlib.sha256(payload).hexdigest(), "size": len(payload),
        "license": "LGPL-2.1-or-later", "source": "test", "kind": "zip",
        "binary": "ffmpeg.exe", "binary_sha256": hashlib.sha256(binary).hexdigest(),
    }
    monkeypatch.setitem(components.COMPONENTS, "ffmpeg", manifest)
    tmp = Path(tempfile.mkdtemp())
    manager = _manager(tmp)
    package = tmp / "ffmpeg-offline.zip"
    with zipfile.ZipFile(package, "w") as archive:
        archive.writestr("component.json", json.dumps({
            "name": "ffmpeg", "version": "test-ffmpeg", "file": "ffmpeg.zip"}))
        archive.writestr("ffmpeg.zip", payload)
    result = manager.import_package(package)
    assert result["installed"] is True
    assert Path(result["path"]).read_bytes() == binary


def test_component_archive_rejects_traversal_and_version_mismatch(monkeypatch):
    tmp = Path(tempfile.mkdtemp())
    manager = _manager(tmp)
    manifest = {
        "version": "v1", "url": "https://github.com/x/y.exe", "sha256": "0" * 64,
        "size": 1, "license": "test", "source": "test", "kind": "file",
    }
    monkeypatch.setitem(components.COMPONENTS, "yt-dlp", manifest)
    traversal = tmp / "traversal.zip"
    with zipfile.ZipFile(traversal, "w") as archive:
        archive.writestr("../evil.exe", b"x")
        archive.writestr("component.json", json.dumps({
            "name": "yt-dlp", "version": "v1", "file": "payload.exe"}))
    with pytest.raises(ComponentError, match="Unsafe"):
        manager.import_package(traversal)
    version = tmp / "version.zip"
    with zipfile.ZipFile(version, "w") as archive:
        archive.writestr("component.json", json.dumps({
            "name": "yt-dlp", "version": "v2", "file": "payload.exe"}))
        archive.writestr("payload.exe", b"x")
    with pytest.raises(ComponentError, match="version"):
        manager.import_package(version)
