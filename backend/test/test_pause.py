# 일시정지·재개: 판정과 게임 시간이 멈추고, 플레이 화면만 요청할 수 있는지 검사.

"""일시정지·재개: 판정과 게임 시간이 멈추고, 플레이 화면만 요청할 수 있다."""
import asyncio
import json
from types import SimpleNamespace

from fastapi import WebSocketDisconnect
import pytest

from backend.app import levels
from backend.app.bridge.mock_bridge import MockBridge
from backend.app.game import Game
from backend.app.ws_game import ws_game


@pytest.fixture
def level_configs(config_files, monkeypatch):
    display, _, _ = config_files
    monkeypatch.setattr(levels, 'CONFIG_DIR', display.parent)
    return levels.load_levels()


def test_mock_pause_freezes_time_and_resume_shifts_start(level_configs):
    game = Game(level_configs[1], MockBridge(level_configs[1]), level_configs)

    async def run():
        assert await game.pause() == '진행 중인 회차만 일시정지할 수 있습니다'
        assert await game.start() is None
        assert await game.resume() == '일시정지한 회차만 재개할 수 있습니다'
        t0 = game.t0
        assert await game.pause() is None
        assert game.state == 'paused'
        assert 'el' in json.loads(game.state_msg())
        game.paused_at -= 5.0  # 5초 동안 멈춰 있었던 것으로 만든다
        assert await game.resume() is None
        assert game.state == 'run'
        assert game.t0 - t0 == pytest.approx(5.0, abs=0.5)
        assert game.paused_at is None and game.paused_elapsed is None
        assert await game.pause() is None
        assert await game.reset() is None  # 종료: 기록 없이 시작 전으로
        assert game.state == 'ready' and game.last_clear is None
    asyncio.run(run())


def test_remote_pause_and_resume_forward_round_and_keep_state_on_reject(level_configs):
    class Remote:
        remote_game = True
        accepted = True
        calls = []
        async def request_pause(self, round_id):
            self.calls.append(('pause', round_id))
            return self.accepted, 'not running'
        async def request_resume(self, round_id):
            self.calls.append(('resume', round_id))
            return self.accepted, 'not ready'

    remote = Remote()
    game = Game(level_configs[1], remote, level_configs)
    game.state, game.round_id = 'run', 'r1'

    async def run():
        assert await game.pause() is None
        assert game.state == 'run'  # 화면 상태는 다음 GameState로 바뀐다
        game.state = 'paused'
        remote.accepted = False
        assert await game.resume() == 'not ready'
        assert game.state == 'paused'
    asyncio.run(run())
    assert remote.calls == [('pause', 'r1'), ('resume', 'r1')]


def _client(game, teleop, messages):
    class Client:
        app = SimpleNamespace(state=SimpleNamespace(game=game, bridge=game.bridge, teleop=teleop))
        sent = []
        async def accept(self):
            pass
        async def send_text(self, message):
            self.sent.append(json.loads(message))
        async def receive_text(self):
            if not messages:
                raise WebSocketDisconnect()
            return json.dumps(messages.pop(0))
    return Client()


def test_player_pause_halts_robot_and_ignores_keys(level_configs):
    game = Game(level_configs[1], MockBridge(level_configs[1]), level_configs)
    asyncio.run(game.start())
    keys, halted = [], []
    teleop = SimpleNamespace(owner=None, halt=halted.append, on_keys=keys.append, on_heartbeat=lambda: None)
    client = _client(game, teleop, [{'t': 'pause'}, {'t': 'k', 'b': 1}])
    teleop.owner = client
    asyncio.run(ws_game(client))
    assert game.state == 'paused'
    assert '일시정지' in halted and keys == []


def test_watcher_cannot_pause_or_resume(level_configs):
    game = Game(level_configs[1], MockBridge(level_configs[1]), level_configs)
    asyncio.run(game.start())
    teleop = SimpleNamespace(owner=object(), halt=lambda reason: None)
    client = _client(game, teleop, [{'t': 'pause'}])
    asyncio.run(ws_game(client))
    assert game.state == 'run'
    assert any(m.get('t') == 'err' and '관전' in m['m'] for m in client.sent)
