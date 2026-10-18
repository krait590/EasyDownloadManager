# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置：单文件、无控制台，内嵌 Web 前端构建产物。"""

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=[],
    datas=[("edm/ui/dist", "edm/ui/dist"),
           ("extension", "extension")],
    hiddenimports=["cryptography.hazmat.primitives.ciphers.aead",
                   "cryptography.hazmat.primitives.kdf.pbkdf2",
                   "cryptography.hazmat.primitives.hashes",
                   "webview", "pystray", "PIL"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="EasyDownloadManager",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon="assets/app.ico",
    version="assets/version_info.txt",
)
