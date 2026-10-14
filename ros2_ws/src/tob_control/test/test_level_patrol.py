"""레벨별 순찰 경로 선택 단위 시험: GameState.level이 바뀌면 그 레벨 전용 경로를, 없으면 기본 경로를 쓴다."""

from types import SimpleNamespace

import pytest

pytest.importorskip('rclpy')
pytest.importorskip('tob_interfaces')

from tob_control.boo_controller_node import BooControllerNode, parse_points, pick_patrol
from tob_control.boo_fsm import BooFsm, DashTimer, FsmConfig

LV1 = [(-3.37, -1.61), (-3.39, 2.97)]
LV2 = [(-3.11, 0.895), (-2.83, 2.8), (-1.2, 2.8)]


def test_짝이_안_맞는_끝_값은_버린다():
    assert parse_points([1.0, 2.0, 3.0, 4.0, 5.0]) == [(1.0, 2.0), (3.0, 4.0)]
    assert parse_points([0.0]) == []


def test_전용_경로가_없거나_점이_모자라면_기본_경로():
    assert pick_patrol(1, {2: LV2}, LV1) is LV1
    assert pick_patrol(3, {2: LV2}, LV1) is LV1
    assert pick_patrol(2, {2: [(0.0, 0.0)]}, LV1) is LV1
    assert pick_patrol(2, {2: LV2}, LV1) is LV2


def node(level=0):
    fsm = BooFsm(FsmConfig(), LV1)
    logs = []
    n = SimpleNamespace(_level=level, _fsm=fsm, _patrol_default=LV1, _patrol_by_level={2: LV2},
                        _spin_by_level={}, _random_by_level={}, _fill_by_level={}, _speed_by_level={},
                        _fill_default=3.0, _base_speed=0.12, _speed_enabled=True, _speed_want=None,
                        _dash_by_level={}, _dash_timer=DashTimer(),
                        get_logger=lambda: SimpleNamespace(info=logs.append))
    n._apply_level = BooControllerNode._apply_level.__get__(n)
    return n, logs


def test_레벨이_2로_바뀌면_Lv2_경로와_처음_지점부터():
    n, logs = node()
    n._fsm._patrol_index = 1
    n._apply_level(2)
    assert n._fsm.patrol_points == LV2 and n._fsm._patrol_index == 0 and n._level == 2
    assert len(logs) >= 1 and '레벨 전용' in logs[0]


def test_같은_레벨_반복_수신과_레벨_0은_아무것도_바꾸지_않는다():
    n, logs = node()
    n._apply_level(2)
    n._fsm._patrol_index = 2
    n._apply_level(2)
    n._apply_level(0)
    assert n._fsm._patrol_index == 2 and n._level == 2 and len(logs) == 2   # 레벨 적용 로그 2줄(경로, 게이지·속도)은 한 번만


def test_Lv2에서_Lv1로_돌아오면_기본_경로():
    n, _ = node()
    n._apply_level(2)
    n._apply_level(1)
    assert n._fsm.patrol_points == LV1 and n._level == 1
