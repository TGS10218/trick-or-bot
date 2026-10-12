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
