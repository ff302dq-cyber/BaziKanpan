"""看过的盘存下来，方便引用合并转发继续追问。"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path


class ReadingStore:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._db.executescript(
                """
                CREATE TABLE IF NOT EXISTS readings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    result_msg_id TEXT,
                    user_id TEXT, group_id TEXT, user_name TEXT,
                    school TEXT, pillars TEXT, gender TEXT,
                    source TEXT, facts TEXT, question TEXT, answer TEXT,
                    history TEXT DEFAULT '[]',
                    created_at INTEGER
                );
                CREATE INDEX IF NOT EXISTS idx_result ON readings(result_msg_id);
                """
            )
            self._db.commit()

    def add(self, **row) -> int:
        row.setdefault("created_at", int(time.time()))
        keys = ",".join(row)
        marks = ",".join("?" for _ in row)
        with self._lock:
            cur = self._db.execute(f"INSERT INTO readings({keys}) VALUES({marks})", tuple(row.values()))
            self._db.commit()
            return int(cur.lastrowid)

    def link_message(self, rid: int, msg_id: str) -> None:
        with self._lock:
            self._db.execute("UPDATE readings SET result_msg_id=? WHERE id=?", (msg_id, rid))
            self._db.commit()

    def by_message(self, msg_id: str) -> dict | None:
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM readings WHERE result_msg_id=? ORDER BY id DESC LIMIT 1", (msg_id,)
            ).fetchone()
        return dict(row) if row else None

    def append_history(self, rid: int, q: str, a: str) -> None:
        with self._lock:
            row = self._db.execute("SELECT history FROM readings WHERE id=?", (rid,)).fetchone()
            hist = json.loads(row["history"] or "[]") if row else []
            hist.append({"q": q, "a": a})
            self._db.execute("UPDATE readings SET history=? WHERE id=?", (json.dumps(hist, ensure_ascii=False), rid))
            self._db.commit()

    def close(self) -> None:
        with self._lock:
            self._db.close()
