"""실제 관리자 경계에서 원인 구분과 진단의 게임 판정 비간섭을 확인한다."""

from uuid import uuid4

import pytest
from rclpy.logging import get_logger, LoggingSeverity

from tob_interfaces.msg import GameState
from tob_interfaces.srv import GameCommand

from test_game_manager_observation import (  # noqa: I100
    begin_hold, command, GameManagerNode, manager as base_manager, observation,
    observe_and_tick, ros_stamp, set_time,
)


@pytest.fixture
def manager():
    """기존 관측 테스트와 동일한 관리자·시계·발행 경계 fixture를 재사용한다."""
    return base_manager.__wrapped__()


@pytest.fixture
def real_logger_manager(manager):
    """노드·DDS 없이 실제 Jazzy 로거의 호출 위치별 심각도 검사를 사용한다."""
    logger = get_logger(f'game_manager_diagnostics_test_{uuid4().hex}')
    logger.set_level(LoggingSeverity.INFO)
    manager.get_logger = lambda: logger
    return manager


def test_diagnostic_severity_changes_do_not_crash_real_logger(real_logger_manager):
    """일반 진단 뒤 연결 경고가 발생하고 회복해도 관리자 로그가 중단되지 않는다."""
    node = real_logger_manager
    for index, warning in enumerate((False, True, False)):
        received = node.clock.steady + index * 2.0
        node._diagnostic_log(
            'connection_test', 'ROS 연결 진단', '연결 상태 전환', received, warning=warning)
        assert node._capture_log_times['connection_test'] == received


def test_command_severity_changes_do_not_crash_real_logger(real_logger_manager):
    """명령 수락·거절·수락에 따른 INFO·WARN 전환도 실제 로거에서 안전하다."""
    node = real_logger_manager
    node.phase = GameState.READY
    command(node, GameCommand.Request.START)
    round_id = node.round_id
    rejected = node._command(
        GameCommand.Request(command=GameCommand.Request.START, level=1, round_id=''),
        GameCommand.Response())
    assert not rejected.accepted
    assert 'START는 READY·CLEARED·FAILED에서만 허용됩니다' in rejected.message
    assert node.round_id == round_id
    assert node.phase == GameState.RUNNING
    command(node, GameCommand.Request.PAUSE)
    assert node.phase == GameState.PAUSED
    assert node.states[-1].phase == GameState.PAUSED


def lines(node):
    """경고와 일반 로그를 합쳐 진단의 의미를 검사한다."""
    return '\n'.join(node.warnings + node.infos)


def test_no_callbacks_are_explicitly_distinguished_from_filtered_input(manager):
    """입력이 전혀 안 온 상태는 소스 필터에서 거절된 상태와 다르게 기록한다."""
    set_time(manager, 10.6)
    manager._tick()
    log = lines(manager)
    assert '관측 콜백 수신 0회' in log
    assert 'rx_total=0' in log
    assert 'stored_total=0' in log
    assert not manager.events


def test_source_rejected_input_is_counted_before_filter(manager):
    """잘못된 출처도 원본 수신에는 집계하되 판정용 표본을 생성하지 않는다."""
    set_time(manager, 10.6)
    manager._receive('observation', observation(manager, source='cctv_wrong'))
    manager._tick()
    log = lines(manager)
    assert manager._observation_rx_count == 1
    assert manager._observation_stored_count == 0
    assert 'rx_total=1' in log
    assert 'stored_total=0' in log
    assert '원본 수신 1회, 채택된 관측 없음' in log
    assert "source='cctv_wrong'" in log
    assert '관측 콜백 수신 0회' not in log
    assert not manager.events


def test_stored_sample_does_not_mean_valid_capture_input(manager):
    """저장된 표본 수와 모든 유효성 검사를 통과한 관측을 혼동하지 않는다."""
    set_time(manager, 10.1)
    msg = observation(manager)
    msg.header.frame_id = 'wrong_optical_frame'
    manager._receive('observation', msg)
    manager._tick()
    assert manager._observation_rx_count == manager._observation_stored_count == 1
    assert 'stored_total=1' in lines(manager)
    assert "header.frame_id='wrong_optical_frame'" in lines(manager)
    assert manager._observation(manager.clock.ns, manager.clock.steady) is None
    assert manager.round.hold_s == 0
    assert not manager.events


@pytest.mark.parametrize('phase_name', ['READY', 'PAUSED', 'CLEARED', 'FAILED'])
def test_non_running_phase_is_visible_even_with_valid_input(manager, phase_name):
    """관측이 충분히 도착해도 RUNNING 외 상태에서는 HIT 판정하지 않는 이유를 남긴다."""
    manager.phase = getattr(GameState, phase_name)
    hold_ticks = round(manager.level['rules']['capture']['hold_s'] * 10)
    for tick in range(1, hold_ticks + 3):
        set_time(manager, 10 + tick / 10)
        manager._receive('observation', observation(manager))
        manager._tick()
    log = lines(manager)
    assert f'phase={phase_name}' in log
    assert 'HIT 판정 안 함: RUNNING 상태 필요' in log
    assert manager._observation_rx_count == hold_ticks + 2
    assert manager.round.hold_s == 0
    assert manager.round.hp == manager.level['rules']['initial_hp']
    assert not manager.events


def test_stopped_ros_clock_is_detected_using_steady_time(manager):
    """ROS 시각이 멈춰도 실제 시간이 흐르면 시계 정지와 수신 만료를 확인한다."""
    begin_hold(manager)
    elapsed = manager.round.elapsed_s
    manager.clock.steady += manager.settings['receive_timeout_s'] + 0.01
    manager._tick()
    log = lines(manager)
    assert 'ROS 시계 진행 없음' in log
    assert '잡힘 유지시간도 증가하지 않음' in log
    assert '수신 이후 만료' in log
    assert manager.round.elapsed_s == elapsed
    assert manager.round.hold_s == 0
    assert not manager.events


@pytest.mark.parametrize(('fault', 'reason'), [
    ('miss', 'detected=false'),
    ('distance', '거리 초과'),
    ('frame', "header.frame_id='wrong_optical_frame'"),
    ('map_valid', 'map_valid=false'),
])
def test_between_tick_capture_reset_logs_previous_hold_and_cause(manager, fault, reason):
    """다음 타이머 전에 정상 입력이 와도 순간적인 실패와 잃은 유지시간을 기록한다."""
    begin_hold(manager)
    set_time(manager, 10.25)
    msg = observation(manager)
    if fault == 'miss':
        msg.detected = False
    elif fault == 'distance':
        msg.distance_m = manager.level['rules']['capture']['distance_m'] + 1.0
    elif fault == 'frame':
        msg.header.frame_id = 'wrong_optical_frame'
    else:
        msg.map_valid = False
    manager._receive('observation', msg)
    set_time(manager, 10.26)
    manager._receive('observation', observation(manager))
    manager._tick()
    resets = [line for line in manager.warnings if '[잡힘 누적 초기화]' in line]
    assert any('hold=0.100s' in line and reason in line for line in resets), resets
    assert manager.round.hold_s == 0
    assert not manager.events


def test_multiple_validity_failures_are_all_reported(manager):
    """첫 프레임 오류가 뒤의 시각·좌표·거리 문제를 가리지 않게 한다."""
    set_time(manager, 11.0)
    msg = observation(manager)
    msg.header.frame_id = 'wrong_optical_frame'
    msg.target_position.header.frame_id = 'wrong_map'
    msg.target_position.header.stamp = ros_stamp(manager.clock.ns - 300_000_000)
    msg.target_position.point.x = float('nan')
    msg.distance_m = -1.0
    manager._receive('observation', msg)
    manager._tick()
    log = lines(manager)
    for expected in ["header.frame_id='wrong_optical_frame'",
                     "target_position.header.frame_id='wrong_map'",
                     '시각 차이=0.300s', 'NaN/무한', 'distance_m=-1.0']:
        assert expected in log
    assert manager.round.hold_s == 0
    assert manager.round.hp == manager.level['rules']['initial_hp']
    assert not manager.events


@pytest.mark.parametrize('invalid', ['zero', 'future', 'malformed'])
def test_invalid_original_stamp_is_received_but_not_stored(manager, invalid):
    """원본 시각 검사에서 탈락한 표본의 수신 기록과 구체적인 값을 남긴다."""
    set_time(manager, 10.1)
    msg = observation(manager)
    if invalid == 'zero':
        msg.header.stamp = ros_stamp(0)
        expected = 'stamp_ns=0'
    elif invalid == 'future':
        msg.header.stamp = ros_stamp(manager.clock.ns + 100_000_000)
        expected = 'age=-0.100s'
    else:
        msg.header.stamp.nanosec = 1_000_000_000
        expected = 'nanosec=1000000000'
    manager._receive('observation', msg)
    manager._tick()
    assert manager._observation_rx_count == 1
    assert manager._observation_stored_count == 0
    assert '관측 원본 시각 오류' in lines(manager)
    assert expected in lines(manager)
    assert 'observation' not in manager._samples
    assert not manager.events


@pytest.mark.parametrize('original_ns', [10_200_000_000, 10_150_000_000])
def test_duplicate_or_out_of_order_input_does_not_renew_freshness(manager, original_ns):
    """반복·역순 표본은 수신 수에만 집계하고 기존 표본의 수신 시각을 연장하지 않는다."""
    begin_hold(manager)
    previous_sample = manager._samples['observation']
    set_time(manager, 10.25)
    manager._receive('observation', observation(manager, original_ns=original_ns))
    assert '중복·역순 관측' in lines(manager)
    assert f'stamp_ns={original_ns}' in lines(manager)
    assert manager._observation_rx_count == 3
    assert manager._observation_stored_count == 2
    assert manager._samples['observation'] is previous_sample
    assert manager.round.hold_s == pytest.approx(0.1)
    assert not manager.events


def test_rejected_start_logs_service_reason_and_preserves_round(manager):
    """게임 시작이 거절되면 서비스 응답과 동일한 이유를 manager 로그에도 남긴다."""
    manager.phase = GameState.READY
    reason = 'pumpkin: 안전 상태를 받지 못했습니다'
    manager._readiness_error = lambda *_: reason
    previous_round_id = manager.round_id
    request = GameCommand.Request(command=GameCommand.Request.START, level=1, round_id='')
    response = manager._command(request, GameCommand.Response())
    assert not response.accepted
    assert response.message == reason
    assert manager.phase == GameState.READY
    assert manager.round_id == previous_round_id
    assert any('[게임 명령]' in line and reason in line for line in manager.warnings)


def test_accepted_start_logs_applied_rules(manager):
    """START가 적용한 규칙과 실제 시작 상태를 로그에서 찾을 수 있다."""
    manager.phase = GameState.READY
    command(manager, GameCommand.Request.START)
    assert manager.phase == GameState.RUNNING
    assert manager.states[-1].hp == manager.level['rules']['initial_hp']
    assert any('[게임 명령]' in line for line in manager.infos)
    assert any('[게임 규칙]' in line for line in manager.infos)


def test_state_diagnostics_log_changes_without_reducing_state_publication(manager):
    """주기적인 상태 발행은 유지하고 동일 HP 로그만 억제한다."""
    for _ in range(10):
        manager._publish_state()
    initial_logs = [line for line in manager.infos if '[HP 상태 발행]' in line]
    assert len(initial_logs) == 1
    assert len(manager.states) == 10
    manager.round.hp -= 1
    for _ in range(10):
        manager._publish_state()
    hp_logs = [line for line in manager.infos if '[HP 상태 발행]' in line]
    assert len(hp_logs) == 2
    assert f'hp={manager.round.hp}' in hp_logs[-1]
    assert len(manager.states) == 20
    assert manager.states[-1].hp == manager.round.hp
    manager.phase = GameState.PAUSED
    manager._publish_state()
    manager.round_id = 'different-round'
    manager._publish_state()
    assert len([line for line in manager.infos if '[HP 상태 발행]' in line]) == 4


def test_readiness_reports_both_robots_and_safety_inputs(manager):
    """START 거절 때 첫 누락만 보여 다른 로봇의 문제를 가리지 않는다."""
    reason = GameManagerNode._readiness_error(
        manager, manager.level, manager.clock.ns, manager.clock.steady)
    for robot in ('pumpkin', 'boo'):
        assert f'{robot}: /tob/{robot}/pose 채택된 위치 없음' in reason
        assert f'{robot}: 안전 상태를 받지 못했습니다' in reason


def test_hit_and_state_logs_use_resolved_topics(manager):
    """remap을 사용해도 실제 발행한 토픽과 HP가 로그에 표시된다."""
    manager._event_pub.topic_name = '/diagnostic/game/event'
    manager._state_pub.topic_name = '/diagnostic/game/state'
    hold_ticks = round(manager.level['rules']['capture']['hold_s'] * 10)
    for tick in range(1, hold_ticks + 2):
        observe_and_tick(manager, 10 + tick / 10)
    log = lines(manager)
    assert '[HIT 발행] /diagnostic/game/event' in log
    assert '[HP 상태 발행] /diagnostic/game/state' in log
    assert manager.states[-1].hp == manager.level['rules']['initial_hp'] - 1


@pytest.mark.parametrize('kind', ['state', 'event'])
def test_publish_failure_logs_boundary_without_claiming_delivery(manager, kind):
    """발행 예외는 정확한 경계와 HP를 남기며 기존과 같이 호출자에게 전달한다."""
    def fail_publish(_):
        raise RuntimeError('DDS publish failure')

    publisher = manager._state_pub if kind == 'state' else manager._event_pub
    publisher.publish = fail_publish
    with pytest.raises(RuntimeError, match='DDS publish failure'):
        if kind == 'state':
            manager._publish_state()
        else:
            hold_ticks = round(manager.level['rules']['capture']['hold_s'] * 10)
            for tick in range(1, hold_ticks + 2):
                observe_and_tick(manager, 10 + tick / 10)
    assert len(manager.errors) == 1
    assert f'[게임 발행 실패] topic=/tob/game/{kind}' in manager.errors[0]
    assert f'manager_hp={manager.round.hp}' in manager.errors[0]
    assert 'DDS publish failure' in manager.errors[0]
    assert '[HIT 발행]' not in lines(manager)
    assert '[HP 상태 발행]' not in lines(manager)
