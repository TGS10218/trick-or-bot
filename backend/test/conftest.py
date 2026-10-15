# 테스트 공용 설정: 저장소 루트를 import 경로에 넣고, 운영 파일을 건드리지 않는 임시 레벨 설정 픽스처를 제공한다.

"""공통 레벨 통합 시험은 운영 파일을 수정하지 않는 임시 설정을 사용한다."""

from pathlib import Path
import sys

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))


@pytest.fixture
def config_files(tmp_path, monkeypatch):
    """지도·공통 레벨·표시 설정을 서로 다른 폴더에 둔다."""
    monkeypatch.delenv('TOB_LEVEL_PATH', raising=False)
    common = yaml.safe_load((REPO / 'ros2_ws/src/tob_game/config/levels/level1.yaml').read_text())
    common['rules']['time_limit_s'] = 20.0
    common['rules']['extra_metadata'] = {'확인': '보존'}
    common['layout']['candies'] = [
        {'id': 'first-id', 'position': {'x': 0.0, 'y': 0.0}, '표시정보': '보존'},
        {'id': 'last-id', 'position': {'x': 1.0, 'y': 0.0}},
    ]
    common['layout']['exit_zone'] = {'position': {'x': 1.0, 'y': 0.0}, 'radius_m': 0.4}
    common['layout']['start_poses']['pumpkin'] = {'x': 4.0, 'y': 4.0, 'yaw_rad': 0.73}
    common['layout']['start_poses']['boo'] = {'x': -2.0, 'y': -3.0, 'yaw_rad': -1.2}
    common_path = tmp_path / 'shared/level.yaml'
    display_path = tmp_path / 'display/level1.yaml'
    map_path = tmp_path / 'maps/map.yaml'
    for p in (common_path, display_path, map_path):
        p.parent.mkdir(parents=True, exist_ok=True)
    common_path.write_text(yaml.safe_dump(common, allow_unicode=True), encoding='utf-8')
    display = {
        'level_config_path': '../shared/level.yaml', 'map_yaml': '../maps/map.yaml',
        'video_fps': 15, 'heartbeat_radius_m': 2.0, 'cctv': [], 'gate_yaw_rad': 0.25,
        'boo_patrol': [{'x': -3.5, 'y': -1.85}, {'x': -3.0, 'y': 2.95}],
    }
    display_path.write_text(yaml.safe_dump(display), encoding='utf-8')
    map_path.write_text(yaml.safe_dump({'image': 'map.pgm', 'resolution': 0.05,
                                      'origin': [-1.0, -2.0, 0.0]}), encoding='utf-8')
    map_path.with_suffix('.pgm').write_bytes(b'P5\n1 1\n255\n\xff')
    return display_path, common_path, common


@pytest.fixture(autouse=True)
def replay_dir(tmp_path_factory, monkeypatch):
    """게임 시험이 운영 폴더(backend/data/replays)에 리플레이 파일을 만들지 않게 임시 폴더로 돌린다."""
    from backend.app import settings
    folder = tmp_path_factory.mktemp('replays')
    monkeypatch.setattr(settings, 'REPLAY_DIR', folder)
    return folder
