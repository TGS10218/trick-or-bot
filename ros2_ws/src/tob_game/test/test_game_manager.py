"""생성된 ROS 메시지와 결정적 시계로 게임 관리자 경계를 검증한다."""

from copy import deepcopy
import json
from types import SimpleNamespace

import pytest
import yaml

rclpy = pytest.importorskip('rclpy', reason='ROS 환경이 없어 노드 시험을 생략합니다')
pytest.importorskip('tob_interfaces.msg', reason='인터페이스 빌드가 필요합니다')
from geometry_msgs.msg import PoseStamped  # noqa: E402, I100
from rclpy.context import Context  # noqa: E402
from rclpy.parameter import Parameter  # noqa: E402
from tob_interfaces.msg import GameEvent, GameState, SafetyState, TargetObservation  # noqa: E402
from tob_interfaces.srv import GameCommand  # noqa: E402

from tob_game.game_manager_node import GameManagerNode  # noqa: E402, I100


def set_stamp(stamp, seconds):
    """원본 ROS 시각을 설정한다."""
    ns = round(seconds * 1e9)
    stamp.sec, stamp.nanosec = divmod(ns, 1_000_000_000)


class Harness:
    """실제 메시지와 수동 시계로 노드 콜백을 실행한다."""

    def __init__(self, node, clock):
        """발행 결과를 모으고 독립적인 시계를 보관한다."""
        self.node, self.clock = node, clock
        self.events, self.states = [], []
        node._event_pub = SimpleNamespace(publish=self.events.append)
        node._state_pub = SimpleNamespace(publish=self.states.append)

    def ready(self):
        """게임을 시작할 수 있는 두 로봇 위치와 안전 허가를 전달한다."""
        for robot in ('pumpkin', 'boo'):
            self.pose(robot)
            self.safety(robot)

    def pose(self, robot='pumpkin', x=4.0, y=4.0, **changes):
        """원점으로 대체하지 않은 지도 위치를 전달한다."""
        msg = PoseStamped()
        set_stamp(msg.header.stamp, changes.pop('stamp', self.clock.ros))
        msg.header.frame_id = changes.pop('frame', 'map')
        msg.pose.position.x, msg.pose.position.y = float(x), float(y)
        self.node._receive(f'{robot}_pose', msg)
        return msg

    def safety(self, robot='pumpkin', **changes):
        """시험할 안전 메시지를 전달한다."""
        msg = SafetyState(robot_id=robot, motion_allowed=True, valid_for_s=0.5)
        set_stamp(msg.header.stamp, changes.pop('stamp', self.clock.ros))
        for key, value in changes.items():
            setattr(msg, key, value)
        self.node._receive(f'{robot}_safety', msg)
        return msg

    def observation(self, **changes):
        """관측과 결합 위치의 원본 시각을 각각 설정한다."""
        msg = TargetObservation(source='boo_camera', detected=True, map_valid=True, distance_m=0.5)
        set_stamp(msg.header.stamp, changes.pop('stamp', self.clock.ros))
        set_stamp(msg.target_position.header.stamp, changes.pop('position_stamp', self.clock.ros))
        msg.header.frame_id = changes.pop('frame', 'camera_optical_frame')
        msg.target_position.header.frame_id = changes.pop('position_frame', 'map')
        msg.target_position.point.x = changes.pop('x', 4.0)
        for key, value in changes.items():
            setattr(msg, key, value)
        self.node._receive('observation', msg)
        return msg

    def command(self, command, round_id=None, level=1):
        """서비스 콜백을 호출하고 응답을 반환한다."""
        request = GameCommand.Request(command=command, level=level)
        request.round_id = self.node.round_id if round_id is None else round_id
        return self.node._command(request, GameCommand.Response())

    def step(self, seconds=0.1, observation=False, ready=True):
        """두 시계를 진행하고 입력 뒤 판정 타이머를 호출한다."""
        self.clock.ros += seconds
        self.clock.steady += max(0, seconds)
        if ready:
            self.ready()
        if observation:
            self.observation()
        self.node._tick()


@pytest.fixture
def harness(monkeypatch, tmp_path, fixture_path):
    """DDS 컨텍스트를 분리하고 운영 로그를 임시 디렉터리로 제한한다."""
    clock = SimpleNamespace(ros=100.0, steady=1000.0)
    monkeypatch.setattr(GameManagerNode, '_ros_ns', lambda self: round(clock.ros * 1e9))
    monkeypatch.setattr(GameManagerNode, '_steady_s', lambda self: clock.steady)
    context = Context()
    rclpy.init(context=context)
    node = GameManagerNode(context=context, parameter_overrides=[
        Parameter('level_path', value=str(fixture_path)),
        Parameter('result_log_path', value=str(tmp_path / 'rounds.jsonl')),
    ])
    test = Harness(node, clock)
    try:
        yield test
    finally:
        node.destroy_node()
        context.shutdown()


def start(harness):
    """준비 입력을 제공하고 새 회차 시작을 확인한다."""
    harness.ready()
    response = harness.command(GameCommand.Request.START, round_id='')
    assert response.accepted, response.message
    return response.round_id


def test_commands_and_new_round(harness):
    """잘못된 명령·레벨·ID·중복 START와 새 회차 초기화를 검증한다."""
    h, commands = harness, GameCommand.Request
    assert not h.command(commands.START).accepted
    h.ready()
    for command, level, round_id in ((99, 1, ''), (commands.START, 2, ''),
                                     (commands.START, 1, 'old')):
        response = h.command(command, round_id, level)
        assert not response.accepted and response.phase == GameState.READY
        assert response.round_id == ''
    first_id = start(h)
    before = deepcopy(h.node.round)
    for command in (commands.START, commands.PAUSE, commands.RESET, commands.RESUME):
        assert not h.command(command, 'wrong').accepted
        assert h.node.round == before and h.node.round_id == first_id
    assert not h.command(commands.START, '').accepted
    assert h.command(commands.PAUSE, level=999).accepted
    assert not h.command(commands.START, '').accepted
    assert h.command(commands.RESUME, level=999).accepted
    assert h.command(commands.RESET, level=999).accepted
    assert h.node.phase == GameState.READY and not h.node.round_id
    assert not h.events
    assert h.command(commands.RESET, '').accepted
    assert start(h) != first_id
    assert h.node.round.hp == 3 and h.node.round.hold_s == 0


def test_snapshot_reload_and_incomplete_config(harness, level, tmp_path):
    """START마다 검증하며 진행 회차에 파일 변경을 반영하지 않는다."""
    h = harness
    path = tmp_path / 'level.yaml'
    path.write_text(yaml.safe_dump(level), encoding='utf-8')
    h.node.settings['level_path'] = str(path)
    start(h)
    level['layout']['exit_zone']['radius_m'] = None
    path.write_text(yaml.safe_dump(level), encoding='utf-8')
    assert h.node.level['layout']['exit_zone']['radius_m'] == 0.25
    h.command(GameCommand.Request.RESET)
    response = h.command(GameCommand.Request.START, '')
    assert not response.accepted and 'layout.exit_zone.radius_m' in response.message
    assert h.node.round_id == ''


@pytest.mark.parametrize('changes', [
    {'robot_id': 'boo'}, {'motion_allowed': False}, {'valid_for_s': 0.0},
    {'valid_for_s': -1.0}, {'valid_for_s': float('nan')},
    {'valid_for_s': float('inf')}, {'valid_for_s': 1.01},
    {'stamp': 99.0}, {'stamp': 0.0}, {'stamp': 101.0},
])
def test_safety_rejection(harness, changes):
    """잘못된 안전 허가로 시작하거나 재개하지 않는다."""
    h = harness
    h.pose('pumpkin')
    h.pose('boo')
    h.safety('boo')
    h.safety(**changes)
    response = h.command(GameCommand.Request.START, '')
    assert not response.accepted and 'pumpkin' in response.message


def test_safety_receive_timeout_and_resume(harness):
    """ROS 시계가 정지해도 수신 중단을 검출하며 RESUME에서도 재검사한다."""
    h = harness
    start(h)
    h.command(GameCommand.Request.PAUSE)
    h.clock.steady += 0.6
    assert not h.command(GameCommand.Request.RESUME).accepted
    h.step()
    assert h.command(GameCommand.Request.RESUME).accepted


@pytest.mark.parametrize('changes', [
    {'detected': False}, {'map_valid': False}, {'source': 'webcam'},
    {'frame': ''}, {'frame': 'wrong'}, {'position_frame': 'odom'},
    {'distance_m': -1.0}, {'distance_m': float('nan')}, {'distance_m': float('inf')},
    {'position_stamp': 99.0}, {'position_stamp': 0.0}, {'position_stamp': 110.0},
    {'position_stamp': 100.1}, {'stamp': 0.0}, {'stamp': 110.0}, {'x': float('nan')},
])
def test_invalid_observation_breaks_hold(harness, changes):
    """관측과 target_position의 시각·좌표·거리 실패가 잡힘을 끊는다."""
    h = harness
    start(h)
    for _ in range(4):
        h.step(observation=True)
    assert h.node.round.hold_s > 0
    h.clock.ros += 0.1
    h.clock.steady += 0.1
    h.observation(**changes)
    h.node._tick()
    assert h.node.round.hold_s == 0 and h.node.round.hp == 3


def test_observation_expiry_gap_and_duplicates(harness):
    """타이머 사이의 무효 관측, 만료, 중복·역순 수신을 검증한다."""
    h = harness
    start(h)
    for _ in range(8):
        h.step(observation=True)
    previous = deepcopy(h.node._samples['observation'])
    h.clock.ros += 0.1
    h.clock.steady += 0.1
    h.node._receive('observation', previous.message)
    older = deepcopy(previous.message)
    older.header.stamp.nanosec = max(0, older.header.stamp.nanosec - 1)
    h.node._receive('observation', older)
    assert h.node._samples['observation'].received_s == previous.received_s
    h.observation(detected=False)
    h.clock.ros += 0.01
    h.clock.steady += 0.01
    h.observation()
    h.node._tick()
    assert h.node.round.hold_s == 0
    for _ in range(6):
        h.step(observation=True)
    h.step(0.6)
    assert h.node.round.hold_s == 0
    h.step(observation=True)
    assert h.node.round.hold_s == 0
    h.clock.steady += 1.0
    h.node._tick()
    assert h.node.round.hold_s == 0


def test_pause_resume_freezes_time_and_requires_new_observation(harness):
    """정지 전 누적을 보존하되 재개 후 첫 새 관측까지 간격을 더하지 않는다."""
    h = harness
    start(h)
    for _ in range(11):
        h.step(observation=True)
    hold = h.node.round.hold_s
    h.clock.ros += 0.05
    h.clock.steady += 0.05
    assert h.command(GameCommand.Request.PAUSE).accepted
    elapsed = h.node.round.elapsed_s
    for _ in range(20):
        h.step()
    assert h.node.round.elapsed_s == elapsed and h.node.round.hold_s == hold
    assert h.command(GameCommand.Request.RESUME).accepted
    h.step()
    assert h.node.round.hold_s == hold
    h.step(observation=True)
    assert h.node.round.hold_s == hold
    for _ in range(11):
        h.step(observation=True)
    assert h.node.round.hp == 2
    cooldown_remaining = h.node.round.cooldown_until_s - h.node.round.elapsed_s
    h.command(GameCommand.Request.PAUSE)
    for _ in range(40):
        h.step(observation=True)
    assert h.node.round.cooldown_until_s - h.node.round.elapsed_s == cooldown_remaining


def test_new_start_never_reuses_old_observations(harness):
    """초기화와 새 START 뒤 이전 관측·누적·쿨다운을 사용하지 않는다."""
    h = harness
    start(h)
    for _ in range(15):
        h.step(observation=True)
    old = deepcopy(h.node._samples['observation'].message)
    h.command(GameCommand.Request.RESET)
    h.step()
    start(h)
    h.node._receive('observation', old)
    for _ in range(30):
        h.step()
    assert h.node.round.hp == 3 and h.node.round.hold_s == 0
    assert h.node.round.cooldown_until_s == 0


def test_resume_observation_wait_expires(harness):
    """재개 후에도 입력 중단이 지속되면 보존했던 잡힘 누적이 만료된다."""
    h = harness
    start(h)
    for _ in range(8):
        h.step(observation=True)
    h.command(GameCommand.Request.PAUSE)
    h.step()
    assert h.command(GameCommand.Request.RESUME).accepted
    assert h.node.round.hold_s > 0
    h.step(0.6, observation=True)
    assert h.node.round.hold_s == 0 and h.node.round.hp == 3


def test_running_invalid_inputs_do_not_pause_or_fail(harness):
    """안전 차단·위치 무효가 자동 상태 전환이나 원점 획득을 만들지 않는다."""
    h = harness
    start(h)
    h.clock.ros += 0.1
    h.clock.steady += 0.1
    h.pose(x=0, y=0, frame='odom')
    h.safety(motion_allowed=False)
    h.node._tick()
    assert h.node.phase == GameState.RUNNING and h.node.round.collected == []
    assert h.node.round.elapsed_s == 0.1


def test_duplicate_safety_never_renews_permission(harness):
    """같은 안전 메시지를 재수신해도 단조 수신 유효기간은 늘어나지 않는다."""
    h = harness
    h.ready()
    previous = deepcopy(h.node._samples['pumpkin_safety'])
    h.clock.steady += 0.4
    h.node._receive('pumpkin_safety', previous.message)
    assert h.node._samples['pumpkin_safety'].received_s == previous.received_s
    h.clock.steady += 0.2
    assert h.node._safety_error('pumpkin', h.node._ros_ns(), h.clock.steady)


@pytest.mark.parametrize('jump', [-10.0, 10.0])
def test_clock_discontinuity(harness, jump):
    """시계 역행과 도약은 입력·누적을 지우고 그 구간을 제외한다."""
    h = harness
    start(h)
    for _ in range(8):
        h.step(observation=True)
    elapsed = h.node.round.elapsed_s
    h.step(jump, ready=False)
    assert h.node.round.elapsed_s == elapsed and h.node.round.hold_s == 0
    assert not h.node._samples and h.node.phase == GameState.RUNNING
    h.step(observation=True)
    assert h.node.round.hold_s == 0


def test_finish_once_and_frozen_state(harness, tmp_path):
    """종료 사건과 결과는 한 번이고 종료 후 상태를 계속 발행한다."""
    h = harness
    start(h)
    h.clock.ros += 0.1
    h.clock.steady += 0.1
    h.pose(x=0, y=0)
    h.node._tick()
    h.clock.ros += 0.1
    h.clock.steady += 0.1
    h.pose(x=1, y=0)
    h.node._tick()
    assert h.node.phase == GameState.CLEARED
    ended = deepcopy(h.node.round)
    for _ in range(20):
        h.step(observation=True)
        h.node._publish_state()
    assert h.node.round == ended
    assert sum(e.event_type == GameEvent.CLEARED for e in h.events) == 1
    records = (tmp_path / 'rounds.jsonl').read_text().splitlines()
    assert len(records) == 1 and json.loads(records[0])['round_id'] == h.node.round_id
    assert h.states[-1].phase == GameState.CLEARED
    previous = h.node.round_id
    assert start(h) != previous


def test_log_failure_does_not_change_result(harness, monkeypatch):
    """기록 실패에도 실패 판정·종료 사건을 유지하고 기록을 반복하지 않는다."""
    h = harness
    start(h)
    attempts = []

    def failure(result):
        attempts.append(result)
        raise OSError('시험용 기록 실패')

    monkeypatch.setattr(h.node._round_logger, 'write', failure)
    for _ in range(120):
        h.step()
    assert h.node.phase == GameState.FAILED and h.node.round.reason == '제한시간 초과'
    assert len(attempts) == 1
    assert sum(e.event_type == GameEvent.FAILED for e in h.events) == 1
    assert h.node.round.elapsed_s == 10.0


@pytest.mark.parametrize('changes', [
    {'frame': ''}, {'frame': 'odom'}, {'x': float('nan')},
    {'stamp': 0.0}, {'stamp': 99.0}, {'stamp': 101.0},
])
def test_pose_rejection(harness, changes):
    """무효 위치로 START하지 않으며 무효 위치를 원점으로 대체하지 않는다."""
    h = harness
    h.pose('boo')
    h.safety('pumpkin')
    h.safety('boo')
    h.pose(**changes)
    assert not h.command(GameCommand.Request.START, '').accepted
