# 공통 레벨 설정·웹 API·mock·좌표 저장 도구의 회귀를 ROS 없이 검사.

"""공통 설정·웹 API·mock·편집 저장의 회귀 경계를 ROS 없이 검증한다."""

import asyncio
from contextlib import suppress
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

from fastapi.testclient import TestClient
from fastapi import WebSocketDisconnect
import pytest
from starlette.datastructures import State
import yaml

from backend.app import game as game_module
from backend.app import levels
from backend.app import main as api
from backend.app.bridge.mock_bridge import MockBridge
from backend.app.game import Game
from backend.app.ws_game import ws_game
from backend.tools.pick_candies import candy_ids, save_layout
from ros2_ws.src.tob_game.tob_game.level_loader import load_level as ros_load
from ros2_ws.src.tob_game.tob_game.rules import evaluate, RoundState

REPO = Path(__file__).resolve().parents[2]


class BridgeFixture:
    """실제 이동 없이 명령과 상태 동기화만 시험하는 연결부."""

    remote_game = False

    def __init__(self):
        self.calls = []
        self.pose = (4.0, 4.0, 0.73)
        self.snapshot = None

    async def request_start(self, level):
        self.calls.append(('start', level))
        return True, ''

    async def request_reset(self, round_id):
        self.calls.append(('reset', round_id))
        return True, ''

    def reset_pumpkin(self):
        self.calls.append(('reset_pumpkin',))

    def pumpkin_pose(self):
        assert not self.remote_game, '실제 모드에서 자체 위치 판정을 호출했습니다'
        return self.pose

    def boo_state(self, active):
        return None  # 부우 상태는 이 시험의 대상이 아니다

    def game_state(self):
        return self.snapshot

    def camera_info(self):
        return {'w': 10, 'h': 10, 'fx': 5, 'fy': 5, 'cx': 5, 'cy': 5, 'frame': 'camera'}

    def robot_status(self, robot):
        return {'docked': True, 'battery': None, 'dock_busy': None, 'start_ready': True}


def session_client(monkeypatch, cfg, bridge=None):
    """서버 시작 때 고정한 설정으로 API를 호출한다. 실제 연결은 만들지 않는다."""
    bridge = bridge or BridgeFixture()
    game = Game(cfg, bridge)
    monkeypatch.setattr(api.app, 'state', State())
    api.app.state.game, api.app.state.bridge = game, bridge
    api.app.state.level_configs = {cfg['lv']: cfg}
    return TestClient(api.app), game


def test_common_values_reach_api_and_ros_rules(config_files, monkeypatch):
    """좌표·반경 fixture 변경이 세션과 ROS 판정에 동일하게 반영된다."""
    display, path, common = config_files
    common['layout']['candies'][0]['position'] = {'x': 7.0, 'y': 8.0}
    common['layout']['exit_zone'] = {'position': {'x': 7.0, 'y': 8.0}, 'radius_m': 0.75}
    path.write_text(yaml.safe_dump(common), encoding='utf-8')
    cfg = levels.load_level(1, display_path=display)
    ros = ros_load(path)
    assert cfg['_common_level'] == ros and cfg['_level_path'] == str(path)
    client, game = session_client(monkeypatch, cfg)
    session = client.get('/api/session').json()
    assert session['candies'][0] == {'id': 'first-id', 'x': 7.0, 'y': 8.0}
    assert session['gate'] == {'x': 7.0, 'y': 8.0, 'yaw': 0.25, 'front': 0.0,
                               'zoneR': 0.75, 'enterR': 0.75, 'dwell': 0.0}
    assert session['hud']['hearts'] == ros['rules']['initial_hp']
    assert isinstance(session['lv'], int) and isinstance(session['time'], (int, float))
    assert session['pickR'] == ros['rules']['candy']['pickup_radius_m']
    assert client.get('/api/levels').json() == [{'id': 1, 'name': common['name'], 'time': 20.0}]
    assert client.get('/api/session?lv=2').status_code == 404
    state = RoundState(hp=3, collected=['last-id'])
    assert evaluate(ros, state, 1.0, (7.0, 8.0))[-1].kind == 'CLEARED'
    assert game.enter_r == 0.75


@pytest.mark.parametrize('cwd', ['root', 'backend', 'other'])
def test_paths_are_independent_of_cwd(config_files, tmp_path, cwd):
    """원본에 적힌 상대 경로는 어떤 터미널 위치에서도 같은 파일을 가리킨다."""
    display, common_path, _ = config_files
    folder = {'root': REPO, 'backend': REPO / 'backend', 'other': tmp_path}[cwd]
    code = ('from backend.app.levels import load_level_config; '
            f'c = load_level_config({str(display)!r}); print(c["_level_path"]); print(c["_map_path"])')
    env = {**os.environ, 'PYTHONPATH': str(REPO)}
    env.pop('TOB_LEVEL_PATH', None)
    output = subprocess.check_output([sys.executable, '-c', code], cwd=folder, env=env, text=True)
    assert output.splitlines() == [str(common_path), str(tmp_path / 'maps/map.yaml')]


def test_source_loader_without_ros(config_files):
    """ROS import를 차단해도 백엔드·검증 모듈을 쓸 수 있다."""
    display, _, _ = config_files
    code = f'''
import builtins
original = builtins.__import__
def guarded(name, *args, **kwargs):
    if name.startswith(('rclpy', 'ament_index_python', 'tob_interfaces')):
        raise AssertionError('ROS 런타임을 불러왔습니다')
    return original(name, *args, **kwargs)
builtins.__import__ = guarded
from backend.app.levels import load_level_config
assert load_level_config({str(display)!r})['lv'] == 1
'''
    subprocess.run([sys.executable, '-c', code], cwd=REPO, check=True)


@pytest.mark.parametrize('key,bad', [
    ('rules.initial_hp', None), ('rules.initial_hp', True), ('rules.time_limit_s', float('nan')),
    ('layout.exit_zone.radius_m', -1), ('rules.capture.distance_m', float('inf')),
])
def test_bad_common_values(config_files, key, bad):
    """백엔드도 ROS와 같은 필수값·수치 검증을 적용한다."""
    display, path, common = config_files
    target = common
    keys = key.split('.')
    for part in keys[:-1]:
        target = target[part]
    target[keys[-1]] = bad
    path.write_text(yaml.safe_dump(common), encoding='utf-8')
    with pytest.raises(levels.LevelConfigError) as error:
        levels.load_level_config(display)
    assert key in str(error.value) and str(path) in str(error.value)


@pytest.mark.parametrize('kind', ['missing_key', 'duplicate', 'bad_yaml', 'missing_file'])
def test_invalid_source_never_falls_back(config_files, kind):
    """잘못된 공통 파일을 옛 좌표나 기본값으로 대체하지 않는다."""
    display, path, common = config_files
    if kind == 'missing_key':
        del common['layout']['start_poses']['boo']
    elif kind == 'duplicate':
        common['layout']['candies'][1]['id'] = common['layout']['candies'][0]['id']
    path.write_text(yaml.safe_dump(common), encoding='utf-8')
    if kind == 'bad_yaml':
        path.write_text('[', encoding='utf-8')
    if kind == 'missing_file':
        path.unlink()
    with pytest.raises(levels.LevelConfigError) as error:
        levels.load_level_config(display)
    assert str(path) in str(error.value)


def test_explicit_and_environment_path(config_files, tmp_path, monkeypatch):
    """설치본 대신 같은 절대 원본을 선택할 수 있고 상대 환경변수는 거절한다."""
    display, path, common = config_files
    override = tmp_path / 'override.yaml'
    override.write_text(yaml.safe_dump(common), encoding='utf-8')
    monkeypatch.setenv('TOB_LEVEL_PATH', str(override))
    assert levels.load_level_config(display)['_level_path'] == str(override)
    assert levels.load_level_config(display, path)['_level_path'] == str(path)
    monkeypatch.setenv('TOB_LEVEL_PATH', 'relative.yaml')
    with pytest.raises(levels.LevelConfigError, match='절대'):
        levels.load_level_config(display)


def test_session_snapshot_and_restart_policy(config_files, monkeypatch):
    """파일 수정은 진행 중 API·게임에 섞이지 않고 다음 시작에 재시작을 요구한다."""
    display, path, common = config_files
    cfg = levels.load_level(1, display_path=display)
    client, game = session_client(monkeypatch, cfg)
    assert asyncio.run(game.start()) is None
    assert game.state == 'run'
    before = client.get('/api/session').json()
    common['layout']['candies'][0]['position']['x'] = 99.0
    path.write_text(yaml.safe_dump(common), encoding='utf-8')
    assert client.get('/api/session').json() == before
    assert game.candies['first-id'][0] == 0
    assert asyncio.run(game.reset()) is None
    calls_before = list(game.bridge.calls)
    assert '재시작' in asyncio.run(game.start())
    assert game.bridge.calls == calls_before
    reloaded = levels.load_level(1, display_path=display)
    assert reloaded['candies'][0]['x'] == 99


def test_mock_server_lifespan_and_websocket(config_files, monkeypatch, tmp_path):
    """서버 실제 초기화와 mock 연결로 API·WS를 확인한다. 이동 입력은 보내지 않는다."""
    display, path, common = config_files
    records_class = api.Records
    monkeypatch.setattr(levels, 'CONFIG_DIR', display.parent)
    monkeypatch.setattr(api, 'MOCK', True)
    monkeypatch.setattr(api, 'Records', lambda: records_class(tmp_path / 'records.db'))
    monkeypatch.setattr(api.app, 'state', State())
    with TestClient(api.app) as client:
        assert isinstance(api.app.state.bridge, MockBridge)
        original = client.get('/api/session').json()
        with client.websocket_connect('/ws/game') as ws:
            messages = [ws.receive_json() for _ in range(6)]
            assert [m['t'] for m in messages] == ['st', 'cds', 'tzs', 'gt', 'hud', 'interactions']
            assert messages[2] == {'t': 'tzs', 'ids': [], 'lv': 1}
            assert messages[3] == {'t': 'gt', 'op': None, 'dw': None, 'need': 0.0, 'lv': 1}
        assert client.post('/api/game/start').json() == {'state': 'run'}
        common['layout']['exit_zone']['radius_m'] = 0.8
        path.write_text(yaml.safe_dump(common), encoding='utf-8')
        assert client.get('/api/session').json() == original
        assert client.post('/api/game/reset').json() == {'state': 'ready'}
        response = client.post('/api/game/start')
        assert response.status_code == 409 and '재시작' in response.json()['detail']
    api.app.state.bridge._cam_thread.join(timeout=2)
    assert not api.app.state.bridge._cam_thread.is_alive()


def test_mock_exit_without_wait(config_files, monkeypatch):
    """마지막 사탕과 같은 주기에 성공하며 문 대기 조건이 없다."""
    cfg = levels.load_level(1, display_path=config_files[0])
    bridge = BridgeFixture()
    game = Game(cfg, bridge)
    monkeypatch.setattr(game_module, 'CHECK_PERIOD', 0.001)

    async def run():
        assert await game.start() is None
        await game._check_gate(1, 0, game.t0)
        assert game.state == 'run' and game.opened_at is None
        await game._check_candies(0, 0, game.t0)
        bridge.pose = (1.4, 0.0, 0.0)
        await game._check_candies(1, 0, game.t0)
        task = asyncio.create_task(game.run())
        try:
            for _ in range(50):
                if game.state == 'clear':
                    break
                await asyncio.sleep(0.002)
            assert game.state == 'clear' and game.opened_at is not None
            assert json.loads(game.gate_msg())['need'] == 0
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
    asyncio.run(run())
    mock = MockBridge(cfg)
    assert mock.pumpkin_pose() == (4.0, 4.0, 0.73)
    assert mock._patrol == [(-3.5, -1.85), (-3.0, 2.95)]


def test_remote_game_remains_authoritative(config_files, monkeypatch):
    """ROS 상태 동기화 후 자체 시간·사탕·탈출 판정 경로를 건너뛴다."""
    cfg = levels.load_level(1, display_path=config_files[0])
    bridge = BridgeFixture()
    bridge.remote_game = True
    bridge.snapshot = {'round_id': 'ros-round', 'collected': ['first-id'], 'candy_total': 2,
                       'max_hp': 3, 'hp': 1, 'exit_enabled': True, 'phase': 1,
                       'elapsed_s': 30.0, 'remaining_s': 0.0, 'reason': ''}
    game = Game(cfg, bridge)
    monkeypatch.setattr(game_module, 'CHECK_PERIOD', 0.001)

    async def run():
        assert await game.start() is None
        assert game.state == 'ready'
        task = asyncio.create_task(game.run())
        try:
            await asyncio.sleep(0.02)
            assert game.state == 'run' and list(game.collected) == ['first-id']
            assert game.hud['hp'] == 1 and game.opened_at is not None
            assert await game.reset() is None
            assert bridge.calls == [('start', 1), ('reset', 'ros-round')]
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
    asyncio.run(run())


def test_remote_pause_preserves_elapsed_and_resume_clock(config_files, monkeypatch):
    """PAUSED는 반복 수신·재접속 동안 같은 시간이며 재개 후 서버 경과시간에서 이어진다."""
    cfg = levels.load_level(1, display_path=config_files[0])
    bridge = BridgeFixture()
    bridge.remote_game = True
    game = Game(cfg, bridge)
    clock = {'now': 100.0}
    monkeypatch.setattr(game_module.time, 'time', lambda: clock['now'])
    snapshot = {'round_id': 'paused-round', 'collected': [], 'candy_total': 2,
                'max_hp': 3, 'hp': 3, 'exit_enabled': False, 'phase': 1,
                'elapsed_s': 5.0, 'remaining_s': 15.0, 'reason': ''}

    async def run():
        await game._sync(snapshot)
        assert game.state == 'run' and game.t0 == 95.0
        snapshot.update(phase=2, elapsed_s=7.0, remaining_s=13.0)
        clock['now'] = 102.0
        await game._sync(snapshot)
        paused = json.loads(game.state_msg())
        assert paused == {'t': 'st', 's': 'paused', 'dur': 20.0, 't0': 95.0, 'el': 7.0, 'lv': 1, 'round': 'paused-round'}
        clock['now'] = 142.0
        await game._sync(snapshot)
        assert json.loads(game.state_msg()) == paused
        assert game.t_end is None and game.last_clear is None
        assert await game.start() is None and bridge.calls == []
        snapshot['phase'] = 1
        await game._sync(snapshot)
        resumed = json.loads(game.state_msg())
        assert resumed == {'t': 'st', 's': 'run', 'dur': 20.0, 't0': 135.0, 'lv': 1, 'round': 'paused-round'}
        snapshot.update(phase=3, elapsed_s=8.0, remaining_s=12.0,
                        collected=['first-id', 'last-id'], exit_enabled=True)
        clock['now'] = 143.0
        await game._sync(snapshot)
        assert json.loads(game.state_msg())['el'] == 8.0
        clock['now'] = 200.0
        assert json.loads(game.state_msg())['el'] == 8.0
        assert game.last_clear['time'] == 8.0

    asyncio.run(run())


@pytest.mark.parametrize('state,resets', [('ready', True), ('run', False), ('paused', False)])
def test_last_viewer_disconnect_preserves_active_round_position(config_files, state, resets):
    """일시정지 상태에서 화면을 닫아도 시작 좌표로 되돌리지 않는다."""
    bridge = BridgeFixture()
    game = Game(levels.load_level(1, display_path=config_files[0]), bridge)
    game.state = state

    class ClosedViewer:
        app = SimpleNamespace(state=SimpleNamespace(
            game=game, bridge=bridge, teleop=SimpleNamespace(owner=None)))

        async def accept(self):
            pass

        async def send_text(self, message):
            pass

        async def receive_text(self):
            raise WebSocketDisconnect()

    asyncio.run(ws_game(ClosedViewer()))
    assert bridge.calls == ([('reset_pumpkin',)] if resets else [])


def test_editor_updates_only_selected_data(config_files):
    """중첩 YAML·기존 ID·다른 규칙을 보존하고 그림 방향은 표시 설정에 둔다."""
    display, path, original = config_files
    display_before = yaml.safe_load(display.read_text())
    save_layout(display, points=[(2.0, 3.0), (4.0, 5.0)],
                start=(6.0, 7.0, 0.81), gate=(8.0, 9.0, -0.55))
    edited = ros_load(path)
    assert edited['rules'] == original['rules']
    assert edited['layout']['start_poses']['boo'] == original['layout']['start_poses']['boo']
    assert edited['layout']['start_poses']['pumpkin'] == {'x': 6.0, 'y': 7.0, 'yaw_rad': 0.81}
    assert [c['id'] for c in edited['layout']['candies']] == ['first-id', 'last-id']
    assert edited['layout']['candies'][0]['표시정보'] == '보존'
    assert edited['layout']['exit_zone'] == {'position': {'x': 8.0, 'y': 9.0}, 'radius_m': 0.4}
    display_before['gate_yaw_rad'] = -0.55
    assert yaml.safe_load(display.read_text()) == display_before
    assert candy_ids([{'id': 'c1'}, {'id': 'custom'}], 3) == ['c1', 'custom', 'c2']


def test_editor_refuses_invalid_or_concurrent_edits(config_files):
    """검증 실패 또는 다른 편집 감지 시 기존 파일을 바꾸지 않는다."""
    display, path, _ = config_files
    before = path.read_text()
    with pytest.raises(levels.LevelConfigError):
        save_layout(display, points=[(float('nan'), 0), (1, 2)])
    assert path.read_text() == before
    path.write_text(before + '\n# 다른 작업\n', encoding='utf-8')
    with pytest.raises(levels.LevelConfigError, match='편집 중'):
        save_layout(display, start=(9, 9, 1), expected_level_text=before)
    assert path.read_text().endswith('# 다른 작업\n')


def test_world_generator_uses_shared_coordinates(config_files, tmp_path):
    """Gazebo를 실행하지 않고 공통 좌표의 월드 표시만 생성한다."""
    display, path, _ = config_files
    output = tmp_path / 'fixture.sdf'
    result = subprocess.run([sys.executable, str(REPO / 'simulation/tools/map_to_world.py'),
                             '--level', str(display), '--out', str(output)],
                            cwd=tmp_path, check=True, capture_output=True, text=True)
    assert str(path) in result.stdout
    import xml.etree.ElementTree as ET
    tree = ET.parse(output)
    zone = tree.find(".//model[@name='mark_exit_zone']")
    assert zone is not None
    assert float(zone.find('.//radius').text) == 0.4
