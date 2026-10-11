"""Verify pose history selection and observation validity independently."""

import time
from types import SimpleNamespace
from unittest.mock import MagicMock

from geometry_msgs.msg import PoseStamped

import pytest

import rclpy
from rclpy.executors import SingleThreadedExecutor
from rclpy.node import Node
from rclpy.time import Time

from tob_interfaces.msg import TargetObservation

from tob_localization import target_localizer_node as module


def pose(seconds, x=0.0, y=0.0, frame='map'):
    """Create a timestamped position in the chosen frame."""
    result = PoseStamped()
    result.header.stamp = Time(nanoseconds=round(seconds * 1e9)).to_msg()
    result.header.frame_id = frame
    result.pose.position.x = float(x)
    result.pose.position.y = float(y)
    result.pose.orientation.w = 1.0
    return result


def detection(seconds=10.0, detected=True):
    """Create visual evidence with deliberately invalid incoming map fields."""
    result = TargetObservation()
    result.header.stamp = Time(nanoseconds=round(seconds * 1e9)).to_msg()
    result.header.frame_id = 'camera'
    result.source = 'boo_camera'
    result.detected = detected
    result.confidence = 0.9
    result.bbox_width = 0.2
    result.map_valid = True
    result.distance_m = 999.0
    result.target_position.point.x = 999.0
    return result


@pytest.fixture
def session(monkeypatch):
    """Use real ROS types with deterministic source and monotonic clocks."""
    rclpy.init(args=[])
    node = module.TargetLocalizerNode()
    node._publisher = MagicMock()
    timeline = SimpleNamespace(now=10_000_000_000, receipt=1_000_000_000)
    clock = SimpleNamespace(now=lambda: Time(nanoseconds=timeline.now))
    monkeypatch.setattr(node, 'get_clock', lambda: clock)
    monkeypatch.setattr(module, 'monotonic_ns', lambda: timeline.receipt)
    yield node, timeline
    node.destroy_node()
    rclpy.shutdown()


def seed(node, boo_time=10.0, pumpkin_time=10.0):
    """Provide positions with a known 3-4-5 planar distance."""
    node._pose_callback('boo', pose(boo_time))
    node._pose_callback('pumpkin', pose(pumpkin_time, 3.0, 4.0))


def test_success_preserves_both_timestamp_contracts(session):
    """Join positions while preserving RGB and chosen pose sample headers."""
    node, _ = session
    seed(node, 9.9, 9.8)
    message = detection()
    node._detection_callback(message)
    output = node._publisher.publish.call_args.args[0]
    assert output.detected and output.map_valid
    assert output.header == message.header
    assert output.source == message.source
    assert output.bbox_width == message.bbox_width
    assert output.target_position.header == pose(9.8).header
    assert output.target_position.point.x == 3.0
    assert output.target_position.point.y == 4.0
    assert output.distance_m == 5.0
    assert message.distance_m == 999.0


def test_absence_and_pose_updates_do_not_reuse_observation(session):
    """Clear prior positions on absence and publish only on detections."""
    node, _ = session
    seed(node)
    node._publisher.publish.assert_not_called()
    node._detection_callback(detection())
    node._detection_callback(detection(10.01, detected=False))
    output = node._publisher.publish.call_args.args[0]
    assert not output.detected and not output.map_valid
    assert output.distance_m == output.target_position.point.x == 0.0
    assert output.confidence == output.bbox_width == 0.0
    node._pose_callback('pumpkin', pose(10.02, 8.0, 9.0))
    assert node._publisher.publish.call_count == 2


@pytest.mark.parametrize('failure', [
    'missing', 'frame', 'nan', 'expired', 'future', 'delta', 'pair', 'receipt',
])
def test_invalid_location_keeps_detection_but_clears_map(session, failure):
    """Separate successful visual evidence from invalid position evidence."""
    node, timeline = session
    seed(node)
    if failure == 'missing':
        node._poses['pumpkin'].clear()
    elif failure == 'receipt':
        timeline.receipt += 2_000_000_000
    else:
        message = pose(10.0, 3.0, 4.0)
        if failure == 'frame':
            message.header.frame_id = 'other_map'
        elif failure == 'nan':
            message.pose.position.x = float('nan')
        elif failure == 'expired':
            message = pose(8.0)
        elif failure == 'future':
            message = pose(11.0)
        elif failure == 'delta':
            message = pose(9.4)
        else:
            message = pose(9.6)
        node._poses['pumpkin'].clear()
        node._pose_callback('pumpkin', message)
    node._detection_callback(detection())
    output = node._publisher.publish.call_args.args[0]
    assert output.detected and not output.map_valid
    assert output.distance_m == output.target_position.point.x == 0.0


def test_selection_uses_nearest_time_and_prefers_past_on_tie(session):
    """Select by original timestamp even when arrivals are out of order."""
    node, _ = session
    node._pose_callback('boo', pose(10.1, 50.0))
    node._pose_callback('boo', pose(9.9))
    node._pose_callback('pumpkin', pose(9.95, 3.0, 4.0))
    node._detection_callback(detection())
    assert node._publisher.publish.call_args.args[0].distance_m == 5.0


def test_old_future_duplicate_detections_are_not_published(session):
    """Reject expired, future, duplicate, and reordered observations."""
    node, _ = session
    node._detection_callback(detection(8.0))
    node._detection_callback(detection(11.0))
    node._publisher.publish.assert_not_called()
    node._detection_callback(detection())
    node._detection_callback(detection())
    node._detection_callback(detection(9.9))
    assert node._publisher.publish.call_count == 1


def test_buffer_limits_and_duplicate_receipt_are_bounded(session):
    """Bound memory and do not refresh receipt age for repeated stamps."""
    node, timeline = session
    for index in range(110):
        node._pose_callback('boo', pose(9.8 + index * 0.001))
    assert len(node._poses['boo']) == 100
    original = node._poses['boo'][-1]
    timeline.receipt += 500_000_000
    node._pose_callback('boo', original[2])
    assert node._poses['boo'][-1][1] == original[1]
    timeline.now += 6_000_000_000
    timeline.receipt += 6_000_000_000
    node._pose_callback('boo', pose(16.0))
    assert len(node._poses['boo']) == 1


def test_clock_reset_clears_both_histories_and_detection_order(session):
    """Permit a new time epoch without retaining positions from the old one."""
    node, timeline = session
    seed(node)
    node._detection_callback(detection())
    timeline.now = 9_000_000_000
    node._detection_callback(detection(9.0))
    assert not node._publisher.publish.call_args.args[0].map_valid
    assert all(not buffer for buffer in node._poses.values())
    seed(node, 9.0, 9.0)
    node._detection_callback(detection(9.01))
    assert node._publisher.publish.call_args.args[0].map_valid


def test_real_ros_inputs_and_final_observation_delivery():
    """Deliver all three input topics and serialize the final map observation."""
    rclpy.init(args=[])
    node = module.TargetLocalizerNode()
    peer = Node('localizer_test_peer')
    executor = SingleThreadedExecutor()
    executor.add_node(node)
    executor.add_node(peer)
    outputs = []
    try:
        qos = node._publisher.qos_profile
        boo = peer.create_publisher(PoseStamped, '/tob/boo/pose', qos)
        pumpkin = peer.create_publisher(PoseStamped, '/tob/pumpkin/pose', qos)
        evidence = peer.create_publisher(
            TargetObservation, '/tob/perception/pumpkin_detection', qos
        )
        subscription = peer.create_subscription(
            TargetObservation, '/tob/target/observation', outputs.append, qos
        )
        assert subscription

        def wait_until(condition):
            deadline = time.monotonic() + 5
            while not condition() and time.monotonic() < deadline:
                executor.spin_once(timeout_sec=0.01)
            assert condition()

        wait_until(lambda: all(p.get_subscription_count() for p in (
            boo, pumpkin, evidence, node._publisher
        )))
        stamp = peer.get_clock().now().nanoseconds
        boo_pose = pose(10.0)
        pumpkin_pose = pose(10.0, 3.0, 4.0)
        for message in (boo_pose, pumpkin_pose):
            message.header.stamp = Time(nanoseconds=stamp).to_msg()
        boo.publish(boo_pose)
        pumpkin.publish(pumpkin_pose)
        wait_until(lambda: all(node._poses.values()))
        assert not outputs
        message = detection()
        message.header.stamp = Time(nanoseconds=stamp).to_msg()
        evidence.publish(message)
        wait_until(lambda: bool(outputs))
        assert outputs[0].map_valid and outputs[0].detected
        assert outputs[0].distance_m == 5.0
        assert outputs[0].header == message.header
        assert outputs[0].target_position.header == pumpkin_pose.header
    finally:
        executor.shutdown()
        node.destroy_node()
        peer.destroy_node()
        rclpy.shutdown()
