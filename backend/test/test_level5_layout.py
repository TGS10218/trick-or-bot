# 레벨 5가 레벨 4 고정 구역을 상속하고, 배치·아이템 규칙이 공통 원본을 따르는지 검사.

"""Operational Lv5 inheritance, placements and shared rule routing; no robot IO."""
# 웹캠 존 id는 ROS 웹캠 출처와 같은 webcam1/webcam2다(2026-10-14 레벨 YAML 변경).
# 옛 id: webcam-3-2(오른쪽 아래) → webcam1, webcam-2-1(왼쪽 중간) → webcam2.
from copy import deepcopy
import math
from pathlib import Path

from backend.app.levels import interaction_rules, load_level, load_level_config, public_session
from backend.tools.verify_level5_zones import MapAudit, fan_position


ROOT = Path(__file__).resolve().parents[2]


def test_latest_level4_fixed_zones_are_inherited_without_duplicate_entities():
    four, five = load_level(4), load_level(5)
    old, level = four['_common_level'], five['_common_level']
    assert level['level'] == 5 and level['name'] == '최후의 밤'
    assert level['rules'] == old['rules']
    assert level['rules']['time_limit_s'] == 240
    assert five['map'] == four['map']
    for key in ('start_poses', 'exit_zone', 'treat_zones', 'art_zones'):
        assert level['layout'][key] == old['layout'][key]
    layout = level['layout']
    assert len(layout['treat_zones']) == len(layout['art_zones']['treat']) == len(layout['art_zones']['webcam']) == 2
    assert layout['treat_zones'][1]['id'] == 't2'
    assert layout['treat_zones'][1]['position'] == {'x': -3.640, 'y': .811}
    assert layout['art_zones']['treat'][1]['id'] == 'treat-4-2'
    assert layout['art_zones']['treat'][1]['rule_id'] == 't2'
    assert layout['art_zones']['webcam'][1]['position'] == {'x': -.390, 'y': -2.289}
    assert all(math.isclose(camera['fov_rad'], math.radians(45 if camera['id'] == 'webcam1' else 25), abs_tol=1e-12)
               for camera in layout['art_zones']['webcam'])
    assert [item['id'] for item in layout['items']] == ['hourglass-5-1', 'cloak-5-1']
    assert [candy['id'] for candy in layout['candies']] == ['c1', 'c2', 'c3']
    assert layout['candies'][1:] == old['layout']['candies'][1:]
    assert layout['candies'][0]['position'] != old['layout']['candies'][0]['position']


def test_session_centers_share_the_rule_source_and_inheritance_is_an_independent_snapshot(tmp_path, monkeypatch):
    four = load_level(4)
    before = deepcopy(four['_common_level'])
    monkeypatch.chdir(tmp_path)
    five = load_level_config(ROOT / 'backend/config/level5.yaml')
    assert Path(five['_map_path']) == ROOT / 'backend/maps/holloween_pumpkin.yaml'
    session = public_session(load_level(5), mock=True)
    rules = {z['id']: z for z in session['treatZones']}
    for art in session['artZones']['treat']:
        rule = rules[art['rule_id']]
        assert art['position'] == {'x': rule['x'], 'y': rule['y']}
        assert art['radius_m'] == rule['r'] == .30
        assert rule['hold'] == 4
    five['_common_level']['layout']['treat_zones'][1]['position']['x'] = 99
    five['_common_level']['layout']['art_zones']['webcam'].clear()
    five['_common_level']['layout']['items'][0]['effect']['duration_s'] = 99
    session['artZones']['treat'][1]['position']['x'] = 88
    assert four['_common_level'] == before
    reloaded = load_level(5)['_common_level']['layout']
    assert reloaded['treat_zones'][1]['position']['x'] == -3.64
    assert len(reloaded['art_zones']['webcam']) == 2
    assert reloaded['items'][0]['effect']['duration_s'] == 10


def test_item_and_candy_positions_use_free_floor_with_updated_camera_ranges():
    five = load_level(5)
    layout = five['_common_level']['layout']
    pgm = MapAudit(five)
    for item in layout['items']:
        assert pgm.free(*pgm.cell(**item['position']))
        assert pgm.clearance(item['position']) > item['pickup_radius_m']
        for pad in layout['treat_zones']:
            assert math.dist(tuple(item['position'].values()), tuple(pad['position'].values())) > .6
    c1 = layout['candies'][0]
    assert pgm.clearance(c1['position']) > five['pick_radius_m']
    assert fan_position(c1['position'], layout['art_zones']['webcam'][0])['inside']
    assert fan_position(layout['treat_zones'][1]['position'], layout['art_zones']['webcam'][0])['inside']
    # The user's shorter 2m right fan ends just before the unchanged hourglass.
    assert layout['items'][0]['position'] == {'x': -1.940, 'y': -.989}
    right_camera = layout['art_zones']['webcam'][1]
    hourglass_fan = fan_position(layout['items'][0]['position'], right_camera)
    assert not hourglass_fan['inside']
    assert hourglass_fan['distance_m'] > right_camera['range_m']
    assert abs(hourglass_fan['offset_deg']) < math.degrees(right_camera['fov_rad'] / 2)
    # The unchanged c2 center is a free cell; its .3m disk has the inherited
    # wall fringe. The full audit separately checks a reachable pickup pose.
    assert pgm.free(*pgm.cell(**layout['candies'][1]['position']))


def test_level5_hourglass_and_cloak_are_both_held_until_used():
    layout = load_level(5)['_common_level']['layout']
    previous = load_level(4)['_common_level']['layout']
    for item, old in zip(layout['items'], previous['items']):
        assert item['effect'] == old['effect']
        assert item['pickup_radius_m'] == old['pickup_radius_m'] == .3
    hourglass, cloak = layout['items']
    state = interaction_rules.new_state()
    h = hourglass['position']
    interaction_rules.advance(layout, state, 0, (h['x'], h['y'] + .30001))
    assert state['collected_items'] == []
    interaction_rules.advance(layout, state, 1, (h['x'], h['y'] + .3))
    assert state['held_items'] == ['hourglass-5-1'] and state['freeze_remaining_s'] == 0
    assert interaction_rules.use_item(layout, state, 1) == 'hourglass-5-1'
    assert state['freeze_remaining_s'] == 10 and not state['held_items']
    c = cloak['position']
    interaction_rules.advance(layout, state, 2, (c['x'], c['y']))
    assert state['held_items'] == ['cloak-5-1'] and state['cloak_remaining_s'] == 0  # Held like the hourglass.
    assert state['freeze_remaining_s'] == 9
    assert interaction_rules.use_item(layout, state, 2) is None  # The cloak is not an hourglass.
    assert interaction_rules.use_item(layout, state, 2, 'cloak') == 'cloak-5-1'
    assert state['cloak_remaining_s'] == 5 and state['cloak_blocks_webcams'] is True and not state['held_items']
    interaction_rules.advance(layout, state, 7, (c['x'], c['y']))
    assert state['cloak_remaining_s'] == 0 and state['freeze_remaining_s'] == 4
    assert interaction_rules.timer_elapsed(state) == 1
    interaction_rules.advance(layout, state, 11, (h['x'], h['y']))
    assert state['freeze_remaining_s'] == 0 and state['held_items'] == []
    assert state['collected_items'] == ['hourglass-5-1', 'cloak-5-1']


def test_level5_latest_left_pad_dwell_remains_independent_and_resets_by_round():
    layout = load_level(5)['_common_level']['layout']
    state = interaction_rules.new_state()
    interaction_rules.advance(layout, state, 0, (-3.540, 1.361))  # superseded Lv4 pad
    interaction_rules.advance(layout, state, 5, (-3.540, 1.361))
    assert state['treat_ms'] == {'t1': 0, 't2': 0}
    p = layout['treat_zones'][1]['position']
    center = p['x'], p['y']
    interaction_rules.advance(layout, state, 5, center)
    interaction_rules.advance(layout, state, 6.5, center)
    assert interaction_rules.snapshot(layout, state)['treat'][1]['stage'] == 1
    interaction_rules.advance(layout, state, 7, (p['x'] + .35, p['y']))
    interaction_rules.advance(layout, state, 9, (p['x'] + .35, p['y']))
    assert state['treat_ms'] == {'t1': 0, 't2': 1500}
    interaction_rules.advance(layout, state, 9, center)
    interaction_rules.advance(layout, state, 11.5, center)
    assert interaction_rules.completed_treat_ids(layout, state) == ['t2']
    restarted = interaction_rules.new_state()
    interaction_rules.advance(layout, restarted, 0, center)
    assert restarted['treat_ms'] == {'t1': 0, 't2': 0}
    assert len(interaction_rules.snapshot(layout, restarted)['treat']) == 2
