"""看过的盘存下来，方便引用合并转发继续追问；另外按 QQ 号存每个人的校准档。"""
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
                CREATE TABLE IF NOT EXISTS archives (
                    user_id TEXT, pillars TEXT, gender TEXT,
                    data TEXT DEFAULT '{}',
                    updated_at INTEGER,
                    PRIMARY KEY (user_id, pillars, gender)
                );
                """
            )
            cols = {r["name"] for r in self._db.execute("PRAGMA table_info(readings)")}
            if "card" not in cols:  # 1.1.0 起存第一段的结构卡
                self._db.execute("ALTER TABLE readings ADD COLUMN card TEXT DEFAULT ''")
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

    def update_answer(self, rid: int, answer: str) -> None:
        with self._lock:
            self._db.execute("UPDATE readings SET answer=? WHERE id=?", (answer, rid))
            self._db.commit()

    # ---------- 校准档 ----------
    # 一个 QQ 号可能看自己的盘，也可能替亲友看，所以按 QQ 号 + 四柱 + 性别分开存，
    # 别人的盘不会混进本人的档。
    def archive(self, user_id: str, pillars: str, gender: str) -> dict:
        with self._lock:
            row = self._db.execute(
                "SELECT data FROM archives WHERE user_id=? AND pillars=? AND gender=?", (user_id, pillars, gender)
            ).fetchone()
        try:
            return json.loads(row["data"]) if row else {}
        except json.JSONDecodeError:
            return {}

    def latest_archive(self, user_id: str) -> dict:
        """这个 QQ 号最近一次用过的档（子平对照指令不带盘时用）"""
        with self._lock:
            row = self._db.execute(
                "SELECT data FROM archives WHERE user_id=? ORDER BY updated_at DESC LIMIT 1", (user_id,)
            ).fetchone()
        try:
            return json.loads(row["data"]) if row else {}
        except json.JSONDecodeError:
            return {}

    def merge_archive(self, user_id: str, pillars: str, gender: str, update: dict) -> dict:
        data = self.archive(user_id, pillars, gender)
        data = merge_archive_data(data, update)
        data["四柱"], data["性别"] = pillars, gender
        with self._lock:
            self._db.execute(
                "INSERT INTO archives(user_id, pillars, gender, data, updated_at) VALUES(?,?,?,?,?) "
                "ON CONFLICT(user_id, pillars, gender) DO UPDATE SET data=excluded.data, updated_at=excluded.updated_at",
                (user_id, pillars, gender, json.dumps(data, ensure_ascii=False), int(time.time())),
            )
            self._db.commit()
        return data

    def close(self) -> None:
        with self._lock:
            self._db.close()


ARCHIVE_SCALARS = ("出生地", "钟表时间", "出生日期", "大类", "认可主功")
ARCHIVE_LISTS = {"流年体感": ("年", "体感"), "实况": ("年", "事")}
CATEGORIES = ("上班", "在读", "自己做事")


def merge_archive_data(data: dict, update: dict) -> dict:
    """把这次从群友话里提取到的东西并进档：单值有新的就覆盖，列表按（年, 内容）去重追加，同一件事后说的覆盖先说的"""
    data = dict(data or {})
    for k in ARCHIVE_SCALARS:
        v = str((update or {}).get(k, "") or "").strip()
        if not v or v in ("无", "未知", "空", "不详"):
            continue
        if k == "大类":  # 只认明确的一类，模型把三类都抄上的不算
            found = [c for c in CATEGORIES if c in v]
            if len(found) != 1:
                continue
            v = found[0]
        data[k] = v
    for k, (yk, vk) in ARCHIVE_LISTS.items():
        items = (update or {}).get(k) or []
        if not isinstance(items, list):
            continue
        cur = [x for x in data.get(k, []) if isinstance(x, dict)]
        for it in items:
            if not isinstance(it, dict) or not str(it.get(vk, "")).strip():
                continue
            key = (str(it.get(yk, "")), str(it.get(vk, "")).strip())
            cur = [x for x in cur if (str(x.get(yk, "")), str(x.get(vk, "")).strip()) != key]
            cur.append({kk: vv for kk, vv in it.items() if vv not in (None, "")})
        if cur:
            data[k] = cur[-30:]
    return data


def archive_text(data: dict) -> str:
    """校准档写进提示词的样子"""
    if not data:
        return ""
    lines = []
    for k in ARCHIVE_SCALARS:
        if data.get(k):
            lines.append(f"- {k}：{data[k]}")
    for it in data.get("流年体感", []):
        lines.append(f"- 本人流年体感：{it.get('年', '某年')} {it.get('体感', '')}")
    for it in data.get("实况", []):
        tag = it.get("验证", "")
        lines.append(f"- 已发生的实况：{it.get('年', '')} {it.get('事', '')}" + (f"（之前对照结果：{tag}）" if tag else ""))
    return "\n".join(lines)
