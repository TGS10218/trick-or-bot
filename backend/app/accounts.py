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
    """비밀번호를 PBKDF2-SHA256(ITERATIONS회)으로 해시한다."""
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS)


class Admins:
    """관리자 계정 (SQLite). 비밀번호는 솔트를 넣은 PBKDF2 해시로만 저장한다."""

    def __init__(self, path: Path = DB_PATH):
        """DB 파일과 테이블을 만들고, 계정이 하나도 없으면 기본 계정을 넣는다."""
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
        """새 솔트를 만들어 해시와 함께 계정을 저장한다."""
        salt = secrets.token_bytes(16)
        with self._lock:
            self._db.execute("INSERT INTO admins (id, salt, password_hash, created_at) VALUES (?, ?, ?, ?)",
                             (admin_id, salt, _hash(password, salt), time.time()))
            self._db.commit()

    def verify(self, admin_id: str, password: str) -> bool:
        """아이디·비밀번호가 맞으면 True. 해시 비교는 compare_digest로 해서 시간 차이로 정보가 새지 않게 한다."""
        with self._lock:
            row = self._db.execute("SELECT salt, password_hash FROM admins WHERE id = ?", (admin_id,)).fetchone()
        if row is None:
            _hash(password, b"\0" * 16)  # 없는 아이디도 응답 시간을 맞춘다
            return False
        return secrets.compare_digest(_hash(password, row[0]), row[1])

    def close(self) -> None:
        """DB 연결을 닫는다."""
        self._db.close()
