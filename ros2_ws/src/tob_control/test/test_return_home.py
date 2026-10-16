"""return_home_node의 순수 계산 부분(절차 DockSequence, 도크 앞 위치 계산) 단위 시험. ROS 환경을 source한 셸에서 실행한다."""
import math

from tob_control.return_home_node import DockAct, DockPhase, DockSequence, load_stage_pose

LEVEL = __file__.rsplit('/ros2_ws/', 1)[0] + '/ros2_ws/src/tob_game/config/levels/level1.yaml'


def test_정상_절차():
    d = DockSequence()
    assert d.phase == DockPhase.IDLE and d.take_action() == DockAct.NONE
    d.start()
    assert d.phase == DockPhase.NAV and d.take_action() == DockAct.SEND_NAV
    assert d.take_action() == DockAct.NONE          # 한 번만 돌려준다
    d.on_nav_result(True)
    assert d.phase == DockPhase.DOCK and d.take_action() == DockAct.SEND_DOCK
    d.on_dock_result(True)
    assert d.phase == DockPhase.DONE and not d.active


def test_이동_실패는_정해진_횟수까지_재시도():
    d = DockSequence(nav_tries=3)
    d.start(); d.take_action()
    for n in (1, 2):
        d.on_nav_result(False)
        assert d.phase == DockPhase.NAV and d.take_action() == DockAct.SEND_NAV, n
    d.on_nav_result(False)
    assert d.phase == DockPhase.FAILED and d.take_action() == DockAct.NONE


def test_도킹_실패는_재시도_뒤_멈춤():
    d = DockSequence(dock_tries=2)
    d.start(); d.take_action(); d.on_nav_result(True); d.take_action()
    d.on_dock_result(False)
    assert d.phase == DockPhase.DOCK and d.take_action() == DockAct.SEND_DOCK
    d.on_dock_result(False)
    assert d.phase == DockPhase.FAILED


def test_이미_도킹이면_바로_끝():
    d = DockSequence()
    d.on_already_docked()
    assert d.phase == DockPhase.DONE
    d.start()                                        # 끝난 것을 다시 시작하지 않는다
    assert d.phase == DockPhase.DONE and d.take_action() == DockAct.NONE


def test_reset과_엉뚱한_단계의_결과_무시():
    d = DockSequence()
    d.on_nav_result(True)                            # IDLE에서 온 결과는 무시
    assert d.phase == DockPhase.IDLE
    d.start(); d.take_action(); d.reset()
    assert d.phase == DockPhase.IDLE and d.take_action() == DockAct.NONE
    d.start(); d.take_action()
    d.on_dock_result(True)                           # NAV에서 온 도킹 결과는 무시
    assert d.phase == DockPhase.NAV


def test_이미_도크_앞이면_이동_없이_도킹():
    d = DockSequence()
    d.start(skip_nav=True)
    assert d.phase == DockPhase.DOCK and d.take_action() == DockAct.SEND_DOCK
    d.on_dock_result(True)
    assert d.phase == DockPhase.DONE


def test_도크_앞은_시작_자리에서_도크를_바라봄():
    x, y, yaw = load_stage_pose(LEVEL, 'boo')        # 시작 (-3.37, -1.61, 2026-10-12 변경) 방향 +1.57 → 도크 쪽은 반대
    assert abs(x + 3.37) < 1e-9 and abs(y + 1.61) < 1e-9
    assert abs(abs(yaw) - (math.pi - 1.57)) < 0.01 or abs(yaw - (1.57 - math.pi)) < 0.01
    x2, y2, _ = load_stage_pose(LEVEL, 'boo', 0.3)   # 시작 방향(+y)으로 0.3 m 더 나와 선다
    assert abs(y2 - (-1.61 + 0.3)) < 0.01
    p = load_stage_pose(LEVEL, 'pumpkin')
    assert abs(p[0] + 0.7) < 1e-9 and abs(p[1] - 3.0) < 1e-9


if __name__ == '__main__':
    import sys
    fails = 0
    for name, fn in list(globals().items()):
        if name.startswith('test_') and callable(fn):
            try:
                fn(); print('OK  ', name)
            except AssertionError as exc:
                fails += 1; print('FAIL', name, exc)
    sys.exit(1 if fails else 0)


def _가짜_복귀_노드(pose_x, align=True):
    """빠져나오기(_exit_start·_exit_tick)만 시험하려고 만든 가짜 node. 직진·회전 명령을 odom에 그대로 적분한다."""
    from types import SimpleNamespace
    from tob_control.return_home_node import ReturnHomeNode

    class Time:
        def __init__(self, ns): self.nanoseconds = ns
        def __sub__(self, o): return Time(self.nanoseconds - o.nanoseconds)

    n = SimpleNamespace(
        _odom=(0.0, 0.0, 0.0), _pose=(pose_x, -1.6, 0.0), _exit_off=0.0, _exit_phase='', _exit_legs=[],
        _exit_align_on=align, _exit_lidar_on=False, _scan=None, _scan_rx=None, _exit_align_x=-4.6, _exit_align_max=0.4, _exit_shift_x=0.0, _exit_heading=math.pi / 2, _exit_dist=1.0,
        _exit_cur_heading=math.pi / 2, _exit_cur_dist=1.0, _exit_speed=0.08, _exit_zone=(-4.6, -1.8, 0.25),
        _latched=True, _t=0, cmd=(0.0, 0.0), log=[])
    n._motion_allowed = lambda: True
    n.get_clock = lambda: SimpleNamespace(now=lambda: Time(n._t))
    n.get_logger = lambda: SimpleNamespace(info=lambda m: n.log.append(m), warn=lambda m: n.log.append(m))
    n._exit_publish = lambda lin, ang: setattr(n, 'cmd', (lin, ang))
    n._exit_start_fn = lambda: ReturnHomeNode._exit_start(n, Time(n._t))
    n._exit_tick_fn = lambda: ReturnHomeNode._exit_tick(n)
    return n


def _빠져나오기_실행(n):
    """0.1초 간격으로 돌리며 odom을 적분하고, 지나간 map 좌표 경로를 돌려준다."""
    n._exit_start_fn()
    x, y, yaw = n._pose[0], n._pose[1], 0.0
    path = [(x, y)]
    for _ in range(3000):
        n._t += 100_000_000
        n._odom = (x - n._pose[0], y - n._pose[1], yaw)     # odom 원점은 시작 자리, 방향은 map과 같다
        n._exit_tick_fn()
        if n._exit_phase == 'DONE':
            break
        lin, ang = n.cmd
        yaw += ang * 0.1
        x += lin * math.cos(yaw) * 0.1
        y += lin * math.sin(yaw) * 0.1
        path.append((x, y))
    return path


def test_빠져나오기_전에_통로_가운데로_먼저_옮긴다():
    n = _가짜_복귀_노드(-4.45)           # 10/14 기록처럼 오른쪽 벽에 붙은 끝 자리
    path = _빠져나오기_실행(n)
    assert n._exit_phase == 'DONE'
    xs_at_turn = [p for p in path if abs(p[0] - (-4.6)) < 0.03]
    assert xs_at_turn, '통로 가운데(x=-4.6) 근처를 지나야 한다'
    end = path[-1]
    assert abs(end[0] - (-4.6)) < 0.1, end              # x를 맞춘 채로 +y로 나간다
    assert 0.9 < end[1] - (-1.6) < 1.2, end             # +y로 약 1.0 m


def test_x가_이미_가운데면_x_맞추기를_건너뜀():
    n = _가짜_복귀_노드(-4.58)
    n._exit_start_fn()
    assert len(n._exit_legs) == 0 and n._exit_cur_heading == math.pi / 2


def test_x_맞추기는_최대_거리를_넘지_않는다():
    n = _가짜_복귀_노드(-3.5)            # 위치추정이 크게 틀린 경우
    n._exit_start_fn()
    assert abs(n._exit_cur_dist - 0.4) < 1e-9 and abs(n._exit_cur_heading - math.pi) < 1e-9


def test_x_맞추기를_끄면_예전처럼_바로_빠져나옴():
    n = _가짜_복귀_노드(-4.45, align=False)
    n._exit_start_fn()
    assert n._exit_legs == [] and n._exit_cur_heading == math.pi / 2


def test_exit_shift_x가_있으면_위치추정과_상관없이_먼저_그만큼_옮김():
    n = _가짜_복귀_노드(-4.6)
    n._exit_shift_x = 0.5
    n._exit_start_fn()
    assert abs(n._exit_cur_dist - 0.5) < 1e-9 and n._exit_cur_heading == 0.0
    assert n._exit_legs == [(math.pi / 2, 1.0)]


def test_exit_shift_x가_음수면_x_음의_방향():
    n = _가짜_복귀_노드(-4.6)
    n._exit_shift_x = -0.3
    n._exit_start_fn()
    assert abs(n._exit_cur_dist - 0.3) < 1e-9 and abs(n._exit_cur_heading - math.pi) < 1e-9


def _게임_상태_노드():
    """_on_game·_want_return만 시험하려고 만든 가짜 node."""
    from types import SimpleNamespace
    from tob_control.return_home_node import ReturnHomeNode

    class Time:
        def __init__(self, ns): self.nanoseconds = ns
        def __sub__(self, o): return Time(self.nanoseconds - o.nanoseconds)

    n = SimpleNamespace(_game=None, _game_rx=None, _quit_return=False, _auto=True, _rearm=False, _returned_round=None,
                        _latched=False, _manual=False, _game_timeout=2.0, log=[])
    n.get_clock = lambda: SimpleNamespace(now=lambda: Time(0))
    n.get_logger = lambda: SimpleNamespace(info=lambda m: n.log.append(m), warn=lambda m: n.log.append(m))
    n._age_s = lambda rx: 0.0 if rx is not None else float('inf')
    n._game_running = lambda: ReturnHomeNode._game_running(n)
    n.send = lambda phase, rid='r1': ReturnHomeNode._on_game(n, SimpleNamespace(phase=phase, round_id=rid))
    n.want = lambda: ReturnHomeNode._want_return(n)
    return n


def test_일시정지_중_종료하면_도크로_복귀한다():
    from tob_interfaces.msg import GameState
    n = _게임_상태_노드()
    n.send(GameState.RUNNING)
    n.send(GameState.PAUSED)
    assert not n.want()                      # 일시정지 중에는 복귀하지 않는다(재개할 수 있다)
    n.send(GameState.READY, '')              # 웹의 '종료' = RESET → READY, round_id 빈 값
    assert n.want()


def test_진행_중_종료도_복귀하고_처음부터_READY이면_복귀하지_않는다():
    from tob_interfaces.msg import GameState
    n = _게임_상태_노드()
    n.send(GameState.READY, '')
    assert not n.want()                      # 게임을 한 적 없는 READY
    n.send(GameState.RUNNING)
    n.send(GameState.READY, '')
    assert n.want()
    n.send(GameState.RUNNING, 'r2')          # 새 게임이 시작되면 중도 종료 표시는 지워진다
    assert not n._quit_return and not n.want()
