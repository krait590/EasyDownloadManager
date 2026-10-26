# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller onedir build with the bundled Windows x64 aria2 engine."""

from pathlib import Path

datas = [
    ("edm/ui/dist", "edm/ui/dist"),
    ("extension", "extension"),
    ("assets/app.ico", "assets"),
    ("vendor/aria2/COPYING", "vendor/aria2"),
    ("vendor/aria2/LICENSE.OpenSSL", "vendor/aria2"),
    ("vendor/aria2/AUTHORS", "vendor/aria2"),
]
_public_key = Path("assets/update_public_key.txt")
if _public_key.is_file():
    datas.append((str(_public_key), "assets"))

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=[
        ("vendor/aria2/aria2c.exe", "vendor/aria2"),
    ],
    datas=datas,
    hiddenimports=[
        "cryptography.hazmat.primitives.ciphers.aead",
        "cryptography.hazmat.primitives.kdf.pbkdf2",
        "cryptography.hazmat.primitives.hashes",
        "cryptography.hazmat.primitives.asymmetric.ed25519",
        "cryptography.hazmat.primitives.serialization",
        "webview", "webview.platforms.edgechromium",
        "pystray", "pystray._win32", "PIL.Image",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "numpy", "tkinter", "Tkinter", "_tkinter", "tcl", "tk",
        "gevent", "yaml", "setuptools", "pkg_resources", "pytest", "unittest",
        "pydoc_data", "test", "PIL.ImageTk", "PIL.ImageQt", "PIL.ImageShow",
        "PIL.ImageDraw", "PIL.ImageFont",
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="EasyDownloadManager",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon="assets/app.ico",
    version="assets/version_info.txt",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="EasyDownloadManager",
)
