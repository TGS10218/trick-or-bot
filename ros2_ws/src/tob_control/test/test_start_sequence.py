"""StartSequence 단위 시험: 도크 위·밖 시작 절차의 순서와 실패 처리."""

import math

from tob_control.start_sequence import StartAct, StartConfig, StartPhase, StartSequence

DOCK = (-3.48, -1.94, -math.pi / 2)
START = (-3.47, -1.90, math.pi / 2)


def cfg(**kw):
    base = dict(dock_pose=DOCK, start_pose=START, status_timeout_s=30.0, pose_wait_s=5.0, confirm_timeout_s=30.0,
                undock_timeout_s=90.0, retry_s=1.0, settle_s=2.0)
    base.update(kw)
    return StartConfig(**base)


def run(seq, t, docked=True, after=None, latest=None, still=99.0, seen=False, busy=False):
    return seq.tick(t, docked, after, latest, still, seen, busy)


def test_도크_위_순서는_도크자리_알림_언도킹_검증_준비완료():
    s = StartSequence(cfg(), 0.0)
    assert run(s, 0.5) == StartAct.PUBLISH_DOCK_POSE           # 도크 자리를 먼저 알린다
    assert s.phase == StartPhase.SET_DOCK_POSE
    assert run(s, 1.0) == StartAct.NONE                          # 확인 전에는 다시 알리는 간격(1초)만 기다린다
    assert run(s, 1.6, after=DOCK) == StartAct.NONE              # AMCL이 도크 자리를 되돌려 줌 → 언도킹 차례
    assert s.phase == StartPhase.UNDOCK
    assert run(s, 1.7) == StartAct.SEND_UNDOCK
    assert s.phase == StartPhase.WAIT_UNDOCK
    s.on_undock_result(True)
    run(s, 20.0)
    assert s.phase == StartPhase.SETTLE
    run(s, 21.0, still=0.5)
    assert s.phase == StartPhase.SETTLE                           # 아직 움직임이 가까운 때
    run(s, 23.0, still=2.5)
    assert s.phase == StartPhase.VERIFY
    run(s, 23.1, latest=(-3.45, -1.88, math.pi / 2 + 0.05))
    assert s.phase == StartPhase.READY


def test_언도킹_뒤_AMCL이_어긋나면_시작자리를_다시_알려_바로잡는다():
    s = StartSequence(cfg(), 0.0)
    run(s, 0.5)
    run(s, 1.0, after=DOCK)
    run(s, 1.1)
    s.on_undock_result(True)
    run(s, 10.0)
    run(s, 12.5, still=3.0)
    assert s.phase == StartPhase.VERIFY
    wrong = (-3.74, -1.67, math.radians(-81))                  # 2026-10-13 실측의 틀린 AMCL 위치
    run(s, 12.6, latest=wrong)
    assert s.phase == StartPhase.SET_START_POSE
    assert run(s, 12.7) == StartAct.PUBLISH_START_POSE
    run(s, 13.0, after=START)
    assert s.phase == StartPhase.READY


def test_교정_뒤에도_어긋나면_FAILED():
    s = StartSequence(cfg(confirm_timeout_s=5.0), 0.0)
    run(s, 0.5)
    run(s, 1.0, after=DOCK)
    run(s, 1.1)
    s.on_undock_result(True)
    run(s, 10.0)
    run(s, 12.5, still=3.0)
    run(s, 12.6, latest=(-4.1, -1.67, math.radians(-99)))
    run(s, 12.7)
    run(s, 20.0, after=None)                                    # AMCL이 확인하지 않는다
    assert s.phase == StartPhase.FAILED


def test_도크자리를_모르면_언도킹을_먼저_하고_가만히_선_뒤_시작자리를_알린다():
    s = StartSequence(cfg(dock_pose=None), 0.0)
    run(s, 0.5)
    assert s.phase == StartPhase.UNDOCK
    assert run(s, 0.6) == StartAct.SEND_UNDOCK
    s.on_undock_result(True)
    run(s, 10.0)
    run(s, 12.5, still=3.0)
    assert s.phase == StartPhase.SET_START_POSE
    assert run(s, 12.6) == StartAct.PUBLISH_START_POSE
    run(s, 13.0, after=START)
    assert s.phase == StartPhase.READY


def test_dock_status가_없으면_추측하지_않고_FAILED():
    s = StartSequence(cfg(status_timeout_s=10.0), 0.0)
    assert run(s, 5.0, docked=None) == StartAct.NONE
    assert s.phase == StartPhase.WAIT_STATUS
    assert run(s, 11.0, docked=None) == StartAct.NONE
    assert s.phase == StartPhase.FAILED and 'dock_status' in s.reason


def test_Create3가_없는_환경은_dock_status_없이_도크_밖으로_본다():
    s = StartSequence(cfg(require_status=False, status_timeout_s=10.0), 0.0)
    run(s, 11.0, docked=None)
    assert s.phase == StartPhase.SET_START_POSE


def test_도크_밖이고_위치가_이미_있으면_건드리지_않는다():
    s = StartSequence(cfg(), 0.0)
    run(s, 2.0, docked=False, seen=True)
    assert s.phase == StartPhase.WAIT_STATUS                      # 기존 위치를 기다리는 시간(5초)
    run(s, 6.0, docked=False, seen=True)
    assert s.phase == StartPhase.READY


def test_도크_밖이고_위치가_없으면_시작자리를_알린다():
    s = StartSequence(cfg(), 0.0)
    run(s, 2.0, docked=False)
    assert run(s, 6.0, docked=False) == StartAct.PUBLISH_START_POSE
    run(s, 6.5, docked=False, after=START)
    assert s.phase == StartPhase.READY


def test_게임_진행_중이면_아무것도_하지_않고_끝낸다():
    s = StartSequence(cfg(), 0.0)
    assert run(s, 1.0, busy=True) == StartAct.NONE
    assert s.phase == StartPhase.READY


def test_언도킹_실패와_시간초과():
    s = StartSequence(cfg(dock_pose=None, undock_timeout_s=10.0), 0.0)
    run(s, 0.5)
    run(s, 0.6)
    s.on_undock_result(False)
    run(s, 1.0)
    assert s.phase == StartPhase.FAILED
    s2 = StartSequence(cfg(dock_pose=None, undock_timeout_s=10.0), 0.0)
    run(s2, 0.5)
    run(s2, 0.6)
    run(s2, 11.0)
    assert s2.phase == StartPhase.FAILED


def test_운영자가_위치를_직접_잡으면_준비_완료로_강제할_수_있다():
    s = StartSequence(cfg(), 0.0)
    run(s, 1.0, docked=None)
    s.force_ready('운영자 확인')
    assert s.phase == StartPhase.READY and run(s, 2.0) == StartAct.NONE
