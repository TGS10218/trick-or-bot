# 리플레이 6단계: 리더보드의 재생 상태와 GET /api/replays/{record_id}의 응답·오류 코드.

"""replay_api: 리더보드가 파일을 열지 않고 records의 연결 열(round_id·replay_fmt·replay_level_fp·replay_mock, Records가 만든다)로만 판정하는지 본다."""
from copy import deepcopy
import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest

from backend.app import levels, main as api, replay_api
from backend.app.records import Records
from backend.app.replay_recorder import FMT, level_fp
from backend.app.replay_session import save

R1, R2, R3, R4 = ("123e4567-e89b-42d3-a456-42661417400%d" % i for i in range(4))


@pytest.fixture(autouse=True)
def clean_module_state():
    replay_api._fp_cache.clear()


@pytest.fixture
def level_configs(config_files, monkeypatch):
    display, _, _ = config_files
    monkeypatch.setattr(levels, "CONFIG_DIR", display.parent)
    return levels.load_levels()


@pytest.fixture
def env(tmp_path, level_configs, monkeypatch):
    """records(연결 열 있음) + 리플레이 폴더 + 앱 상태. TestClient는 lifespan 없이 쓴다 (기존 시험과 같은 방식)."""
    path, folder = tmp_path / "r.db", tmp_path / "replays"
    records = Records(path)
    db = sqlite3.connect(path)
    state = SimpleNamespace(records=records, level_configs=level_configs, replay_log=SimpleNamespace(directory=folder))
    monkeypatch.setattr(api.app, "state", state)
    yield SimpleNamespace(db=db, records=records, folder=folder, state=state, client=TestClient(api.app),
                          fp=level_fp(level_configs[1]), configs=level_configs)
    db.close()
    records.close()


def add(env, nickname, time_s, round_id=None, lv=1, fmt=FMT, fp=None, mock=False, saved=True):
    """기록 한 줄. saved=True면 T1처럼 저장 시점의 값(형식 버전·레벨 지문·시험 여부)을 같이 남기고, False면 그 열을 비워 둔다."""
    values = (fmt, fp or env.fp, int(mock)) if saved and round_id else (None, None, None)
    cur = env.db.execute("INSERT INTO records (lv, nickname, time_s, created_at, round_id, replay_fmt, replay_level_fp, replay_mock) "
                         "VALUES (?, ?, ?, 0, ?, ?, ?, ?)", (lv, nickname, time_s, round_id, *values))
    env.db.commit()
    return cur.lastrowid


def doc(fp, level=1, fmt=FMT, mock=False):
    return {"meta": {"fmt": fmt, "game_version": "t", "level": level, "level_fp": fp, "duration_ms": 12500,
                     "timer_ms": 12000, "end_reason": "cleared", "mock": mock, "recorder": "backend"},
            "tracks": {"pumpkin": [[0, 1.0, 2.0, 0.0]], "boo": []}, "gaps": {"pumpkin": [], "boo": []},
            "sg": [[0, 0.0]], "events": [{"t": 500, "kind": "CANDY", "actor": "pumpkin", "candy_id": "c1", "x": 1.0, "y": 2.0}]}


def write(env, round_id, **kw):
    """파일을 만든다. 옛 형식(fmt)은 옛 서버가 남긴 파일처럼 그냥 쓴다."""
    document = doc(kw.pop("fp", env.fp), **kw)
    if document["meta"]["fmt"] == FMT:
        save(env.folder, round_id, document)
    else:
        env.folder.mkdir(parents=True, exist_ok=True)
        (env.folder / f"{round_id}.json").write_text(json.dumps(document), encoding="utf-8")


def board(env, lv=1, limit=10):
    """재생 상태를 요청하는 리더보드 (replay=1)."""
    return env.client.get(f"/api/leaderboard?lv={lv}&limit={limit}&replay=1").json()


# ---- 리더보드 상태 ----
def test_each_row_gets_a_status_and_existing_fields_stay_as_they_were(env):
    ready, missing, old_style = add(env, "A", 10.0, R1, mock=True), add(env, "B", 11.0, R2), add(env, "C", 12.0)
    write(env, R1)
    rows = board(env)["records"]
    assert [r["id"] for r in rows] == [ready, missing, old_style] and board(env)["lv"] == 1
    assert [(r["rank"], r["nickname"], r["time"]) for r in rows] == [(1, "A", 10.0), (2, "B", 11.0), (3, "C", 12.0)]
    assert [(r["replay"], r["mock"]) for r in rows] == [("ready", True), ("missing", None), ("none", None)]   # 시험 여부는 기록 열에서 오고, 파일이 없으면 알 수 없다
    assert all(set(r) == {"rank", "id", "nickname", "time", "replay", "mock"} for r in rows)


def test_legacy_comes_from_the_values_saved_with_the_record_not_from_the_file(env):
    add(env, "A", 1.0, R1, fmt=0)                                              # 옛 형식으로 저장된 기록
    add(env, "B", 2.0, R2, fp="sha256:" + "0" * 64)                            # 레벨이 바뀌기 전의 지문
    add(env, "C", 3.0, R3)
    add(env, "D", 4.0, R4, saved=False)                                        # 저장 시점의 값이 없는 기록: 비교할 수 없어 "있음"
    for rid in (R1, R2, R3, R4):
        write(env, rid)                                                        # 파일 자체는 모두 현재 형식이다
    assert [r["replay"] for r in board(env)["records"]] == ["legacy", "legacy", "ready", "ready"]


def test_level_change_after_the_record_was_saved_makes_it_legacy(env):
    add(env, "A", 5.0, R1)
    write(env, R1)
    assert board(env)["records"][0]["replay"] == "ready"
    changed = deepcopy(env.configs[1])
    changed["_common_level"]["layout"]["candies"][0]["position"]["x"] += 0.5     # 사탕 위치가 바뀜
    env.state.level_configs = {1: changed}
    assert board(env)["records"][0]["replay"] == "legacy"
    env.state.level_configs = {}                                                  # 그 레벨이 없어졌다
    assert board(env)["records"][0]["replay"] == "legacy"


def test_non_uuid_round_id_and_records_without_link_values_mean_none(env):
    add(env, "A", 1.0, "not-a-uuid")
    assert board(env)["records"][0]["replay"] == "none"
    plain = Records(env.folder.parent / "plain.db")                               # 연결 값이 하나도 없는 기록
    plain.add(1, "OLD", 9.0)
    env.state.records = plain
    assert board(env)["records"] == [{"rank": 1, "id": 1, "nickname": "OLD", "time": 9.0, "replay": "none", "mock": None}]
    assert env.client.get("/api/replays/1").status_code == 404
    plain.close()


def test_default_leaderboard_response_is_exactly_the_old_shape_and_never_touches_files(env, monkeypatch):
    """replay를 요청하지 않으면 예전 응답과 완전히 같다 (기존 시험 test_leaderboard_api_is_unchanged가 지키는 약속)."""
    rid = add(env, "A", 10.0, R1)
    write(env, R1)
    touched = []
    monkeypatch.setattr(replay_api, "inspect", lambda *a, **k: touched.append(1))
    for url in ("/api/leaderboard?lv=1&limit=10", "/api/leaderboard?lv=1&limit=10&replay=0", "/api/leaderboard?lv=1&limit=10&replay=false"):
        assert env.client.get(url).json() == {"lv": 1, "records": [{"rank": 1, "id": rid, "nickname": "A", "time": 10.0}]}
    assert touched == []


def test_the_leaderboard_never_opens_a_replay_file_and_sees_a_deleted_file_at_once(env, monkeypatch):
    add(env, "A", 5.0, R1)
    write(env, R1)
    opened = []
    for name in ("read_text", "read_bytes", "open"):
        real = getattr(Path, name)
        monkeypatch.setattr(Path, name, lambda self, *a, _real=real, _name=name, **k: opened.append(_name) or _real(self, *a, **k))
    for _ in range(3):
        assert board(env)["records"][0]["replay"] == "ready"
    (env.folder / f"{R1}.json").unlink()
    assert board(env)["records"][0]["replay"] == "missing"                        # 존재는 매번 본다
    assert opened == []                                                           # 어떤 경우에도 파일을 열지 않는다


# ---- GET /api/replays/{record_id} ----
def test_get_replay_returns_the_file_with_long_cache_and_never_exposes_the_round_id(env):
    rid = add(env, "A", 12.0, R1)
    write(env, R1)
    res = env.client.get(f"/api/replays/{rid}")
    assert res.status_code == 200 and res.headers["content-type"] == "application/json"
    assert res.json() == doc(env.fp)
    assert res.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert R1 not in res.text and R1 not in str(res.headers)                      # 판 번호는 밖으로 나가지 않는다
    again = env.client.get(f"/api/replays/{rid}", headers={"If-None-Match": res.headers["etag"]})
    assert again.status_code == 304 and not again.content


@pytest.mark.parametrize("setup, code", [
    ("old-style", 404), ("unknown-id", 404), ("missing", 410), ("legacy", 409), ("corrupt", 410), ("bad-id", 404),
    ("legacy-found-on-open", 409),
])
def test_errors_use_distinct_codes_and_are_never_cached(env, setup, code):
    if setup == "unknown-id":
        rid = 999
    elif setup == "old-style":
        rid = add(env, "A", 1.0)
    elif setup == "bad-id":
        rid = add(env, "A", 1.0, "not-a-uuid")
    elif setup == "legacy-found-on-open":                                         # 저장 시점의 값이 없던 기록: 열어 보고서야 옛 형식임을 안다
        rid = add(env, "A", 1.0, R1, saved=False)
        write(env, R1, fmt=0)
    else:
        rid = add(env, "A", 1.0, R1, fmt=0 if setup == "legacy" else FMT)
        if setup == "legacy":
            write(env, R1)
        elif setup == "corrupt":
            env.folder.mkdir(parents=True, exist_ok=True)
            (env.folder / f"{R1}.json").write_text("깨짐", encoding="utf-8")
    res = env.client.get(f"/api/replays/{rid}")
    assert res.status_code == code and res.headers["cache-control"] == "no-store"


def test_non_integer_record_id_is_rejected_by_the_router(env):
    assert env.client.get("/api/replays/abc").status_code == 422
    assert env.client.get("/api/replays/..%2F..%2Fetc").status_code in (404, 422)


def test_file_deleted_between_the_check_and_the_read_gives_410(env, monkeypatch):
    """상태 판단(inspect)은 통과했는데 읽는 순간 파일이 사라진 경우."""
    rid = add(env, "A", 1.0, R1)
    write(env, R1)
    monkeypatch.setattr(replay_api, "inspect", lambda *a, **k: replay_api.Info("ready", False))
    (env.folder / f"{R1}.json").unlink()
    assert env.client.get(f"/api/replays/{rid}").status_code == 410


# ---- Records 조회 ----
def test_records_accessors_with_and_without_the_replay_columns(env, tmp_path):
    a, b = add(env, "A", 1.0, R1, mock=True), add(env, "B", 2.0)
    assert env.records.get(a) == {"id": a, "lv": 1, "nickname": "A", "time_s": 1.0, "round_id": R1, "replay_fmt": FMT,
                                  "replay_level_fp": env.fp, "replay_mock": True}
    assert env.records.get(b)["round_id"] is None and env.records.get(999) is None
    infos = env.records.replay_infos([a, b, 999])
    assert infos[a]["round_id"] == R1 and infos[a]["replay_mock"] is True and infos[b]["replay_fmt"] is None and infos[999]["round_id"] is None
    assert env.records.replay_infos([]) == {}
    plain = Records(tmp_path / "plain.db")
    plain.add(1, "X", 3.0)
    assert plain.get(1)["round_id"] is None and plain.replay_infos([1])[1] == {
        "round_id": None, "replay_fmt": None, "replay_level_fp": None, "replay_mock": None}
    plain.close()


def test_foreign_table_without_the_replay_columns_is_still_readable(env):
    """다른 쪽이 만든 표처럼 연결 열이 없어도 읽는다 (없는 열은 None)."""
    add(env, "A", 1.0, R1)
    for column in ("replay_fmt", "replay_level_fp", "replay_mock"):
        env.db.execute(f"ALTER TABLE records DROP COLUMN {column}")
    env.db.commit()
    assert env.records.replay_infos([1])[1] == {"round_id": R1, "replay_fmt": None, "replay_level_fp": None, "replay_mock": None}
    write(env, R1)
    assert board(env)["records"][0]["replay"] == "ready"
