# 레벨 3 트릿존·모래시계: 공통 규칙, mock 서버, 세션 스냅샷, ROS GameState 전달 경계를 검사.

"""No robots/cameras are started: shared rules, mock server, and snapshot boundaries."""

import asyncio
from copy import deepcopy
import json
import math
from types import SimpleNamespace

import pytest

# 웹캠 id는 ROS 웹캠 출처와 같은 webcam1/webcam2다(2026-10-14 레벨 YAML 변경).
# 옛 id: webcam2(왼쪽, (-4.140, 1.311)) → webcam2, webcam1(오른쪽, (-0.390, -2.289)) → webcam1.

from backend.app.game import Game
from backend.app.levels import interaction_rules, load_levels, public_session, validate_common_level, LevelConfigError
from ros2_ws.src.tob_game.tob_game.rules import evaluate, RoundState, Observation, exit_enabled


def configured():
    return load_levels()[3]


def mock_game():
    cfg = configured()
    bridge = SimpleNamespace(remote_game=False, reset_pumpkin=lambda: None)
    game = Game(cfg, bridge)
    game.state, game.round_id, game.t0 = 'run', 'mock-round', 0
    return game


def test_level3_preserves_actual_gameplay_and_level2_confirmed_coordinates():
    levels = load_levels()
    three, two, base = (levels[n]['_common_level'] for n in (3, 2, 1))
    for key in ('candies', 'start_poses', 'exit_zone'):
        assert three['layout'][key] == base['layout'][key]
    assert {k: v for k, v in three['rules'].items() if k != 'time_limit_s'} == {
        k: v for k, v in base['rules'].items() if k != 'time_limit_s'}
    assert three['rules']['time_limit_s'] == 180
    assert three['layout']['treat_zones'] == two['layout']['treat_zones']
    assert three['layout']['art_zones']['treat'] == two['layout']['art_zones']['treat']
    cameras = three['layout']['art_zones']['webcam']
    assert len(cameras) == len({c['id'] for c in cameras}) == 2
    assert cameras[0] == two['layout']['art_zones']['webcam'][0]
    assert all(math.isclose(c['fov_rad'], math.radians(45 if c['id'] == 'webcam1' else 25)) for c in cameras)
    assert cameras[1]['range_m'] == 2.0
    assert len(three['layout']['items']) == 1
    session = public_session(levels[3])
    assert session['items'] == three['layout']['items']
    assert session['hud']['cctv'] == 0  # Real recognition remains unlinked.


def test_treat_three_existing_thresholds_outside_preserves_and_once_per_round():
    layout = configured()['_common_level']['layout']
    state = interaction_rules.new_state()
    p = (-1.29, -1.539)
    interaction_rules.advance(layout, state, 0, p)
    for elapsed, expected in [(1.332, 0), (1.333, 1), (2.666, 2)]:
        interaction_rules.advance(layout, state, elapsed, p)
        assert interaction_rules.snapshot(layout, state)['treat'][0]['stage'] == expected
    interaction_rules.advance(layout, state, 3, None)
    interaction_rules.advance(layout, state, 20, None)
    assert state['treat_ms']['t1'] == 2666
    interaction_rules.advance(layout, state, 21, p)  # Re-enter; outside gap is not dwell.
    interaction_rules.advance(layout, state, 22.334, p)
    treat = interaction_rules.snapshot(layout, state)['treat'][0]
    assert treat == {'id': 't1', 'elapsed_ms': 4000, 'stage': 3, 'completed': True}
    interaction_rules.advance(layout, state, 999, p)
    assert interaction_rules.snapshot(layout, state)['treat'][0] == treat


def test_mock_pause_does_not_advance_or_collect_and_reset_clears_all_state():
    game = mock_game()
    async def run():
        p = (-1.29, -1.539)
        await game._check_interactions(p, 0)
        await game._check_interactions(p, 1.333)
        before = game.interactions_msg()
        game.state = 'paused'
        await game._check_interactions(p, 100)
        assert game.interactions_msg() == before
        game.state = 'run'
        await game._check_interactions(p, 2.666)  # Authoritative active time excludes pause.
        assert json.loads(game.interactions_msg())['treat'][0]['stage'] == 2
        await game.mock_webcam('webcam2', True, {'x': -3.34, 'y': .711})
        await game.reset()
        snapshot = json.loads(game.interactions_msg())
        assert snapshot['round'] == ''
        assert snapshot['treat'][0]['stage'] == 0
        assert all(not c['detected'] for c in snapshot['webcams'])
    asyncio.run(run())


def test_mock_cameras_are_independent_aggregate_transitions_deduplicate():
    game = mock_game()
    messages = []
    async def capture(message):
        messages.append(json.loads(message))
    game.broadcast = capture
    async def run():
        with pytest.raises(ValueError, match='지도 좌표'):
            await game.mock_webcam('webcam2', True)
        with pytest.raises(ValueError, match='없는 웹캠'):
            await game.mock_webcam('other', False)
        target = {'x': -3.34, 'y': .711}
        await game.mock_webcam('webcam2', True, target)
        await game.mock_webcam('webcam1', True, target)
        await game.mock_webcam('webcam2', False)
        assert game.hud['cc'] == 1
        assert game.webcams['webcam1']['target'] == target
        assert game.webcams['webcam2']['target'] is None
        assert [m['cc'] for m in messages if m['t'] == 'hud'] == [1]
        snapshot = json.loads(game.interactions_msg())
        assert snapshot['tracking'] == 'unlinked'
        assert snapshot['round'] == json.loads(game.state_msg())['round']
        await game.mock_webcam('webcam1', False)
        assert [m['cc'] for m in messages if m['t'] == 'hud'] == [1, 0]
    asyncio.run(run())


@pytest.mark.parametrize('level_number', [2, 3])
def test_all_candies_and_all_treats_are_required_from_one_progress_clock(level_number):
    level = load_levels()[level_number]['_common_level']
    state = RoundState(hp=3)
    state.collected = [candy['id'] for candy in level['layout']['candies']]
    gate = tuple(level['layout']['exit_zone']['position'].values())
    evaluate(level, state, 0, gate)
    assert not state.outcome and not exit_enabled(level, state)
    center = tuple(level['layout']['treat_zones'][0]['position'].values())
    evaluate(level, state, 1, center)
    evaluate(level, state, 3, center)
    assert state.interactions['treat_ms']['t1'] == 2000 and state.treated == []
    evaluate(level, state, 5, center)
    assert state.interactions['treat_ms']['t1'] == 4000
    assert state.treated == ['t1'] and exit_enabled(level, state)
    evaluate(level, state, 5, gate)
    assert state.outcome == 'CLEARED'  # No new dwell or gate animation requirement.


def test_mock_completion_event_snapshot_and_exit_share_single_accumulator():
    game = mock_game()
    game.collected = {cid: 0 for cid in game.candies}
    messages = []
    async def capture(message):
        messages.append(json.loads(message))
    game.broadcast = capture
    async def run():
        await game._check_gate(*game.gate, 0)
        assert game.state == 'run' and game.opened_at is None
        await game._check_interactions((-1.29, -1.539), 0)
        await game._check_interactions((-1.29, -1.539), 2)
        assert game.interactions['treat_ms']['t1'] == 2000 and not game.exit_ready()
        await game._check_interactions((-1.29, -1.539), 4)
        await game._check_interactions((-1.29, -1.539), 5)
        assert game.exit_ready()
        assert json.loads(game.treated_msg())['ids'] == ['t1']
        assert json.loads(game.interactions_msg())['treat'][0]['completed']
        assert [msg['id'] for msg in messages if msg['t'] == 'tz'] == ['t1']
        await game._check_gate(*game.gate, 5)
        assert game.state == 'clear'
    asyncio.run(run())


@pytest.mark.parametrize('level_number', [2, 3])
@pytest.mark.parametrize('progress_linked', [False, True])
def test_ros_treat_completion_preserves_web_dev_protocol_and_server_gate(level_number, progress_linked):
    """Existing completion-only and new progress packets share one web outcome.

    No pose or motion methods exist on this bridge: remote completion and exit
    must come from GameState, never a second browser/backend dwell calculation.
    """
    cfg = load_levels()[level_number]
    game = Game(cfg, SimpleNamespace(remote_game=True))
    zone = cfg['_common_level']['layout']['treat_zones'][0]
    zid = zone['id']
    messages = []

    async def capture(message):
        messages.append(json.loads(message))

    game.broadcast = capture
    packet = {
        'round_id': 'ros-round-1', 'level': level_number, 'phase': 1,
        'elapsed_s': 10.0, 'remaining_s': cfg['time_limit_s'] - 10.0,
        'hp': cfg['hearts'], 'max_hp': cfg['hearts'],
        'candy_total': len(cfg['candies']), 'collected': list(game.candies),
        'treat_total': 1, 'treats': [], 'exit_enabled': False, 'reason': '',
    }
    if progress_linked:
        packet.update(interactions_linked=True, treat_ms={zid: 2000},
                      collected_items=[], boo_frozen=False, freeze_remaining_s=0.0)

    async def run():
        await game._sync(packet)
        assert game.state == 'run' and game.opened_at is None
        assert json.loads(game.treated_msg())['ids'] == []
        progress = json.loads(game.interactions_msg())
        assert progress['status'] == ('authoritative' if progress_linked else 'unlinked')
        if progress_linked:
            assert progress['treat'][0]['elapsed_ms'] == 2000
            assert progress['treat'][0]['stage'] == 1

        packet['treats'] = [zid]
        if progress_linked:
            packet['treat_ms'] = {zid: round(zone['hold_s'] * 1000)}
        await game._sync(packet)
        await game._sync(packet)  # Repeated ROS publications are not new completions.
        assert [msg['id'] for msg in messages if msg['t'] == 'tz'] == [zid]
        assert json.loads(game.treated_msg())['ids'] == [zid]
        assert game.opened_at is None  # Only server exit_enabled may unlock the gate.
        if progress_linked:
            assert json.loads(game.interactions_msg())['treat'][0]['completed']

        packet.update(exit_enabled=True, phase=3)
        await game._sync(packet)
        assert game.opened_at is not None and game.state == 'clear'

        packet.update(round_id='ros-round-2', phase=1, elapsed_s=0.0,
                      remaining_s=cfg['time_limit_s'], collected=[], treats=[], exit_enabled=False)
        if progress_linked:
            packet['treat_ms'] = {zid: 0}
        await game._sync(packet)
        assert game.state == 'run' and game.opened_at is None
        assert game.round_id == 'ros-round-2' and not game.collected and not game.treated
        assert json.loads(game.interactions_msg())['treat'][0]['stage'] == 0
        assert [msg['id'] for msg in messages if msg['t'] == 'tz'] == [zid]

    asyncio.run(run())


def test_freeze_item_uses_active_effect_clock_once_and_keeps_failure_priority():
    level = deepcopy(configured()['_common_level'])
    item = level['layout']['items'][0]
    state = RoundState(hp=3)
    p = (item['position']['x'], item['position']['y'])
    evaluate(level, state, 5, p)
    assert state.interactions['freeze_remaining_s'] == 0  # 줍기만으로는 시작하지 않는다
    assert state.interactions['collected_items'] == state.interactions['held_items'] == [item['id']]
    assert interaction_rules.use_item(level['layout'], state.interactions, 5) == item['id']
    assert state.interactions['freeze_remaining_s'] == 10 and state.interactions['held_items'] == []
    evaluate(level, state, 6, p)
    assert state.interactions['freeze_remaining_s'] == 9
    assert interaction_rules.timer_elapsed(state.interactions) == 5
    # Pumpkin continues: treat dwell progresses while the game countdown stays put.
    evaluate(level, state, 7, (-1.29, -1.539))
    evaluate(level, state, 11, (-1.29, -1.539))
    assert state.interactions['treat_ms']['t1'] == 4000
    assert interaction_rules.timer_elapsed(state.interactions) == 5
    evaluate(level, state, 15, p)
    assert state.interactions['freeze_remaining_s'] == 0  # Pickup cannot restart it.
    assert interaction_rules.timer_elapsed(state.interactions) == 5
    time_limit = level['rules']['time_limit_s']
    evaluate(level, state, time_limit + 9)
    assert not state.outcome
    evaluate(level, state, time_limit + 10)
    assert state.outcome == 'FAILED'
    expired = RoundState(hp=3)
    evaluate(level, expired, time_limit, p)
    assert expired.outcome == 'FAILED' and expired.interactions['freeze_remaining_s'] == 0
    zero_hp = RoundState(hp=0)
    zero_hp.collected = [c['id'] for c in level['layout']['candies']]
    exit_position = level['layout']['exit_zone']['position']
    evaluate(level, zero_hp, 1, (exit_position['x'], exit_position['y']))
    assert zero_hp.outcome == 'FAILED'


def test_mock_item_freezes_countdown_not_duration_and_clear_does_not_resume_boo(monkeypatch):
    from backend.app import game as game_module
    clock = {'now': 101.0}
    monkeypatch.setattr(game_module.time, 'time', lambda: clock['now'])
    game = mock_game()
    game.t0 = 100.0
    item = game.level['_common_level']['layout']['items'][0]
    frozen = []
    game.bridge.set_boo_frozen = frozen.append
    async def run():
        await game._check_interactions(tuple(item['position'].values()), 1)
        # 먹어도 정지하지 않고 가지고만 있는다
        assert 'frozen' not in json.loads(game.state_msg())
        assert game.interactions['freeze_remaining_s'] == 0
        assert json.loads(game.interactions_msg())['items'] == [{'id': item['id'], 'kind': 'hourglass', 'collected': True, 'held': True}]
        assert await game.use_item() is True
        assert await game.use_item() is False  # 효과 중이거나 가진 게 없으면 무시한다
        assert json.loads(game.state_msg())['dur'] == game.level['time_limit_s']
        assert json.loads(game.state_msg())['frozen'] is True
        assert json.loads(game.state_msg())['el'] == 1
        assert json.loads(game.interactions_msg())['items'] == [{'id': item['id'], 'kind': 'hourglass', 'collected': True, 'held': False}]
        await game._check_interactions(tuple(item['position'].values()), 2)
        assert game.duration == game.level['time_limit_s']
        assert json.loads(game.state_msg())['el'] == 1
        assert game.interactions['freeze_remaining_s'] == 9
        game.state = 'paused'
        await game._check_interactions(None, 100)
        assert game.interactions['freeze_remaining_s'] == 9
        game.state = 'run'
        await game._check_interactions(None, 11)
        assert 'frozen' not in json.loads(game.state_msg())
        assert game.interactions['freeze_remaining_s'] == 0
        assert frozen[-1] is False
        await game._set_state('clear')
        assert frozen[-1] is True
    asyncio.run(run())


def test_freeze_keeps_capture_rules_active_and_does_not_pause_game():
    level = configured()['_common_level']
    item = level['layout']['items'][0]
    p = tuple(item['position'].values())
    state = RoundState(hp=3)
    evaluate(level, state, 5, p, Observation(5_000_000_000, .5))
    interaction_rules.use_item(level['layout'], state.interactions, 5)
    events = evaluate(level, state, 7, p, Observation(7_000_000_000, .5))
    assert state.hp == 2 and any(event.kind == 'HIT' for event in events)
    assert interaction_rules.timer_elapsed(state.interactions) == 5
    assert state.interactions['freeze_remaining_s'] == 8
    assert not state.outcome


@pytest.mark.parametrize('pickup_time', [1.0, 1.0004])
def test_freeze_uneven_ticks_never_change_countdown_or_whole_second_display(pickup_time):
    layout = configured()['_common_level']['layout']
    state = interaction_rules.new_state()
    position = tuple(layout['items'][0]['position'].values())
    interaction_rules.advance(layout, state, pickup_time, position)
    interaction_rules.use_item(layout, state, pickup_time)
    frozen_countdown = interaction_rules.timer_elapsed(state)
    displayed = math.ceil(240 - frozen_countdown)
    for elapsed in (1.1006, 1.19991, 2.004321, 4.444444444, 8.0004999, 10.99999):
        interaction_rules.advance(layout, state, elapsed, position)
        assert interaction_rules.timer_elapsed(state) == frozen_countdown
        assert math.ceil(240 - interaction_rules.timer_elapsed(state)) == displayed
    interaction_rules.advance(layout, state, pickup_time + 10, position)
    assert state['freeze_remaining_s'] == 0
    assert interaction_rules.timer_elapsed(state) == frozen_countdown
    interaction_rules.advance(layout, state, pickup_time + 10.123456789, position)
    assert interaction_rules.timer_elapsed(state) == pytest.approx(pickup_time + .123456789)


def test_pickup_only_holds_the_item_until_it_is_used():
    layout = configured()['_common_level']['layout']
    state = interaction_rules.new_state()
    item = layout['items'][0]
    position = tuple(item['position'].values())
    assert interaction_rules.use_item(layout, state, 0) is None  # 가진 게 없으면 쓸 수 없다
    interaction_rules.advance(layout, state, 1, position)
    interaction_rules.advance(layout, state, 4, None)  # 쓰기 전까지는 시간이 그대로 흐른다
    assert state['held_items'] == [item['id']] and state['freeze_remaining_s'] == 0
    assert interaction_rules.timer_elapsed(state) == 4
    assert interaction_rules.snapshot(layout, state)['items'] == [
        {'id': item['id'], 'kind': 'hourglass', 'collected': True, 'held': True}]
    assert interaction_rules.use_item(layout, state, 4.02) == item['id']
    assert interaction_rules.timer_elapsed(state, 4.02) == pytest.approx(4.02)  # 사용 순간부터 멈춘다 (소급 없음)
    interaction_rules.advance(layout, state, 5.02, None)
    assert interaction_rules.timer_elapsed(state) == pytest.approx(4.02)
    assert interaction_rules.snapshot(layout, state)['items'][0]['held'] is False
    assert interaction_rules.use_item(layout, state, 5.02) is None  # 한 번 쓴 아이템은 다시 쓸 수 없다


def test_second_held_item_cannot_be_used_while_an_effect_is_running():
    layout = deepcopy(configured()['_common_level']['layout'])
    second = deepcopy(layout['items'][0])
    second['id'] = 'hourglass-extra'
    layout['items'].append(second)
    position = tuple(layout['items'][0]['position'].values())
    state = interaction_rules.new_state()
    interaction_rules.advance(layout, state, 1, position)
    assert state['held_items'] == ['hourglass-3-1', 'hourglass-extra']
    assert interaction_rules.use_item(layout, state, 1) == 'hourglass-3-1'
    assert interaction_rules.use_item(layout, state, 3) is None  # 효과 중에는 무시하고 아이템은 그대로 남는다
    assert state['held_items'] == ['hourglass-extra'] and state['freeze_remaining_s'] == 10
    interaction_rules.advance(layout, state, 11, position)
    assert state['freeze_remaining_s'] == 0
    assert interaction_rules.use_item(layout, state, 11) == 'hourglass-extra'


def test_unused_item_vanishes_when_the_round_ends():
    level = configured()['_common_level']
    position = tuple(level['layout']['items'][0]['position'].values())
    state = RoundState(hp=3)
    evaluate(level, state, 5, position)
    assert state.interactions['held_items']
    evaluate(level, state, level['rules']['time_limit_s'], position)
    assert state.outcome == 'FAILED' and state.interactions['held_items'] == []
    assert state.interactions['freeze_remaining_s'] == 0


def test_mock_use_item_is_ignored_unless_running_and_unused_item_vanishes_at_the_end(monkeypatch):
    from backend.app import game as game_module
    monkeypatch.setattr(game_module.time, 'time', lambda: 101.0)
    game = mock_game()
    game.t0 = 100.0
    item = game.level['_common_level']['layout']['items'][0]
    position = tuple(item['position'].values())
    async def run():
        assert await game.use_item() is False  # 가진 게 없다
        await game._check_interactions(position, 1)
        for state in ('ready', 'paused', 'clear', 'over'):
            game.state = state
            assert await game.use_item() is False
            assert game.interactions['held_items'] == [item['id']]
            assert game.interactions['freeze_remaining_s'] == 0
        game.state = 'run'
        await game._set_state('over', 'timeout')  # 쓰지 않고 끝나면 사라진다
        assert game.interactions['held_items'] == []
        assert json.loads(game.interactions_msg())['items'] == [{'id': item['id'], 'kind': 'hourglass', 'collected': True, 'held': False}]
    asyncio.run(run())


def test_remote_use_item_asks_game_manager_only_when_it_could_be_accepted():
    cfg = configured()
    calls = []

    async def request_use_item(round_id, kind='hourglass'):
        calls.append(round_id)
        return True, ''

    bridge = SimpleNamespace(remote_game=True, reset_pumpkin=lambda: None, request_use_item=request_use_item)
    game = Game(cfg, bridge)
    game.state, game.round_id, game.interactions_linked = 'run', 'ros-round', True
    item_id = game.level['_common_level']['layout']['items'][0]['id']
    async def run():
        assert await game.use_item() is False  # 가진 게 없다
        game.interactions['held_items'] = [item_id]
        game.interactions_linked = False
        assert await game.use_item() is False  # 예전 빌드의 메시지라 보유 상태를 알 수 없다
        game.interactions_linked = True
        game.interactions['freeze_remaining_s'] = 5
        assert await game.use_item() is False  # 이미 효과 중
        game.interactions['freeze_remaining_s'] = 0
        game.state = 'paused'
        assert await game.use_item() is False
        assert calls == []
        game.state = 'run'
        assert await game.use_item() is True
        assert calls == ['ros-round']
    asyncio.run(run())


def test_ros_game_state_held_items_reach_the_screen_message():
    cfg = configured()
    level_number = cfg['lv']
    bridge = SimpleNamespace(remote_game=True, reset_pumpkin=lambda: None)
    game = Game(cfg, bridge)
    game.broadcast = lambda message: asyncio.sleep(0)
    item_id = game.level['_common_level']['layout']['items'][0]['id']
    packet = {
        'round_id': 'ros-round-1', 'level': level_number, 'phase': 1,
        'elapsed_s': 10.0, 'remaining_s': cfg['time_limit_s'] - 10.0,
        'hp': cfg['hearts'], 'max_hp': cfg['hearts'], 'candy_total': len(cfg['candies']),
        'collected': [], 'treat_total': 1, 'treats': [], 'exit_enabled': False, 'reason': '',
        'interactions_linked': True, 'treat_ms': {}, 'collected_items': [item_id], 'held_items': [item_id],
        'boo_frozen': False, 'freeze_remaining_s': 0.0,
    }
    async def run():
        await game._sync(packet)
        assert json.loads(game.interactions_msg())['items'] == [{'id': item_id, 'kind': 'hourglass', 'collected': True, 'held': True}]
        packet.update(held_items=[], boo_frozen=True, freeze_remaining_s=10.0)
        await game._sync(packet)
        message = json.loads(game.interactions_msg())
        assert message['items'] == [{'id': item_id, 'kind': 'hourglass', 'collected': True, 'held': False}]
        assert message['effects'] == {'freeze_remaining_s': 10.0, 'boo_frozen': True,
                                      'pumpkin_cloaked': False, 'cloak_remaining_s': 0.0,
                                      'cloak_blocks_webcams': False}
    asyncio.run(run())


def test_ros_bridge_copies_held_item_ids_and_marks_old_messages_unlinked():
    pytest.importorskip('rclpy', reason='ROS Python이 없는 환경에서는 브리지 변환 시험 생략')
    from backend.app.bridge.ros_bridge import RosBridge
    base = dict(round_id='r', level=3, phase=1, elapsed_s=1.0, remaining_s=2.0, hp=3, max_hp=3, candy_total=3,
                collected_candy_ids=[], exit_enabled=False, reason='', treat_total=1, completed_treat_ids=[],
                treat_zone_ids=['t1'], treat_elapsed_ms=[0], collected_item_ids=['i'], boo_frozen=False,
                freeze_remaining_s=0.0, pumpkin_cloaked=False, cloak_remaining_s=0.,
                cloak_blocks_webcams=False, stamp=SimpleNamespace(sec=1, nanosec=0))
    def fixture():
        bridge = object.__new__(RosBridge)  # Exercise callbacks without starting a ROS node.
        bridge._game_state = None
        bridge._node = SimpleNamespace(
            get_clock=lambda: SimpleNamespace(now=lambda: SimpleNamespace(nanoseconds=10**9)))
        return bridge
    current, old = fixture(), fixture()
    RosBridge._on_game_state(current, SimpleNamespace(**base, held_item_ids=['i']))
    RosBridge._on_game_state(old, SimpleNamespace(**base))  # held_item_ids가 없는 예전 빌드
    assert current._game_state['interactions_linked'] is True and current._game_state['held_items'] == ['i']
    assert old._game_state['interactions_linked'] is False and old._game_state['held_items'] == []


def test_mock_freeze_stops_boo_translation_yaw_and_brain_but_not_pumpkin(monkeypatch):
    from backend.app.bridge import mock_bridge
    timeline = {'now': 0.0}
    monkeypatch.setattr(mock_bridge.time, 'monotonic', lambda: timeline['now'])
    bridge = mock_bridge.MockBridge(configured())
    bridge._patrol = [(0.0, 0.0), (4.0, 0.0)]
    bridge._boo_speed = 1
    timeline['now'] = 2.0
    bridge.set_boo_frozen(True)
    boo = bridge.boo_pose()
    pumpkin = bridge.pumpkin_pose()
    bridge._pumpkin.set_cmd(.1, 0)
    bridge._boo_brain.bs, bridge._boo_brain.sg = 'chase', 1
    timeline['now'] = 12.0
    assert bridge.boo_pose() == boo
    assert bridge.pumpkin_pose() != pumpkin
    assert bridge.boo_state(True)['bs'] == 'chase'
    bridge.set_boo_frozen(False)
    assert bridge.boo_pose() == boo  # No jump over ten seconds of patrol.
    timeline['now'] = 13.0
    assert bridge.boo_pose()[:2] == (3.0, 0.0)


@pytest.mark.parametrize('field,value', [('pickup_radius_m', None), ('pickup_radius_m', -1), ('pickup_radius_m', 0)])
def test_active_items_require_explicit_valid_numbers(field, value):
    cfg = configured()
    common = deepcopy(cfg['_common_level'])
    common['layout']['items'][0].update(enabled=True, pickup_radius_m=.3)
    common['layout']['items'][0][field] = value
    with pytest.raises(LevelConfigError, match=field):
        validate_common_level(common, cfg['_level_path'])
