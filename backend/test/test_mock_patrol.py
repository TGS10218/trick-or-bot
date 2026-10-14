# mock 부우 순찰 경로: 2점은 왕복, 3점 이상은 순서대로 돌고 마지막 점에서 첫 점으로 돌아가는지 검사.

"""mock 부우 순찰: 2점은 왕복, 3점 이상은 순서대로 돌고 마지막 점에서 첫 점으로 돌아간다."""
import math

import pytest

from backend.app import levels
from backend.app.bridge import mock_bridge
from backend.app.bridge.mock_bridge import MockBridge


@pytest.fixture
def patrol_at(config_files, monkeypatch):
    """순찰점과 속도 1 m/s를 정하고, t초 뒤 부우의 (x, y, yaw)를 돌려주는 함수를 만든다."""
    mock = MockBridge(levels.load_level(1, display_path=config_files[0]))
    mock._boo_speed = 1.0
    mock._t_start = 0.0

    def at(points, t):
        mock._patrol = points
        monkeypatch.setattr(mock_bridge.time, 'monotonic', lambda: t)
        return mock._patrol_pose()
    return at


def close(pose, x, y, yaw):
    assert pose is not None
    assert (pose[0], pose[1]) == pytest.approx((x, y), abs=1e-6)
    assert math.cos(pose[2] - yaw) == pytest.approx(1.0, abs=1e-6)   # 각도는 2π 차이를 같게 본다


def test_two_points_go_back_and_forth(patrol_at):
    pts = [(0.0, 0.0), (4.0, 0.0)]
    close(patrol_at(pts, 0.0), 0.0, 0.0, 0.0)
    close(patrol_at(pts, 2.0), 2.0, 0.0, 0.0)
    close(patrol_at(pts, 6.0), 2.0, 0.0, math.pi)     # 돌아오는 길은 반대 방향을 본다
    close(patrol_at(pts, 8.0), 0.0, 0.0, 0.0)         # 한 바퀴(2L) 뒤 처음 위치


def test_three_points_loop_back_to_first_point(patrol_at):
    pts = [(0.0, 0.0), (4.0, 0.0), (4.0, 3.0)]        # 구간 길이 4, 3, 5 (마지막 점 → 첫 점)
    close(patrol_at(pts, 2.0), 2.0, 0.0, 0.0)
    close(patrol_at(pts, 5.5), 4.0, 1.5, math.pi / 2)
    close(patrol_at(pts, 9.5), 2.0, 1.5, math.atan2(-3.0, -4.0))   # 마지막 점에서 첫 점으로 곧장 돌아온다
    close(patrol_at(pts, 12.0), 0.0, 0.0, 0.0)        # 한 바퀴(12 m) 뒤 처음으로


def test_no_patrol_without_two_distinct_points(patrol_at):
    assert patrol_at([], 1.0) is None
    assert patrol_at([(1.0, 1.0)], 1.0) is None
    assert patrol_at([(1.0, 1.0), (1.0, 1.0)], 1.0) is None
