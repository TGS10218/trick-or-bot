"""Exercise the real bridge callbacks/subscription wiring using a node stub."""
# 웹캠 존 id는 ROS 웹캠 출처와 같은 webcam1/webcam2다(2026-10-14 레벨 YAML 변경).
# 옛 id: webcam-3-2(오른쪽 아래) → webcam1, webcam-2-1(왼쪽 중간) → webcam2.
from copy import deepcopy
from types import SimpleNamespace

import pytest

pytest.importorskip('rclpy')
pytest.importorskip('tob_interfaces')
from builtin_interfaces.msg import Time
from tob_interfaces.msg import GameState, TargetObservation
from rclpy.qos import ReliabilityPolicy, DurabilityPolicy

from backend.app.bridge import ros_bridge
from backend.test.test_webcam_observations import CONFIG


def stamp(seconds):
    sec, nano = divmod(round(seconds * 1e9), 10**9)
    return Time(sec=sec, nanosec=nano)


@pytest.fixture
def bridge(monkeypatch):
    bridge = object.__new__(ros_bridge.RosBridge)
    bridge._game_state = bridge._boo_state = bridge._boo_det = None
    bridge._detection_after_ns = 0
    bridge._map_frame = 'map'
    bridge.clock = SimpleNamespace(nanoseconds=10_000_000_000)
    subscriptions = []
    def subscribe(kind, topic, callback, qos):
        subscriptions.append(SimpleNamespace(kind=kind, topic=topic, callback=callback, qos=qos))
        return subscriptions[-1]
    bridge._node = SimpleNamespace(
        get_clock=lambda: SimpleNamespace(now=lambda: bridge.clock), create_subscription=subscribe)
    monkeypatch.setattr(ros_bridge, 'ROBOT', {'webcam_ui': deepcopy(CONFIG)})
    bridge._setup_webcam_observations()
    bridge._webcam_cache._monotonic = lambda: 100.
    # The injected test monotonic epoch differs from setup's real clock.
    bridge._webcam_cache._last_mono = None
    return bridge


def state(bridge, seconds, *, phase=GameState.RUNNING, cloaked=False,
          blocks=True, level=5, round_id='round-a'):
    bridge.clock.nanoseconds = round(seconds * 1e9)
    bridge._on_game_state(GameState(
        stamp=stamp(seconds), round_id=round_id, level=level, phase=phase,
        pumpkin_cloaked=cloaked, cloak_blocks_webcams=blocks))


def receive(bridge, seconds, *, index=0, detected=True, original=None):
    bridge.clock.nanoseconds = round(seconds * 1e9)
    source = f'webcam{index + 1}'
    msg = TargetObservation(source=source, detected=detected, map_valid=False)
    msg.header.frame_id = f'{source}_camera_frame'
    msg.header.stamp = stamp(seconds if original is None else original)
    bridge._webcam_subscriptions[index].callback(msg)


def test_only_explicit_raw_detection_topics_subscribed_with_compatible_qos(bridge):
    subscriptions = bridge._webcam_subscriptions
    assert [sub.topic for sub in subscriptions] == [entry['topic'] for entry in CONFIG['cameras']]
    assert all(sub.kind is TargetObservation for sub in subscriptions)
    assert all(sub.qos.reliability == ReliabilityPolicy.BEST_EFFORT
               and sub.qos.durability == DurabilityPolicy.VOLATILE
               and sub.qos.depth == 1 for sub in subscriptions)
    state(bridge, 10.1)
    receive(bridge, 10.2, index=0)
    assert bridge.webcam_observations()['webcam1']['detected']
    assert not bridge.webcam_observations()['webcam2']['detected']
    receive(bridge, 10.21, index=1)
    receive(bridge, 10.22, index=0, detected=False)
    assert not bridge.webcam_observations()['webcam1']['detected']
    assert bridge.webcam_observations()['webcam2']['detected']
    assert bridge._boo_det is None  # fixed-camera callbacks never write Boo's cache


@pytest.mark.parametrize('boundary', ['pause', 'round', 'level', 'cloak'])
def test_callback_boundary_requires_fresh_capture_even_between_game_ticks(bridge, boundary):
    state(bridge, 10.1)
    receive(bridge, 10.2)
    assert bridge.webcam_observations()['webcam1']['detected']
    if boundary == 'pause':
        state(bridge, 10.3, phase=GameState.PAUSED)
        receive(bridge, 10.31)
        assert not bridge.webcam_observations()['webcam1']['detected']
        state(bridge, 10.4)
    elif boundary == 'cloak':
        state(bridge, 10.3, cloaked=True)
        receive(bridge, 10.31)
        assert bridge._webcam_cache.snapshot()['webcam1']['detected']  # raw remains independent
        assert not bridge.webcam_observations()['webcam1']['detected']
        state(bridge, 10.4)
    elif boundary == 'round':
        state(bridge, 10.4, round_id='round-b')
    else:
        state(bridge, 10.4, level=4)
    receive(bridge, 10.41, original=10.39)
    assert not bridge.webcam_observations()['webcam1']['detected']
    receive(bridge, 10.42)
    assert bridge.webcam_observations()['webcam1']['detected']


def test_cloak_only_suppresses_when_authoritative_policy_blocks_webcams(bridge):
    state(bridge, 10.1, cloaked=True, blocks=False)
    receive(bridge, 10.2)
    assert bridge.webcam_observations()['webcam1']['detected']
    # Effective suppression transition alone, without cloak bit changing.
    state(bridge, 10.3, cloaked=True, blocks=True)
    receive(bridge, 10.31)
    assert not bridge.webcam_observations()['webcam1']['detected']
    state(bridge, 10.4, cloaked=True, blocks=False)
    assert not bridge.webcam_observations()['webcam1']['detected']
    receive(bridge, 10.5)
    assert bridge.webcam_observations()['webcam1']['detected']


def test_absent_config_adds_no_subscriptions(bridge, monkeypatch):
    monkeypatch.setattr(ros_bridge, 'ROBOT', {})
    bridge._setup_webcam_observations()
    assert bridge._webcam_subscriptions == []
    assert bridge.webcam_observations() == {}
