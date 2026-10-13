"""WatchdogLogic 단위 시험: Nav2가 제때 active가 안 되면 다시 시작을 요청하고, 횟수를 다 쓰면 멈춘다."""

import pytest

pytest.importorskip('rclpy')
pytest.importorskip('nav2_msgs')
from tob_control.nav2_watchdog import WatchdogLogic as L


def test_정상_시작은_아무것도_하지_않는다():
    w = L(0.0, startup_grace_s=60.0)
    assert w.on_active_result(False, 5.0) == L.NONE       # 시작하는 중
    assert w.on_active_result(True, 15.0) == L.NONE
    assert w.retries == 0


def test_처음_시작이_grace를_넘기면_다시_시작을_요청():
    w = L(0.0, startup_grace_s=60.0, grace_s=40.0)
    assert w.on_active_result(False, 59.0) == L.NONE
    assert w.on_active_result(False, 60.5) == L.RESTART
    w.restarted(61.0)
    assert w.on_active_result(False, 70.0) == L.NONE       # 다시 시작한 뒤에는 grace_s(40초)를 기다린다
    assert w.on_active_result(False, 101.5) == L.RESTART


def test_횟수를_다_쓰면_포기():
    w = L(0.0, startup_grace_s=10.0, grace_s=10.0, max_retries=2)
    t = 11.0
    for _ in range(2):
        assert w.on_active_result(False, t) == L.RESTART
        w.restarted(t)
        t += 11.0
    assert w.on_active_result(False, t) == L.GIVE_UP


def test_active가_되면_횟수가_0으로_돌아간다():
    w = L(0.0, startup_grace_s=10.0, grace_s=10.0)
    assert w.on_active_result(False, 11.0) == L.RESTART
    w.restarted(11.0)
    assert w.on_active_result(True, 20.0) == L.NONE
    assert w.retries == 0


def test_active였다가_꺼지면_그때부터_센다():
    w = L(0.0, startup_grace_s=10.0, grace_s=10.0)
    assert w.on_active_result(True, 5.0) == L.NONE
    assert w.on_active_result(False, 100.0) == L.NONE      # 꺼진 시각부터 센다(100초 부터)
    assert w.on_active_result(False, 109.0) == L.NONE
    assert w.on_active_result(False, 110.5) == L.RESTART
