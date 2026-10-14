"""Raw webcam -> existing game/WS UI path, without a ROS node or robot."""
# 웹캠 존 id는 ROS 웹캠 출처와 같은 webcam1/webcam2다(2026-10-14 레벨 YAML 변경).
# 옛 id: webcam-3-2(오른쪽 아래) → webcam1, webcam-2-1(왼쪽 중간) → webcam2.
import asyncio
from copy import deepcopy
import json
from types import SimpleNamespace as NS

import pytest
from fastapi import WebSocketDisconnect

from backend.app.bridge.webcam_observations import WebcamObservationCache
from backend.app.game import Game
from backend.app.levels import load_levels
from backend.app.ws_game import ws_game


class Remote:
    remote_game = True

    def __init__(self):
        self.now, self.mono = 100., 10.
        self.packet = None
        self.cache = WebcamObservationCache({'cameras': [
            {'source': 'webcam1', 'topic': '/right', 'expected_frame': 'right_frame', 'zone_id': 'webcam1'},
            {'source': 'webcam2', 'topic': '/left', 'expected_frame': 'left_frame', 'zone_id': 'webcam2'},
        ]}, lambda: round(self.now * 1e9), monotonic=lambda: self.mono)

    def tick(self, seconds=.1):
        self.now += seconds
        self.mono += seconds

    def observe(self, source='webcam1', detected=True, *, stamp=None):
        ns = round((self.now if stamp is None else stamp) * 1e9)
        return self.cache.receive(source, NS(source=source, detected=detected, map_valid=False,
            header=NS(frame_id='right_frame' if source == 'webcam1' else 'left_frame',
                      stamp=NS(sec=ns // 10**9, nanosec=ns % 10**9))))

    def webcam_observations(self):
        return self.cache.snapshot()

    def reset_webcam_observations(self):
        self.cache.reset()

    def game_state(self):
        return self.packet

    def boo_state(self, _):
        return None

    def robot_status(self, _):
        return {'start_ready': True}


def fixture():
    levels, bridge = load_levels(), Remote()
    game = Game(levels[4], bridge, levels)
    bridge.packet = {
        'round_id': 'r1', 'level': 4, 'phase': 1, 'elapsed_s': 10., 'remaining_s': 170.,
        'hp': 3, 'max_hp': 3, 'candy_total': 3, 'collected': [], 'treats': [],
        'exit_enabled': False, 'reason': '', 'interactions_linked': True,
        'treat_ms': {'t1': 1333}, 'collected_items': [], 'held_items': [],
        'pumpkin_cloaked': False, 'cloak_blocks_webcams': True,
    }
    messages = []
    original_broadcast = game.broadcast

    async def capture(message):
        messages.append(json.loads(message))
        await original_broadcast(message)
    game.broadcast = capture
    return game, bridge, messages


def test_true_without_map_and_false_map_only_the_confirmed_zone_and_deduplicate():
    async def run():
        game, bridge, messages = fixture()
        await game._sync(bridge.packet)
        messages.clear()
        bridge.tick()
        assert bridge.observe()
        await game._sync_webcams()
        assert game.webcams['webcam1'] == {
            'id': 'webcam1', 'source': 'webcam1', 'detected': True, 'target': None}
        assert not game.webcams['webcam2']['detected']
        assert game.hud['cc'] == 1
        for _ in range(3):
            bridge.tick(.02)
            assert bridge.observe()
            await game._sync_webcams()
        assert len([m for m in messages if m['t'] == 'interactions']) == 1
        bridge.tick()
        assert bridge.observe(detected=False)
        await game._sync_webcams()
        assert game.hud['cc'] == 0 and not game.webcams['webcam1']['detected']
        assert json.loads(game.interactions_msg())['tracking'] == 'unlinked'
        with pytest.raises(ValueError, match='mock'):
            await game.mock_webcam('webcam1', True, {'x': 0, 'y': 0})
    asyncio.run(run())


def test_timeout_is_per_camera_and_hud_remains_on_until_last_camera_expires():
    async def run():
        game, bridge, _ = fixture()
        await game._sync(bridge.packet)
        bridge.tick()
        bridge.observe()
        bridge.tick(.3)
        bridge.observe('webcam2')
        await game._sync_webcams()
        assert all(c['detected'] for c in game.webcams.values())
        bridge.tick(.21)
        await game._sync_webcams()
        assert not game.webcams['webcam1']['detected']
        assert game.webcams['webcam2']['detected'] and game.hud['cc'] == 1
        bridge.tick(.3)
        await game._sync_webcams()
        assert game.hud['cc'] == 0
    asyncio.run(run())


@pytest.mark.parametrize('boundary', ['pause', 'cloak', 'round', 'level', 'end'])
def test_boundaries_clear_detections_and_require_new_capture(boundary):
    async def run():
        game, bridge, _ = fixture()
        await game._sync(bridge.packet)
        bridge.tick()
        bridge.observe()
        await game._sync_webcams()
        assert game.hud['cc'] == 1
        changes = {'pause': {'phase': 2}, 'cloak': {'pumpkin_cloaked': True},
                   'round': {'round_id': 'r2'}, 'level': {'level': 5}, 'end': {'phase': 4}}
        bridge.tick()
        bridge.packet.update(changes[boundary])
        await game._sync(bridge.packet)
        assert game.hud['cc'] == 0
        assert not any(c['detected'] for c in game.webcams.values())
        bridge.tick()
        bridge.observe()  # A capture during pause/cloak/end must not revive on resume.
        await game._sync_webcams()
        if boundary in ('pause', 'cloak', 'end'):
            assert game.hud['cc'] == 0
            old_stamp = bridge.now
            bridge.tick()
            bridge.packet.update(phase=1, pumpkin_cloaked=False)
            await game._sync(bridge.packet)
            assert game.hud['cc'] == 0
            bridge.tick(.01)
            assert not bridge.observe(stamp=old_stamp)
            await game._sync_webcams()
            assert game.hud['cc'] == 0
        bridge.tick()
        assert bridge.observe()
        await game._sync_webcams()
        assert game.hud['cc'] == 1
    asyncio.run(run())


def test_cloak_that_does_not_block_webcams_preserves_detection():
    async def run():
        game, bridge, _ = fixture()
        bridge.packet['cloak_blocks_webcams'] = False
        await game._sync(bridge.packet)
        bridge.tick()
        bridge.observe()
        await game._sync_webcams()
        bridge.packet['pumpkin_cloaked'] = True
        await game._sync(bridge.packet)
        assert game.hud['cc'] == 1
    asyncio.run(run())


def test_mapping_absent_from_current_level_is_ignored_without_index_fallback():
    async def run():
        game, bridge, _ = fixture()
        bridge.packet['level'] = 2  # Only left zone exists; webcam1 must NOT light it.
        await game._sync(bridge.packet)
        bridge.tick()
        bridge.observe()
        await game._sync_webcams()
        assert set(game.webcams) == {'webcam2'} and game.hud['cc'] == 0
        bridge.observe('webcam2')
        await game._sync_webcams()
        assert game.webcams['webcam2']['detected']
    asyncio.run(run())


def test_websocket_reconnect_expires_before_initial_snapshot_without_loop_tick():
    async def run():
        game, bridge, _ = fixture()
        await game._sync(bridge.packet)
        bridge.tick()
        bridge.observe()
        await game._sync_webcams()
        before = deepcopy(game.interactions)
        bridge.tick(.6)  # No subsequent loop tick or ROS packet.
        class Client:
            app = NS(state=NS(game=game, bridge=bridge, teleop=NS(owner=None)))
            sent = []
            async def accept(self): pass
            async def send_text(self, message): self.sent.append(json.loads(message))
            async def receive_text(self): raise WebSocketDisconnect()
        client = Client()
        await ws_game(client)
        snapshot = next(m for m in client.sent if m['t'] == 'interactions')
        assert not any(c['detected'] for c in snapshot['webcams'])
        assert next(m for m in client.sent if m['t'] == 'hud')['cc'] == 0
        assert game.interactions == before
    asyncio.run(run())


def test_remote_loop_checks_expiry_even_without_game_state_packet(monkeypatch):
    async def run():
        game, bridge, _ = fixture()
        await game._sync(bridge.packet)
        bridge.tick()
        bridge.observe()
        await game._sync_webcams()
        bridge.packet = None
        bridge.tick(.6)
        sleeps = 0
        async def tick(_):
            nonlocal sleeps
            sleeps += 1
            if sleeps == 2:
                raise asyncio.CancelledError()
        monkeypatch.setattr('backend.app.game.asyncio.sleep', tick)
        with pytest.raises(asyncio.CancelledError):
            await game.run()
        assert game.hud['cc'] == 0 and not any(c['detected'] for c in game.webcams.values())
    asyncio.run(run())


def test_mock_pause_resume_clears_only_cameras_without_replaying_raw_preview():
    async def run():
        bridge = NS(remote_game=False, reset_pumpkin=lambda: None)
        game = Game(load_levels()[4], bridge)
        game.state, game.round_id, game.t0 = 'run', 'mock', 1.
        await game.mock_webcam('webcam2', True, {'x': 123, 'y': 456})
        game.interactions['treat_ms']['t1'] = 1333
        before = deepcopy(game.interactions)
        await game.pause()
        assert game.hud['cc'] == 0
        await game.resume()
        assert not any(c['detected'] for c in game.webcams.values())
        assert game.interactions == before
        await game.mock_webcam('webcam2', True, {'x': 123, 'y': 456})
        assert game.hud['cc'] == 1
    asyncio.run(run())
