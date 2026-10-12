"""capture_monitor(잡힘 규칙 계산기) 단위 시험. ROS 없이 실행한다.

기준은 게임 관리 노드의 규칙(tob_game/rules.py apply_capture, config/levels/level1.yaml rules.capture):
거리 <= 0.70 m인 유효 관측이 2.0 s 이어지면 HIT → 쿨다운 3.0 s → 계속 가까우면 hold를 새로 세어 또 HIT.
"""
import os

from tob_control.capture_monitor import CaptureMonitor, CaptureRule, load_capture_rule

DT = 0.1


def run(mon, seconds, valid=True, distance=0.68):
    """seconds 동안 DT 간격으로 update하고, 조건이 충족된 시각(경과 초) 목록을 돌려준다."""
    hits, t = [], 0.0
    for _ in range(round(seconds / DT)):
        t += DT
        if mon.update(DT, valid, distance).satisfied:
            hits.append(round(t, 1))
    return hits


def test_hit_after_hold_then_cooldown_then_again():
    mon = CaptureMonitor(CaptureRule(0.70, 2.0, 3.0))
    # 가까이 계속 있으면: 첫 표본(0.1 s)에서 누적을 시작해 2.1 s에 첫 HIT, 쿨다운 3.0 s 뒤 다시 시작해 7.1 s에 두 번째 HIT(5 s 주기)
    assert run(mon, 12.2) == [2.1, 7.1, 12.1]


def test_distance_over_limit_resets_hold():
    mon = CaptureMonitor(CaptureRule(0.70, 2.0, 3.0))
    run(mon, 1.5)
    st = mon.update(DT, True, 0.71)       # 기준 초과 → 누적 0
    assert st.hold_s == 0.0 and not st.in_range and '초과' in st.reason
    assert run(mon, 1.9) == []            # 다시 처음부터: 첫 표본은 시작만, 1.9 s 동안 누적은 1.8 s라 모자란다
    assert run(mon, 0.2) == [0.2]         # 0.2 s 더 지나 누적이 2.0 s가 되는 순간


def test_boundary_distance_counts():
    mon = CaptureMonitor(CaptureRule(0.70, 2.0, 3.0))
    assert run(mon, 2.1, distance=0.70) == [2.1]   # 기준 거리와 같으면 잡힘(<=)


def test_lost_detection_resets_hold():
    mon = CaptureMonitor(CaptureRule(0.70, 2.0, 3.0))
    run(mon, 1.9)
    st = mon.update(DT, False, None)
    assert st.hold_s == 0.0 and '감지' in st.reason
    assert run(mon, 2.0) == []            # 끊긴 뒤 다시 2.0 s를 채우려면 첫 표본 포함 2.1 s가 필요하다


def test_unknown_or_bad_distance_resets():
    mon = CaptureMonitor(CaptureRule())
    run(mon, 1.0)
    for bad in (None, float('nan'), float('inf'), -0.1):
        st = mon.update(DT, True, bad)
        assert st.hold_s == 0.0 and not st.satisfied


def test_cooldown_runs_even_without_observation():
    mon = CaptureMonitor(CaptureRule(0.70, 2.0, 3.0))
    assert run(mon, 2.1) == [2.1]
    run(mon, 3.0, valid=False)            # 쿨다운은 관측이 없어도 시간이 흐르면 줄어든다
    st = mon.update(DT, True, 0.68)
    assert st.cooldown_left_s == 0.0 and st.in_range and '쿨다운' not in st.reason


def test_confirm_hit_restarts_cooldown_and_reset():
    mon = CaptureMonitor(CaptureRule(0.70, 2.0, 3.0))
    run(mon, 1.0)
    mon.confirm_hit()
    st = mon.update(DT, True, 0.68)
    assert st.cooldown_left_s > 2.8 and st.hold_s == 0.0 and '쿨다운' in st.reason
    mon.reset()
    mon.update(DT, True, 0.68)                       # 첫 표본은 누적을 시작만 한다
    assert mon.update(DT, True, 0.68).hold_s > 0.0   # 쿨다운도 지워져 바로 세기 시작


def test_load_rule_from_team_level_file():
    here = os.path.dirname(__file__)
    path = os.path.join(here, '..', '..', 'tob_game', 'config', 'levels', 'level1.yaml')
    rule, problem = load_capture_rule(path)
    assert problem == '' and (rule.distance_m, rule.hold_s, rule.cooldown_s) == (0.70, 2.0, 3.0)


def test_load_rule_falls_back_to_default():
    rule, problem = load_capture_rule('')
    assert problem and rule == CaptureRule()
    rule, problem = load_capture_rule('/nonexistent/level.yaml')
    assert problem and rule == CaptureRule()
