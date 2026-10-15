"""DockPairGate 단위 시험: 두 로봇이 도킹 상태로 유지돼야 다음 레벨 시작 절차를 연다."""

from tob_control.start_sequence import DockPairGate, PairState


def test_두_로봇이_hold_s_동안_도킹이면_통과():
    g = DockPairGate(0.0, hold_s=3.0, timeout_s=90.0)
    assert g.tick(1.0, True, True) == PairState.WAIT
    assert g.tick(3.9, True, True) == PairState.WAIT          # 아직 3초가 안 됐다
    assert g.tick(4.1, True, True) == PairState.OK
    assert g.tick(100.0, False, False) == PairState.OK         # 한 번 통과하면 바뀌지 않는다


def test_이_로봇의_도킹이_풀리면_유지_시간을_다시_센다():
    g = DockPairGate(0.0, hold_s=3.0, timeout_s=90.0)
    g.tick(1.0, True, True)
    assert g.tick(2.5, False, True) == PairState.WAIT          # 이 로봇이 도크에서 빠짐
    assert '이 로봇' in g.reason
    g.tick(3.0, True, True)
    assert g.tick(5.5, True, True) == PairState.WAIT           # 3.0부터 다시 세니 6.0이 돼야 통과
    assert g.tick(6.1, True, True) == PairState.OK


def test_상대가_먼저_언도킹해도_도킹했던_것을_기억한다():
    # 2026-10-14 실물 시험: 펌킨이 Boo보다 먼저 확인을 끝내 언도킹했고, Boo는 43 s 막혔다.
    g = DockPairGate(0.0, hold_s=3.0, timeout_s=90.0)
    g.tick(0.0, True, True)
    g.tick(1.0, True, True)
    assert g.tick(2.5, True, False) == PairState.WAIT          # 상대가 도크에서 빠졌어도 도킹했던 것은 기억한다
    assert g.tick(3.1, True, False) == PairState.OK


def test_상대가_잠깐만_도킹으로_보인_것은_기억하지_않는다():
    g = DockPairGate(0.0, hold_s=1.0, timeout_s=90.0)
    g.tick(1.0, True, True)                                    # 0.5 s가 안 되는 순간 값
    g.tick(1.2, True, False)
    assert g.tick(5.0, True, False) == PairState.WAIT
    assert '상대 로봇' in g.reason


def test_값을_못_받았으면_도킹_아님으로_본다():
    g = DockPairGate(0.0, hold_s=1.0, timeout_s=10.0)
    assert g.tick(5.0, None, True) == PairState.WAIT
    assert '이 로봇' in g.reason
    assert g.tick(5.5, True, None) == PairState.WAIT
    assert '상대 로봇' in g.reason


def test_시간_안에_확인_못_하면_FAILED이고_누가_문제인지_적는다():
    g = DockPairGate(0.0, hold_s=3.0, timeout_s=10.0)
    assert g.tick(5.0, True, False) == PairState.WAIT
    assert g.tick(10.5, True, False) == PairState.FAILED
    assert '상대 로봇' in g.reason and '이 로봇' not in g.reason
    assert g.tick(11.0, True, True) == PairState.FAILED        # 실패 뒤에는 바뀌지 않는다


def test_상대를_보지_않는_설정은_이_로봇만_확인한다():
    g = DockPairGate(0.0, hold_s=2.0, timeout_s=10.0, need_peer=False)
    g.tick(1.0, True, None)
    assert g.tick(3.5, True, None) == PairState.OK
    assert '이 로봇' in g.reason
