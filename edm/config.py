import filecmp, os, json, shutil, platform
from pathlib import Path

APP_NAME = "EasyDownloadManager"
APP_VERSION = "2.4.4"
NATIVE_HOST_NAME = "com.easydownloadmanager.host"
EXTENSION_ID = "glkfnenjhhebbojbmlilgdelmmndlohn"
CHROME_EXTENSION_ORIGIN = f"chrome-extension://{EXTENSION_ID}/"
SENSITIVE_CONFIG_KEYS = {"proxy_pass"}

def data_dir() -> Path:
    """应用数据目录（跨平台）。"""
    if platform.system() == "Windows":
        base = os.environ.get("APPDATA") or str(Path.home())
        return Path(base) / "EDM"
    if platform.system() == "Darwin":
        return Path.home() / "Library" / "Application Support" / "EDM"
    return Path(os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local" / "share"))) / "EDM"

def temp_dir() -> Path:
    p = data_dir() / "temp"
    p.mkdir(parents=True, exist_ok=True)
    return p

def vault_root() -> Path:
    """隐私空间根目录（随机目录名存放于 meta 中）。"""
    return data_dir()

def extension_dir() -> Path:
    """浏览器扩展源码目录（开发时为仓库 extension/，打包后随资源分发）。"""
    import sys
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / "extension"

def ensure_extension_dir() -> Path:
    """把随程序分发的浏览器扩展复制到稳定的用户目录并返回该目录。

    onefile 打包时扩展位于临时解包目录，浏览器无法直接加载，因此复制一份到
    %APPDATA%/EDM/extension，便于用户“加载已解压的扩展程序”。
    """
    src = extension_dir()
    dst = data_dir() / "extension"
    try:
        if src.exists():
            dst.mkdir(parents=True, exist_ok=True)
            for item in src.rglob("*"):
                if item.is_file():
                    target = dst / item.relative_to(src)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    if not target.exists() or not filecmp.cmp(item, target, shallow=False):
                        shutil.copy2(item, target)
    except Exception:
        pass
    return dst

DEFAULT_SAVE_DIR = str(Path.home() / "Downloads")

CATEGORY_DEFAULTS = [
    {"name": "视频",   "extensions": [".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".webm", ".ts", ".m4v"], "regex": ""},
    {"name": "音频",   "extensions": [".mp3", ".wav", ".flac", ".aac", ".ogg", ".m4a", ".wma"], "regex": ""},
    {"name": "图片",   "extensions": [".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".svg", ".ico"], "regex": ""},
    {"name": "文档",   "extensions": [".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".txt", ".md", ".epub"], "regex": ""},
    {"name": "压缩包", "extensions": [".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz"], "regex": ""},
    {"name": "程序",   "extensions": [".exe", ".msi", ".dmg", ".deb", ".rpm", ".AppImage", ".apk", ".bat", ".cmd", ".ps1"], "regex": ""},
    {"name": "其它",   "extensions": [], "regex": ""},
]

DEFAULT_CONFIG = {
    "save_dir": DEFAULT_SAVE_DIR,
    "default_threads": 8,
    "max_concurrent": 3,
    "global_speed_limit": 0,          # 0 = 不限速，单位 KB/s
    "per_task_speed_limit": 0,
    "clipboard_monitor": True,
    "clipboard_interval": 1.5,
    "category_auto_sort": False,
    "auto_extract_archives": False,   # 下载完成后自动解压 zip/7z/rar
    "auto_extract_delete": False,     # 解压后删除原压缩包
    "category_rules": CATEGORY_DEFAULTS,
    "categories_root": str(Path.home() / "Downloads"),
    # 分类保存目录：分类名 -> 目录。为空时回退到 categories_root/分类名
    "category_save_dirs": {},
    "snapshot_enabled": True,
    "antivirus_scan": False,
    "antivirus_engine": "auto",       # auto / defender / clamav / off
    "default_to_vault": False,
    "proxy": "",                      # http://host:port, https://..., socks5://...
    "proxy_user": "",
    "proxy_pass": "",
    "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36 EDM/2.0",
    "after_all_complete": "none",     # none / shutdown / sleep / hibernate
    "tray_icon_hidden": False,
    "stealth_mode": False,
    "vault_enabled": False,           # 隐私空间入口默认隐藏，可在设置的高级选项中开启
    "vault_entry_mode": "logo",       # 隐私空间入口方式：always / logo / settings
    "vault_entry_hidden": False,      # 是否在左侧导航中隐藏“隐私空间”入口
    "vault_level": "aes128",          # 隐私空间固定使用一种加密方式，不再让用户选择
    "advanced_options_visible": False,
    "sniff_enabled": True,            # 浏览器媒体嗅探默认开启
    "browser_integration_enabled": True,
    "browser_intercept_min_bytes": 1048576,
    "browser_default_mode": "ask",    # ask / edm / browser
    "browser_site_rules": {},
    "browser_type_rules": {},
    "aria2_enabled": True,
    "aria2_path": "",
    "aria2_dht_enabled": True,
    "aria2_pex_enabled": True,
    "aria2_seed_time": 0,
    "retry_max_attempts": 2,
    "media_default_quality": "auto",
    "media_download_subtitles": False,
    "component_dir": "",
    "update_manifest_url": "https://github.com/krait590/EasyDownloadManager/releases/latest/download/update-manifest.json",
    "update_channel": "stable",
    "update_public_key": "",
    "update_auto_check": True,
    "power_schedule_enabled": False,
    "scheduled_start": "",            # HH:MM
    "scheduled_stop": "",
    "downloaded_today": {},
    "predict_enabled": True,
    "theme": "dark",                 # dark / light
    "detail_panel_visible": False,    # 下载页下方详情面板是否展开
    # ---- 设备互联（ADM Link）----
    "link_enabled": True,             # 局域网设备互联总开关
    "link_name": "",                  # 本机显示名（空 = 计算机名）
    "link_port": 42990,               # 互联服务端口（占用自动 +1）
    "link_device_id": "",             # 首次启动生成的 UUID
    "link_fp": "",                    # 设备指纹
    "link_devices": {},               # 已配对设备与每设备策略
}

class Config:
    """轻量配置存储（SQLite KV）。"""
    def __init__(self, db):
        self.db = db
        self._cache = dict(DEFAULT_CONFIG)
        self._load()

    def _load(self):
        rows = self.db.query("SELECT key, value FROM config")
        for row in rows:
            k, v = row["key"], row["value"]
            try:
                parsed = json.loads(v)
            except Exception:
                parsed = v
            if k in SENSITIVE_CONFIG_KEYS and isinstance(parsed, str):
                from .security import is_protected, protect_text, unprotect_text
                if parsed and not is_protected(parsed):
                    self._cache[k] = parsed
                    self.db.execute("INSERT OR REPLACE INTO config(key, value) VALUES(?,?)",
                                    (k, json.dumps(protect_text(parsed))))
                    continue
                try:
                    parsed = unprotect_text(parsed)
                except Exception:
                    parsed = ""
            self._cache[k] = parsed

    def get(self, key, default=None):
        return self._cache.get(key, default if default is not None else DEFAULT_CONFIG.get(key))

    def set(self, key, value):
        self._cache[key] = value
        stored = value
        if key in SENSITIVE_CONFIG_KEYS and isinstance(value, str) and value:
            from .security import protect_text
            stored = protect_text(value)
        self.db.execute("INSERT OR REPLACE INTO config(key, value) VALUES(?,?)",
                        (key, json.dumps(stored, ensure_ascii=False)))

    def save(self):
        for k, v in self._cache.items():
            self.set(k, v)
