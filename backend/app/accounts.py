# 관리자 계정 저장소(SQLite). 비밀번호는 솔트를 넣은 PBKDF2 해시로만 저장하고, 비어 있으면 기본 계정을 넣는다.

import hashlib
import secrets
import sqlite3
import threading
import time
from pathlib import Path

from .settings import ADMIN_ID, ADMIN_PASSWORD, BACKEND_DIR

DB_PATH = BACKEND_DIR / "data" / "admin.db"
ITERATIONS = 200_000


def _hash(password: str, salt: bytes) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS)


class Admins:
    """관리자 계정 (SQLite). 비밀번호는 솔트를 넣은 PBKDF2 해시로만 저장한다."""

    def __init__(self, path: Path = DB_PATH):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._lock = threading.Lock()
        self._db.execute("""
            CREATE TABLE IF NOT EXISTS admins (
                id TEXT PRIMARY KEY,
                salt BLOB NOT NULL,
                password_hash BLOB NOT NULL,
                created_at REAL NOT NULL
            )""")
        self._db.commit()
        # 계정이 하나도 없으면 기본 계정을 넣는다 (기본 admin / 1234, 환경변수로 바꿀 수 있다)
        if self._db.execute("SELECT COUNT(*) FROM admins").fetchone()[0] == 0:
            self.add(ADMIN_ID, ADMIN_PASSWORD)

    def add(self, admin_id: str, password: str) -> None:
        salt = secrets.token_bytes(16)
        with self._lock:
            self._db.execute("INSERT INTO admins (id, salt, password_hash, created_at) VALUES (?, ?, ?, ?)",
                             (admin_id, salt, _hash(password, salt), time.time()))
            self._db.commit()

    def verify(self, admin_id: str, password: str) -> bool:
        with self._lock:
            row = self._db.execute("SELECT salt, password_hash FROM admins WHERE id = ?", (admin_id,)).fetchone()
        if row is None:
            _hash(password, b"\0" * 16)  # 없는 아이디도 응답 시간을 맞춘다
            return False
        return secrets.compare_digest(_hash(password, row[0]), row[1])

    def close(self) -> None:
        self._db.close()
