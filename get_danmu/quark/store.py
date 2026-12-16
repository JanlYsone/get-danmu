"""扫描状态的本地缓存（SQLite），用于增量识别新增/变化/删除的文件"""
import os
import sqlite3
import time
from contextlib import closing

SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
    fid          TEXT PRIMARY KEY,
    pdir_fid     TEXT NOT NULL,
    name         TEXT NOT NULL,
    parent_name  TEXT,
    size         INTEGER,
    updated_at   INTEGER,
    state        TEXT NOT NULL DEFAULT 'new',
    attempts     INTEGER NOT NULL DEFAULT 0,
    keyword      TEXT,
    platform     TEXT,
    episode_url  TEXT,
    xml_name     TEXT,
    xml_fid      TEXT,
    message      TEXT,
    first_seen   INTEGER,
    processed_at INTEGER
);
CREATE INDEX IF NOT EXISTS idx_files_pdir ON files(pdir_fid);
CREATE INDEX IF NOT EXISTS idx_files_state ON files(state);

CREATE TABLE IF NOT EXISTS dirs (
    path           TEXT PRIMARY KEY,
    fid            TEXT NOT NULL,
    total          INTEGER,
    max_updated_at INTEGER,
    scanned_at     INTEGER
);
"""


class ScanStore:
    """文件扫描状态表，fid 作为唯一键保证幂等"""

    def __init__(self, db_path):
        self.db_path = db_path
        parent = os.path.dirname(os.path.abspath(db_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        with closing(self._conn()) as conn:
            conn.executescript(SCHEMA)
            conn.commit()

    def _conn(self):
        conn = sqlite3.connect(self.db_path, timeout=30)
        conn.row_factory = sqlite3.Row
        return conn

    # ---------------- 文件记录 ----------------
    def get(self, fid):
        with closing(self._conn()) as conn:
            row = conn.execute("SELECT * FROM files WHERE fid = ?", (fid,)).fetchone()
            return dict(row) if row else None

    def upsert_seen(self, fid, pdir_fid, name, size, updated_at, parent_name=""):
        """记录一条扫描结果，返回是否需要处理（新增或内容有变化）"""
        record = self.get(fid)
        now = int(time.time())
        with closing(self._conn()) as conn:
            if record is None:
                conn.execute(
                    "INSERT INTO files (fid, pdir_fid, name, parent_name, size, updated_at, state, attempts, first_seen) "
                    "VALUES (?, ?, ?, ?, ?, ?, 'new', 0, ?)",
                    (fid, pdir_fid, name, parent_name, size, updated_at, now),
                )
                conn.commit()
                return True
            changed = record["updated_at"] != updated_at or record["size"] != size or record["name"] != name
            if changed:
                conn.execute(
                    "UPDATE files SET name = ?, parent_name = ?, size = ?, updated_at = ?, state = 'new', "
                    "attempts = 0, message = NULL WHERE fid = ?",
                    (name, parent_name, size, updated_at, fid),
                )
                conn.commit()
            return changed

    def set_state(self, fid, state, **fields):
        columns = ["state = ?"]
        values = [state]
        for key, value in fields.items():
            columns.append(f"{key} = ?")
            values.append(value)
        values.append(fid)
        with closing(self._conn()) as conn:
            conn.execute(f"UPDATE files SET {', '.join(columns)} WHERE fid = ?", values)
            conn.commit()

    def mark_done(self, fid, keyword=None, platform=None, episode_url=None, xml_name=None, xml_fid=None):
        self.set_state(
            fid, "done", keyword=keyword, platform=platform, episode_url=episode_url,
            xml_name=xml_name, xml_fid=xml_fid, message=None, processed_at=int(time.time()),
        )

    def mark_failed(self, fid, message, max_attempts=3):
        record = self.get(fid) or {}
        attempts = int(record.get("attempts") or 0) + 1
        state = "failed" if attempts >= max_attempts else "new"
        self.set_state(fid, state, attempts=attempts, message=str(message)[:900], processed_at=int(time.time()))

    def mark_missing(self, pdir_fid, alive_fids):
        """把本次未出现的文件标记为 removed，用于感知网盘侧删除"""
        alive = set(alive_fids)
        removed = []
        with closing(self._conn()) as conn:
            rows = conn.execute(
                "SELECT fid FROM files WHERE pdir_fid = ? AND state != 'removed'", (pdir_fid,)
            ).fetchall()
            for row in rows:
                if row["fid"] not in alive:
                    conn.execute("UPDATE files SET state = 'removed' WHERE fid = ?", (row["fid"],))
                    removed.append(row["fid"])
            conn.commit()
        return removed

    def purge_removed(self, pdir_fid):
        with closing(self._conn()) as conn:
            conn.execute("DELETE FROM files WHERE pdir_fid = ? AND state = 'removed'", (pdir_fid,))
            conn.commit()

    def pending(self, limit=100):
        with closing(self._conn()) as conn:
            rows = conn.execute(
                "SELECT * FROM files WHERE state = 'new' ORDER BY first_seen ASC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in rows]

    # ---------------- 目录状态 ----------------
    def dir_state(self, path):
        with closing(self._conn()) as conn:
            row = conn.execute("SELECT * FROM dirs WHERE path = ?", (path,)).fetchone()
            return dict(row) if row else None

    def save_dir_state(self, path, fid, total, max_updated_at):
        with closing(self._conn()) as conn:
            conn.execute(
                "INSERT INTO dirs (path, fid, total, max_updated_at, scanned_at) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(path) DO UPDATE SET fid = ?, total = ?, max_updated_at = ?, scanned_at = ?",
                (path, fid, total, max_updated_at, int(time.time()),
                 fid, total, max_updated_at, int(time.time())),
            )
            conn.commit()

    def stats(self):
        with closing(self._conn()) as conn:
            rows = conn.execute("SELECT state, COUNT(*) AS c FROM files GROUP BY state").fetchall()
            return {row["state"]: row["c"] for row in rows}
