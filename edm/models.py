from dataclasses import dataclass, field, asdict
from typing import Optional, List, Dict, Any
from enum import Enum
import time, uuid

class TaskStatus(str, Enum):
    QUEUED = "queued"        # 排队等待
    RUNNING = "running"      # 下载中
    PAUSED = "paused"        # 已暂停
    COMPLETED = "completed"  # 已完成
    FAILED = "failed"        # 失败
    CANCELLED = "cancelled"  # 已取消/删除
    MIRRORING = "mirroring"  # 整站镜像中
    SCRAPING = "scraping"    # 站点解析中

class VaultLevel(str, Enum):
    XOR = "xor"              # 快速
    AES128 = "aes128"        # 标准
    AES256 = "aes256"        # 高强度

STATUS_LABELS = {
    TaskStatus.QUEUED: "排队中",
    TaskStatus.RUNNING: "下载中",
    TaskStatus.PAUSED: "已暂停",
    TaskStatus.COMPLETED: "已完成",
    TaskStatus.FAILED: "失败",
    TaskStatus.CANCELLED: "已取消",
    TaskStatus.MIRRORING: "镜像抓取",
    TaskStatus.SCRAPING: "解析中",
}

def _now():
    return time.time()

@dataclass
class DownloadTask:
    """一个下载任务。"""
    url: str
    filename: Optional[str] = None
    save_path: Optional[str] = None
    threads: int = 8
    speed_limit: int = 0              # KB/s, 0=不限
    referer: str = ""
    cookie: str = ""
    user_agent: str = ""
    proxy: str = ""
    proxy_user: str = ""
    proxy_pass: str = ""
    expected_hash: str = ""           # sha256:xxx 或 md5:xxx
    to_vault: bool = False
    vault_level: str = "aes128"
    antivirus: bool = False
    media_quality: str = "auto"       # auto/1080p/720p/audio
    mirror_depth: int = 2
    note: str = ""
    engine: str = "auto"              # auto / aria2 / internal
    source: str = "app"               # app / browser / extension / drop
    schedule_start: str = ""          # "YYYY-MM-DD HH:MM" 或空
    schedule_stop: str = ""
    priority: int = 0
    # ---- 运行时字段 ----
    id: Optional[str] = None
    status: str = TaskStatus.QUEUED.value
    total_size: int = 0
    downloaded: int = 0
    speed: float = 0.0
    eta: float = 0.0
    threads_info: List[Dict[str, Any]] = field(default_factory=list)
    error: str = ""
    created_at: float = field(default_factory=_now)
    started_at: Optional[float] = None
    finished_at: Optional[float] = None
    response_headers: Dict[str, str] = field(default_factory=dict)
    snapshot_id: Optional[int] = None
    task_type: str = "file"           # file / hls / mirror / scrape / ytdlp / bt
    extra: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "DownloadTask":
        d = dict(d)
        d["status"] = d.get("status", TaskStatus.QUEUED.value)
        d["threads_info"] = d.get("threads_info") or []
        d["response_headers"] = d.get("response_headers") or {}
        d["extra"] = d.get("extra") or {}
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})

    @property
    def percent(self) -> float:
        if self.total_size <= 0:
            return 0.0
        return min(100.0, self.downloaded * 100.0 / self.total_size)

    @property
    def is_finished(self) -> bool:
        return self.status in (TaskStatus.COMPLETED.value, TaskStatus.FAILED.value, TaskStatus.CANCELLED.value)

@dataclass
class Snapshot:
    """任务完成快照（回收站/历史回溯）。"""
    id: Optional[int] = None
    task_id: Optional[str] = None
    url: str = ""
    filename: str = ""
    save_path: str = ""
    total_size: int = 0
    downloaded_at: float = 0.0
    duration: float = 0.0
    response_headers: Dict[str, str] = field(default_factory=dict)
    sha256: str = ""
    md5: str = ""
    threads: int = 1
    note: str = ""
    source: str = "completed"         # completed / deleted
    extra: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Snapshot":
        d = dict(d)
        d["response_headers"] = d.get("response_headers") or {}
        d["extra"] = d.get("extra") or {}
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})

@dataclass
class VaultEntry:
    id: Optional[int] = None
    original_name: str = ""
    enc_name: str = ""
    size: int = 0
    level: str = VaultLevel.AES128.value
    created_at: float = 0.0
    note: str = ""
    category: str = ""

@dataclass
class ActionChain:
    """动作链（.edmchain）。"""
    name: str = "新动作链"
    trigger: str = "download_complete"
    conditions: List[Dict[str, Any]] = field(default_factory=list)
    actions: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"version": "2.0", "name": self.name, "trigger": self.trigger,
                "conditions": self.conditions, "actions": self.actions}

    @classmethod
    def from_dict(cls, d: dict) -> "ActionChain":
        return cls(name=d.get("name", "未命名"), trigger=d.get("trigger", "download_complete"),
                   conditions=d.get("conditions") or [], actions=d.get("actions") or [])
