"""boo_fsm 시나리오 시험(ROS 없이 실행)."""

from tob_control.boo_fsm import Behavior, BooFsm, CmdKind, FsmConfig

PATROL = [(1.0, 0.0), (2.0, 0.0)]
SEEN = (3.0, 1.0)


def make(**kw):
    fsm = BooFsm(FsmConfig(**kw), PATROL)
    fsm.set_enabled(True)
    return fsm


def run(fsm, seconds, seen, dt=0.1):
    cmd = None
    for _ in range(round(seconds / dt)):
        cmd = fsm.step(dt, seen)
    return cmd


def test_idle_until_enabled():
    fsm = BooFsm(FsmConfig(), PATROL)
    assert fsm.step(0.1, None).kind == CmdKind.NONE
    assert fsm.behavior == Behavior.IDLE


def test_patrol_goes_to_first_point_then_next_after_arrival():
    fsm = make()
    cmd = fsm.step(0.1, None)
    assert fsm.behavior == Behavior.PATROL
    assert (cmd.kind, cmd.target) == (CmdKind.GOTO, PATROL[0])
    fsm.on_nav_result(success=True)
    assert fsm.step(0.1, None).target == PATROL[1]
    fsm.on_nav_result(success=True)
    assert fsm.step(0.1, None).target == PATROL[0]


def test_seen_makes_suspect_and_stops():
    fsm = make()
    cmd = fsm.step(0.1, SEEN)
    assert fsm.behavior == Behavior.SUSPECT
    assert cmd.kind == CmdKind.STOP


def test_suspicion_fills_to_chase_in_fill_time():
    fsm = make(suspicion_fill_s=3.0)
    run(fsm, 2.5, SEEN)
    assert fsm.behavior == Behavior.SUSPECT
    assert 0.7 < fsm.suspicion < 0.95
    cmd = run(fsm, 0.7, SEEN)
    assert fsm.behavior == Behavior.CHASE
    assert cmd.kind == CmdKind.GOTO and cmd.target == SEEN


def test_suspicion_decays_back_to_patrol():
    fsm = make(suspicion_fill_s=3.0, suspicion_decay_s=2.0)
    run(fsm, 1.5, SEEN)
    assert fsm.behavior == Behavior.SUSPECT
    run(fsm, 2.5, None)
    assert fsm.behavior == Behavior.PATROL
    assert fsm.suspicion == 0.0


def test_chase_follows_latest_seen_position():
    fsm = make(suspicion_fill_s=0.5)
    run(fsm, 0.8, SEEN)
    assert fsm.behavior == Behavior.CHASE
    cmd = fsm.step(0.1, (4.0, 1.0))
    assert cmd.kind == CmdKind.GOTO and cmd.target == (4.0, 1.0)


def test_lost_goes_search_to_last_seen_then_patrol_lv1():
    fsm = make(suspicion_fill_s=0.5, lost_timeout_s=1.0, search_hold_s=0.0, look_around=False)
    run(fsm, 0.8, SEEN)
    cmd = run(fsm, 1.2, None)
    assert fsm.behavior == Behavior.SEARCH
    assert cmd.kind in (CmdKind.GOTO, CmdKind.NONE)
    fsm.on_nav_result(success=True)
    fsm.step(0.1, None)
    assert fsm.behavior == Behavior.PATROL
    assert fsm.last_seen == SEEN   # 기억은 남아도 새 관측으로 쓰지 않는다


def test_search_hold_waits_after_arrival():
    fsm = make(suspicion_fill_s=0.5, lost_timeout_s=0.5, search_hold_s=1.0, look_around=False)
    run(fsm, 0.8, SEEN)
    run(fsm, 0.8, None)
    assert fsm.behavior == Behavior.SEARCH
    fsm.on_nav_result(success=True)
    run(fsm, 0.5, None)
    assert fsm.behavior == Behavior.SEARCH
    run(fsm, 0.7, None)
    assert fsm.behavior == Behavior.PATROL


def _to_search_arrived(**kw):
    fsm = make(suspicion_fill_s=0.5, lost_timeout_s=0.5, **kw)
    run(fsm, 0.8, SEEN)
    run(fsm, 0.8, None)
    assert fsm.behavior == Behavior.SEARCH
    fsm.on_nav_result(success=True)
    return fsm


def test_search_looks_around_once_on_arrival_then_patrols_when_done():
    fsm = _to_search_arrived(look_around=True, search_hold_s=0.5)
    assert fsm.step(0.1, None).kind == CmdKind.LOOK
    assert run(fsm, 2.0, None).kind == CmdKind.NONE   # 두리번거리는 동안 다시 명령하지 않고 수색을 유지한다
    assert fsm.behavior == Behavior.SEARCH
    fsm.on_look_done()
    run(fsm, 0.3, None)
    assert fsm.behavior == Behavior.SEARCH            # search_hold_s는 두리번거리기가 끝난 뒤부터 센다
    run(fsm, 0.4, None)
    assert fsm.behavior == Behavior.PATROL


def test_search_look_timeout_ends_search_even_without_done():
    fsm = _to_search_arrived(look_around=True, look_timeout_s=2.0)
    assert fsm.step(0.1, None).kind == CmdKind.LOOK
    run(fsm, 1.5, None)
    assert fsm.behavior == Behavior.SEARCH
    run(fsm, 0.8, None)
    assert fsm.behavior == Behavior.PATROL


def test_search_look_not_counted_in_search_timeout():
    # 가는 데 쓴 시간 + 두리번거리는 시간이 search_timeout_s를 넘어도 두리번거리기는 끝까지 한다
    fsm = make(suspicion_fill_s=0.5, lost_timeout_s=0.5, search_timeout_s=2.0, look_around=True, look_timeout_s=10.0)
    run(fsm, 0.8, SEEN)
    run(fsm, 0.8, None)
    run(fsm, 1.0, None)
    fsm.on_nav_result(success=True)
    assert fsm.step(0.1, None).kind == CmdKind.LOOK
    run(fsm, 3.0, None)
    assert fsm.behavior == Behavior.SEARCH


def test_search_look_stops_if_pumpkin_seen_again():
    fsm = _to_search_arrived(look_around=True)
    assert fsm.step(0.1, None).kind == CmdKind.LOOK
    fsm.step(0.1, (5.0, 5.0))
    assert fsm.behavior == Behavior.CHASE
    fsm.on_look_done()   # 늦게 온 알림은 CHASE에서는 무시된다
    assert fsm.step(0.1, (5.0, 5.0)).kind == CmdKind.GOTO


def test_search_without_look_skips_directly():
    fsm = _to_search_arrived(look_around=False)
    fsm.step(0.1, None)
    assert fsm.behavior == Behavior.PATROL


def test_search_reacquire_returns_to_chase():
    fsm = make(suspicion_fill_s=0.5, lost_timeout_s=0.5)
    run(fsm, 0.8, SEEN)
    run(fsm, 0.8, None)
    assert fsm.behavior == Behavior.SEARCH
    fsm.step(0.1, (5.0, 5.0))
    assert fsm.behavior == Behavior.CHASE


def test_search_timeout_returns_to_patrol():
    fsm = make(suspicion_fill_s=0.5, lost_timeout_s=0.5, search_timeout_s=3.0)
    run(fsm, 0.8, SEEN)
    run(fsm, 0.8, None)
    run(fsm, 3.5, None)
    assert fsm.behavior == Behavior.PATROL


def test_patrol_failure_is_not_arrival_and_stops_after_limit():
    fsm = make(max_goal_failures=2)
    fsm.step(0.1, None)
    fsm.on_nav_result(success=False)
    fsm.on_nav_result(success=False)
    cmd = fsm.step(0.1, None)
    assert cmd.kind == CmdKind.STOP


def test_patrol_success_resets_failures():
    fsm = make(max_goal_failures=2)
    fsm.step(0.1, None)
    fsm.on_nav_result(success=False)
    fsm.on_nav_result(success=True)
    fsm.on_nav_result(success=False)
    assert fsm.step(0.1, None).kind == CmdKind.GOTO


def test_disable_returns_idle_and_clears_memory():
    fsm = make(suspicion_fill_s=0.5)
    run(fsm, 0.8, SEEN)
    assert fsm.behavior == Behavior.CHASE
    fsm.set_enabled(False)
    assert fsm.behavior == Behavior.IDLE
    assert fsm.last_seen is None and fsm.suspicion == 0.0
    assert fsm.step(0.1, SEEN).kind == CmdKind.NONE


def test_canceled_result_is_ignored():
    fsm = make()
    fsm.step(0.1, None)
    fsm.on_nav_result(success=False, canceled=True)
    assert fsm.step(0.1, None).target == PATROL[0]


def test_failure_stop_is_released_after_hold():
    fsm = make(max_goal_failures=2, failure_hold_s=1.0)
    fsm.step(0.1, None)
    fsm.on_nav_result(success=False)
    fsm.on_nav_result(success=False)
    assert fsm.step(0.1, None).kind == CmdKind.STOP
    assert run(fsm, 1.5, None).kind in (CmdKind.STOP, CmdKind.GOTO)
    assert fsm.step(0.1, None).kind == CmdKind.GOTO   # 쉬었다가 다시 시도


def test_reset_clears_memory_and_restarts_from_first_patrol_point():
    """라운드가 바뀌어 reset하면 의심 게이지·마지막 관측·순찰 지점 번호가 지워지고, 다시 켜야 움직인다(개발팀장 지시 2026-10-11)."""
    fsm = make()
    fsm.step(0.1, None)
    fsm.on_nav_result(success=True)           # 순찰 지점 1을 지나 번호가 올라간다
    fsm.step(0.1, SEEN)
    run(fsm, 3.2, SEEN)
    assert fsm.behavior == Behavior.CHASE and fsm.last_seen == SEEN
    fsm.reset()
    assert fsm.behavior == Behavior.IDLE
    assert fsm.suspicion == 0.0 and fsm.last_seen is None
    assert fsm.step(0.1, SEEN).kind == CmdKind.NONE      # 다시 켜기 전에는 아무것도 하지 않는다
    fsm.set_enabled(True)
    cmd = fsm.step(0.1, None)
    assert fsm.behavior == Behavior.PATROL
    assert (cmd.kind, cmd.target) == (CmdKind.GOTO, PATROL[0])


def test_far_sighting_starts_suspect_and_chase_after_three_seconds():
    """거리 조건이 없다: 지도 끝처럼 먼 좌표에서 보여도 곧바로 의심하고, 계속 보이면 3초 뒤 추격한다(개발팀장 지시 2026-10-11)."""
    fsm = make()
    far = (50.0, 50.0)
    fsm.step(0.1, None)
    fsm.step(0.1, far)
    assert fsm.behavior == Behavior.SUSPECT
    run(fsm, 2.7, far)
    assert fsm.behavior == Behavior.SUSPECT
    assert fsm.suspicion < 1.0
    cmd = run(fsm, 0.4, far)
    assert fsm.behavior == Behavior.CHASE
    assert (cmd.kind, cmd.target) == (CmdKind.GOTO, far)
