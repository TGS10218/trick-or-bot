"""필수 설정, 표현 범위, 파일 경로와 스냅샷을 검증한다."""

from pathlib import Path

import pytest
from tob_game.level_loader import LevelConfigError, load_level
import yaml


@pytest.mark.parametrize('key,bad', [
    ('level', True), ('level', 2), ('level', 1.0), ('name', ''), ('frame_id', None),
    ('rules.initial_hp', True), ('rules.initial_hp', 1.5), ('rules.initial_hp', 65536),
    ('rules.initial_hp', 0), ('rules.capture.damage_hp', -1),
    ('rules.capture.damage_hp', 65536), ('rules.capture.damage_hp', False),
    ('rules.capture.hold_s', float('nan')), ('rules.capture.cooldown_s', 0),
    ('rules.capture.distance_m', -0.5), ('rules.time_limit_s', float('inf')),
    ('rules.time_limit_s', 1e39), ('rules.candy.pickup_radius_m', False),
    ('rules.simultaneous_result_priority', 'unknown'),
    ('rules.simultaneous_result_priority', None), ('layout.exit_zone.radius_m', None),
    ('layout.exit_zone.position.x', float('-inf')), ('layout.start_poses.boo.yaw_rad', None),
    ('layout.candies', []), ('layout.candies', None),
])
def test_invalid_value(level, tmp_path, key, bad):
    """잘못된 값의 파일과 키가 오류에 포함되어야 한다."""
    target = level
    parts = key.split('.')
    for part in parts[:-1]:
        target = target[part]
    target[parts[-1]] = bad
    path = tmp_path / 'bad.yaml'
    path.write_text(yaml.safe_dump(level), encoding='utf-8')
    with pytest.raises(LevelConfigError) as error:
        load_level(path)
    assert str(path) in str(error.value) and key in str(error.value)


@pytest.mark.parametrize('candies', [
    [{'id': 'a', 'position': {'x': 0, 'y': 0}}] * 2,
    [{'id': ' ', 'position': {'x': 0, 'y': 0}}],
    [{'id': None, 'position': {'x': 0, 'y': 0}}],
    [{'id': 'a', 'position': {'x': float('nan'), 'y': 0}}],
    [{'id': 'a', 'position': None}],
])
def test_bad_candies(level, tmp_path, candies):
    """중복·빈 식별자 및 무효 좌표를 거절한다."""
    level['layout']['candies'] = candies
    path = tmp_path / 'candies.yaml'
    path.write_text(yaml.safe_dump(level), encoding='utf-8')
    with pytest.raises(LevelConfigError, match='layout.candies'):
        load_level(path)


def test_missing_and_invalid_yaml(level, tmp_path):
    """누락·파싱 실패·파일 없음·비매핑 YAML을 거절한다."""
    path = tmp_path / 'bad.yaml'
    del level['rules']['capture']['hold_s']
    path.write_text(yaml.safe_dump(level), encoding='utf-8')
    with pytest.raises(LevelConfigError, match='rules.capture.hold_s'):
        load_level(path)
    for text in ('[', 'null', '[]', '!!python/object:os.system {}'):
        path.write_text(text, encoding='utf-8')
        with pytest.raises(LevelConfigError, match='YAML'):
            load_level(path)
    with pytest.raises(LevelConfigError, match='YAML'):
        load_level(tmp_path / 'missing.yaml')


def test_relative_path_and_snapshot(fixture_path, monkeypatch, tmp_path):
    """실행 디렉터리와 무관하며 두 번 로드한 자료가 공유되지 않는다."""
    monkeypatch.chdir(tmp_path)
    one = load_level('level1.yaml', fixture_path.parent / 'settings.yaml')
    two = load_level(fixture_path)
    one['rules']['initial_hp'] = 99
    assert two['rules']['initial_hp'] == 3
    with pytest.raises(LevelConfigError, match='상대 경로'):
        load_level('level1.yaml')


def test_actual_level_is_valid():
    """백엔드에서 복사한 실제 레벨도 동일한 검증을 통과해야 한다."""
    path = Path(__file__).parents[1] / 'config/levels/level1.yaml'
    assert load_level(path)['level'] == 1
