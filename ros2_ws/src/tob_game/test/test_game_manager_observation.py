"""실제 ROS 메시지로 직접 관측 경계를 검사한다. 노드·DDS 연결은 생성하지 않는다."""

from pathlib import Path
import sys
from types import SimpleNamespace

from builtin_interfaces.msg import Time
import pytest
from tob_interfaces.msg import GameEvent, GameState, TargetObservation
from tob_interfaces.srv import GameCommand
import yaml

# 설치 사본 대신 현재 체크아웃의 관리자 코드를 검사한다.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tob_game.game_manager_node import GameManagerNode  # noqa: E402,I100
from tob_game.level_loader import load_level  # noqa: E402
from tob_game.rules import RoundState  # noqa: E402


@pytest.fixture
def manager():
    """실제 YAML과 관리자 메서드를 사용하고 시계와 발행 경계만 대체한다."""
    config = Path(__file__).resolve().parents[1] / 'config'
    node = object.__new__(GameManagerNode)
    node._config_file = config / 'game_manager.yaml'
    node.settings = yaml.safe_load(
        node._config_file.read_text())['game_manager']['ros__parameters']
    node.settings['level_path'] = str(config / node.settings['level_path'])
    node.level = load_level(node.settings['level_path'])
    node.phase, node.round_id = GameState.RUNNING, 'observation-test'
    node.round = RoundState(hp=node.level['rules']['initial_hp'])
    node.clock = SimpleNamespace(ns=10_000_000_000, steady=100.0)
    node._ros_ns = lambda: node.clock.ns
    node._steady_s = lambda: node.clock.steady
    node._active_ns = 0
    node._last_game_ns = node._clock_seen_ns = node.clock.ns
    node._observation_after_ns = node.clock.ns
    node._resume_received_s = node.clock.steady
    node._samples, node._watermarks = {}, {}
    node._init_capture_diagnostics()
    node._log_connections = lambda *_: None
    node._finished = False
    node._pose = lambda *_: None
    node._readiness_error = lambda *_: ''
    node.events, node.states = [], []
    node._event_pub = SimpleNamespace(publish=node.events.append, topic_name='/tob/game/event')
    node._state_pub = SimpleNamespace(publish=node.states.append, topic_name='/tob/game/state')
    node.get_clock = lambda: SimpleNamespace(now=lambda: SimpleNamespace(
        to_msg=lambda: ros_stamp(node.clock.ns)))
    node.warnings, node.infos, node.errors = [], [], []
    node.get_logger = lambda: SimpleNamespace(
        warning=node.warnings.append, info=node.infos.append, error=node.errors.append)
    return node


def ros_stamp(nanoseconds):
    """정수 원본 시각으로 실제 ROS Time 메시지를 만든다."""
    return Time(sec=nanoseconds // 1_000_000_000, nanosec=nanoseconds % 1_000_000_000)


def set_time(node, seconds):
    """ROS 시계와 단조 시계를 같은 간격으로 진행한다."""
    now = round(seconds * 1e9)
    node.clock.steady += (now - node.clock.ns) / 1e9
    node.clock.ns = now


def observation(node, source='boo_camera', original_ns=None, detected=True):
    """기존 직접 관측 계약을 만족하는 메시지를 만들고 지정한 조건만 바꾼다."""
    msg = TargetObservation(source=source, detected=detected, map_valid=True)
    original_ns = node.clock.ns if original_ns is None else original_ns
    msg.header.stamp = ros_stamp(original_ns)
    msg.header.frame_id = node.settings['observation_frame_ids'][0]
    msg.target_position.header.stamp = ros_stamp(original_ns)
    msg.target_position.header.frame_id = node.level['frame_id']
    msg.distance_m = node.level['rules']['capture']['distance_m'] / 2
    return msg


def observe_and_tick(node, seconds, **kwargs):
    """새 관측을 수신하고 실제 게임 판정 주기를 실행한다."""
    set_time(node, seconds)
    node._receive('observation', observation(node, **kwargs))
    node._tick()


def begin_hold(node):
    """두 유효 표본으로 실제 잡힘 누적을 시작한다."""
    observe_and_tick(node, 10.1)
    observe_and_tick(node, 10.2)
    assert node.round.hold_s == pytest.approx(0.1)


def command(node, kind):
    """실제 서비스 메서드를 호출하며 관측 생명주기 경계를 통과한다."""
    request = GameCommand.Request(
        command=kind, level=1,
        round_id='' if kind == GameCommand.Request.START else node.round_id)
    response = node._command(request, GameCommand.Response())
    assert response.accepted, response.message


@pytest.mark.parametrize('source', ['webcam_1', 'webcam_2'])
def test_webcam_on_direct_topic_cannot_accumulate_capture(manager, source):
    """기존 토픽으로 잘못 전달된 웹캠 제보만으로 누적·피격이 발생하지 않는다."""
    hold_ticks = round(manager.level['rules']['capture']['hold_s'] * 10)
    for tick in range(1, hold_ticks + 3):
        observe_and_tick(manager, 10 + tick / 10, source=source)
    assert manager.round.hold_s == 0
    assert manager.round.hp == manager.level['rules']['initial_hp']
    assert not manager.events
    assert 'observation' not in manager._samples
    assert 'observation' not in manager._watermarks


def test_boo_observations_keep_capture_and_cooldown(manager):
    """허용된 직접 관측은 YAML 유지시간 이후 피격하고 기존 쿨다운을 적용한다."""
    capture = manager.level['rules']['capture']
    hold_ticks = round(capture['hold_s'] * 10)
    for tick in range(1, hold_ticks + 1):
        observe_and_tick(manager, 10 + tick / 10)
    assert manager.round.hp == manager.level['rules']['initial_hp']
    assert manager.round.hold_s == pytest.approx(capture['hold_s'] - 0.1)
    hit_tick = hold_ticks + 1
    observe_and_tick(manager, 10 + hit_tick / 10)
    assert manager.round.hp == manager.level['rules']['initial_hp'] - capture['damage_hp']
    assert [event.event_type for event in manager.events] == [GameEvent.HIT]
    assert manager.states[-1].hp == manager.round.hp
    assert any('[HIT 발행]' in line and f'hp={manager.round.hp}' in line
               and manager.round_id in line for line in manager.infos)
    assert manager.round.hold_s == 0
    cooldown_end_tick = hit_tick + round(capture['cooldown_s'] * 10)
    for tick in range(hit_tick + 1, cooldown_end_tick + 1):
        observe_and_tick(manager, 10 + tick / 10)
        assert manager.round.hold_s == 0
    observe_and_tick(manager, 10 + (cooldown_end_tick + 1) / 10)
    assert manager.round.hold_s == pytest.approx(0.1)
    assert len(manager.events) == 1


@pytest.mark.parametrize(('distance_m', 'hit_count'), [(0.65, 1), (0.856, 0)])
def test_real_oakd_frame_uses_capture_rules_with_shipped_config(manager, distance_m, hit_count):
    """실측 OAK-D 프레임을 허용하되 실제 거리·유지시간 조건을 계속 적용한다."""
    capture = manager.level['rules']['capture']
    hold_ticks = round(capture['hold_s'] * 10)
    for tick in range(1, hold_ticks + 3):
        set_time(manager, 10 + tick / 10)
        msg = observation(manager)
        # 운영 로그에서 확인한 프레임. 설정에서 가져오면 잘못된 설정도 통과한다.
        msg.header.frame_id = 'oakd_rgb_camera_optical_frame'
        msg.distance_m = distance_m
        manager._receive('observation', msg)
        manager._tick()
        if tick <= hold_ticks:
            assert manager.round.hp == manager.level['rules']['initial_hp']
    assert not any('header.frame_id=' in line for line in manager.warnings)
    assert [event.event_type for event in manager.events] == [GameEvent.HIT] * hit_count
    expected_hp = manager.level['rules']['initial_hp'] - hit_count * capture['damage_hp']
    assert manager.round.hp == expected_hp
    if hit_count:
        assert manager.states[-1].hp == manager.round.hp


@pytest.mark.parametrize(('case', 'expected'), [
    ('frame', "header.frame_id='unconfigured_camera_frame'"),
    ('source', "source='cctv_test'"),
    ('map_valid', 'map_valid=false'),
    ('target_frame', "target_position.header.frame_id='odom'"),
    ('stale', '원본 시각 만료 header.stamp'),
    ('future', 'age=-0.100s'),
    ('target_future', '목표 위치 시각 오류'),
    ('skew', '시각 차이=0.300s'),
    ('position', 'NaN/무한'),
    ('distance', 'distance_m=-1.0'),
])
def test_rejected_observation_logs_actual_cause_without_damage(manager, case, expected):
    """실제 입력 거부 경로에서 원인을 남기며 무효 관측으로 HP를 깎지 않는다."""
    set_time(manager, 11.0)
    msg = observation(manager)
    if case == 'frame':
        msg.header.frame_id = 'unconfigured_camera_frame'
    elif case == 'source':
        msg.source = 'cctv_test'
    elif case == 'map_valid':
        msg.map_valid = False
    elif case == 'target_frame':
        msg.target_position.header.frame_id = 'odom'
    elif case == 'stale':
        msg.header.stamp = ros_stamp(manager.clock.ns - 600_000_000)
    elif case == 'future':
        msg.header.stamp = ros_stamp(manager.clock.ns + 100_000_000)
    elif case == 'target_future':
        msg.target_position.header.stamp = ros_stamp(manager.clock.ns + 100_000_000)
    elif case == 'skew':
        msg.target_position.header.stamp = ros_stamp(manager.clock.ns - 300_000_000)
    elif case == 'position':
        msg.target_position.point.x = float('nan')
    elif case == 'distance':
        msg.distance_m = -1.0
    manager._receive('observation', msg)
    manager._tick()
    assert any(expected in line for line in manager.warnings), manager.warnings
    if case == 'frame':
        assert any(str(manager.settings['observation_frame_ids']) in line
                   for line in manager.warnings)
    assert manager.round.hold_s == 0
    assert manager.round.hp == manager.level['rules']['initial_hp']
    assert not manager.events


def test_frame_warning_is_throttled_and_valid_input_recovers(manager):
    """10Hz 거부 입력의 로그 폭주를 막고 이후 정상 관측의 HIT는 그대로 처리한다."""
    for tick in range(1, 32):
        set_time(manager, 10 + tick / 10)
        msg = observation(manager)
        msg.header.frame_id = 'unconfigured_camera_frame'
        manager._receive('observation', msg)
        manager._tick()
    assert len(manager.warnings) == 2
    assert not manager.events
    for tick in range(32, 63):
        observe_and_tick(manager, 10 + tick / 10)
    assert [event.event_type for event in manager.events] == [GameEvent.HIT]
    assert manager.states[-1].hp == manager.level['rules']['initial_hp'] - 1


def test_missing_observation_warns_after_start_grace_and_is_quiet_when_paused(manager):
    """새 관측 대기시간이 지난 RUNNING 상태에서만 입력 부재를 경고한다."""
    set_time(manager, 10.4)
    manager._tick()
    assert not manager.warnings
    set_time(manager, 10.6)
    manager._tick()
    assert len(manager.warnings) == 1
    assert '관측 콜백 수신 0회' in manager.warnings[0]
    manager.phase = GameState.PAUSED
    for tick in range(7, 40):
        set_time(manager, 10 + tick / 10)
        manager._tick()
    assert len(manager.warnings) == 1


def test_normal_miss_with_empty_target_is_not_reported_as_clock_error(manager):
    """미탐지 메시지의 비어 있는 목표 시각을 시계 불량으로 오인하지 않는다."""
    set_time(manager, 10.1)
    msg = observation(manager, detected=False)
    msg.map_valid = False
    msg.target_position.header.stamp = ros_stamp(0)
    manager._receive('observation', msg)
    manager._tick()
    assert not manager.warnings
    assert any('detected=false' in line for line in manager.infos)
    assert not manager.events


@pytest.mark.parametrize('stamp_case', ['newer', 'far_future', 'malformed'])
def test_unapproved_source_preserves_boo_sample_order_and_hold(manager, stamp_case):
    """비허용 출처는 표본·순서 기록·누적을 바꾸거나 후속 Boo 표본을 막지 않는다."""
    begin_hold(manager)
    previous_sample = manager._samples['observation']
    previous_watermarks = dict(manager._watermarks)
    previous_round = vars(manager.round).copy()
    set_time(manager, 10.25)
    msg = observation(manager, source='webcam_1')
    if stamp_case == 'far_future':
        msg.header.stamp = ros_stamp(manager.clock.ns + 100_000_000_000)
    elif stamp_case == 'malformed':
        msg.header.stamp.nanosec = 1_000_000_000
    manager._receive('observation', msg)
    assert manager._samples['observation'] is previous_sample
    assert manager._watermarks == previous_watermarks
    assert vars(manager.round) == previous_round
    # 웹캠의 10.25초보다 오래됐어도 마지막 Boo의 10.2초보다 새 표본이다.
    observe_and_tick(manager, 10.3, original_ns=10_230_000_000)
    assert manager._watermarks['observation'] == 10_230_000_000
    assert manager.round.hold_s == pytest.approx(0.13)


def test_boo_miss_between_ticks_still_breaks_capture(manager):
    """허용된 카메라의 미탐지는 다음 타이머 전에 재감지해도 누적을 끊는다."""
    begin_hold(manager)
    set_time(manager, 10.25)
    manager._receive('observation', observation(manager, detected=False))
    assert manager.round.hold_s == 0
    assert not manager._samples['observation'].message.detected
    observe_and_tick(manager, 10.3)
    assert manager._observation(manager.clock.ns, manager.clock.steady) is not None
    assert manager.round.hold_s == 0
    assert manager.round.hp == manager.level['rules']['initial_hp']


@pytest.mark.parametrize('clock', ['original', 'receipt'])
def test_boo_expiry_breaks_capture(manager, clock):
    """원본 시각과 단조 수신 시각 중 하나만 만료되어도 누적을 초기화한다."""
    begin_hold(manager)
    if clock == 'original':
        manager.clock.ns += round((manager.settings['observation_timeout_s'] + 0.01) * 1e9)
    else:
        manager.clock.steady += manager.settings['receive_timeout_s'] + 0.01
    manager._tick()
    assert manager._observation(manager.clock.ns, manager.clock.steady) is None
    assert manager.round.hold_s == 0
    assert manager.round.hp == manager.level['rules']['initial_hp']


@pytest.mark.parametrize('boundary', ['resume', 'new_round'])
def test_lifecycle_requires_new_boo_observations(manager, boundary):
    """재개·새 회차는 오래된 관측을 재사용하지 않고 재개의 기존 누적만 보존한다."""
    begin_hold(manager)
    set_time(manager, 10.25)
    command(manager, GameCommand.Request.PAUSE if boundary == 'resume'
            else GameCommand.Request.RESET)
    set_time(manager, 10.3)
    command(manager, GameCommand.Request.RESUME if boundary == 'resume'
            else GameCommand.Request.START)
    expected_hold = 0.1 if boundary == 'resume' else 0.0
    assert 'observation' not in manager._samples
    assert manager.round.hold_s == pytest.approx(expected_hold)
    observe_and_tick(manager, 10.35, original_ns=10_250_000_000)
    assert manager._observation(manager.clock.ns, manager.clock.steady) is None
    assert manager.round.hold_s == pytest.approx(expected_hold)
    observe_and_tick(manager, 10.4)
    assert manager._observation(manager.clock.ns, manager.clock.steady) is not None
    assert manager.round.hold_s == pytest.approx(expected_hold)
    assert manager.round.hp == manager.level['rules']['initial_hp']


def install_cloak_fixture(node):
    """Synthetic pickup center, separate from production level coordinates."""
    node.level['layout']['items'] = [
        {'id': 'test-cloak', 'kind': 'cloak', 'enabled': True,
         'position': {'x': 2., 'y': 0.}, 'pickup_radius_m': .3,
         'effect': {'kind': 'cloak', 'duration_s': 5., 'blocks_webcams': True}},
    ]


def test_cloak_keeps_raw_diagnostics_but_blocks_capture_and_buffered_expiry(manager):
    install_cloak_fixture(manager)
    begin_hold(manager)
    manager._pose = lambda *_: (2., 0.)
    observe_and_tick(manager, 10.3)
    # 주워서 보관만 한 동안에는 아무것도 막지 않는다: 잡힘 누적이 이어진다.
    assert manager.states[-1].held_item_ids == ['test-cloak']
    assert not manager.states[-1].pumpkin_cloaked
    assert manager.round.hold_s == pytest.approx(.2)
    command(manager, GameCommand.Request.USE_CLOAK)
    assert manager.states[-1].pumpkin_cloaked and not manager.states[-1].held_item_ids
    assert manager.round.hold_s == 0  # 쓰는 순간 누적이 끊긴다.
    for step in range(1, 51):
        observe_and_tick(manager, 10.3 + step / 10)
        assert manager.round.hp == 3 and manager.round.hold_s == 0
    manager._publish_state()
    assert not manager.states[-1].pumpkin_cloaked
    assert manager._raw_observation is not None and manager._observation_rx_count == 53
    assert 'observation' not in manager._samples
    # A newly RECEIVED packet captured before expiry is still not new evidence.
    observe_and_tick(manager, 15.4, original_ns=15_250_000_000)
    assert manager.round.last_capture_stamp is None
    observe_and_tick(manager, 15.5)
    observe_and_tick(manager, 15.6)
    assert manager.round.hold_s == pytest.approx(.1)
    assert any('망토' in line for line in manager.warnings)


@pytest.mark.parametrize('case', ['stale', 'invalid', 'wrong_frame'])
def test_cloak_cannot_be_collected_from_invalid_or_expired_authority_pose(manager, case):
    from geometry_msgs.msg import PoseStamped
    from tob_game.game_manager_node import Sample
    install_cloak_fixture(manager)
    del manager._pose  # Use the real freshness/frame/finite-coordinate boundary.
    msg = PoseStamped()
    msg.header.frame_id = 'map'
    msg.header.stamp = ros_stamp(manager.clock.ns)
    msg.pose.position.x, msg.pose.position.y = 2., 0.
    if case == 'stale':
        msg.header.stamp = ros_stamp(manager.clock.ns - 2_000_000_000)
    elif case == 'invalid':
        msg.pose.position.x = float('nan')
    else:
        msg.header.frame_id = 'odom'
    manager._samples['pumpkin_pose'] = Sample(msg, manager.clock.steady)
    manager._tick()
    manager._publish_state()
    assert manager.round.interactions['collected_items'] == []
    assert not manager.states[-1].pumpkin_cloaked
    msg.header.frame_id = 'map'
    msg.header.stamp = ros_stamp(manager.clock.ns)
    msg.pose.position.x = 2.
    manager._tick()
    manager._publish_state()
    assert manager.round.interactions['collected_items'] == ['test-cloak']
    assert manager.round.interactions['held_items'] == ['test-cloak']
    assert not manager.states[-1].pumpkin_cloaked  # 주운 것만으로는 시작하지 않는다.
    command(manager, GameCommand.Request.USE_CLOAK)
    assert manager.states[-1].pumpkin_cloaked
