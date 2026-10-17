# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置：单文件、无控制台、最小化 Qt 依赖。"""

drop_prefixes = (
    "Qt6WebEngine", "Qt6Qml", "Qt6Quick", "Qt6Charts", "Qt6Multimedia",
    "Qt6Pdf", "Qt6QmlModels", "Qt6QmlWorkerScript", "Qt6QuickControls2",
    "Qt6QuickTemplates2", "Qt6QuickWidgets", "Qt6QuickShapes", "Qt6QuickTest",
    "Qt63D", "Qt6Sql", "Qt6Test", "Qt6Designer", "Qt6Help", "Qt6OpenGL",
    "Qt6OpenGLWidgets", "Qt6Bluetooth", "Qt6Nfc", "Qt6Positioning",
    "Qt6Sensors", "Qt6SensorsQuick", "Qt6SerialPort", "Qt6SerialBus",
    "Qt6Location", "Qt6RemoteObjects", "Qt6Scxml", "Qt6StateMachine",
    "Qt6TextToSpeech", "Qt6WebChannel", "Qt6WebSockets", "Qt6Xml",
    "Qt6XmlPatterns", "Qt6UiTools", "Qt6DBus", "Qt6PrintSupport",
    "Qt6NetworkAuth", "Qt6Network",
)

exclude_mods = [
    "tkinter", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick", "PySide6.QtQml", "PySide6.QtQuick",
    "PySide6.QtQuick3D", "PySide6.QtCharts", "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets", "PySide6.QtPdf", "PySide6.QtPdfWidgets",
    "PySide6.Qt3DCore", "PySide6.Qt3DRender", "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic", "PySide6.Qt3DAnimation", "PySide6.Qt3DExtras",
    "PySide6.QtBluetooth", "PySide6.QtNfc", "PySide6.QtPositioning",
    "PySide6.QtSensors", "PySide6.QtSerialPort", "PySide6.QtSql",
    "PySide6.QtTest", "PySide6.QtDesigner", "PySide6.QtHelp",
    "PySide6.QtOpenGL", "PySide6.QtOpenGLWidgets", "PySide6.QtNetwork",
    "PySide6.QtPrintSupport", "PySide6.QtXml", "PySide6.QtDBus",
    "PySide6.QtUiTools", "PySide6.QtTextToSpeech", "PySide6.QtWebSockets",
    "PySide6.QtWebChannel", "PySide6.QtScxml", "PySide6.QtStateMachine",
    "PySide6.QtRemoteObjects", "PySide6.QtLocation", "PySide6.QtConcurrent",
]

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=[],
    datas=[("extension", "extension")],
    hiddenimports=["cryptography.hazmat.primitives.ciphers.aead",
                   "cryptography.hazmat.primitives.kdf.pbkdf2",
                   "cryptography.hazmat.primitives.hashes"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=exclude_mods,
    noarchive=False,
)

# 裁剪未使用的 Qt6 动态库（只保留 Qt6Core/Gui/Widgets 及必要插件）
kept = []
for dest, src, typ in a.binaries:
    name = dest.rsplit("/", 1)[-1] if "/" in dest else dest
    if name.startswith(drop_prefixes):
        continue
    kept.append((dest, src, typ))
a.binaries = kept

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
