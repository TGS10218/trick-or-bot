# 리플레이 3단계: 기록기(순수 로직). 가짜 스냅샷만으로 시계·길 압축·위치 없음 구간·사건·게이지·상한을 검사한다.

"""ReplayRecorder: Game·ROS 없이 10 Hz 스냅샷을 먹여 만든 문서의 모양과 값을 본다."""

import json
from pathlib import Path

import pytest

from backend.app import replay_recorder as rr
from backend.app.replay_recorder import FMT, ReplayRecorder, Snapshot, level_fp, pose_is_fresh

ROUND = "123e4567-e89b-42d3-a456-426614174000"
FP = "sha256:" + "cd" * 32


class Sim:
    """0.1초마다 스냅샷을 넘기는 시험 도구. 바꿀 값만 step()에 넘긴다."""

    def __init__(self, **start):
        self.rec = ReplayRecorder()
        self.rec.start(ROUND, start.pop("level", 1), FP, start.pop("mock", True), "test", {"i1": "hourglass", "i2": "cloak"})
        assert not start
        self.now = 100.0
        self.v = dict(state="run", pumpkin=(0.0, 0.0, 0.0), boo=(5.0, 5.0, 0.0), hp=3, bs="patrol", sg=0.0,
                      collected=(), treated=(), items_collected=(), freeze_remaining_s=0.0, cloak_remaining_s=0.0)
        self.first = True

    def step(self, dt=0.1, **changes):
        if not self.first:
            self.now += dt
        self.first = False
        self.v.update(changes)
        self.rec.observe(Snapshot(now=self.now, **self.v))

    def run(self, seconds, **changes):
        for i in range(round(seconds * 10)):
            self.step(**(changes if i == 0 else {}))

    def finish(self, **kw):
        return self.rec.finish(kw.pop("timer_ms", 1000), kw.pop("end_reason", "cleared"), **kw)


def kinds(doc):
    return [e["kind"] for e in doc["events"]]


def times(doc, robot="pumpkin"):
    return [p[0] for p in doc["tracks"][robot]]


# ---- 시계 ----
def test_clock_starts_at_the_first_run_and_pause_time_is_excluded():
    sim = Sim()
    sim.step(state="paused")             # 첫 run 전의 paused는 무시한다
    sim.step(state="run")
    sim.run(1.0)
    sim.step(state="paused")             # t=1100
    sim.run(5.0, pumpkin=None)
    sim.step(state="run", pumpkin=(0.0, 0.0, 0.0))
    sim.run(1.0)
    doc = sim.finish()
    assert times(doc)[0] == 0 and doc["meta"]["duration_ms"] == 2100   # 5.1초 멈춤은 뺌
    assert doc["meta"]["fmt"] == FMT and [(e["kind"], e["t"]) for e in doc["events"]] == [("PAUSE", 1100), ("RESUME", 1100)]
    assert doc["gaps"]["pumpkin"] == []                                # 멈춰 있는 동안의 위치 공백은 구간이 아니다


# ---- 길 ----
def test_path_records_every_four_seconds_when_still_and_by_distance_when_moving_and_ends_with_the_last_point():
    still = Sim()
    still.step()
    still.run(5.0)
    assert times(still.finish()) == [0, 4000, 5000]

    moving = Sim()
    moving.step(pumpkin=(0.0, 0.0, 0.0))
    for i in range(1, 21):               # 0.1초마다 0.04 m: 0.10 m 이상 벌어질 때 기록 (3걸음마다 0.12 m)
        moving.step(pumpkin=(0.04 * i, 0.0, 0.0))
    t = times(moving.finish())
    assert t[:4] == [0, 300, 600, 900] and t[-1] == 2000


@pytest.mark.parametrize("bad", [(float("nan"), 0, 0), None], ids=["nan", "none"])
def test_unusable_poses_are_skipped_and_a_robot_never_seen_has_an_empty_track(bad):
    sim = Sim()
    sim.step(pumpkin=(0.0, 0.0, 0.0), boo=None)
    sim.step(pumpkin=bad, boo=None)
    sim.step(pumpkin=(2.0, 0.0, 0.0), boo=None)
    doc = sim.finish()
    assert [p[1] for p in doc["tracks"]["pumpkin"]] == [0.0, 2.0] and doc["tracks"]["boo"] == []


def test_short_silence_is_not_a_gap_and_long_silence_is_when_the_robot_moved_or_the_data_is_stale():
    sim = Sim()
    sim.step(pumpkin=(0.0, 0.0, 0.0))
    sim.run(0.4, pumpkin=None)                        # 0.4초 공백: 기준 이하
    sim.step(pumpkin=(0.5, 0.0, 0.0))
    sim.run(1.0, pumpkin=None)                        # 1.1초 공백 + 위치가 달라짐
    sim.step(pumpkin=(1.5, 0.0, 0.0))
    sim.run(2.0, pumpkin=(1.5, 0.0, 0.0, 0.6))        # 나이가 0.5초를 넘은 위치는 없는 것으로 본다
    sim.step(pumpkin=(1.5, 0.0, 0.0))
    doc = sim.finish()
    assert doc["gaps"]["pumpkin"] == [[500, 1600]]    # 같은 자리의 공백(마지막 2초)은 정지로 본다
    assert 500 in times(doc) and 1600 in times(doc)   # 구간의 앞뒤 점이 길에 있다


def test_trailing_silence_and_never_seen_robot_get_gaps_at_finish():
    sim = Sim()
    sim.step(boo=None)
    sim.run(3.0)
    sim.step(pumpkin=(1.0, 0.0, 0.0))
    sim.run(2.0, pumpkin=None)                        # 마지막 2초는 위치가 없다
    doc = sim.finish()
    assert doc["gaps"]["pumpkin"] == [[3100, 5100]]
    assert doc["tracks"]["boo"] == [] and doc["gaps"]["boo"] == [[0, 5100]]


@pytest.mark.parametrize("age, ok", [(0.0, True), (0.5, True), (0.5001, False), (-0.05, True), (-0.0501, False),
                                     (float("nan"), False), (None, False)])
def test_pose_is_fresh_matches_the_game_manager_limits(age, ok):
    assert pose_is_fresh(age) is ok


# ---- 사건 ----
def test_each_event_kind_is_made_once_with_its_fields_and_the_pumpkin_position():
    sim = Sim()
    sim.step(pumpkin=(1.0, 2.0, 0.0), collected=("c1",), hp=3)   # 첫 스냅샷은 기준선일 뿐 사건이 아니다
    sim.run(0.5, pumpkin=(1.0, 2.0, 0.0))
    sim.step(pumpkin=(1.5, 2.5, 0.0), collected=("c1", "c2"))
    sim.step(treated=("t1",))
    sim.step(hp=2)
    sim.step(items_collected=("i1",))
    sim.step(freeze_remaining_s=5.0)
    sim.step(freeze_remaining_s=4.9)                   # 계속 켜져 있어도 새 사건이 아니다
    sim.step(bs="chase", sg=1.0)
    sim.step(hp=3)                                     # 하트가 늘어난 것은 피격이 아니다
    events = {e["kind"]: e for e in sim.finish()["events"]}

    assert events["CANDY"] == {"t": 600, "kind": "CANDY", "actor": "pumpkin", "candy_id": "c2", "x": 1.5, "y": 2.5}
    assert events["TREAT"]["id"] == "t1"
    assert events["HIT"] == {"t": 800, "kind": "HIT", "actor": "boo", "target": "pumpkin", "hp": 2, "x": 1.5, "y": 2.5}
    assert (events["ITEM_PICKUP"]["item_id"], events["ITEM_PICKUP"]["item_kind"]) == ("i1", "hourglass")
    assert (events["ITEM_USE"]["item_kind"], events["ITEM_USE"]["duration_s"]) == ("hourglass", 5.0)
    assert (events["BOO_STATE"]["from"], events["BOO_STATE"]["to"], events["BOO_STATE"]["sg"]) == ("patrol", "chase", 1.0)


def test_event_position_is_null_when_the_pumpkin_was_never_seen():
    sim = Sim()
    sim.step(pumpkin=None, boo=None)
    sim.step(pumpkin=None, collected=("c1",))          # 위치를 한 번도 못 받았다: 0으로 채우지 않는다
    assert [(e["x"], e["y"]) for e in sim.finish()["events"]] == [(None, None)]


def test_event_position_is_null_when_the_pumpkin_pose_is_older_than_half_a_second():
    sim = Sim()
    sim.step(pumpkin=(1.0, 1.0, 0.0))
    sim.run(0.3, pumpkin=None)
    sim.step(pumpkin=None, hp=2)                       # 마지막 위치가 0.4초 전: 아직 쓸 수 있다
    sim.run(0.3, pumpkin=None)
    sim.step(pumpkin=None, collected=("c1",))          # 0.8초 전: 쓸 수 없다
    hit, candy = sim.finish()["events"]
    assert (hit["x"], hit["y"]) == (1.0, 1.0) and (candy["x"], candy["y"]) == (None, None)


# ---- 의심 게이지 ----
def test_gauge_records_first_big_changes_and_state_changes_with_interval_and_clamping():
    sim = Sim()
    sim.step(sg=0.0)
    sim.run(1.0, sg=0.0)                                # 변화 없음: 더 기록하지 않는다
    sim.step(sg=0.02)                                   # 0.05 미만: 기록 안 함
    sim.step(sg=0.30)                                   # 크게 변함
    sim.step(sg=0.32, bs="suspect")                     # 작은 변화여도 상태가 바뀌면 강제 기록
    sim.step(sg=0.9)                                    # 0.1초 뒤: 최소 간격 전이라 기록 안 함
    sim.step(sg=0.9)
    sim.step(sg=float("nan"))                           # 쓰레기 값은 무시
    sim.step(sg=2.0)                                    # 1로 자른다
    assert sim.finish()["sg"] == [[0, 0.0], [1200, 0.3], [1300, 0.32], [1500, 0.9], [1700, 1.0]]


# ---- 상한 ----
@pytest.mark.parametrize("cap", ["events", "track", "gauge"])
def test_reaching_a_cap_means_no_replay_for_this_round(monkeypatch, cap):
    """상한에 닿으면 그 판의 리플레이는 만들지 않는다 (finish가 ReplayOverflow, 기록기는 끝난다)."""
    monkeypatch.setattr(rr, {"events": "MAX_EVENTS", "track": "MAX_TRACK_POINTS", "gauge": "MAX_TRACK_POINTS"}[cap], 3)
    sim = Sim()
    sim.step(pumpkin=(0.0, 0.0, 0.0))
    for i in range(1, 20):
        sim.step(pumpkin=(0.2 * i if cap == "track" else 0.0, 0.0, 0.0), hp=3 - i if cap == "events" else 3, sg=0.1 * i if cap == "gauge" else 0.0,
                 bs="patrol" if cap != "gauge" else ("chase" if i % 2 else "patrol"))
    assert sim.rec.overflowed
    with pytest.raises(rr.ReplayOverflow):
        sim.finish()
    assert not sim.rec.active


def test_below_the_caps_the_replay_is_made(monkeypatch):
    monkeypatch.setattr(rr, "MAX_EVENTS", 3)
    sim = Sim()
    sim.step()
    sim.step(hp=2)
    sim.step(hp=1)                                       # 사건 2개: 상한(3) 아래
    assert not sim.rec.overflowed and len(sim.finish()["events"]) == 2


# ---- 레벨 지문 ----
def test_level_fp_is_stable_and_sees_only_layout_and_map_changes():
    level = {"_common_level": {"frame_id": "map", "layout": {"candies": [{"position": {"x": 0.0, "y": 1.0}}]}, "rules": {"t": 1}},
             "map": {"res": 0.05, "w": 4, "h": 4, "ox": -1.0, "oy": -1.0, "occ": [[0]]}, "name": "A"}
    fp = level_fp(level)
    assert fp.startswith("sha256:") and len(fp) == 71 and level_fp(json.loads(json.dumps(level))) == fp
    other = json.loads(json.dumps(level))
    other["name"], other["_common_level"]["rules"]["t"], other["map"]["occ"] = "B", 99, [[1]]   # 규칙·이름·점유 격자는 지문과 무관
    assert level_fp(other) == fp
    for change in (lambda c: c["_common_level"]["layout"]["candies"][0]["position"].__setitem__("x", 0.25),
                   lambda c: c["map"].__setitem__("ox", -0.95), lambda c: c["_common_level"].__setitem__("frame_id", "odom")):
        changed = json.loads(json.dumps(level))
        change(changed)
        assert level_fp(changed) != fp


# ---- 끝 ----
def test_finish_fills_meta_and_a_finished_or_discarded_round_cannot_finish_again():
    sim = Sim(level=3, mock=False)
    with pytest.raises(RuntimeError):                    # 진행이 없으면 문서를 못 만든다
        sim.rec.finish(1000)
    sim.step()
    sim.run(2.0)
    meta = sim.finish(timer_ms=1800, duration_ms=2500)["meta"]
    assert (meta["level"], meta["mock"], meta["timer_ms"], meta["duration_ms"], meta["level_fp"]) == (3, False, 1800, 2500, FP)
    with pytest.raises(RuntimeError):
        sim.rec.finish(1000)
    sim.step()                                           # 끝난 뒤의 스냅샷은 무시

    sim = Sim()
    sim.step()
    sim.rec.discard()
    sim.step()
    with pytest.raises(RuntimeError):
        sim.rec.finish(1000)


# ---- 프런트와의 계약 ----
def test_frontend_sample_has_the_same_shape_as_a_real_recorder_document():
    """프런트 재생 엔진 시험이 쓰는 샘플(frontend/test/fixtures/replay-sample.json)이 기록기 출력과 계속 맞는지 지킨다.
    형식(FMT)을 바꾸면 이 시험이 실패하므로 샘플을 새 기록기로 다시 만들어야 한다."""
    sim = Sim()
    sim.step()
    sim.run(1.0)
    real = sim.finish()
    sample = json.loads((Path(__file__).resolve().parents[2] / "frontend" / "test" / "fixtures" / "replay-sample.json").read_text(encoding="utf-8"))
    assert set(sample) == set(real) and set(sample["meta"]) == set(real["meta"]) and sample["meta"]["fmt"] == FMT
    assert set(sample["gaps"]) == set(real["gaps"]) and sample["gaps"]["pumpkin"]          # 끊김 구간이 있는 샘플
