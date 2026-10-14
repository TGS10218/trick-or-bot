# RosBridge 콜백이 GameState·BooState의 망토 상태와 관측 신선도를 화면 메시지로 넘기는지 검사.

"""Real message callbacks without constructing a ROS node or any camera."""
from types import SimpleNamespace

import pytest

pytest.importorskip('rclpy')
from builtin_interfaces.msg import Time
from tob_interfaces.msg import GameState, BooState, TargetObservation
from backend.app.bridge.ros_bridge import RosBridge


def stamp(seconds):
    ns = round(seconds * 1e9)
    return Time(sec=ns // 10**9, nanosec=ns % 10**9)


def bridge_fixture():
    bridge = object.__new__(RosBridge)
    bridge._game_state = bridge._boo_state = bridge._boo_det = None
    bridge._detection_after_ns = 0
    bridge.clock = SimpleNamespace(nanoseconds=10_000_000_000)
    bridge._node = SimpleNamespace(get_clock=lambda: SimpleNamespace(now=lambda: bridge.clock))
    return bridge


def state_packet(bridge, seconds, *, cloaked=False, round_id='test-round'):
    bridge.clock.nanoseconds = round(seconds * 1e9)
    msg = GameState(stamp=stamp(seconds), round_id=round_id, phase=GameState.RUNNING,
                    level=4, pumpkin_cloaked=cloaked, cloak_blocks_webcams=True,
                    cloak_remaining_s=5. if cloaked else 0.)
    bridge._on_game_state(msg)
    return msg


def detection(bridge, seconds, *, original=None, source='boo_camera', detected=True):
    bridge.clock.nanoseconds = round(seconds * 1e9)
    msg = TargetObservation(source=source, detected=detected, map_valid=True,
                            bbox_center_x=.5, bbox_center_y=.5, bbox_width=.2, bbox_height=.2)
    msg.header.stamp = stamp(seconds if original is None else original)
    bridge._on_boo_detection(msg)


def test_ros_hud_filters_direct_cloak_and_requires_fresh_stamp_not_receipt_only():
    bridge = bridge_fixture()
    state_packet(bridge, 10)
    detection(bridge, 10.1)
    assert bridge.boo_detection() is not None
    state_packet(bridge, 10.2, cloaked=True)
    assert bridge.boo_detection() is None
    detection(bridge, 10.3)
    assert bridge.boo_detection() is None
    state_packet(bridge, 15.2)
    detection(bridge, 15.3, original=15.1)
    assert bridge.boo_detection() is None
    detection(bridge, 15.4)
    assert bridge.boo_detection() is not None
    # 웹캠 출처 id는 ROS 웹캠 출처와 같은 webcam1/webcam2다(2026-10-14, 옛 webcam-2-1 → webcam2).
    detection(bridge, 15.45, source='webcam2', detected=False)
    assert bridge.boo_detection() is not None  # Another source cannot erase direct input.
    state_packet(bridge, 16, round_id='next-round')
    detection(bridge, 16.1, original=15.9)
    assert bridge.boo_detection() is None
    detection(bridge, 16.2)
    assert bridge.boo_detection() is not None


def test_ros_cloak_state_and_remaining_are_forwarded_once_without_new_timer():
    bridge = bridge_fixture()
    msg = state_packet(bridge, 10, cloaked=True)
    msg.cloak_remaining_s = 2.25
    bridge._on_game_state(msg)
    snapshot = bridge.game_state()
    assert snapshot['interactions_linked']
    assert snapshot['pumpkin_cloaked'] and snapshot['cloak_blocks_webcams']
    assert snapshot['cloak_remaining_s'] == 2.25
    assert bridge.game_state() == snapshot


def test_ros_boo_hud_does_not_replay_old_chase_after_cloak_or_round_change():
    bridge = bridge_fixture()
    state_packet(bridge, 10)
    msg = BooState(round_id='test-round', behavior=BooState.CHASE, suspicion=1.)
    msg.header.stamp = stamp(10.1)
    bridge._on_boo_state(msg)
    assert bridge.boo_state(True)['bs'] == 'chase'
    state_packet(bridge, 10.2, cloaked=True)
    msg.header.stamp = stamp(10.3)
    bridge._on_boo_state(msg)
    assert bridge.boo_state(True) is None
    state_packet(bridge, 15.2)
    msg.header.stamp = stamp(15.1)
    bridge._on_boo_state(msg)
    assert bridge.boo_state(True) is None
    msg.header.stamp = stamp(15.3)
    bridge._on_boo_state(msg)
    assert bridge.boo_state(True)['bs'] == 'chase'
    state_packet(bridge, 16, round_id='next-round')
    msg.header.stamp = stamp(16.1)
    bridge._on_boo_state(msg)
    assert bridge.boo_state(True) is None
