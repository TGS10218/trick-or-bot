# 레벨 4 모래시계·망토 효과(보관 후 사용, 독립 시계, 웹캠 차단, 만료 뒤 새 관측 요구)를 검사.

"""Effect fixtures are deliberately distinct from operational level coordinates.

No robot, camera thread, network, or client-authoritative pickup is used.
"""

import asyncio
from copy import deepcopy
import json
import math
from types import SimpleNamespace

import pytest

# 웹캠 id는 ROS 웹캠 출처와 같은 webcam1/webcam2다(2026-10-14 레벨 YAML 변경).
# 옛 id: webcam-2-1(왼쪽, (-4.140, 1.311)) → webcam2, webcam-3-2(오른쪽, (-0.390, -2.289)) → webcam1.
# 레벨 YAML의 webcam 목록 순서는 [webcam2, webcam1]이라 snapshot['webcams'][1]은 webcam1이다.
from backend.app.game import Game
from backend.app.levels import interaction_rules, load_levels, public_session, validate_common_level, LevelConfigError
from ros2_ws.src.tob_game.tob_game.rules import evaluate, RoundState, Observation, exit_enabled


def config_fixture(blocks_webcams=True):
    config = deepcopy(load_levels()[3])
    layout = config['_common_level']['layout']
    layout['items'] = [
        {'id': 'test-freeze', 'kind': 'hourglass', 'enabled': True,
         'position': {'x': 0., 'y': 0.}, 'pickup_radius_m': .3,
         'effect': {'kind': 'freeze', 'duration_s': 10.}},
        {'id': 'test-cloak', 'kind': 'cloak', 'enabled': True,
         'position': {'x': 2., 'y': 0.}, 'pickup_radius_m': .3,
         'effect': {'kind': 'cloak', 'duration_s': 5., 'blocks_webcams': blocks_webcams}},
    ]
    return config


@pytest.mark.parametrize('boundary', [(2., .3), (1.7, 0.)])
def test_cloak_radius_boundary_once_and_invalid_position(boundary):
    layout = config_fixture()['_common_level']['layout']
    state = interaction_rules.new_state()
    for elapsed, position in enumerate([None, (float('nan'), 0), (2, float('inf')), (2, .30001)]):
        interaction_rules.advance(layout, state, elapsed, position)
        assert state['collected_items'] == []
    interaction_rules.advance(layout, state, 4, boundary)
    assert state['collected_items'] == state['held_items'] == ['test-cloak']
    assert state['cloak_remaining_s'] == 0  # Picking it up only holds it, like an hourglass.
    assert state['freeze_remaining_s'] == 0 and interaction_rules.timer_elapsed(state) == 4
    interaction_rules.advance(layout, state, 5, (2, 0))
    assert state['held_items'] == ['test-cloak'] and state['cloak_remaining_s'] == 0  # Standing on it starts nothing.
    assert interaction_rules.use_item(layout, state, 5, 'cloak') == 'test-cloak'
    assert state['cloak_remaining_s'] == 5 and state['cloak_blocks_webcams'] is True
    assert state['held_items'] == [] and interaction_rules.use_item(layout, state, 5, 'cloak') is None
    interaction_rules.advance(layout, state, 6, (2, 0))
    assert state['cloak_remaining_s'] == 4  # Same ID does not restart/extend.
    interaction_rules.advance(layout, state, 10, (2, 0))
    assert state['cloak_remaining_s'] == 0 and len(state['collected_items']) == 1 and state['held_items'] == []


@pytest.mark.parametrize('first', ['cloak', 'freeze'])
def test_effect_clocks_run_independently_and_both_expiry_orders(first):
    layout = config_fixture()['_common_level']['layout']
    state = interaction_rules.new_state()
    if first == 'cloak':
        interaction_rules.advance(layout, state, 0, (2, 0))
        assert interaction_rules.use_item(layout, state, 0, 'cloak') == 'test-cloak'
        interaction_rules.advance(layout, state, 1, (0, 0))
        interaction_rules.use_item(layout, state, 1)
        interaction_rules.advance(layout, state, 5, None)
        assert state['cloak_remaining_s'] == 0 and state['freeze_remaining_s'] == 6
        interaction_rules.advance(layout, state, 11, None)
        assert interaction_rules.timer_elapsed(state) == 1
    else:
        interaction_rules.advance(layout, state, 0, (0, 0))
        interaction_rules.use_item(layout, state, 0)
        interaction_rules.advance(layout, state, 8, (2, 0))
        assert interaction_rules.use_item(layout, state, 8, 'cloak') == 'test-cloak'
        interaction_rules.advance(layout, state, 10, None)
        assert state['freeze_remaining_s'] == 0 and state['cloak_remaining_s'] == 3
        interaction_rules.advance(layout, state, 13, None)
        assert interaction_rules.timer_elapsed(state) == 3
    assert state['freeze_remaining_s'] == state['cloak_remaining_s'] == 0


def test_manual_hourglass_does_not_queue_cloak_extend_it_or_lose_dwell_between_ticks():
    layout = config_fixture()['_common_level']['layout']
    state = interaction_rules.new_state()
    interaction_rules.advance(layout, state, 0, (0, 0))
    interaction_rules.advance(layout, state, 0, (2, 0))
    assert state['held_items'] == ['test-freeze', 'test-cloak']
    assert state['cloak_remaining_s'] == 0 and state['freeze_remaining_s'] == 0  # Picking up starts neither.
    assert interaction_rules.use_item(layout, state, 0, 'cloak') == 'test-cloak'
    assert state['held_items'] == ['test-freeze']
    assert state['cloak_remaining_s'] == 5 and state['freeze_remaining_s'] == 0
    pad = tuple(layout['treat_zones'][0]['position'].values())
    interaction_rules.advance(layout, state, 1, pad)
    assert interaction_rules.use_item(layout, state, 1.25) == 'test-freeze'
    assert state['cloak_remaining_s'] == 3.75  # Active time before the command counts.
    assert state['inside'] == {'t1'}
    interaction_rules.advance(layout, state, 2, pad)
    assert state['treat_ms']['t1'] == 1000  # Command did not truncate the .25s interval.
    assert state['cloak_remaining_s'] == 3 and state['freeze_remaining_s'] == 9.25
    assert interaction_rules.timer_elapsed(state) == 1.25
    interaction_rules.advance(layout, state, 5, pad)
    assert state['cloak_remaining_s'] == 0 and state['freeze_remaining_s'] == 6.25
    assert state['treat_ms']['t1'] == 4000


def test_use_item_cannot_turn_a_cloak_or_unknown_inventory_id_into_a_freeze():
    layout = config_fixture()['_common_level']['layout']
    state = interaction_rules.new_state()
    state['held_items'] = ['test-cloak', 'unknown']
    assert not interaction_rules.can_use_item(state, layout)
    assert interaction_rules.use_item(layout, state, 1) is None
    assert state['freeze_remaining_s'] == state['cloak_remaining_s'] == 0
    interaction_rules.advance(layout, state, 1, (0, 0))
    assert interaction_rules.can_use_item(state, layout)
    assert interaction_rules.use_item(layout, state, 1) == 'test-freeze'
    assert state['held_items'] == ['test-cloak', 'unknown']
    assert state['freeze_remaining_s'] == 10 and state['cloak_remaining_s'] == 0


def test_each_key_uses_only_its_own_kind_and_unknown_ids_or_kinds_are_never_used():
    layout = config_fixture()['_common_level']['layout']
    state = interaction_rules.new_state()
    state['held_items'] = ['test-freeze', 'unknown']
    assert interaction_rules.holds_item(state, layout) and not interaction_rules.holds_item(state, layout, 'cloak')
    assert interaction_rules.use_item(layout, state, 1, 'cloak') is None  # An hourglass is never a cloak.
    assert state['cloak_remaining_s'] == 0 and state['held_items'] == ['test-freeze', 'unknown']
    state['held_items'].append('test-cloak')
    assert interaction_rules.use_item(layout, state, 1, 'cloak') == 'test-cloak'
    assert state['cloak_remaining_s'] == 5 and state['freeze_remaining_s'] == 0
    assert state['held_items'] == ['test-freeze', 'unknown']
    state['held_items'].append('test-cloak')
    assert not interaction_rules.can_use_item(state, layout, 'cloak')  # One cloak at a time, no extension.
    assert interaction_rules.use_item(layout, state, 2, 'cloak') is None and state['cloak_remaining_s'] == 5  # Rejected: untouched.
    assert interaction_rules.use_item(layout, state, 2, 'bogus') is None
    assert interaction_rules.use_item(layout, state, 2) == 'test-freeze'  # The cloak does not block an hourglass.
    assert state['cloak_remaining_s'] == 4 and state['freeze_remaining_s'] == 10
    assert state['held_items'] == ['unknown', 'test-cloak']
    assert [(row['id'], row['kind']) for row in interaction_rules.snapshot(layout, state)['items']] == [
        ('test-freeze', 'hourglass'), ('test-cloak', 'cloak')]


def test_mock_manual_use_expires_cloak_and_requires_new_webcam_reports(monkeypatch):
    from backend.app import game as game_module
    timeline = {'now': 100.}
    monkeypatch.setattr(game_module.time, 'time', lambda: timeline['now'])
    cloaked = []
    bridge = SimpleNamespace(remote_game=False, reset_pumpkin=lambda: None,
                             set_pumpkin_cloaked=cloaked.append, boo_state=lambda _: None)
    game = Game(config_fixture(), bridge)
    game.state, game.round_id, game.t0 = 'run', 'use-after-cloak', 100.

    async def run():
        await game._check_interactions((0, 0), 0)
        await game._check_interactions((2, 0), 0)
        assert not game._cloak_active() and not cloaked[-1]  # Picking the cloak up does not start it.
        assert await game.use_item('cloak') and game._cloak_active() and cloaked[-1]
        await game._check_interactions(None, 4.9)
        await game.mock_webcam('webcam2', True, {'x': 2., 'y': 0.})
        assert not game.webcams['webcam2']['detected']
        timeline['now'] = 105.05
        assert await game.use_item()
        assert not cloaked[-1] and not game._cloak_active()
        assert game._freeze_active() and game.interactions['freeze_remaining_s'] == 10
        assert not game.webcams['webcam2']['detected'] and game.hud['cc'] == 0
        assert game._raw_webcams['webcam2']['detected']
        await game.mock_webcam('webcam2', True, {'x': 2., 'y': 0.})
        assert game.webcams['webcam2']['detected'] and game.hud['cc'] == 1
    asyncio.run(run())


def test_cloak_use_breaks_capture_immediately_and_expiry_requires_new_observation():
    level = config_fixture()['_common_level']
    state = RoundState(hp=3)
    evaluate(level, state, 0, (2, 0), Observation(1, .1))  # Picks the cloak up; the baseline observation.
    evaluate(level, state, 1, None, Observation(1_000_000_001, .1))
    assert state.hold_s == 1
    assert state.interactions['held_items'] == ['test-cloak'] and state.interactions['cloak_remaining_s'] == 0
    assert interaction_rules.use_item(level['layout'], state.interactions, 2, 'cloak') == 'test-cloak'
    evaluate(level, state, 2, None, Observation(2_000_000_001, .1))
    assert state.hold_s == 0 and state.hp == 3  # Would have hit on this tick.
    for elapsed in (3, 4, 5, 6):
        evaluate(level, state, elapsed, None, Observation(elapsed * 10**9 + 1, .1))
        assert state.hold_s == 0 and state.hp == 3
    buffered = Observation(6_900_000_000, .1)
    evaluate(level, state, 7, None, buffered, observation_now_ns=7_000_000_000)
    evaluate(level, state, 7.1, None, buffered)
    assert state.hold_s == 0 and state.last_capture_stamp is None
    evaluate(level, state, 7.2, None, Observation(7_200_000_000, .1))
    evaluate(level, state, 8.2, None, Observation(8_200_000_000, .1))
    assert state.hold_s == 1 and state.hp == 3


def test_two_treats_remain_independent_during_both_effects_and_gate_requires_both():
    level = config_fixture()['_common_level']
    # Test fixture has two disjoint pads; each needs the existing TOTAL 4 seconds.
    level['layout']['treat_zones'] = [
        {'id': 't1', 'position': {'x': 4., 'y': 0.}, 'radius_m': .3, 'hold_s': 4.},
        {'id': 't2', 'position': {'x': 6., 'y': 0.}, 'radius_m': .3, 'hold_s': 4.},
    ]
    state = RoundState(hp=3)
    state.collected = [c['id'] for c in level['layout']['candies']]
    evaluate(level, state, 0, (0, 0))
    interaction_rules.use_item(level['layout'], state.interactions, 0)
    evaluate(level, state, 0, (2, 0))
    interaction_rules.use_item(level['layout'], state.interactions, 0, 'cloak')
    evaluate(level, state, 0, (4, 0))
    evaluate(level, state, 4, (4, 0))
    assert state.treated == ['t1'] and not exit_enabled(level, state)
    assert state.interactions['freeze_remaining_s'] == 6
    assert state.interactions['cloak_remaining_s'] == 1
    evaluate(level, state, 4, (6, 0))
    evaluate(level, state, 8, (6, 0))
    assert state.treated == ['t1', 't2'] and exit_enabled(level, state)
    assert interaction_rules.timer_elapsed(state.interactions) == 0
    evaluate(level, state, 8, tuple(level['layout']['exit_zone']['position'].values()))
    assert state.outcome == 'CLEARED'
    frozen = deepcopy(state.interactions)
    evaluate(level, state, 100)
    assert state.interactions == frozen  # Completed round cannot advance/restart effects.


@pytest.mark.parametrize('blocks_webcams', [True, False])
def test_mock_cloak_blocks_direct_hit_and_configured_camera_scope_until_fresh_report(blocks_webcams, monkeypatch):
    from backend.app import game as game_module
    monkeypatch.setattr(game_module.time, 'time', lambda: 0.)  # t0 is 0, so using the cloak happens at elapsed 0
    config = config_fixture(blocks_webcams)
    calls = []
    bridge = SimpleNamespace(remote_game=False, reset_pumpkin=lambda: None,
                             set_pumpkin_cloaked=calls.append,
                             boo_state=lambda _: {'bs': 'search', 'sg': 0, 'round': None})
    game = Game(config, bridge)
    game.state, game.round_id, game.t0 = 'run', 'test-round', 0
    async def run():
        target = {'x': 2., 'y': 0.}
        await game.mock_webcam('webcam2', True, target)
        await game.mock_webcam('webcam1', True, target)
        await game._check_interactions((2, 0), 0)
        assert calls[-1] is False and game.hud['cc'] == 1  # Held, not worn: still seen, and a hit still lands.
        assert not json.loads(game.interactions_msg())['effects']['pumpkin_cloaked']
        assert await game.use_item('cloak') is True
        assert calls[-1] is True
        assert game.hud['cc'] == (0 if blocks_webcams else 1)
        await game.hit()
        assert game.hud['hp'] == game.max_hearts
        await game.mock_webcam('webcam2', False)
        await game.mock_webcam('webcam1', True, target)
        assert game._raw_webcams['webcam1']['detected']  # Raw input is preserved.
        snapshot = json.loads(game.interactions_msg())
        assert snapshot['effects']['pumpkin_cloaked']
        assert snapshot['tracking'] == 'unlinked'
        assert snapshot['webcams'][1]['detected'] == (not blocks_webcams)
        game.state = 'paused'
        await game._check_interactions(None, 99)
        assert game.interactions['cloak_remaining_s'] == 5
        assert json.loads(game.interactions_msg())['effects']['pumpkin_cloaked']
        game.state = 'run'
        await game._check_interactions(None, 5)
        assert calls[-1] is False
        assert game.hud['cc'] == (0 if blocks_webcams else 1)
        # Reconnect snapshots use remaining state; no timer or report is restarted.
        assert json.loads(game.interactions_msg())['effects']['cloak_remaining_s'] == 0
        assert all(not camera['detected'] for camera in game.webcams.values()) if blocks_webcams else True
        with pytest.raises(ValueError, match='회차'):
            await game.mock_webcam('webcam2', True, target, round_id='old-round')
        await game.mock_webcam('webcam1', True, target, round_id='test-round')
        assert game.hud['cc'] == 1
        assert not game.webcams['webcam2']['detected']
        await game.mock_webcam('webcam2', True, target, round_id='test-round')
        assert all(camera['detected'] for camera in game.webcams.values())
        await game.reset()
        assert game.interactions['collected_items'] == []
        assert game.interactions['cloak_remaining_s'] == 0 and not calls[-1]
        assert not any(camera['detected'] for camera in game.webcams.values())
    asyncio.run(run())


def test_mock_cloak_preserves_raw_detection_camera_and_patrol_movement(monkeypatch):
    from backend.app.bridge import mock_bridge
    timeline = {'now': 10.0}
    monkeypatch.setattr(mock_bridge.time, 'monotonic', lambda: timeline['now'])
    bridge = mock_bridge.MockBridge(config_fixture())
    monkeypatch.setattr(bridge, '_in_boo_light', lambda: True)
    bridge._boo_view = ([.5, .5, .2, .2], 10)
    assert bridge.boo_detection() is not None
    bridge._boo_brain.bs, bridge._boo_brain.sg = 'chase', 1
    bridge.set_pumpkin_cloaked(True)
    before = bridge.boo_pose()
    assert bridge._boo_view[0] is not None and bridge.boo_detection() is None
    assert bridge.boo_state(True)['bs'] == 'search'
    for i in range(1, 6):
        timeline['now'] = 10 + i
        state = bridge.boo_state(True)
        assert state['bs'] not in ('suspect', 'chase') and state['sg'] == 0
    assert bridge.boo_pose() != before  # Cloak is not an hourglass freeze.
    bridge.set_pumpkin_cloaked(False)
    assert bridge.boo_detection() is None
    bridge._boo_view = ([.5, .5, .2, .2], 14.9)
    assert bridge.boo_detection() is None  # Buffered cloak-era frame cannot replay.
    timeline['now'] = 15.1
    bridge._boo_view = ([.5, .5, .2, .2], 15.1)
    assert bridge.boo_detection() is not None


@pytest.mark.parametrize('field,value', [('blocks_webcams', None), ('blocks_webcams', 'yes'), ('duration_s', 0)])
def test_cloak_rules_require_explicit_confirmed_policy(field, value):
    config = config_fixture()
    config['_common_level']['layout']['items'][1]['effect'][field] = value
    with pytest.raises(LevelConfigError, match=field):
        validate_common_level(config['_common_level'], config['_level_path'])


def test_operational_level4_has_two_independent_rules_preserves_confirmed_anchors_and_items():
    levels = load_levels()
    three, four = [levels[n]['_common_level'] for n in (3, 4)]
    layout = four['layout']
    assert four['rules'] == levels[1]['_common_level']['rules']
    for key in ('candies', 'start_poses', 'exit_zone'):
        assert layout[key] == three['layout'][key]
    assert layout['art_zones']['webcam'] == three['layout']['art_zones']['webcam']
    assert len(layout['art_zones']['webcam']) == 2
    rules = {zone['id']: zone for zone in layout['treat_zones']}
    assert set(rules) == {'t1', 't2'}
    assert rules['t1'] == three['layout']['treat_zones'][0]
    assert rules['t2']['position'] != rules['t1']['position']
    assert rules['t2']['hold_s'] == rules['t1']['hold_s'] == 4
    arts = layout['art_zones']['treat']
    assert len(arts) == 2 and {zone['rule_id'] for zone in arts} == set(rules)
    for art in arts:
        assert art['position'] == rules[art['rule_id']]['position']
        assert art['radius_m'] == rules[art['rule_id']]['radius_m']
    items = {item['kind']: item for item in layout['items']}
    assert set(items) == {'cloak', 'hourglass'}
    assert items['cloak']['effect'] == {'kind': 'cloak', 'duration_s': 5., 'blocks_webcams': True}
    assert items['hourglass']['effect'] == {'kind': 'freeze', 'duration_s': 10.}
    assert all(item['enabled'] and item['pickup_radius_m'] == .3 for item in items.values())


def test_relocated_left_pad_uses_shared_center_in_fan_without_inferring_detection():
    """Exercise the actual configured pad, including leaving and round restart.

    Only the removed position is fixed here as a regression fixture. The new
    position is always read from the authoritative YAML through its loader.
    """
    config = load_levels()[4]
    session = public_session(config, mock=True)
    layout = config['_common_level']['layout']
    rule = next(zone for zone in layout['treat_zones'] if zone['id'] == 't2')
    art = next(zone for zone in session['artZones']['treat'] if zone['rule_id'] == 't2')
    public = next(zone for zone in session['treatZones'] if zone['id'] == 't2')
    center = rule['position']
    position = center['x'], center['y']
    assert art['id'] == 'treat-4-2'
    assert art['position'] == center == {'x': public['x'], 'y': public['y']}
    assert rule['radius_m'] == art['radius_m'] == public['r'] == .3
    assert rule['hold_s'] == public['hold'] == 4
    camera = next(zone for zone in session['artZones']['webcam'] if zone['id'] == 'webcam2')
    dx, dy = (center[axis] - camera['position'][axis] for axis in ('x', 'y'))
    offset = math.atan2(dy, dx) - camera['yaw_rad']
    offset = math.atan2(math.sin(offset), math.cos(offset))
    assert 0 < math.hypot(dx, dy) < camera['range_m']
    assert abs(offset) < camera['fov_rad'] / 2
    removed_position = (-3.540, 1.361)
    assert math.dist(position, removed_position) > rule['radius_m']

    async def accepted_start(_level):
        return True, ''

    bridge = SimpleNamespace(remote_game=False, reset_pumpkin=lambda: None,
                             request_start=accepted_start,
                             robot_status=lambda _: {'docked': True, 'battery': None, 'dock_busy': None, 'start_ready': True})
    game = Game(config, bridge)
    game.state, game.round_id, game.t0 = 'run', 'relocated-pad', 0
    messages = []

    async def capture(message):
        messages.append(json.loads(message))

    game.broadcast = capture

    async def run():
        await game._check_interactions(removed_position, 0)
        await game._check_interactions(removed_position, 4)
        assert game.interactions['treat_ms'] == {'t1': 0, 't2': 0}
        await game._check_interactions(position, 5)
        await game._check_interactions(position, 6.5)
        assert game.interactions['treat_ms'] == {'t1': 0, 't2': 1500}
        outside = position[0], position[1] + rule['radius_m'] + .0001
        await game._check_interactions(outside, 6.6)
        await game._check_interactions(outside, 8)
        assert game.interactions['treat_ms'] == {'t1': 0, 't2': 1500}
        await game._check_interactions(position, 8)
        await game._check_interactions(position, 10.5)
        await game._check_interactions(position, 12)
        assert list(game.treated) == ['t2']
        assert [(row['id'], row['stage'], row['completed']) for row in
                json.loads(game.interactions_msg())['treat']] == [('t1', 0, False), ('t2', 3, True)]
        assert [message['id'] for message in messages if message['t'] == 'tz'] == ['t2']
        assert not any(camera['detected'] for camera in game.webcams.values())
        assert game.hud['cc'] == 0  # Standing in the drawn fan is not a video observation.

        await game.reset()
        assert not game.treated and not game.interactions['treat_ms']
        assert await game.start(4) is None
        assert game.treat_zones['t2'] == (*position, .3, 4.)
        await game._check_interactions(position, 0)
        await game._check_interactions(position, 4)
        assert list(game.treated) == ['t2']
        assert game.interactions['treat_ms']['t1'] == 0
        assert [message['id'] for message in messages if message['t'] == 'tz'] == ['t2', 't2']

    asyncio.run(run())
