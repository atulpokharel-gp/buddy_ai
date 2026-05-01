"""SQLite memory store — long-term structured memory."""
from __future__ import annotations
import json
import time
from typing import Any
import aiosqlite

from backend.config import get_settings


SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    metadata TEXT,
    ts REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id);

CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    title TEXT,
    created_at REAL,
    updated_at REAL
);

CREATE TABLE IF NOT EXISTS workflows (
    id TEXT PRIMARY KEY,
    name TEXT,
    description TEXT,
    apps_used TEXT,
    websites TEXT,
    files_used TEXT,
    steps TEXT,
    approval_points TEXT,
    created_at REAL,
    updated_at REAL,
    status TEXT DEFAULT 'recorded'
);

CREATE TABLE IF NOT EXISTS app_usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    app_name TEXT,
    window_title TEXT,
    pid INTEGER,
    started REAL,
    ended REAL
);
CREATE INDEX IF NOT EXISTS idx_app_usage_app ON app_usage(app_name);

CREATE TABLE IF NOT EXISTS terminal_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project TEXT,
    cwd TEXT,
    command TEXT,
    exit_code INTEGER,
    stdout_summary TEXT,
    stderr_summary TEXT,
    success INTEGER,
    notes TEXT,
    ts REAL
);

CREATE TABLE IF NOT EXISTS user_preferences (
    key TEXT PRIMARY KEY,
    value TEXT,
    updated_at REAL
);

CREATE TABLE IF NOT EXISTS file_metadata (
    path TEXT PRIMARY KEY,
    size INTEGER,
    sha256 TEXT,
    last_seen REAL,
    metadata TEXT
);

CREATE TABLE IF NOT EXISTS error_solutions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    error_signature TEXT,
    solution TEXT,
    project TEXT,
    success_count INTEGER DEFAULT 0,
    ts REAL
);

CREATE TABLE IF NOT EXISTS improvement_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    file_path TEXT,
    issue TEXT,
    proposed_patch TEXT,
    backup_path TEXT,
    status TEXT,
    ts REAL,
    applied_at REAL,
    rejected_at REAL,
    rolled_back_at REAL
);

CREATE TABLE IF NOT EXISTS trusted_devices (
    device_id TEXT PRIMARY KEY,
    name TEXT,
    type TEXT,
    connection TEXT,
    trusted INTEGER DEFAULT 1,
    permissions TEXT,
    capabilities TEXT,
    address TEXT,
    last_seen REAL,
    created_at REAL
);

CREATE TABLE IF NOT EXISTS file_transfers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    direction TEXT,
    device_id TEXT,
    filename TEXT,
    size INTEGER,
    sha256 TEXT,
    status TEXT,
    ts REAL
);
"""


class SQLiteMemory:
    def __init__(self) -> None:
        self.settings = get_settings()
        self._db: aiosqlite.Connection | None = None

    async def start(self) -> None:
        self._db = await aiosqlite.connect(str(self.settings.db_path))
        self._db.row_factory = aiosqlite.Row
        await self._db.executescript(SCHEMA)
        await self._db.commit()

    async def stop(self) -> None:
        if self._db:
            await self._db.close()
            self._db = None

    @property
    def db(self) -> aiosqlite.Connection:
        if not self._db:
            raise RuntimeError("SQLiteMemory not started")
        return self._db

    # ---- messages ----
    async def save_message(self, session_id: str, role: str, content: str, metadata: dict | None = None) -> int:
        meta = json.dumps(metadata) if metadata else None
        ts = time.time()
        cur = await self.db.execute(
            "INSERT INTO messages(session_id, role, content, metadata, ts) VALUES (?,?,?,?,?)",
            (session_id, role, content, meta, ts),
        )
        await self.db.execute(
            "INSERT OR REPLACE INTO sessions(id, title, created_at, updated_at) "
            "VALUES (?, COALESCE((SELECT title FROM sessions WHERE id=?), ?), "
            "COALESCE((SELECT created_at FROM sessions WHERE id=?), ?), ?)",
            (session_id, session_id, "Conversation", session_id, ts, ts),
        )
        await self.db.commit()
        return cur.lastrowid or 0

    async def get_messages(self, session_id: str, limit: int = 200) -> list[dict]:
        cur = await self.db.execute(
            "SELECT * FROM messages WHERE session_id=? ORDER BY ts ASC LIMIT ?",
            (session_id, limit),
        )
        rows = await cur.fetchall()
        return [dict(r) for r in rows]

    async def list_sessions(self) -> list[dict]:
        cur = await self.db.execute("SELECT * FROM sessions ORDER BY updated_at DESC LIMIT 100")
        return [dict(r) for r in await cur.fetchall()]

    async def update_session_title(self, session_id: str, title: str) -> None:
        await self.db.execute("UPDATE sessions SET title=?, updated_at=? WHERE id=?", (title, time.time(), session_id))
        await self.db.commit()

    # ---- workflows ----
    async def save_workflow(self, wf: dict[str, Any]) -> str:
        wf_id = wf["id"]
        ts = time.time()
        await self.db.execute(
            "INSERT OR REPLACE INTO workflows(id, name, description, apps_used, websites, "
            "files_used, steps, approval_points, created_at, updated_at, status) "
            "VALUES (?,?,?,?,?,?,?,?,COALESCE((SELECT created_at FROM workflows WHERE id=?), ?),?,?)",
            (
                wf_id, wf.get("name", ""), wf.get("description", ""),
                json.dumps(wf.get("apps_used", [])),
                json.dumps(wf.get("websites", [])),
                json.dumps(wf.get("files_used", [])),
                json.dumps(wf.get("steps", [])),
                json.dumps(wf.get("approval_points", [])),
                wf_id, ts, ts, wf.get("status", "recorded"),
            ),
        )
        await self.db.commit()
        return wf_id

    async def list_workflows(self) -> list[dict]:
        cur = await self.db.execute("SELECT * FROM workflows ORDER BY updated_at DESC")
        out = []
        for r in await cur.fetchall():
            d = dict(r)
            for k in ("apps_used", "websites", "files_used", "steps", "approval_points"):
                if d.get(k):
                    try:
                        d[k] = json.loads(d[k])
                    except Exception:
                        pass
            out.append(d)
        return out

    async def get_workflow(self, wf_id: str) -> dict | None:
        cur = await self.db.execute("SELECT * FROM workflows WHERE id=?", (wf_id,))
        row = await cur.fetchone()
        if not row:
            return None
        d = dict(row)
        for k in ("apps_used", "websites", "files_used", "steps", "approval_points"):
            if d.get(k):
                try:
                    d[k] = json.loads(d[k])
                except Exception:
                    pass
        return d

    async def delete_workflow(self, wf_id: str) -> None:
        await self.db.execute("DELETE FROM workflows WHERE id=?", (wf_id,))
        await self.db.commit()

    # ---- terminal ----
    async def log_terminal(self, **kwargs: Any) -> int:
        kwargs.setdefault("ts", time.time())
        cols = ",".join(kwargs.keys())
        ph = ",".join("?" * len(kwargs))
        cur = await self.db.execute(f"INSERT INTO terminal_history({cols}) VALUES ({ph})", tuple(kwargs.values()))
        await self.db.commit()
        return cur.lastrowid or 0

    async def list_terminal(self, project: str | None = None, limit: int = 100) -> list[dict]:
        if project:
            cur = await self.db.execute(
                "SELECT * FROM terminal_history WHERE project=? ORDER BY ts DESC LIMIT ?", (project, limit)
            )
        else:
            cur = await self.db.execute(
                "SELECT * FROM terminal_history ORDER BY ts DESC LIMIT ?", (limit,)
            )
        return [dict(r) for r in await cur.fetchall()]

    # ---- preferences ----
    async def set_pref(self, key: str, value: Any) -> None:
        await self.db.execute(
            "INSERT OR REPLACE INTO user_preferences(key, value, updated_at) VALUES(?,?,?)",
            (key, json.dumps(value), time.time()),
        )
        await self.db.commit()

    async def get_pref(self, key: str, default: Any = None) -> Any:
        cur = await self.db.execute("SELECT value FROM user_preferences WHERE key=?", (key,))
        row = await cur.fetchone()
        if not row:
            return default
        try:
            return json.loads(row["value"])
        except Exception:
            return default

    # ---- improvement log ----
    async def log_improvement(self, file_path: str, issue: str, proposed_patch: str, backup_path: str | None = None) -> int:
        cur = await self.db.execute(
            "INSERT INTO improvement_log(file_path, issue, proposed_patch, backup_path, status, ts) "
            "VALUES(?,?,?,?,'pending',?)",
            (file_path, issue, proposed_patch, backup_path, time.time()),
        )
        await self.db.commit()
        return cur.lastrowid or 0

    async def update_improvement(self, imp_id: int, **kwargs: Any) -> None:
        cols = ",".join(f"{k}=?" for k in kwargs)
        await self.db.execute(f"UPDATE improvement_log SET {cols} WHERE id=?", (*kwargs.values(), imp_id))
        await self.db.commit()

    async def list_improvements(self, limit: int = 50) -> list[dict]:
        cur = await self.db.execute("SELECT * FROM improvement_log ORDER BY ts DESC LIMIT ?", (limit,))
        return [dict(r) for r in await cur.fetchall()]

    # ---- trusted devices ----
    async def upsert_device(self, device: dict[str, Any]) -> None:
        await self.db.execute(
            "INSERT OR REPLACE INTO trusted_devices(device_id, name, type, connection, trusted, "
            "permissions, capabilities, address, last_seen, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,COALESCE((SELECT created_at FROM trusted_devices WHERE device_id=?),?))",
            (
                device["device_id"], device.get("name", ""), device.get("type", ""),
                device.get("connection", ""), int(device.get("trusted", True)),
                json.dumps(device.get("permissions", [])),
                json.dumps(device.get("capabilities", [])),
                device.get("address", ""),
                device.get("last_seen", time.time()),
                device["device_id"], device.get("created_at", time.time()),
            ),
        )
        await self.db.commit()

    async def list_devices(self) -> list[dict]:
        cur = await self.db.execute("SELECT * FROM trusted_devices ORDER BY last_seen DESC")
        out = []
        for r in await cur.fetchall():
            d = dict(r)
            for k in ("permissions", "capabilities"):
                if d.get(k):
                    try:
                        d[k] = json.loads(d[k])
                    except Exception:
                        pass
            out.append(d)
        return out

    async def delete_device(self, device_id: str) -> None:
        await self.db.execute("DELETE FROM trusted_devices WHERE device_id=?", (device_id,))
        await self.db.commit()

    async def log_transfer(self, **kwargs: Any) -> int:
        kwargs.setdefault("ts", time.time())
        cols = ",".join(kwargs.keys())
        ph = ",".join("?" * len(kwargs))
        cur = await self.db.execute(f"INSERT INTO file_transfers({cols}) VALUES ({ph})", tuple(kwargs.values()))
        await self.db.commit()
        return cur.lastrowid or 0

    async def list_transfers(self, limit: int = 50) -> list[dict]:
        cur = await self.db.execute("SELECT * FROM file_transfers ORDER BY ts DESC LIMIT ?", (limit,))
        return [dict(r) for r in await cur.fetchall()]


_memory: SQLiteMemory | None = None


def get_sqlite_memory() -> SQLiteMemory:
    global _memory
    if _memory is None:
        _memory = SQLiteMemory()
    return _memory
