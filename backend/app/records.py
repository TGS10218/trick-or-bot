# 클리어 기록 저장소(SQLite). 서버가 판정한 기록만 저장하고 레벨별 순위를 돌려준다.

import sqlite3
import threading
import time
from pathlib import Path

from .settings import BACKEND_DIR

DB_PATH = BACKEND_DIR / "data" / "records.db"
# 리더보드가 리플레이 상태를 파일을 열지 않고 판정하려고 읽는 열. 기록을 저장할 때(T1) 남겨야 하는 값이고, 없으면 None으로 읽는다.
REPLAY_COLUMNS = ("round_id", "replay_fmt", "replay_level_fp", "replay_mock")


class Records:
    """클리어 기록 (SQLite). 기록 시간은 서버가 판정한 값만 저장한다."""

    def __init__(self, path: Path = DB_PATH):
        """DB 파일·테이블·(레벨, 시간) 인덱스를 만든다."""
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._lock = threading.Lock()
        self._db.execute("""
            CREATE TABLE IF NOT EXISTS records (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                lv INTEGER NOT NULL,
                nickname TEXT NOT NULL,
                time_s REAL NOT NULL,
                created_at REAL NOT NULL
            )""")
        self._db.execute("CREATE INDEX IF NOT EXISTS records_lv_time ON records (lv, time_s)")
        self._db.commit()

    def add(self, lv: int, nickname: str, time_s: float) -> int:
        """기록을 저장하고 새 ID를 돌려준다."""
        with self._lock:
            cur = self._db.execute("INSERT INTO records (lv, nickname, time_s, created_at) VALUES (?, ?, ?, ?)",
                                   (lv, nickname, time_s, time.time()))
            self._db.commit()
            return cur.lastrowid

    def top(self, lv: int, limit: int = 10) -> list[dict]:
        """레벨의 빠른 순 상위 기록. 시간이 같으면 먼저 저장한 기록이 앞선다."""
        with self._lock:
            rows = self._db.execute(
                "SELECT id, nickname, time_s FROM records WHERE lv = ? ORDER BY time_s, id LIMIT ?", (lv, limit)).fetchall()
        return [{"rank": i + 1, "id": r[0], "nickname": r[1], "time": r[2]} for i, r in enumerate(rows)]

    def _replay_select(self) -> str:
        """리플레이 연결 열의 SELECT 목록. 아직 없는 열(옛 DB, T1 전)은 NULL로 읽는다."""
        have = {col[1] for col in self._db.execute("PRAGMA table_info(records)")}
        return ", ".join(col if col in have else "NULL" for col in REPLAY_COLUMNS)

    @staticmethod
    def _replay_info(row) -> dict:
        """(round_id, replay_fmt, replay_level_fp, replay_mock) → 사전. 시험 여부는 bool 또는 None."""
        info = dict(zip(REPLAY_COLUMNS, row))
        info["replay_mock"] = None if info["replay_mock"] is None else bool(info["replay_mock"])
        return info

    def get(self, record_id: int) -> dict | None:
        """기록 한 줄 (id, lv, nickname, time_s + 리플레이 연결 열). 없으면 None. 열이 없으면 그 값은 None."""
        with self._lock:
            row = self._db.execute(f"SELECT id, lv, nickname, time_s, {self._replay_select()} FROM records WHERE id = ?",
                                   (record_id,)).fetchone()
        return None if row is None else {"id": row[0], "lv": row[1], "nickname": row[2], "time_s": row[3], **self._replay_info(row[4:])}

    def replay_infos(self, record_ids: list[int]) -> dict[int, dict]:
        """기록 ID들의 리플레이 연결 값 {id: {round_id, replay_fmt, replay_level_fp, replay_mock}}. 없는 열·없는 기록은 None 값."""
        ids = list(record_ids)
        out = {i: self._replay_info((None,) * len(REPLAY_COLUMNS)) for i in ids}
        with self._lock:
            if ids:
                marks = ",".join("?" * len(ids))
                for row in self._db.execute(f"SELECT id, {self._replay_select()} FROM records WHERE id IN ({marks})", ids):
                    out[row[0]] = self._replay_info(row[1:])
        return out

    def close(self) -> None:
        """DB 연결을 닫는다."""
        self._db.close()
