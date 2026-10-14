"""레벨별 허용 웹캠 필터 단위 시험: 팀원의 웹캠 관측 병합(_on_webcam) 위에 얹은 levelN.webcam_sources만 확인한다."""

from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

pytest.importorskip('rclpy')
pytest.importorskip('tob_interfaces')

from tob_control.boo_controller_node import BooControllerNode, parse_sources
from tob_control.boo_fsm import BooFsm, DashTimer, FsmConfig
from test_level_spin_webcam import bnode, wobs

LV1 = [(-3.37, -1.61), (-3.39, 2.97)]
BY_LEVEL = {2: ['webcam2'], 3: ['webcam1', 'webcam2'], 4: ['webcam1', 'webcam2'], 5: ['webcam1', 'webcam2']}


def level_node(global_sources=('webcam1', 'webcam2')):
    """_apply_level만 쓰는 최소 컨트롤러와, 그가 남긴 log 목록."""
    logs = []
    n = SimpleNamespace(_level=0, _fsm=BooFsm(FsmConfig(), LV1), _patrol_default=LV1, _patrol_by_level={},
                        _spin_by_level={}, _random_by_level={}, _fill_by_level={}, _speed_by_level={},
                        _fill_default=3.0, _base_speed=0.12, _speed_enabled=True, _speed_want=None,
                        _dash_by_level={}, _dash_timer=DashTimer(), get_logger=lambda: SimpleNamespace(info=logs.append),
                        _webcam_by_level=BY_LEVEL, _webcam_sources=list(global_sources),
                        _webcam_level_sources=[], _webcam={}, _webcam_ignored=set())
    n._apply_level = BooControllerNode._apply_level.__get__(n)
    return n, logs


def webcam_node(level_sources, level=2, **kw):
    """_on_webcam·_seen_point를 쓰는 최소 컨트롤러(팀원 시험의 bnode에 레벨 목록을 더한 것)."""
    logs = []
    n = bnode(_direct_point=lambda: None, _webcam_level_sources=list(level_sources), _webcam_ignored=set(), _level=level,
              get_logger=lambda: SimpleNamespace(info=logs.append), **kw)
    return n, logs


def test_출처_이름은_공백과_빈_이름과_중복을_버린다():
    assert parse_sources(['webcam1', ' webcam2 ', '', 'webcam1']) == ['webcam1', 'webcam2']
    assert parse_sources(['']) == []     # 파라미터 선언 기본값은 "웹캠 없음"이다


def test_control_yaml은_Lv2에_웹캠_하나_Lv3부터_5까지_두_개를_적고_Lv1은_적지_않는다():
    path = Path(__file__).resolve().parents[1] / 'config' / 'control.yaml'
    params = yaml.safe_load(path.read_text())['/**']['boo_controller']['ros__parameters']
    assert params['webcam_sources'] == ['webcam1', 'webcam2']     # 전역 목록이 상한이다
    assert params['accepted_sources'] == ['boo_camera']
    assert 'level1' not in params
    assert params['level2']['webcam_sources'] == ['webcam2']
    for n in (3, 4, 5):
        assert params[f'level{n}']['webcam_sources'] == ['webcam1', 'webcam2']


def test_레벨에_따라_허용_웹캠이_바뀌고_로그는_두_줄_그대로():
    n, logs = level_node()
    for level, expected in ((2, ['webcam2']), (3, ['webcam1', 'webcam2']), (1, []), (5, ['webcam1', 'webcam2'])):
        del logs[:]
        n._apply_level(level)
        assert n._webcam_level_sources == expected
        assert len(logs) == 2 and logs[1].endswith(f'허용 웹캠: {", ".join(expected) or "없음"}')   # 팀원 시험이 기대하는 2줄


def test_레벨_0과_같은_레벨_반복은_허용_웹캠을_바꾸지_않는다():
    n, logs = level_node()
    n._apply_level(3)
    n._webcam['webcam1'] = 'kept'
    n._apply_level(0)
    n._apply_level(3)
    assert n._webcam_level_sources == ['webcam1', 'webcam2'] and n._webcam == {'webcam1': 'kept'} and len(logs) == 2


def test_전역_webcam_sources가_상한이다():
    n, _ = level_node(global_sources=['webcam1'])
    n._apply_level(3)
    assert n._webcam_level_sources == ['webcam1']


def test_레벨을_모르는_동안에는_웹캠을_받지_않고_한_번만_알린다():
    n, logs = webcam_node([], level=0)
    for _ in range(3):
        n._on_webcam(wobs('webcam2'))
    assert n._webcam == {} and len(logs) == 1 and '아직 레벨을 모른다' in logs[0]


def test_Lv2는_webcam2만_저장하고_webcam1은_출처당_한_번만_알리고_버린다():
    n, logs = webcam_node(['webcam2'])
    for _ in range(3):
        n._on_webcam(wobs('webcam1'))
    n._on_webcam(wobs('webcam2'))
    assert list(n._webcam) == ['webcam2']
    assert len(logs) == 1 and "'webcam1'" in logs[0] and "레벨 2의 허용 목록 ['webcam2']" in logs[0]
    assert 'control.yaml levelN.webcam_sources' in logs[0] and '아직 레벨을 모른다' not in logs[0]


def test_전역_목록에_없는_출처는_알리지_않고_버린다():
    n, logs = webcam_node(['webcam1', 'webcam2'])
    n._on_webcam(wobs('other'))
    assert n._webcam == {} and logs == []


def test_허용하지_않는_웹캠은_Boo_카메라가_보는_동안에도_알림만_하고_버림_개수는_세지_않는다():
    n, logs = webcam_node(['webcam2'])
    n._direct_seen_at = n.get_clock().now()        # 지금 Boo 카메라가 펌킨을 보고 있다
    n._on_webcam(wobs('webcam1'))
    n._on_webcam(wobs('webcam2'))
    assert len(logs) == 1 and n._webcam == {} and n._webcam_dropped == 1    # 허용된 webcam2만 "Boo 우선"으로 버려진다


def test_허용하지_않는_웹캠의_관측으로는_의심하지_않고_허용한_웹캠으로는_의심한다():
    n, _ = webcam_node(['webcam2'])
    n._on_webcam(wobs('webcam1', x=1.0, y=1.0))
    assert n._seen_point() is None
    n._on_webcam(wobs('webcam2', x=2.5, y=3.5))
    assert n._seen_point() == (2.5, 3.5) and not n._seen_is_direct


def test_레벨이_바뀌면_이전_레벨의_웹캠_관측과_무시_알림을_버린다():
    n, logs = level_node()
    n._on_webcam = BooControllerNode._on_webcam.__get__(n)
    n._direct_seen_at, n._obs_timeout, n._webcam_dropped = None, 0.5, 0
    n.get_clock = lambda: SimpleNamespace(now=lambda: 0)
    n._apply_level(3)
    n._on_webcam(wobs('webcam1'))
    assert list(n._webcam) == ['webcam1']
    n._apply_level(2)
    assert n._webcam == {}
    del logs[:]
    n._on_webcam(wobs('webcam1'))                  # Lv2에서는 webcam1이 무시되고 다시 알린다
    assert n._webcam == {} and len(logs) == 1
