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
    for number in (1, 3, 4, 5):
        assert levels.public_session(configs[number])['artZones'] == {'treat': [], 'webcam': []}
    assert session['candies'] == configs[1]['candies']
    assert session['gate'] == levels.public_session(configs[1])['gate']
    assert 'treat' not in common['rules']
    assert common['rules'] == {**configs[1]['_common_level']['rules'], 'time_limit_s': 210.0}
    session['artZones']['treat'][0]['position']['x'] = 99
    assert common['layout']['art_zones']['treat'][0]['position']['x'] != 99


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
