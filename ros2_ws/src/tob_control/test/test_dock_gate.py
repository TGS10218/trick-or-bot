"""UndockGate 단위 시험: 도크 위·언도킹 중에는 초기 위치를 알리지 않고, 도크 밖에서 멈춘 뒤에만 허용한다."""

from tob_control.dock_gate import UndockGate


def test_도크_위에서는_기다린다():
    g = UndockGate(born_s=0.0)
    g.update_docked(True)
    ok, why = g.ready(30.0)
    assert not ok and '도크 위' in why


def test_dock_status가_없으면_대기_시간_뒤_허용():
    g = UndockGate(born_s=0.0, status_wait_s=5.0)
    assert not g.ready(1.0)[0]
    assert g.ready(5.0)[0]


def test_언도킹_회전_중에는_기다리고_멈춘_뒤_허용():
    g = UndockGate(born_s=0.0, settle_s=2.0)
    g.update_docked(True)
    g.update_docked(False)                    # 도크에서 떨어졌지만 아직 후진·회전 중
    g.update_motion(-0.05, 0.0, 10.0)
    g.update_motion(0.0, 0.8, 11.0)
    assert not g.ready(11.5)[0]               # 마지막 움직임 0.5 s 전
    g.update_motion(0.0, 0.0, 12.0)
    assert not g.ready(12.9)[0]               # 정지 0.9 s 전
    assert g.ready(13.1)[0]                   # 마지막 움직임 2.1 s 전


def test_이미_도크_밖에서_가만히_있으면_바로_허용():
    g = UndockGate(born_s=0.0)
    g.update_docked(False)
    g.update_motion(0.0, 0.0, 1.0)
    assert g.ready(1.0)[0]


def test_odom을_못_받아도_도크_밖이면_허용():
    g = UndockGate(born_s=0.0)
    g.update_docked(False)
    assert g.ready(1.0)[0]
