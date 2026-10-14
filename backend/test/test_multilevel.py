# 다섯 레벨이 지도·규칙을 공유하고, 레벨 선택은 명시적 START 에서만 일어나는지 검사.

"""Five visual levels share rules/layout; selection happens only at explicit START."""
import asyncio
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace

from fastapi import WebSocketDisconnect
from fastapi.testclient import TestClient
import pytest
from starlette.datastructures import State
import yaml

from backend.app import levels
from backend.app import main as api
from backend.app.bridge.mock_bridge import MockBridge
from backend.app.game import Game
from backend.app.ws_game import ws_game


REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def five_levels(config_files, monkeypatch):
    display, original, _ = config_files
    display_data = yaml.safe_load(display.read_text())
    for lv in range(2, 6):
        path = original.parent / f'level{lv}.yaml'
        path.write_text(yaml.safe_dump({'extends': original.name, 'level': lv, 'name': f'Level {lv}'}))
        config = {**display_data, 'level_config_path': f'../shared/level{lv}.yaml'}
        (display.parent / f'level{lv}.yaml').write_text(yaml.safe_dump(config))
    monkeypatch.setattr(levels, 'CONFIG_DIR', display.parent)
    return levels.load_levels()


def test_repository_levels_share_map_and_rules_with_explicit_level_two_placements(monkeypatch):
    monkeypatch.delenv('TOB_LEVEL_PATH', raising=False)
    configs = levels.load_levels()
    assert set(configs) == {1, 2, 3, 4, 5}
    base = configs[1]

    def rules_except_time(config):
        return {k: v for k, v in config['_common_level']['rules'].items() if k != 'time_limit_s'}

    for lv, config in configs.items():
        # 시간은 레벨별 원본을 따르며 나머지 공통 규칙은 같다.
        assert config['lv'] == lv
        assert config['time_limit_s'] == {1: 240, 2: 210, 3: 180, 4: 240, 5: 240}[lv]
        assert rules_except_time(config) == rules_except_time(base)
        # Preserve the incoming level 2 candy/voice-zone overrides alongside artwork.
        gameplay_layout = {key: value for key, value in config['_common_level']['layout'].items()
                           if key != 'art_zones'}
        expected_layout = deepcopy(base['_common_level']['layout'])
        if lv == 2:
            expected_layout['candies'][0]['position'] = {'x': -3.39, 'y': 0.9}
        if lv in (2, 3):
            expected_layout['treat_zones'] = [
                {'id': 't1', 'position': {'x': -1.29, 'y': -1.539},
                 'radius_m': 0.3, 'hold_s': 4.0},
            ]
        if lv in (4, 5):
            # Levels 4/5 share the second rule zone; placements are
            # checked against rule IDs and the actual map in separate tests.
            expected_layout['treat_zones'] = config['_common_level']['layout']['treat_zones']
        if lv in (3, 4, 5):
            expected_layout['items'] = config['_common_level']['layout']['items']
        if lv == 5:
            # The Lv5 layout intentionally moves c1; a dedicated geometry
            # regression checks its free cell and path against the real map.
            expected_layout['candies'][0] = deepcopy(config['_common_level']['layout']['candies'][0])
        assert gameplay_layout == expected_layout
        assert config['map'] == base['map']
    assert configs[2]['name'] == '둘레길'
    assert configs[5]['name'] == '최후의 밤'


def test_inherited_path_selection_override_and_changed_parent(five_levels, monkeypatch):
    base = five_levels[1]
    monkeypatch.setenv('TOB_LEVEL_PATH', base['_level_path'])
    configs = levels.load_levels()
    assert set(configs) == {1, 2, 3, 4, 5}
    assert configs[5]['_level_path'].endswith('level5.yaml')
    path, common = levels.load_requested_level(base['_level_path'], 5)
    assert str(path) == configs[5]['_level_path'] and common['level'] == 5
    content = yaml.safe_load(Path(base['_level_path']).read_text())
    content['layout']['candies'][0]['position']['x'] = 9
    Path(base['_level_path']).write_text(yaml.safe_dump(content))
    with pytest.raises(levels.LevelConfigError, match='재시작'):
        levels.ensure_level_unchanged(configs[5])
    updated = levels.load_levels()
    assert all(config['candies'][0]['x'] == 9 for config in updated.values())


def test_invalid_inheritance_and_requested_id_fail_without_fallback(config_files):
    _, original, _ = config_files
    cycle = original.parent / 'cycle.yaml'
    cycle.write_text('extends: cycle.yaml\nlevel: 2\n')
    with pytest.raises(levels.LevelConfigError, match='순환'):
        levels.load_common_level(cycle)
    other = original.parent / 'level2.yaml'
    other.write_text(yaml.safe_dump({'extends': original.name, 'level': 3}))
    with pytest.raises(levels.LevelConfigError, match='요청 레벨 2'):
        levels.load_requested_level(original, 2)
    with pytest.raises(levels.LevelConfigError):
        levels.load_requested_level(original, 6)


def test_session_reads_do_not_select_or_move_and_start_selects_requested_mock_level(five_levels, monkeypatch):
    bridge = MockBridge(five_levels[1])  # No camera thread or server lifespan starts.
    game = Game(five_levels[1], bridge, five_levels)
    monkeypatch.setattr(api.app, 'state', State())
    api.app.state.game, api.app.state.bridge, api.app.state.level_configs = game, bridge, five_levels
    client = TestClient(api.app)
    pose = bridge.pumpkin_pose()
    assert client.get('/api/session?lv=5').json()['lv'] == 5
    assert game.lv == 1 and bridge.pumpkin_pose() == pose
    assert client.post('/api/game/start?lv=5').json() == {'state': 'run'}
    assert game.lv == 5 and json.loads(game.state_msg())['lv'] == 5
    assert json.loads(game.gate_msg())['lv'] == 5
    assert client.post('/api/game/start?lv=2').status_code == 409
    assert game.lv == 5 and game.state == 'run'
    game.state = 'paused'
    assert client.post('/api/game/start?lv=2').status_code == 409
    assert game.lv == 5
    assert client.post('/api/game/reset').json() == {'state': 'ready'}
    assert client.post('/api/game/start?lv=2').json() == {'state': 'run'}
    assert game.lv == 2 and game.level['name'] == 'Level 2'


def test_remote_selection_waits_for_authoritative_level_and_rejected_start_preserves_state(five_levels):
    class Remote:
        remote_game = True
        accepted = False
        calls = []
        async def request_start(self, lv):
            self.calls.append(lv)
            return self.accepted, 'not ready'
        def robot_status(self, robot):
            return {'docked': True, 'battery': None, 'dock_busy': None, 'start_ready': True}

    remote = Remote()
    game = Game(five_levels[1], remote, five_levels)
    async def run():
        assert await game.start(3) == 'not ready'
        assert game.lv == 1 and game.state == 'ready'
        remote.accepted = True
        assert await game.start(3) is None
        assert game.lv == 1  # Service acceptance is not a synthetic GameState.
        await game._sync({'round_id': 'new-3', 'level': 3, 'collected': ['first-id'],
                         'candy_total': 2, 'max_hp': 3, 'hp': 3, 'exit_enabled': False,
                         'phase': 1, 'elapsed_s': 1, 'remaining_s': 19, 'reason': ''})
        assert game.lv == 3 and game.state == 'run'
        assert list(game.collected) == ['first-id']
        assert remote.calls == [3, 3]
    asyncio.run(run())


def test_websocket_start_selects_level_and_labels_round_messages(five_levels, monkeypatch, tmp_path):
    records_class = api.Records
    monkeypatch.setattr(api, 'MOCK', True)
    monkeypatch.setattr(api, 'Records', lambda: records_class(tmp_path / 'records.db'))
    monkeypatch.setattr(api.app, 'state', State())
    with TestClient(api.app) as client:
        with client.websocket_connect('/ws/game') as ws:
            for _ in range(6):
                assert ws.receive_json()['lv'] == 1
            ws.send_json({'t': 'start', 'lv': 4})
            seen = set()
            for _ in range(12):
                message = ws.receive_json()
                if message['t'] in ('cds', 'tzs', 'gt', 'hud', 'st'):
                    assert message['lv'] == 4
                    seen.add(message['t'])
                if message['t'] == 'st' and message['s'] == 'run':
                    break
            assert seen == {'cds', 'tzs', 'gt', 'hud', 'st'}
            assert api.app.state.game.lv == 4
    api.app.state.bridge._cam_thread.join(timeout=2)


@pytest.mark.parametrize('phase', ['run', 'paused'])
def test_rejected_websocket_level_switch_preserves_control_owner(five_levels, phase):
    bridge = MockBridge(five_levels[1])
    game = Game(five_levels[1], bridge, five_levels)
    game.state = phase
    previous_owner = object()
    halted = []
    teleop = SimpleNamespace(owner=previous_owner, halt=halted.append)
    class Viewer:
        app = SimpleNamespace(state=SimpleNamespace(game=game, bridge=bridge, teleop=teleop))
        received = False
        messages = []
        async def accept(self):
            pass
        async def send_text(self, message):
            self.messages.append(json.loads(message))
        async def receive_text(self):
            if self.received:
                raise WebSocketDisconnect()
            self.received = True
            return json.dumps({'t': 'start', 'lv': 2})
    viewer = Viewer()
    asyncio.run(ws_game(viewer))
    assert teleop.owner is previous_owner and halted == []
    assert game.lv == 1 and game.state == phase
    assert any(message == {'t': 'role', 'r': 'watch'} for message in viewer.messages)
