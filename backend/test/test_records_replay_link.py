# 리플레이 T1: 기록(records)과 리플레이 파일을 잇는 열의 저장 — DB 올리기, 저장할 때 남기는 값, 같은 판 한 번만.

"""Records: 옛 DB에 연결 열을 덧붙이고(기존 기록은 그대로), 리플레이가 저장된 판의 기록에만 연결 값을 남긴다.
POST /api/records: ReplayLog가 기억한 저장 정보를 기록에 잇는다."""
import sqlite3
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest

from backend.app import main as api
from backend.app.records import REPLAY_COLUMNS, Records

R1 = "123e4567-e89b-42d3-a456-426614174000"
INFO = {"fmt": 1, "level_fp": "sha256:" + "ab" * 32, "mock": True}


def test_old_database_gets_the_link_columns_once_and_keeps_its_records(tmp_path):
    path = tmp_path / "old.db"
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE records (id INTEGER PRIMARY KEY AUTOINCREMENT, lv INTEGER NOT NULL, nickname TEXT NOT NULL, "
               "time_s REAL NOT NULL, created_at REAL NOT NULL)")
    db.execute("INSERT INTO records (lv, nickname, time_s, created_at) VALUES (1, '옛', 9.5, 0)")
    db.commit()
    db.close()
    for _ in range(2):                                                          # 두 번 열어도 같다 (이미 있으면 덧붙이지 않는다)
        records = Records(path)
        assert records.top(1) == [{"rank": 1, "id": 1, "nickname": "옛", "time": 9.5}]
        assert records.get(1) == {"id": 1, "lv": 1, "nickname": "옛", "time_s": 9.5, "round_id": None, "replay_fmt": None,
                                  "replay_level_fp": None, "replay_mock": None}
        records.close()
    have = [col[1] for col in sqlite3.connect(path).execute("PRAGMA table_info(records)")]
    assert all(column in have for column in REPLAY_COLUMNS)


def test_add_keeps_the_old_call_working_and_stores_the_link_values_when_given(tmp_path):
    records = Records(tmp_path / "r.db")
    plain = records.add(1, "A", 10.0)                                           # 예전 호출 방식
    linked = records.add(1, "B", 11.0, R1, INFO)
    assert records.get(plain)["round_id"] is None
    assert records.get(linked) == {"id": linked, "lv": 1, "nickname": "B", "time_s": 11.0, "round_id": R1, "replay_fmt": 1,
                                   "replay_level_fp": INFO["level_fp"], "replay_mock": True}
    assert records.replay_infos([plain, linked])[linked]["replay_mock"] is True
    records.close()


def test_the_same_round_is_stored_only_once(tmp_path):
    records = Records(tmp_path / "r.db")
    first = records.add(1, "A", 10.0, R1, INFO)
    assert records.add(1, "B", 9.0, R1, INFO) is None                          # 이미 저장된 판: 아무것도 쓰지 않는다
    assert records.top(1) == [{"rank": 1, "id": first, "nickname": "A", "time": 10.0}]
    assert records.add(1, "C", 12.0) and records.add(1, "D", 13.0)             # 판 번호가 없는 기록은 여러 개 가능
    records.close()


@pytest.fixture
def server(tmp_path, monkeypatch):
    """게임·기록·리플레이 기록 담당만 있는 앱 상태. TestClient는 lifespan 없이 쓴다."""
    records = Records(tmp_path / "r.db")
    game = SimpleNamespace(state="clear", round_id=R1, last_clear={"lv": 1, "time": 12.3, "saved": False})
    state = SimpleNamespace(game=game, records=records, replay_log=SimpleNamespace(saved={R1: INFO}))
    monkeypatch.setattr(api.app, "state", state)
    yield SimpleNamespace(state=state, game=game, records=records, client=TestClient(api.app))
    records.close()


def test_saving_a_record_links_the_round_when_its_replay_was_saved(server):
    res = server.client.post("/api/records", json={"nickname": "내 기록"})
    assert res.status_code == 200
    row = server.records.get(res.json()["id"])
    assert (row["round_id"], row["replay_fmt"], row["replay_level_fp"], row["replay_mock"]) == (R1, 1, INFO["level_fp"], True)


@pytest.mark.parametrize("saved", [{}, None], ids=["replay-not-saved", "no-replay-log"])
def test_saving_a_record_without_a_saved_replay_leaves_the_link_empty(server, saved):
    if saved is None:
        del server.state.replay_log                                             # 기록 담당이 없는 앱 (옛 시험·REPLAY_LOG를 끈 경우와 같은 모양)
    else:
        server.state.replay_log.saved = saved
    res = server.client.post("/api/records", json={"nickname": "연결 없음"})
    assert res.status_code == 200
    assert server.records.get(res.json()["id"])["round_id"] is None


def test_the_same_round_cannot_be_saved_twice_even_if_the_flag_is_reset(server):
    assert server.client.post("/api/records", json={"nickname": "A"}).status_code == 200
    server.game.last_clear["saved"] = False                                    # 확인 → 저장 사이에 요청이 겹친 경우처럼
    again = server.client.post("/api/records", json={"nickname": "B"})
    assert again.status_code == 409
    assert [r["nickname"] for r in server.records.top(1)] == ["A"]
