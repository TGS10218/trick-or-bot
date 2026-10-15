# 리플레이 5단계: 위치에 나이(age)를 붙여 읽는 Bridge 함수. ROS 없이 TF 모양의 가짜 객체로 검사한다.

"""pose_age_s·pose_from_tf: 시각을 모르는 위치와 유한하지 않은 값은 걸러 내고, mock 브리지는 나이 0으로 돌려준다."""
import math
from types import SimpleNamespace

import pytest

from backend.app.bridge.base import pose_age_s, pose_from_tf
from backend.app.bridge.mock_bridge import MockBridge

NS = 1_000_000_000


def tf(x=1.0, y=2.0, yaw=0.0, sec=10, nanosec=0):
    """TransformStamped 모양: 위치 (x, y), z축 회전 yaw, 시각 sec.nanosec."""
    q = SimpleNamespace(x=0.0, y=0.0, z=math.sin(yaw / 2), w=math.cos(yaw / 2))
    return SimpleNamespace(header=SimpleNamespace(stamp=SimpleNamespace(sec=sec, nanosec=nanosec)),
                           transform=SimpleNamespace(translation=SimpleNamespace(x=x, y=y, z=0.0), rotation=q))


@pytest.mark.parametrize("stamp, now, age", [(10 * NS, 10 * NS + NS // 2, 0.5), (10 * NS, 10 * NS, 0.0), (11 * NS, 10 * NS, -1.0),
                                              (0, 10 * NS, None), (-5, 10 * NS, None)])
def test_pose_age_is_now_minus_stamp_and_unknown_when_the_stamp_is_not_positive(stamp, now, age):
    assert pose_age_s(stamp, now) == age


def test_pose_from_tf_gives_x_y_yaw_and_age_and_rejects_unknown_or_non_finite():
    x, y, yaw, age = pose_from_tf(tf(1.5, -2.0, 0.7, sec=10, nanosec=NS // 4), 10 * NS + NS // 2)
    assert (x, y) == (1.5, -2.0) and yaw == pytest.approx(0.7) and age == pytest.approx(0.25)
    assert pose_from_tf(tf(sec=0, nanosec=0), 10 * NS) is None                   # 시각을 모른다
    assert pose_from_tf(tf(x=float("nan")), 10 * NS) is None
    assert pose_from_tf(tf(y=float("inf")), 10 * NS) is None


def test_default_bridge_reports_age_zero_and_none_when_the_position_is_unknown(config_files, monkeypatch):
    from backend.app import levels
    monkeypatch.setattr(levels, "CONFIG_DIR", config_files[0].parent)
    bridge = MockBridge(levels.load_levels()[1])
    x, y, yaw = bridge.pumpkin_pose()
    assert bridge.pumpkin_pose_checked() == (x, y, yaw, 0.0) and bridge.boo_pose_checked()[3] == 0.0
    monkeypatch.setattr(bridge, "pumpkin_pose", lambda: None)
    assert bridge.pumpkin_pose_checked() is None
