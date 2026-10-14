"""시작 준비 확인: 펌킨·부우의 start_ready가 모두 참이 아니면 시작을 거절하고 화면에 안내 문구를 보낸다."""
import asyncio
import json

import pytest

from backend.app import levels
from backend.app.bridge.mock_bridge import MockBridge
from backend.app.game import Game


class ReadyBridge(MockBridge):
    """mock 로봇은 항상 준비 완료라서, 시험에서 로봇별 start_ready 값을 바꿀 수 있게 한다."""

    def __init__(self, level):
        super().__init__(level)
        self.ready = {'pumpkin': True, 'boo': True}

    def robot_status(self, robot):
        return {**super().robot_status(robot), 'start_ready': self.ready[robot]}


@pytest.fixture
def level_configs(config_files, monkeypatch):
    display, _, _ = config_files
    monkeypatch.setattr(levels, 'CONFIG_DIR', display.parent)
    return levels.load_levels()


@pytest.mark.parametrize('not_ready, message', [
    (('pumpkin',), '아직 펌킨이 준비되지 않았습니다.'),
    (('boo',), '아직 부우가 준비되지 않았습니다.'),
    (('pumpkin', 'boo'), '아직 펌킨과 부우가 준비되지 않았습니다.'),
])
def test_start_refused_until_both_start_ready(level_configs, not_ready, message):
    bridge = ReadyBridge(level_configs[1])
    game = Game(level_configs[1], bridge, level_configs)
    for robot in not_ready:
        bridge.ready[robot] = False

    assert json.loads(game.ready_msg()) == {'t': 'sr', 'm': message}
    assert asyncio.run(game.start()) == message
    assert game.state == 'ready'

    for robot in not_ready:
        bridge.ready[robot] = True
    assert json.loads(game.ready_msg()) == {'t': 'sr', 'm': None}
    assert asyncio.run(game.start()) is None
    assert game.state == 'run'


def test_unreceived_start_ready_is_not_ready(level_configs):
    """start_ready를 아직 못 받은 로봇(None)은 준비되었다고 추측하지 않는다."""
    bridge = ReadyBridge(level_configs[1])
    game = Game(level_configs[1], bridge, level_configs)
    bridge.ready['boo'] = None
    assert asyncio.run(game.start()) == '아직 부우가 준비되지 않았습니다.'


def test_mock_robots_are_always_ready(level_configs):
    game = Game(level_configs[1], MockBridge(level_configs[1]), level_configs)
    assert game.not_ready() is None
