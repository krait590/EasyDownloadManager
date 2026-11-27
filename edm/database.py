import sqlite3, json, os, threading
from pathlib import Path
from typing import Optional, List, Dict, Any
from .config import data_dir

class DatabaseError(Exception):
    """数据库不可用（只读/损坏等）时抛出的可读异常。"""


def _safe_json(value, default):
    if not value:
        return default
    try:
        parsed = json.loads(value)
    except Exception:
        return default
    return parsed if isinstance(parsed, type(default)) else default

SCHEMA = """
CREATE TABLE IF NOT EXISTS config (
    key TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    url TEXT, filename TEXT, save_path TEXT,
    threads INTEGER, speed_limit INTEGER,
    referer TEXT, cookie TEXT, user_agent TEXT,
    proxy TEXT, proxy_user TEXT, proxy_pass TEXT,
    expected_hash TEXT, to_vault INTEGER, vault_level TEXT,
    antivirus INTEGER, media_quality TEXT, mirror_depth INTEGER,
    note TEXT, schedule_start TEXT, schedule_stop TEXT, priority INTEGER,
    status TEXT, total_size INTEGER, downloaded INTEGER,
    speed REAL, eta REAL, threads_info TEXT, error TEXT,
    created_at REAL, started_at REAL, finished_at REAL,
    response_headers TEXT, snapshot_id INTEGER, task_type TEXT, extra TEXT,
    stealth INTEGER DEFAULT 0,
    engine TEXT DEFAULT 'auto',
    source TEXT DEFAULT 'app',
    secrets TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT, url TEXT, filename TEXT, save_path TEXT,
    total_size INTEGER, downloaded_at REAL, duration REAL,
    response_headers TEXT, sha256 TEXT, md5 TEXT,
    threads INTEGER, note TEXT, source TEXT, extra TEXT
);
CREATE TABLE IF NOT EXISTS vault_index (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    original_name TEXT, enc_name TEXT, size INTEGER,
    level TEXT, created_at REAL, note TEXT, category TEXT
);
CREATE TABLE IF NOT EXISTS chains (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT, trigger TEXT, conditions TEXT, actions TEXT,
    enabled INTEGER DEFAULT 1, created_at REAL
);
CREATE TABLE IF NOT EXISTS errors_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    url TEXT, filename TEXT, error TEXT, status_code INTEGER,
    occurred_at REAL, suggestion TEXT
);
CREATE TABLE IF NOT EXISTS stats_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL, total_speed REAL, active_connections INTEGER
);
CREATE TABLE IF NOT EXISTS download_patterns (
    host TEXT PRIMARY KEY,
    count INTEGER, last_seen REAL,
    hours TEXT, ext TEXT, avg_size INTEGER, avg_speed REAL
);
"""

class Database:
    """SQLite 存储层。所有写操作串行化，GUI 与引擎共用。"""
    def __init__(self, path: Optional[Path] = None):
        self.path = Path(path) if path else data_dir() / "config.db"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        try:
            self.conn.executescript(SCHEMA)
            self.conn.commit()
            self._migrate()
        except sqlite3.OperationalError as exc:
            msg = str(exc).lower()
            if "readonly" in msg or "read-only" in msg:
                raise DatabaseError(
                    f"数据库不可写（{self.path}）：{exc}\n请检查该文件/目录权限，或先关闭占用它的程序后重试。"
                ) from exc
            raise

    def _migrate(self):
        """通过 PRAGMA user_version 做增量迁移，并把旧敏感字段迁出明文列。"""
        current = int((self.query_one("PRAGMA user_version") or {}).get("user_version", 0))
        vault_cols = {r["name"] for r in self.query("PRAGMA table_info(vault_index)")}
        if "category" not in vault_cols:
            self.execute("ALTER TABLE vault_index ADD COLUMN category TEXT")
        task_cols = {r["name"] for r in self.query("PRAGMA table_info(tasks)")}
        additions = {
            "stealth": "INTEGER DEFAULT 0",
            "engine": "TEXT DEFAULT 'auto'",
            "source": "TEXT DEFAULT 'app'",
            "secrets": "TEXT DEFAULT ''",
        }
        for name, declaration in additions.items():
            if name not in task_cols:
                self.execute(f"ALTER TABLE tasks ADD COLUMN {name} {declaration}")
        if current < 3:
            self._migrate_sensitive_tasks()
            self.execute("DELETE FROM config WHERE key='sniff_port'")
            self.execute("PRAGMA user_version=3")

    def _migrate_sensitive_tasks(self):
        from . import security
        rows = self.query("SELECT id,cookie,proxy_pass,extra,secrets FROM tasks")
        for row in rows:
            try:
                payload = security.unprotect_json(row.get("secrets") or "")
            except Exception:
                payload = {}
            try:
                extra = json.loads(row.get("extra") or "{}")
            except Exception:
                extra = {}
            headers = extra.pop("request_headers", {})
            if row.get("cookie"):
                payload["cookie"] = row["cookie"]
            if row.get("proxy_pass"):
                payload["proxy_pass"] = row["proxy_pass"]
            if headers:
                payload["request_headers"] = headers
            token = security.protect_json(payload) if payload else row.get("secrets") or ""
            if token or row.get("cookie") or row.get("proxy_pass") or headers:
                self.execute("UPDATE tasks SET cookie='',proxy_pass='',secrets=?,extra=? WHERE id=?",
                             (token, json.dumps(extra, ensure_ascii=False), row["id"]))

    def execute(self, sql, params=()):
        with self._lock:
            cur = self.conn.execute(sql, params)
            self.conn.commit()
            return cur

    def query(self, sql, params=()):
        with self._lock:
            cur = self.conn.execute(sql, params)
            return [dict(r) for r in cur.fetchall()]

    def query_one(self, sql, params=()):
        with self._lock:
            cur = self.conn.execute(sql, params)
            row = cur.fetchone()
            return dict(row) if row else None

    # ---------- tasks ----------
    def save_task(self, t: Dict[str, Any]):
        from . import security
        def j(v):
            return json.dumps(v, ensure_ascii=False, default=str) if v else ""

        extra = dict(t.get("extra") or {})
        request_headers = extra.pop("request_headers", {})
        extra.pop("browser_request_headers", None)
        extra.pop("vault_sink", None)
        payload = {
            "cookie": t.get("cookie", ""),
            "proxy_pass": t.get("proxy_pass", ""),
            "request_headers": request_headers,
        }
        if not any(payload.values()):
            token = ""
        else:
            token = security.protect_json(payload)
        self.execute(
            """INSERT OR REPLACE INTO tasks(
               id,url,filename,save_path,threads,speed_limit,referer,cookie,user_agent,
               proxy,proxy_user,proxy_pass,expected_hash,to_vault,vault_level,antivirus,
               media_quality,mirror_depth,note,schedule_start,schedule_stop,priority,
               status,total_size,downloaded,speed,eta,threads_info,error,created_at,
               started_at,finished_at,response_headers,snapshot_id,task_type,extra,stealth,
               engine,source,secrets)
               VALUES(
               :id,:url,:filename,:save_path,:threads,:speed_limit,:referer,:cookie,:user_agent,
               :proxy,:proxy_user,:proxy_pass,:expected_hash,:to_vault,:vault_level,:antivirus,
               :media_quality,:mirror_depth,:note,:schedule_start,:schedule_stop,:priority,
               :status,:total_size,:downloaded,:speed,:eta,:threads_info,:error,:created_at,
               :started_at,:finished_at,:response_headers,:snapshot_id,:task_type,:extra,:stealth,
               :engine,:source,:secrets)""",
            {"id": t["id"], "url": t.get("url",""), "filename": t.get("filename",""),
             "save_path": t.get("save_path",""), "threads": int(t.get("threads") or 8),
             "speed_limit": int(t.get("speed_limit") or 0), "referer": t.get("referer",""),
             "cookie": "", "user_agent": t.get("user_agent",""),
             "proxy": t.get("proxy",""), "proxy_user": t.get("proxy_user",""),
             "proxy_pass": "", "expected_hash": t.get("expected_hash",""),
             "to_vault": 1 if t.get("to_vault") else 0, "vault_level": t.get("vault_level","aes128"),
             "antivirus": 1 if t.get("antivirus") else 0, "media_quality": t.get("media_quality","auto"),
             "mirror_depth": int(t.get("mirror_depth") or 2), "note": t.get("note",""),
             "schedule_start": t.get("schedule_start",""), "schedule_stop": t.get("schedule_stop",""),
             "priority": int(t.get("priority") or 0), "status": t.get("status","queued"),
             "total_size": int(t.get("total_size") or 0), "downloaded": int(t.get("downloaded") or 0),
             "speed": float(t.get("speed") or 0), "eta": float(t.get("eta") or 0),
             "threads_info": j(t.get("threads_info")), "error": t.get("error",""),
             "created_at": float(t.get("created_at") or 0), "started_at": t.get("started_at"),
             "finished_at": t.get("finished_at"), "response_headers": j(t.get("response_headers")),
             "snapshot_id": t.get("snapshot_id"), "task_type": t.get("task_type","file"),
             "extra": j(extra), "stealth": 1 if t.get("stealth") else 0,
             "engine": t.get("engine", "auto"), "source": t.get("source", "app"),
             "secrets": token})

    def load_tasks(self, include_deleted=False) -> List[Dict[str, Any]]:
        rows = self.query("SELECT * FROM tasks ORDER BY created_at DESC")
        return [self._task_from_row(r) for r in rows]

    def get_task(self, task_id: str) -> Optional[Dict[str, Any]]:
        r = self.query_one("SELECT * FROM tasks WHERE id=?", (task_id,))
        if not r: return None
        return self._task_from_row(r)

    @staticmethod
    def _task_from_row(r: Dict[str, Any]) -> Dict[str, Any]:
        from . import security
        r = dict(r)
        r["to_vault"] = bool(r["to_vault"])
        r["antivirus"] = bool(r["antivirus"])
        r["stealth"] = bool(r["stealth"])
        r["threads_info"] = _safe_json(r["threads_info"], [])
        r["response_headers"] = _safe_json(r["response_headers"], {})
        extra = _safe_json(r["extra"], {})
        try:
            payload = security.unprotect_json(r.get("secrets") or "")
        except Exception:
            payload = {}
        if payload.get("cookie"):
            r["cookie"] = payload["cookie"]
        if payload.get("proxy_pass"):
            r["proxy_pass"] = payload["proxy_pass"]
        if payload.get("request_headers"):
            extra["request_headers"] = payload["request_headers"]
        r["extra"] = extra or {}
        r.pop("secrets", None)
        r["engine"] = r.get("engine") or "auto"
        r["source"] = r.get("source") or "app"
        return r

    def delete_task(self, task_id: str):
        self.execute("DELETE FROM tasks WHERE id=?", (task_id,))

    # ---------- snapshots ----------
    def add_snapshot(self, s: Dict[str, Any]) -> int:
        cur = self.execute(
            """INSERT INTO snapshots(task_id,url,filename,save_path,total_size,downloaded_at,duration,
               response_headers,sha256,md5,threads,note,source,extra) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (s.get("task_id"), s.get("url",""), s.get("filename",""), s.get("save_path",""),
             int(s.get("total_size") or 0), float(s.get("downloaded_at") or 0), float(s.get("duration") or 0),
             json.dumps(s.get("response_headers") or {}, ensure_ascii=False), s.get("sha256",""),
             s.get("md5",""), int(s.get("threads") or 1), s.get("note",""), s.get("source","completed"),
             json.dumps(s.get("extra") or {}, ensure_ascii=False)))
        return cur.lastrowid

    def list_snapshots(self, source: Optional[str] = None) -> List[Dict[str, Any]]:
        if source:
            rows = self.query("SELECT * FROM snapshots WHERE source=? ORDER BY downloaded_at DESC", (source,))
        else:
            rows = self.query("SELECT * FROM snapshots ORDER BY downloaded_at DESC")
        for r in rows:
            r["response_headers"] = json.loads(r["response_headers"]) if r["response_headers"] else {}
            r["extra"] = json.loads(r["extra"]) if r["extra"] else {}
        return rows

    def delete_snapshot(self, sid: int):
        self.execute("DELETE FROM snapshots WHERE id=?", (sid,))

    def get_snapshot(self, sid: int) -> Optional[Dict[str, Any]]:
        r = self.query_one("SELECT * FROM snapshots WHERE id=?", (sid,))
        if not r: return None
        r["response_headers"] = json.loads(r["response_headers"]) if r["response_headers"] else {}
        r["extra"] = json.loads(r["extra"]) if r["extra"] else {}
        return r

    # ---------- vault ----------
    def add_vault_entry(self, e: Dict[str, Any]) -> int:
        cur = self.execute(
            "INSERT INTO vault_index(original_name,enc_name,size,level,created_at,note,category) VALUES(?,?,?,?,?,?,?)",
            (e["original_name"], e["enc_name"], int(e["size"]), e["level"],
             float(e.get("created_at") or 0), e.get("note", ""), e.get("category", "")))
        return cur.lastrowid

    def list_vault_entries(self) -> List[Dict[str, Any]]:
        return self.query("SELECT * FROM vault_index ORDER BY created_at DESC")

    def get_vault_entry(self, eid: int) -> Optional[Dict[str, Any]]:
        return self.query_one("SELECT * FROM vault_index WHERE id=?", (eid,))

    def delete_vault_entry(self, eid: int):
        self.execute("DELETE FROM vault_index WHERE id=?", (eid,))

    def clear_vault_entries(self):
        self.execute("DELETE FROM vault_index")

    # ---------- chains ----------
    def save_chain(self, c: Dict[str, Any]) -> int:
        if c.get("id"):
            self.execute("UPDATE chains SET name=?,trigger=?,conditions=?,actions=?,enabled=? WHERE id=?",
                         (c["name"], c["trigger"], json.dumps(c.get("conditions") or [], ensure_ascii=False),
                          json.dumps(c.get("actions") or [], ensure_ascii=False), 1 if c.get("enabled", True) else 0, c["id"]))
            return c["id"]
        cur = self.execute(
            "INSERT INTO chains(name,trigger,conditions,actions,enabled,created_at) VALUES(?,?,?,?,?,?)",
            (c["name"], c["trigger"], json.dumps(c.get("conditions") or [], ensure_ascii=False),
             json.dumps(c.get("actions") or [], ensure_ascii=False), 1 if c.get("enabled", True) else 0, __import__("time").time()))
        return cur.lastrowid

    def list_chains(self) -> List[Dict[str, Any]]:
        rows = self.query("SELECT * FROM chains ORDER BY id")
        for r in rows:
            r["conditions"] = json.loads(r["conditions"]) if r["conditions"] else []
            r["actions"] = json.loads(r["actions"]) if r["actions"] else []
            r["enabled"] = bool(r["enabled"])
        return rows

    def get_chain(self, cid: int) -> Optional[Dict[str, Any]]:
        r = self.query_one("SELECT * FROM chains WHERE id=?", (cid,))
        if not r: return None
        r["conditions"] = json.loads(r["conditions"]) if r["conditions"] else []
        r["actions"] = json.loads(r["actions"]) if r["actions"] else []
        r["enabled"] = bool(r["enabled"])
        return r

    def delete_chain(self, cid: int):
        self.execute("DELETE FROM chains WHERE id=?", (cid,))

    # ---------- errors / stats / patterns ----------
    def add_error(self, url, filename, error, status_code, suggestion):
        self.execute("INSERT INTO errors_log(url,filename,error,status_code,occurred_at,suggestion) VALUES(?,?,?,?,?,?)",
                     (url, filename, error[:500], status_code or 0, __import__("time").time(), suggestion or ""))

    def list_errors(self, limit=100) -> List[Dict[str, Any]]:
        return self.query("SELECT * FROM errors_log ORDER BY occurred_at DESC LIMIT ?", (limit,))

    def clear_errors(self):
        self.execute("DELETE FROM errors_log")

    def add_stats_point(self, ts, speed, conns):
        self.execute("INSERT INTO stats_history(ts,total_speed,active_connections) VALUES(?,?,?)", (ts, speed, conns))
        self.execute("DELETE FROM stats_history WHERE id NOT IN (SELECT id FROM stats_history ORDER BY id DESC LIMIT 7200)")

    def get_stats(self, since=None) -> List[Dict[str, Any]]:
        if since:
            return self.query("SELECT * FROM stats_history WHERE ts>=? ORDER BY id", (since,))
        return self.query("SELECT * FROM stats_history ORDER BY id DESC LIMIT 7200")

    def record_pattern(self, host, ext, size, speed):
        r = self.query_one("SELECT * FROM download_patterns WHERE host=?", (host,))
        import time
        now = time.time(); hour = int(time.strftime("%H", time.localtime(now)))
        if r:
            hours = json.loads(r["hours"]) if r["hours"] else {}
            hours[str(hour)] = hours.get(str(hour), 0) + 1
            exts = json.loads(r["ext"]) if r["ext"] else {}
            if ext: exts[ext] = exts.get(ext, 0) + 1
            self.execute("UPDATE download_patterns SET count=?,last_seen=?,hours=?,ext=?,avg_size=?,avg_speed=? WHERE host=?",
                         (r["count"]+1, now, json.dumps(hours), json.dumps(exts),
                          (r["avg_size"]*r["count"]+size)//(r["count"]+1) if size else r["avg_size"],
                          (r["avg_speed"]*r["count"]+speed)//(r["count"]+1) if speed else r["avg_speed"], host))
        else:
            hours = {str(hour): 1}; exts = {ext: 1} if ext else {}
            self.execute("INSERT INTO download_patterns(host,count,last_seen,hours,ext,avg_size,avg_speed) VALUES(?,?,?,?,?,?,?)",
                         (host, 1, now, json.dumps(hours), json.dumps(exts), size or 0, speed or 0))

    def get_pattern(self, host) -> Optional[Dict[str, Any]]:
        r = self.query_one("SELECT * FROM download_patterns WHERE host=?", (host,))
        if r:
            r["hours"] = json.loads(r["hours"]) if r["hours"] else {}
            r["ext"] = json.loads(r["ext"]) if r["ext"] else {}
        return r
