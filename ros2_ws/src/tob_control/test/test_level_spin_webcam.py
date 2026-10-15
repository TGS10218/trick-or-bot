"""레벨 3~5 순찰 지점 한 바퀴 돌기·무작위 순서·레벨별 게이지/속도, 웹캠 관측 병합 단위 시험(순수 로직, 로봇 없음)."""

from types import SimpleNamespace

import pytest

pytest.importorskip('rclpy')
pytest.importorskip('tob_interfaces')

import rclpy.time
from rclpy.clock import ClockType
from tob_interfaces.msg import TargetObservation

from tob_control.boo_controller_node import BooControllerNode
from tob_control.boo_fsm import Behavior, BooFsm, CmdKind, DashTimer, FsmConfig

PTS = [(0.0, 0.0), (1.0, 0.0), (2.0, 0.0), (3.0, 0.0), (4.0, 0.0)]


def fsm(spin=(), rnd=False, pts=PTS, **cfg):
    f = BooFsm(FsmConfig(**cfg), pts)
    f.set_patrol_points(pts, spin_indices=spin, random_order=rnd)
    f.set_enabled(True)
    return f


def test_한_바퀴_도는_지점은_돌기가_끝나야_다음_지점으로_간다():
    f = fsm(spin=[0])
    assert f.step(0.1, None).kind == CmdKind.GOTO and f.step(0.1, None).target == PTS[0]
    f.on_nav_result(True)
    assert f.step(0.1, None).kind == CmdKind.SPIN
    assert f.step(0.1, None).kind == CmdKind.NONE          # 도는 동안 기다린다
    f.on_patrol_spin_done()
    cmd = f.step(0.1, None)
    assert cmd.kind == CmdKind.GOTO and cmd.target == PTS[1]


def test_돌기_알림이_없어도_시간이_지나면_다음_지점():
    f = fsm(spin=[0], patrol_spin_timeout_s=2.0)
    f.step(0.1, None)
    f.on_nav_result(True)
    assert f.step(0.1, None).kind == CmdKind.SPIN
    for _ in range(19):
        assert f.step(0.1, None).kind == CmdKind.NONE
    cmd = f.step(0.1, None)
    assert cmd.kind == CmdKind.GOTO and cmd.target == PTS[1]


def test_돌기_도중_펌킨을_보면_의심으로_가고_돌아와도_같은_지점부터():
    f = fsm(spin=[0])
    f.step(0.1, None)
    f.on_nav_result(True)
    assert f.step(0.1, None).kind == CmdKind.SPIN
    cmd = f.step(0.1, (5.0, 5.0))
    assert f.behavior == Behavior.SUSPECT and cmd.kind == CmdKind.STOP
    f.on_patrol_spin_done()      # 늦게 온 돌기 끝 알림은 무시된다
    assert f._patrol_index == 0 and not f._spin_pending


def test_도착_실패한_돌기_지점은_돌지_않고_다음으로():
    f = fsm(spin=[0])
    f.step(0.1, None)
    f.on_nav_result(False)
    assert f.step(0.1, None).target == PTS[1]


def test_돌기_지점이_아니면_예전처럼_바로_다음_지점():
    f = fsm(spin=[2])
    f.step(0.1, None)
    f.on_nav_result(True)
    assert f.step(0.1, None).target == PTS[1]


def test_무작위_순서는_같은_지점을_연속으로_고르지_않고_모두_방문한다():
    f = fsm(rnd=True)
    f._rng.seed(7)
    seen, prev = set(), f._patrol_index
    for _ in range(300):
        f._advance_patrol()
        assert f._patrol_index != prev
        prev = f._patrol_index
        seen.add(prev)
    assert seen == set(range(5))


def test_순서_고정이면_차례대로_돈다():
    f = fsm()
    order = []
    for _ in range(7):
        order.append(f._patrol_index)
        f._advance_patrol()
    assert order == [0, 1, 2, 3, 4, 0, 1]


def test_레벨_3_4_5_적용_시_도착_돌기_무작위_게이지_속도():
    logs = []
    n = SimpleNamespace(
        _level=0, _fsm=BooFsm(FsmConfig(), PTS[:2]), _patrol_default=PTS[:2], _patrol_by_level={3: PTS, 4: PTS, 5: PTS},
        _spin_by_level={3: [0, 3], 4: [0, 1, 2, 3, 4], 5: [0, 1, 2, 3, 4]}, _random_by_level={3: False, 4: True, 5: True},
        _fill_by_level={3: 2.0, 4: 1.5, 5: 1.2}, _speed_by_level={3: 0.18, 4: 0.20, 5: 0.22}, _fill_default=3.0, _base_speed=0.12,
        _speed_enabled=True, _speed_want=None, _dash_by_level={5: 30.0}, _dash_timer=DashTimer(),
        get_logger=lambda: SimpleNamespace(info=logs.append))
    n._apply_level = BooControllerNode._apply_level.__get__(n)
    n._apply_level(3)
    assert n._fsm._spin_flags == [True, False, False, True, False] and not n._fsm._random_order
    assert n._fsm.cfg.suspicion_fill_s == 2.0 and n._speed_want == 0.18
    n._apply_level(4)
    assert n._fsm._random_order and all(n._fsm._spin_flags) and n._speed_want == 0.20
    n._apply_level(1)       # Lv1은 전용 경로가 없으므로 기본 경로·기본 게이지·기본 속도
    assert n._fsm.patrol_points == PTS[:2] and n._fsm.cfg.suspicion_fill_s == 3.0 and n._speed_want == 0.12
    assert not any(n._fsm._spin_flags) and not n._fsm._random_order
    n._apply_level(5)       # Lv5만 30초마다 돌진, 속도는 레벨 속도 0.22 그대로
    assert n._dash_timer.interval_s == 30.0 and n._speed_want == 0.22
    n._apply_level(4)
    assert n._dash_timer.interval_s == 0.0


# ---- 웹캠 관측 병합 ----

NOW = 1_000_000_000_000


def clock(ns):
    return lambda: SimpleNamespace(now=lambda: rclpy.time.Time(nanoseconds=ns, clock_type=ClockType.ROS_TIME))


def wobs(source='webcam1', x=1.0, y=2.0, detected=True, map_valid=True, age_ns=100_000_000):
    m = TargetObservation()
    m.source, m.detected, m.map_valid, m.confidence = source, detected, map_valid, 0.9
    t = rclpy.time.Time(nanoseconds=NOW - age_ns, clock_type=ClockType.ROS_TIME).to_msg()
    m.header.stamp = t
    m.target_position.header.frame_id, m.target_position.header.stamp = 'map', t
    m.target_position.point.x, m.target_position.point.y = x, y
    return m


def bnode(**kw):
    ns = dict(_webcam_on=True, _webcam_sources=['webcam1', 'webcam2'], _webcam={}, _frame='map', _obs_timeout=0.5,
              _min_conf=0.0, _cloak_active=False, _cloak_blocks_webcams=False, _observations_after_cloak=None,
              _round_start=rclpy.time.Time(nanoseconds=0, clock_type=ClockType.ROS_TIME), _direct_seen_at=None, _webcam_dropped=0,
              _seen_is_direct=False, get_clock=clock(NOW))
    ns.update(kw)
    n = SimpleNamespace(**ns)
    for name in ('_webcam_point', '_seen_point', '_on_webcam', '_age_s', '_low_confidence', '_cloak_blocks_source'):
        setattr(n, name, getattr(BooControllerNode, name).__get__(n))
    return n


def feed(n, msg):
    n._on_webcam(msg)


def test_웹캠만_유효하면_웹캠_좌표로_의심한다():
    n = bnode(_direct_point=lambda: None)
    feed(n, wobs(x=1.5, y=2.5))
    assert n._seen_point() == (1.5, 2.5) and not n._seen_is_direct


def test_Boo_카메라가_유효하면_웹캠보다_우선():
    n = bnode(_direct_point=lambda: (9.0, 9.0))
    feed(n, wobs(x=1.5, y=2.5))
    assert n._seen_point() == (9.0, 9.0) and n._seen_is_direct


def test_Boo_카메라가_보는_동안_도착한_웹캠_메시지는_저장하지_않고_버린다():
    n = bnode(_direct_point=lambda: (9.0, 9.0))
    n._seen_point()                      # Boo 카메라 관측이 유효했던 시각이 기록된다
    feed(n, wobs())
    assert n._webcam == {} and n._webcam_dropped == 1


def test_허용하지_않은_출처나_낡은_관측_감지_안_됨은_무시():
    n = bnode(_direct_point=lambda: None)
    feed(n, wobs(source='other'))
    feed(n, wobs(source='webcam1', age_ns=2_000_000_000))
    feed(n, wobs(source='webcam2', detected=False))
    assert n._seen_point() is None


def test_두_웹캠이_모두_유효하면_더_최근에_받은_것():
    n = bnode(_direct_point=lambda: None)
    feed(n, wobs(source='webcam1', x=1.0, y=1.0))
    n.get_clock = clock(NOW + 10_000_000)
    feed(n, wobs(source='webcam2', x=2.0, y=2.0, age_ns=50_000_000))
    n.get_clock = clock(NOW + 20_000_000)
    assert n._seen_point() == (2.0, 2.0)


def test_투명망토가_웹캠을_막으면_웹캠_좌표를_쓰지_않는다():
    n = bnode(_direct_point=lambda: None, _cloak_active=True, _cloak_blocks_webcams=True)
    feed(n, wobs())
    assert n._seen_point() is None
    n2 = bnode(_direct_point=lambda: None, _cloak_active=True, _cloak_blocks_webcams=False)
    feed(n2, wobs())
    assert n2._seen_point() == (1.0, 2.0)      # 망토가 웹캠을 막지 않는 레벨 설정이면 웹캠은 그대로 쓴다


# ---- 돌진(Lv5) ----

from tob_control.boo_fsm import DashTimer


def test_돌진은_펌킨_위치로_가고_도착하면_두리번_뒤_순찰로_복귀한다():
    f = fsm()
    f.step(0.1, None)
    cmd = f.start_dash((9.0, 9.0))
    assert cmd.kind == CmdKind.GOTO and cmd.target == (9.0, 9.0) and f.behavior == Behavior.SEARCH and f.dash_active
    assert f.step(0.1, None).kind == CmdKind.NONE            # 이동 중
    f.on_nav_result(True)                                    # 도착
    assert f.step(0.1, None).kind == CmdKind.LOOK            # 좌우 두리번
    f.on_look_done()
    f.step(0.1, None)
    assert f.behavior == Behavior.PATROL and not f.dash_active


def test_돌진_중_펌킨을_보면_추격으로_넘어간다():
    f = fsm()
    f.step(0.1, None)
    f.start_dash((9.0, 9.0))
    cmd = f.step(0.1, (5.0, 5.0))
    assert f.behavior == Behavior.CHASE and cmd.target == (5.0, 5.0) and not f.dash_active


def test_의심_추격_중이거나_꺼져_있으면_돌진하지_않는다():
    f = fsm()
    f.step(0.1, None)
    f.step(0.1, (5.0, 5.0))                                  # SUSPECT
    assert not f.can_dash() and f.start_dash((9.0, 9.0)).kind == CmdKind.NONE and f.behavior == Behavior.SUSPECT
    g = BooFsm(FsmConfig(), PTS)
    assert not g.can_dash()                                  # 아직 켜지지 않음(IDLE)


def test_돌진은_일반_수색보다_오래_기다린다():
    f = fsm(search_timeout_s=15.0, dash_timeout_s=45.0)
    f.step(0.1, None)
    f.start_dash((9.0, 9.0))
    for _ in range(200):                                     # 20 s: 일반 수색이라면 이미 끝났을 시간
        f.step(0.1, None)
    assert f.behavior == Behavior.SEARCH and f.dash_active
    for _ in range(300):
        f.step(0.1, None)
    assert f.behavior == Behavior.PATROL                     # 45 s가 넘으면 못 간 채로 끝낸다


def test_돌진_타이머는_활성_시간만_세고_30초마다_울린다():
    t = DashTimer(30.0)
    t.tick(10.0, active=False)
    assert not t.due()
    t.tick(29.9, active=True)
    assert not t.due()
    t.tick(0.2, active=True)
    assert t.due()
    t.reset()
    assert not t.due()
    t.retry_in(5.0)
    t.tick(4.9, active=True)
    assert not t.due()
    t.tick(0.2, active=True)
    assert t.due()
    assert not DashTimer(0.0).due()                          # 주기 0이면 돌진 없음


def test_의심_추격_중에는_돌진_주기를_세지_않는다():
    # 2026-10-15 확정: 돌진이 취소된 시점·추격이 끝난 시점부터 30 s를 다시 센다.
    from types import SimpleNamespace
    from tob_control.boo_controller_node import BooControllerNode
    from tob_control.boo_fsm import Behavior, DashTimer

    node = SimpleNamespace(_dash_timer=DashTimer(30.0), _dash_goal=None,
                           _fsm=SimpleNamespace(behavior=Behavior.CHASE, dash_active=False),
                           _last_target=None, _try_dash=lambda: (_ for _ in ()).throw(AssertionError('돌진하면 안 된다')))
    for _ in range(10):
        BooControllerNode._dash_tick(node, 10.0, True)       # 100 s 동안 추격
    assert node._dash_timer.elapsed_s == 0.0
    node._fsm.behavior = Behavior.PATROL
    BooControllerNode._dash_tick(node, 29.0, True)
    assert node._dash_timer.elapsed_s == 29.0
