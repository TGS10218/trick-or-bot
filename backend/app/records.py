# 클리어 기록 저장소(SQLite). 서버가 판정한 기록만 저장하고 레벨별 순위를 돌려준다.

import sqlite3
import threading
import time
from pathlib import Path

from .settings import BACKEND_DIR

DB_PATH = BACKEND_DIR / "data" / "records.db"
# 기록과 리플레이 파일을 잇는 열(T1). 리플레이가 저장된 판의 기록에만 값이 있고, 리더보드는 이 열로만 리플레이 상태를 판정한다 (파일은 열지 않는다).
REPLAY_COLUMN_TYPES = {"round_id": "TEXT", "replay_fmt": "INTEGER", "replay_level_fp": "TEXT", "replay_mock": "INTEGER"}
REPLAY_COLUMNS = tuple(REPLAY_COLUMN_TYPES)


class Records:
    """클리어 기록 (SQLite). 기록 시간은 서버가 판정한 값만 저장한다."""

    def __init__(self, path: Path = DB_PATH):
        """DB 파일·테이블·(레벨, 시간) 인덱스를 만들고, 옛 DB에는 리플레이 연결 열만 덧붙인다 (기존 열·기록은 그대로)."""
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
        have = {col[1] for col in self._db.execute("PRAGMA table_info(records)")}
        for column, kind in REPLAY_COLUMN_TYPES.items():
            if column not in have:
                self._db.execute(f"ALTER TABLE records ADD COLUMN {column} {kind}")
        self._db.execute("CREATE UNIQUE INDEX IF NOT EXISTS records_round ON records (round_id) WHERE round_id IS NOT NULL")
        self._db.commit()

    def add(self, lv: int, nickname: str, time_s: float, round_id: str | None = None, replay: dict | None = None) -> int | None:
        """기록을 저장하고 새 ID를 돌려준다.

        round_id와 replay({fmt, level_fp, mock})는 리플레이가 저장된 판의 기록에 남기는 연결 값이다(없으면 비워 둔다).
        같은 판 번호가 이미 저장돼 있으면 아무것도 쓰지 않고 None을 돌려준다.
        """
        replay = replay or {}
        mock = replay.get("mock")
        with self._lock:
            try:
                cur = self._db.execute(
                    "INSERT INTO records (lv, nickname, time_s, created_at, round_id, replay_fmt, replay_level_fp, replay_mock) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (lv, nickname, time_s, time.time(), round_id, replay.get("fmt"), replay.get("level_fp"), None if mock is None else int(mock)))
            except sqlite3.IntegrityError:           # 같은 판 번호 (records_round)
                return None
            self._db.commit()
            return cur.lastrowid

    def top(self, lv: int, limit: int = 10) -> list[dict]:
        """레벨의 빠른 순 상위 기록. 시간이 같으면 먼저 저장한 기록이 앞선다."""
        with self._lock:
            rows = self._db.execute(
                "SELECT id, nickname, time_s FROM records WHERE lv = ? ORDER BY time_s, id LIMIT ?", (lv, limit)).fetchall()
        return [{"rank": i + 1, "id": r[0], "nickname": r[1], "time": r[2]} for i, r in enumerate(rows)]

    def _replay_select(self) -> str:
        """리플레이 연결 열의 SELECT 목록. 열이 없는 DB(다른 쪽이 만든 표)여도 읽을 수 있게 없는 열은 NULL로 읽는다."""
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
