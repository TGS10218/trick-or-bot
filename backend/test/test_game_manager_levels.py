# ROS game_manager의 명령·판정(시작·일시정지·재개·아이템·망토 사용, 레벨 선택)을 노드 생성 없이 검사.

"""GameManager 명령·판정 메서드를 전송 없이 검사한다. ROS 노드를 생성하지 않는다."""

from copy import deepcopy
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest
import yaml

pytest.importorskip('rclpy', reason='ROS Python이 없는 환경에서는 관리자 전송 경계 시험 생략')
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / 'ros2_ws/src/tob_game'))
from tob_game.game_manager_node import GameManagerNode
from tob_game.level_loader import load_level
from tob_game.rules import RoundState
from tob_interfaces.msg import GameEvent, GameState
from tob_interfaces.srv import GameCommand

LEVELS = REPO / 'ros2_ws/src/tob_game/config/levels'


def manager_fixture(path=LEVELS / 'level1.yaml'):
    """Node.__init__과 rclpy.init을 호출하지 않고 실제 명령 메서드를 사용한다."""
    node = object.__new__(GameManagerNode)
    node._config_file = LEVELS.parent / 'game_manager.yaml'
    node.settings = yaml.safe_load(
        node._config_file.read_text())['game_manager']['ros__parameters']
    node.settings['level_path'] = str(path)
    node.phase, node.level, node.round_id = GameState.READY, None, ''
    node.round = RoundState(hp=0)
    node._active_ns = 0
    node._last_game_ns = node._clock_seen_ns = 1_000_000_000
    node._samples, node._watermarks = {}, {}
    node._observation_after_ns = 0
    node._finished = False
    node._ros_ns = lambda: 1_000_000_000
    node._steady_s = lambda: 5.0
    node._init_capture_diagnostics()
    node._log_connections = lambda *_: None
    node._readiness_error = lambda *_: ''
    node.states, node.events, node.logs = [], [], []
    node._state_pub = SimpleNamespace(publish=node.states.append, topic_name='/tob/game/state')
    node._event_pub = SimpleNamespace(publish=node.events.append, topic_name='/tob/game/event')
    node._round_logger = SimpleNamespace(write=node.logs.append)
    node.get_clock = lambda: SimpleNamespace(now=lambda: SimpleNamespace(
        to_msg=lambda: GameState().stamp))
    node.warnings, node.infos, node.errors = [], [], []
    node.get_logger = lambda: SimpleNamespace(
        warning=node.warnings.append, info=node.infos.append, error=node.errors.append)
    return node


def command(node, kind, level=1, round_id=''):
    """실제 서비스 메시지로 명령을 실행한다. DDS 연결은 없다."""
    request = GameCommand.Request(command=kind, level=level, round_id=round_id)
    return node._command(request, GameCommand.Response())


def test_hourglass_freezes_only_countdown_and_boo_with_manual_pause_remaining():
    node = manager_fixture()
    node.settings.update(observation_timeout_s=.5, receive_timeout_s=.5)
    timeline = {'now': 1_000_000_000}
    node._ros_ns = lambda: timeline['now']
    assert command(node, GameCommand.Request.START, 3).accepted
    item = node.level['layout']['items'][0]
    node._pose = lambda *_: tuple(item['position'].values())
    node._observation = lambda *_: None
    node._tick()
    node._publish_state()
    assert node.phase == GameState.RUNNING
    # 먹기만 해서는 정지하지 않는다. 가지고 있다가 USE_ITEM으로 쓴다.
    assert not node.states[-1].boo_frozen and node.states[-1].freeze_remaining_s == 0
    assert node.states[-1].collected_item_ids == node.states[-1].held_item_ids == [item['id']]
    assert command(node, GameCommand.Request.USE_ITEM, round_id=node.round_id).accepted
    assert node.states[-1].boo_frozen and node.states[-1].freeze_remaining_s == 10
    assert node.states[-1].collected_item_ids == [item['id']] and not node.states[-1].held_item_ids
    for _ in range(4):
        timeline['now'] += 500_000_000
        node._tick()
    node._publish_state()
    assert node.states[-1].remaining_s == node.level['rules']['time_limit_s']
    assert node.states[-1].freeze_remaining_s == 8
    assert command(node, GameCommand.Request.PAUSE, round_id=node.round_id).accepted
    for _ in range(4):
        timeline['now'] += 500_000_000
        node._tick()
    node._publish_state()
    assert node.states[-1].phase == GameState.PAUSED
    assert node.states[-1].freeze_remaining_s == 8
    assert command(node, GameCommand.Request.RESUME, round_id=node.round_id).accepted
    for _ in range(16):
        timeline['now'] += 500_000_000
        node._tick()
    node._publish_state()
    assert not node.states[-1].boo_frozen and node.states[-1].freeze_remaining_s == 0
    assert node.states[-1].remaining_s == node.level['rules']['time_limit_s']
    timeline['now'] += 500_000_000
    node._tick()
    node._publish_state()
    assert node.states[-1].remaining_s == node.level['rules']['time_limit_s'] - .5


def test_use_item_command_needs_a_running_round_and_an_unused_item():
    node = manager_fixture()
    timeline = {'now': 1_000_000_000}
    node._ros_ns = lambda: timeline['now']
    use = GameCommand.Request.USE_ITEM
    assert not command(node, use).accepted  # READY
    assert command(node, GameCommand.Request.START, 3).accepted
    round_id = node.round_id
    assert not command(node, use, round_id='other-round').accepted
    nothing = command(node, use, round_id=round_id)
    assert not nothing.accepted and '아이템' in nothing.message
    item = node.level['layout']['items'][0]
    node._pose = lambda *_: tuple(item['position'].values())
    node._observation = lambda *_: None
    node._tick()
    assert command(node, GameCommand.Request.PAUSE, round_id=round_id).accepted
    paused = command(node, use, round_id=round_id)
    assert not paused.accepted and node.round.interactions['held_items'] == [item['id']]  # 일시정지 중에는 못 쓴다
    assert command(node, GameCommand.Request.RESUME, round_id=round_id).accepted
    assert command(node, use, round_id=round_id).accepted
    again = command(node, use, round_id=round_id)
    assert not again.accepted and node.round.interactions['freeze_remaining_s'] == 10
    for _ in range(21):
        timeline['now'] += 500_000_000
        node._tick()
    assert node.round.interactions['freeze_remaining_s'] == 0
    assert not command(node, use, round_id=round_id).accepted  # 한 번 쓴 아이템은 없다


def test_use_cloak_command_needs_a_running_round_and_a_held_cloak_of_its_own_kind():
    node = manager_fixture()
    timeline = {'now': 1_000_000_000}
    node._ros_ns = lambda: timeline['now']
    use_cloak, use_item = GameCommand.Request.USE_CLOAK, GameCommand.Request.USE_ITEM
    assert not command(node, use_cloak).accepted  # READY
    assert command(node, GameCommand.Request.START, 3).accepted
    round_id = node.round_id
    freeze = node.level['layout']['items'][0]
    cloak = deepcopy(freeze)
    cloak.update(id='test-cloak', kind='cloak', position={'x': 99., 'y': 99.},
                 effect={'kind': 'cloak', 'duration_s': 5., 'blocks_webcams': True})
    node.level['layout']['items'].append(cloak)
    node._observation = lambda *_: None
    assert not command(node, use_cloak, round_id='other-round').accepted
    nothing = command(node, use_cloak, round_id=round_id)
    assert not nothing.accepted and '아이템' in nothing.message
    node._pose = lambda *_: tuple(freeze['position'].values())
    node._tick()
    assert node.round.interactions['held_items'] == [freeze['id']]
    wrong_kind = command(node, use_cloak, round_id=round_id)  # 모래시계만 가졌다
    assert not wrong_kind.accepted and '아이템' in wrong_kind.message
    assert node.round.interactions['held_items'] == [freeze['id']]
    node._pose = lambda *_: (99., 99.)
    node._tick()
    assert node.round.interactions['held_items'] == [freeze['id'], 'test-cloak']
    assert node.round.interactions['cloak_remaining_s'] == 0
    assert command(node, GameCommand.Request.PAUSE, round_id=round_id).accepted
    assert not command(node, use_cloak, round_id=round_id).accepted  # 일시정지 중에는 못 쓴다
    assert command(node, GameCommand.Request.RESUME, round_id=round_id).accepted
    assert command(node, use_cloak, round_id=round_id).accepted
    assert node.round.interactions['cloak_remaining_s'] == 5
    assert node.round.interactions['held_items'] == [freeze['id']]
    again = command(node, use_cloak, round_id=round_id)
    assert not again.accepted and node.round.interactions['cloak_remaining_s'] == 5
    assert command(node, use_item, round_id=round_id).accepted  # 망토 효과 중에도 모래시계는 쓴다
    assert node.round.interactions['freeze_remaining_s'] == 10 and node.round.interactions['held_items'] == []


def test_ros_treat_elapsed_and_completed_ids_use_the_same_clock():
    node = manager_fixture()
    timeline = {'now': 1_000_000_000}
    node._ros_ns = lambda: timeline['now']
    assert command(node, GameCommand.Request.START, 3).accepted
    zone = node.level['layout']['treat_zones'][0]
    node._pose = lambda *_: tuple(zone['position'].values())
    node._observation = lambda *_: None
    node._tick()
    for _ in range(4):
        timeline['now'] += 500_000_000
        node._tick()
    node._publish_state()
    assert list(node.states[-1].treat_elapsed_ms) == [2000]
    assert node.states[-1].completed_treat_ids == []
    assert not node.states[-1].exit_enabled
    for _ in range(4):
        timeline['now'] += 500_000_000
        node._tick()
    node._publish_state()
    assert node.states[-1].treat_total == 1
    assert list(node.states[-1].treat_elapsed_ms) == [4000]
    assert node.states[-1].completed_treat_ids == ['t1']
    assert not node.states[-1].exit_enabled  # Candies remain mandatory.
    node.round.collected = [c['id'] for c in node.level['layout']['candies']]
    node._pose = lambda *_: tuple(node.level['layout']['exit_zone']['position'].values())
    node._tick()
    assert node.phase == GameState.CLEARED and node.states[-1].exit_enabled


@pytest.mark.parametrize('level', range(1, 6))
def test_start_selects_requested_snapshot_and_immediate_exit_without_motion(level):
    """각 레벨 원본의 제한시간과 탈출 조건으로 실제 관리자가 즉시 성공을 발행한다."""
    node = manager_fixture()
    pose_marker = object()
    node._samples['pumpkin_pose'] = pose_marker
    response = command(node, GameCommand.Request.START, level)
    assert response.accepted and node.phase == GameState.RUNNING
    assert node.level == load_level(LEVELS / f'level{level}.yaml')
    assert node.level['level'] == node.states[-1].level == level
    assert node.states[-1].remaining_s == node.level['rules']['time_limit_s']
    assert node._samples['pumpkin_pose'] is pose_marker  # 시작 위치를 재적용하지 않는다.
    assert node.settings['level_path'] == str(LEVELS / 'level1.yaml')
    center = node.level['layout']['exit_zone']['position']
    node._pose = lambda *_: (center['x'], center['y'])
    node._observation = lambda *_: None
    node.round.collected = [c['id'] for c in node.level['layout']['candies']]
    node.round.interactions['treat_ms'] = {zone['id']: round(zone['hold_s'] * 1000)
                                          for zone in node.level['layout'].get('treat_zones', [])}
    node._tick()
    assert node.phase == GameState.CLEARED
    assert node.events[-1].event_type == GameEvent.CLEARED
    assert node.events[-1].level == node.logs[-1]['level'] == level
    assert node.states[-1].exit_enabled
    assert node.round.elapsed_s == 0.0  # 문 애니메이션/별도 대기 없이 같은 판정 주기.


@pytest.mark.parametrize('phase', [GameState.RUNNING, GameState.PAUSED])
def test_active_round_rejects_switch_without_mutating_snapshot(phase):
    """진행 중·일시정지 중 START는 새 레벨을 적용하지 않는다."""
    node = manager_fixture()
    assert command(node, GameCommand.Request.START, 1).accepted
    previous = node.level, node.round, node.round_id, node._active_ns
    node.phase = phase
    response = command(node, GameCommand.Request.START, 5)
    assert not response.accepted
    assert previous == (node.level, node.round, node.round_id, node._active_ns)
    assert node.phase == phase and node.states[-1].level == 1


@pytest.mark.parametrize('phase', [GameState.CLEARED, GameState.FAILED])
def test_completed_round_can_select_sibling_level(phase):
    """끝난 회차 뒤에만 형제 YAML로 전환하고 새 회차 ID를 만든다."""
    node = manager_fixture()
    assert command(node, GameCommand.Request.START, 2).accepted
    first_id = node.round_id
    node.phase = phase
    assert command(node, GameCommand.Request.START, 5).accepted
    assert node.round_id != first_id
    assert node.level['level'] == node.states[-1].level == 5


def test_readiness_failure_does_not_apply_candidate():
    """위치/안전 준비 거절은 현재 완료 회차와 그 설정을 보존한다."""
    node = manager_fixture()
    assert command(node, GameCommand.Request.START, 1).accepted
    node.phase = GameState.CLEARED
    previous = node.level, node.round_id, node.round
    node._readiness_error = lambda *_: 'pumpkin: 안전 상태가 만료되었습니다'
    response = command(node, GameCommand.Request.START, 4)
    assert not response.accepted and '안전 상태' in response.message
    assert previous == (node.level, node.round_id, node.round)
    assert node.phase == GameState.CLEARED and node.states[-1].level == 1


@pytest.mark.parametrize('level', [0, 6])
def test_unsupported_level_is_rejected_before_round_creation(level):
    """지원 범위 밖 레벨은 기본 레벨로 대체하지 않는다."""
    node = manager_fixture()
    response = command(node, GameCommand.Request.START, level)
    assert not response.accepted
    assert node.level is None and node.round_id == '' and node.phase == GameState.READY


@pytest.mark.parametrize('case', ['missing', 'wrong_id'])
def test_missing_or_mismatched_sibling_preserves_previous_round(tmp_path, case):
    """누락된 설정이나 파일명과 다른 level ID를 묵시적으로 수락하지 않는다."""
    data = deepcopy(load_level(LEVELS / 'level1.yaml'))
    base = tmp_path / 'custom-source.yaml'
    base.write_text(yaml.safe_dump(data), encoding='utf-8')
    node = manager_fixture(base)
    assert command(node, GameCommand.Request.START, 1).accepted
    node.phase = GameState.CLEARED
    previous = node.level, node.round_id, node.round
    if case == 'wrong_id':
        data['level'] = 3
        (tmp_path / 'level2.yaml').write_text(yaml.safe_dump(data), encoding='utf-8')
    response = command(node, GameCommand.Request.START, 2)
    assert not response.accepted
    assert previous == (node.level, node.round_id, node.round)


def test_common_config_changes_apply_only_to_next_accepted_start(tmp_path):
    """실행 중 스냅샷과 디스크의 다음 회차 설정을 분리한다."""
    data = deepcopy(load_level(LEVELS / 'level1.yaml'))
    base = tmp_path / 'custom-source.yaml'
    base.write_text(yaml.safe_dump(data), encoding='utf-8')
    node = manager_fixture(base)
    assert command(node, GameCommand.Request.START, 1).accepted
    data['name'] = '다음 회차 이름'
    base.write_text(yaml.safe_dump(data), encoding='utf-8')
    assert node.level['name'] != data['name']
    assert not command(node, GameCommand.Request.START, 1).accepted
    node.phase = GameState.CLEARED
    assert command(node, GameCommand.Request.START, 1).accepted
    assert node.level['name'] == data['name']


def test_cloak_and_freeze_share_pause_clock_but_not_countdown_or_each_other():
    node = manager_fixture()
    timeline = {'now': 1_000_000_000}
    node._ros_ns = lambda: timeline['now']
    assert command(node, GameCommand.Request.START, 3).accepted
    freeze = node.level['layout']['items'][0]
    cloak = deepcopy(freeze)
    cloak.update(id='test-cloak', kind='cloak',
                 effect={'kind': 'cloak', 'duration_s': 5., 'blocks_webcams': True})
    node.level['layout']['items'].append(cloak)
    node._pose = lambda *_: tuple(freeze['position'].values())
    node._observation = lambda *_: None
    node._tick()
    node._publish_state()
    assert not node.states[-1].pumpkin_cloaked and not node.states[-1].boo_frozen  # 먹기만 해서는 시작하지 않는다
    assert node.states[-1].held_item_ids == [freeze['id'], 'test-cloak']
    assert command(node, GameCommand.Request.USE_CLOAK, round_id=node.round_id).accepted
    assert node.states[-1].pumpkin_cloaked and not node.states[-1].boo_frozen
    assert node.states[-1].held_item_ids == [freeze['id']]
    assert not command(node, GameCommand.Request.USE_CLOAK, round_id=node.round_id).accepted  # 가진 망토가 없다
    assert command(node, GameCommand.Request.USE_ITEM, round_id=node.round_id).accepted
    assert node.states[-1].pumpkin_cloaked and node.states[-1].boo_frozen
    for _ in range(4):
        timeline['now'] += 500_000_000
        node._tick()
        node._publish_state()
    assert node.states[-1].cloak_remaining_s == 3
    assert node.states[-1].freeze_remaining_s == 8
    countdown = node.states[-1].remaining_s
    assert command(node, GameCommand.Request.PAUSE, round_id=node.round_id).accepted
    for _ in range(8):
        timeline['now'] += 500_000_000
        node._tick()
        node._publish_state()
    node._publish_state()
    assert node.states[-1].cloak_remaining_s == 3 and node.states[-1].freeze_remaining_s == 8
    assert command(node, GameCommand.Request.RESUME, round_id=node.round_id).accepted
    for _ in range(6):
        timeline['now'] += 500_000_000
        node._tick()
        node._publish_state()
    assert not node.states[-1].pumpkin_cloaked and node.states[-1].boo_frozen
    assert node.states[-1].freeze_remaining_s == 5
    assert node.states[-1].remaining_s == countdown
    assert command(node, GameCommand.Request.RESET, round_id=node.round_id).accepted
    assert not node.states[-1].pumpkin_cloaked and not node.states[-1].boo_frozen
    assert node.states[-1].collected_item_ids == []


def test_between_tick_use_item_expires_cloak_without_replaying_buffered_observations():
    node = manager_fixture()
    timeline = {'now': 1_000_000_000}
    node._ros_ns = lambda: timeline['now']
    assert command(node, GameCommand.Request.START, 3).accepted
    freeze = node.level['layout']['items'][0]
    cloak = deepcopy(freeze)
    cloak.update(id='test-cloak', kind='cloak',
                 effect={'kind': 'cloak', 'duration_s': 5., 'blocks_webcams': True})
    node.level['layout']['items'].append(cloak)
    node._pose = lambda *_: tuple(freeze['position'].values())
    node._observation = lambda *_: None
    node._tick()
    node._samples['observation'] = object()  # 망토를 쓰는 순간 그 전에 받은 관측은 쓸 수 없다.
    assert command(node, GameCommand.Request.USE_CLOAK, round_id=node.round_id).accepted
    assert 'observation' not in node._samples
    assert node._observation_after_ns == timeline['now']
    for _ in range(10):
        timeline['now'] += 490_000_000
        node._tick()
    assert node.round.interactions['cloak_remaining_s'] == .1
    node._samples['observation'] = object()  # In-flight sample is unusable after expiry.
    timeline['now'] += 150_000_000
    assert command(node, GameCommand.Request.USE_ITEM, round_id=node.round_id).accepted
    assert node.states[-1].cloak_remaining_s == 0 and not node.states[-1].pumpkin_cloaked
    assert node.states[-1].boo_frozen and node.states[-1].freeze_remaining_s == 10
    assert 'observation' not in node._samples
    assert node._observation_after_ns == timeline['now']
