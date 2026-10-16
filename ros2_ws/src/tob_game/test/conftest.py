"""ROS 없이도 사용할 수 있는 독립적인 레벨 시험 데이터."""

from pathlib import Path

import pytest

from tob_game.level_loader import load_level


@pytest.fixture
def fixture_path():
    """실제 운영 설정과 다른 시험 파일을 반환한다."""
    return Path(__file__).parent / 'fixtures' / 'level1.yaml'


@pytest.fixture
def level(fixture_path):
    """테스트마다 새 검증 스냅샷을 사용한다."""
    return load_level(fixture_path)
