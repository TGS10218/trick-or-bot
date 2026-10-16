"""거리·사탕·연속 관측·일시정지·종료 경계를 장비 없이 검증한다."""

import pytest

from tob_game.rules import break_capture, evaluate, Observation, RoundState


def obs(seconds, distance=0.5):
    """서로 다른 원본 시각을 갖는 시험 관측을 만든다."""
    return Observation(int((seconds + 100) * 1e9), distance)


def test_candy_boundary_and_same_tick_exit(level):
    """반경 경계, 중복 방지와 마지막 사탕 주기의 탈출을 확인한다."""
    state = RoundState(3)
    assert not evaluate(level, state, 0, (0.250001, 0))
    assert [e.kind for e in evaluate(level, state, 1, (0.25, 0))] == ['CANDY_COLLECTED']
    assert not evaluate(level, state, 2, (0, 0))
    events = evaluate(level, state, 3, (1.25, 0))
    assert [e.kind for e in events] == ['CANDY_COLLECTED', 'CLEARED']
    assert state.collected == ['c1', 'c2']
    assert evaluate(level, state, 99, (0, 0), obs(99)) == []
    assert state.elapsed_s == 3 and state.hp == 3


def test_capture_cooldown_and_no_reused_observation(level):
    """한 관측 재사용은 피격을 만들지 않고 쿨다운 종료 후 다시 누적한다."""
    state = RoundState(3)
    evaluate(level, state, 0, observation=obs(0))
    assert not evaluate(level, state, 2, observation=obs(0))
    assert [e.kind for e in evaluate(level, state, 2, observation=obs(2))] == ['HIT']
    assert state.hp == 2 and state.hold_s == 0 and state.cooldown_until_s == 5
    evaluate(level, state, 4, observation=obs(4))
    evaluate(level, state, 5, observation=obs(4))
    assert state.hold_s == 0
    evaluate(level, state, 5, observation=obs(5))
    assert [e.kind for e in evaluate(level, state, 7, observation=obs(7))] == ['HIT']
    assert state.hp == 1


@pytest.mark.parametrize('invalid', [
    None, obs(1, 0.5001), obs(1, -1), obs(1, float('nan')), obs(1, float('inf')),
])
def test_capture_break(level, invalid):
    """만료·미감지·거리 위반은 기존 잡힘 누적을 끊는다."""
    state = RoundState(3)
    evaluate(level, state, 0, observation=obs(0))
    evaluate(level, state, 0.5, observation=obs(0.5))
    evaluate(level, state, 1, observation=invalid)
    assert state.hold_s == 0
    evaluate(level, state, 2, observation=obs(2))
    assert state.hp == 3 and state.hold_s == 0


def test_pause_preserves_hold_and_cooldown(level):
    """호출자가 동결한 시간과 누적은 새 관측의 첫 시각에서 이어진다."""
    state = RoundState(3)
    evaluate(level, state, 0, observation=obs(0))
    evaluate(level, state, 1, observation=obs(1))
    break_capture(state, preserve_hold=True)
    state.awaiting_observation = True
    evaluate(level, state, 1.1)
    assert state.hold_s == 1
    evaluate(level, state, 1.2, observation=obs(50))
    assert state.hold_s == 1
    evaluate(level, state, 2.2, observation=obs(51))
    assert state.hp == 2


@pytest.mark.parametrize('priority,outcome', [('failed', 'FAILED'), ('cleared', 'CLEARED')])
@pytest.mark.parametrize('failure', ['time', 'hp'])
def test_simultaneous_result(level, priority, outcome, failure):
    """사탕·피격을 반영한 뒤 설정의 성공·실패 우선순위를 적용한다."""
    level['rules']['simultaneous_result_priority'] = priority
    state = RoundState(1, collected=['c1'])
    if failure == 'hp':
        level['rules']['capture']['damage_hp'] = 3
        evaluate(level, state, 0, observation=obs(0))
        events = evaluate(level, state, 2, (1, 0), obs(2))
        assert state.hp == 0
        assert [e.kind for e in events[:2]] == ['CANDY_COLLECTED', 'HIT']
    else:
        events = evaluate(level, state, 10, (1, 0))
    assert events[-1].kind == outcome and state.outcome == outcome


def test_invalid_position_time_and_timeout(level):
    """무효 위치는 획득에 쓰지 않으며 제한시간 이상이면 실패한다."""
    state = RoundState(3)
    assert not evaluate(level, state, 1, (float('nan'), 0))
    for elapsed in (-1, float('nan'), float('inf')):
        with pytest.raises(ValueError):
            evaluate(level, state, elapsed)
    assert evaluate(level, state, 10)[-1].reason == '제한시간 초과'


def test_fractional_sample_hold_boundary(level):
    """0.1초씩 누적해도 정확히 2초인 경계에서 피격되어야 한다."""
    state = RoundState(3)
    for i in range(20):
        assert not evaluate(level, state, i / 10, observation=obs(i / 10))
    assert evaluate(level, state, 2, observation=obs(2))[0].kind == 'HIT'
