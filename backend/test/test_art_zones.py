# 장식용 구역(웹캠·트릿 아트 배치)이 게임 규칙을 바꾸지 않고, 잘못된 좌표는 거절되는지 검사.

"""Visual placements cross the shared config boundary without activating rules."""

from copy import deepcopy

import pytest

from backend.app import levels


def test_level2_visual_areas_are_unique_and_do_not_change_game_rules():
    configs = levels.load_levels()
    session = levels.public_session(configs[2], mock=True)
    common = configs[2]['_common_level']
    assert session['artZones'] == common['layout']['art_zones']
    assert len(session['artZones']['treat']) == len(session['artZones']['webcam']) == 1
    assert session['hud']['cctv'] == 0  # The drawn fan is not an active camera.
    assert levels.public_session(configs[1])['artZones'] == {'treat': [], 'webcam': []}
    assert session['candies'] == [
        {'id': candy['id'], **candy['position']} for candy in common['layout']['candies']
    ]
    assert session['gate'] == levels.public_session(configs[1])['gate']
    assert 'treat' not in common['rules']
    assert common['rules'] == {**configs[1]['_common_level']['rules'], 'time_limit_s': 210.0}
    session['artZones']['treat'][0]['position']['x'] = 99
    assert common['layout']['art_zones']['treat'][0]['position']['x'] != 99


def test_art_and_voice_zones_share_the_users_local_position_and_radius():
    config = levels.load_level(2)
    session = levels.public_session(config)
    assert session['artZones']['treat'][0]['position'] == {'x': -1.29, 'y': -1.539}
    assert session['artZones']['webcam'][0]['fov_rad'] == pytest.approx(0.4363323129985824)
    assert session['treatZones'] == [
        {'id': 't1', 'x': -1.29, 'y': -1.539, 'r': 0.3, 'hold': 4.0},
    ]
    art = session['artZones']['treat'][0]
    voice = session['treatZones'][0]
    assert art['position'] == {'x': voice['x'], 'y': voice['y']}
    assert art['radius_m'] == voice['r']
    assert session['gate']['x'] == -4.6 and session['gate']['zoneR'] == 0.25


@pytest.mark.parametrize('kind,key,bad', [
    ('treat', 'radius_m', 0), ('treat', 'position', {'x': 0}),
    ('webcam', 'range_m', -1), ('webcam', 'yaw_rad', float('nan')),
    ('webcam', 'fov_rad', 7), ('webcam', 'fov_rad', True),
])
def test_invalid_visual_coordinates_are_rejected(kind, key, bad):
    config = levels.load_level(2)
    common = deepcopy(config['_common_level'])
    common['layout']['art_zones'][kind][0][key] = bad
    with pytest.raises(levels.LevelConfigError, match=f'art_zones.{kind}'):
        levels.validate_common_level(common, config['_level_path'])


def test_duplicate_visual_ids_are_rejected():
    config = levels.load_level(2)
    common = deepcopy(config['_common_level'])
    common['layout']['art_zones']['treat'].append(deepcopy(common['layout']['art_zones']['treat'][0]))
    with pytest.raises(levels.LevelConfigError, match='id'):
        levels.validate_common_level(common, config['_level_path'])
