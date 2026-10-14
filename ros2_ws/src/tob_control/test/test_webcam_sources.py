"""웹캠 제보의 출처별 보관과 레벨별 허용 웹캠 단위 시험: 실제 노드·토픽 없이 콜백과 레벨 적용만 확인한다."""

from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

pytest.importorskip('rclpy')
pytest.importorskip('tob_interfaces')
from tob_interfaces.msg import TargetObservation

from tob_control.boo_controller_node import parse_sources
from tob_control.boo_fsm import DashTimer
from test_hourglass_freeze import controller

BY_LEVEL = {2: ['webcam2'], 3: ['webcam1', 'webcam2'], 4: ['webcam1', 'webcam2'], 5: ['webcam1', 'webcam2']}


def level_node():
    """레벨 적용과 웹캠 콜백만 쓰는 최소 컨트롤러와, 그가 남긴 log 목록."""
    node, _ = controller()
    logs = []
    node.get_logger = lambda: SimpleNamespace(info=logs.append, warn=logs.append)
    node._level = 0
    node._patrol_default = [(2.0, 3.0), (4.0, 5.0)]
    node._patrol_by_level = {}
    node._webcam_by_level = BY_LEVEL
    node._webcam_sources = []
    node._webcam_obs = {}
    node._webcam_ignored = set()
    node._obs = node._obs_rx = None
    # 레벨 적용(_apply_level)이 같이 바꾸는 순찰·게이지·속도·돌진 값 (이 시험은 웹캠만 보므로 레벨 전용 값 없이 기본값)
    node._spin_by_level, node._random_by_level, node._fill_by_level = {}, {}, {}
    node._speed_by_level, node._dash_by_level = {}, {}
    node._fill_default, node._base_speed, node._speed_enabled, node._speed_want = 3.0, 0.12, True, None
    node._dash_timer = DashTimer()
    return node, logs


def webcam(source, detected=True, xy=(1.0, 2.0)):
    msg = TargetObservation()
    msg.source, msg.detected, msg.map_valid = source, detected, detected
    msg.target_position.point.x, msg.target_position.point.y = xy
    return msg


def test_출처_이름은_공백과_빈_이름과_중복을_버린다():
    assert parse_sources(['webcam1', ' webcam2 ', '', 'webcam1']) == ['webcam1', 'webcam2']
    assert parse_sources(['']) == []     # 파라미터 선언 기본값은 "웹캠 없음"이다


def test_control_yaml은_Lv2에_웹캠_하나_Lv3부터_5까지_두_개를_적고_Boo_카메라만_직접_출처로_둔다():
    path = Path(__file__).resolve().parents[1] / 'config' / 'control.yaml'
    params = yaml.safe_load(path.read_text())['/**']['boo_controller']['ros__parameters']
    assert params['accepted_sources'] == ['boo_camera']
    assert 'level1' not in params
    assert params['level2']['webcam_sources'] == ['webcam2']
    for n in (3, 4, 5):
        assert params[f'level{n}']['webcam_sources'] == ['webcam1', 'webcam2']


def test_레벨에_따라_허용_웹캠이_바뀐다():
    node, logs = level_node()
    for level, expected in ((2, ['webcam2']), (3, ['webcam1', 'webcam2']), (1, []), (5, ['webcam1', 'webcam2'])):
        node._apply_level(level)
        assert node._webcam_sources == expected
    # 레벨 변경 log(레벨마다 순찰 경로 줄 + 게이지·속도 줄)의 마지막 줄에 허용 웹캠이 함께 남는다
    assert 'webcam1, webcam2' in logs[-1]
    assert any(line.startswith('레벨 1:') and '허용 웹캠: 없음' in line for line in logs)


def test_레벨_0은_허용_웹캠을_바꾸지_않는다():
    node, _ = level_node()
    node._apply_level(3)
    node._apply_level(0)
    assert node._webcam_sources == ['webcam1', 'webcam2']


def test_레벨을_모르는_동안에는_웹캠_관측을_보관하지_않는다():
    node, logs = level_node()
    node._on_webcam_obs(webcam('webcam2'))
    assert node._webcam_obs == {} and len(logs) == 1


def test_Lv2는_webcam2만_보관하고_webcam1은_출처당_한_번만_알리고_버린다():
    node, logs = level_node()
    node._apply_level(2)
    del logs[:]
    for _ in range(3):
        node._on_webcam_obs(webcam('webcam1'))
    node._on_webcam_obs(webcam('webcam2'))
    assert list(node._webcam_obs) == ['webcam2']
    assert len(logs) == 1 and "'webcam1'" in logs[0]


def test_웹캠은_출처별로_따로_보관되고_서로_또는_Boo_카메라_칸을_덮어쓰지_않는다():
    node, _ = level_node()
    node._apply_level(3)
    boo = webcam('boo_camera')
    node._obs, node._obs_rx = boo, 'rx'
    node._on_webcam_obs(webcam('webcam1', xy=(1.0, 1.0)))
    node._on_webcam_obs(webcam('webcam2', detected=False))     # 한 웹캠의 미탐지가 다른 웹캠의 감지를 지우지 않는다
    assert node._webcam_obs['webcam1'][0].detected and not node._webcam_obs['webcam2'][0].detected
    node._on_webcam_obs(webcam('webcam1', xy=(3.0, 4.0)))      # 같은 출처는 최신 1건만 남는다
    assert node._webcam_obs['webcam1'][0].target_position.point.x == 3.0
    assert node._obs is boo and node._obs_rx == 'rx'


def test_레벨이_바뀌면_이전_레벨의_웹캠_관측과_무시_알림을_버린다():
    node, logs = level_node()
    node._apply_level(3)
    node._on_webcam_obs(webcam('webcam1'))
    node._apply_level(2)
    assert node._webcam_obs == {}
    del logs[:]
    node._on_webcam_obs(webcam('webcam1'))                     # Lv2에서는 webcam1이 무시되고 다시 알린다
    assert node._webcam_obs == {} and len(logs) == 1


def test_새_라운드는_보관한_웹캠_관측을_버리되_레벨의_허용_목록은_유지한다():
    node, _ = level_node()
    node._cap = SimpleNamespace(reset=lambda: None)
    node._apply_level(3)
    node._on_webcam_obs(webcam('webcam2'))
    node._reset_for_new_round('round-b')
    assert node._webcam_obs == {} and node._webcam_sources == ['webcam1', 'webcam2']
