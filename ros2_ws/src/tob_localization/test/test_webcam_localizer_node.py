"""Test coordinate-only localization using synthetic geometry and real ROS messages."""

import time
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest
import rclpy
from rclpy.executors import SingleThreadedExecutor
from rclpy.node import Node
from rclpy.parameter import Parameter
from rclpy.time import Time
from tob_interfaces.msg import TargetObservation
from tob_localization import webcam_localizer_node as module
import yaml


def calibration():
    """Provide known image-to-map geometry without real camera measurements."""
    return {'schema_version': 1, 'cameras': {'webcam1': {
        'camera_id': 'webcam1', 'source': 'webcam1', 'camera_frame_id': 'webcam1_camera_frame',
        'map_frame': 'map', 'map_units': 'm', 'plane': 'ground',
        'transform_direction': 'image_pixels_to_map_metres',
        'image_processing': dict.fromkeys(('crop', 'resize', 'flip', 'undistort'), False),
        'image_size': {'width': 200, 'height': 120}, 'bbox_anchor': None,
        'homography': [[0.02, 0, -1], [0, 0.03, -2], [0, 0, 1]],
        'valid_image_polygon_px': [[0, 0], [199, 0], [199, 119], [0, 119]],
    }}}


def detection(stamp=10_000_000_000, detected=True):
    """Build normalized visual evidence whose bottom center is (100,84)."""
    message = TargetObservation(source='webcam1', detected=detected)
    message.header.stamp = Time(nanoseconds=stamp).to_msg()
    message.header.frame_id = 'webcam1_camera_frame'
    if detected:
        message.confidence = 0.9
        message.bbox_center_x = message.bbox_center_y = 0.5
        message.bbox_width, message.bbox_height = 0.2, 0.4
    return message


@pytest.fixture
def session(tmp_path, monkeypatch):
    """Run a real node with a temporary calibration and controlled clocks."""
    rclpy.init(args=[], domain_id=178)
    path = tmp_path / 'camera_mapping.yaml'
    path.write_text(yaml.safe_dump(calibration()))
    node = module.WebcamLocalizerNode(
        namespace='/tob/webcam1', use_global_arguments=False,
        parameter_overrides=[Parameter(k, value=v) for k, v in {
            'camera_id': 'webcam1', 'calibration_file': str(path),
            'detection_timeout_s': 1.0,
        }.items()])
    timeline = SimpleNamespace(now=10_000_000_000, mono=100_000_000_000)
    monkeypatch.setattr(node, 'get_clock', lambda: SimpleNamespace(
        now=lambda: Time(nanoseconds=timeline.now)))
    monkeypatch.setattr(module, 'monotonic_ns', lambda: timeline.mono)
    publisher = node._publisher
    node._publisher = Mock()
    yield node, timeline, publisher
    node.destroy_node()
    rclpy.shutdown()


def test_bottom_center_map_header_and_absence(session):
    """Use bbox bottom rather than center and clear all prior map fields."""
    node, timeline, _ = session
    evidence = detection()
    evidence.distance_m = 99.0  # Input map fields are not copied.
    node._detection_callback(evidence)
    output = node._publisher.publish.call_args.args[0]
    assert output.map_valid and output.detected
    assert output.header == evidence.header
    assert output.target_position.header.frame_id == 'map'
    assert output.target_position.header.stamp == evidence.header.stamp
    assert output.target_position.point.x == pytest.approx(1.0)
    assert output.target_position.point.y == pytest.approx(0.52, abs=1e-6)
    assert output.target_position.point.z == output.distance_m == 0
    timeline.now += 1
    node._detection_callback(detection(timeline.now, detected=False))
    output = node._publisher.publish.call_args.args[0]
    assert not output.map_valid and not output.detected
    assert output.target_position == TargetObservation().target_position
    assert output.confidence == output.bbox_width == 0


@pytest.mark.parametrize('failure', ['outside', 'clipped', 'denominator'])
def test_valid_detection_with_unusable_map_publishes_invalid(session, failure):
    """Preserve visual evidence but never invent a map coordinate."""
    node, _, _ = session
    message = detection()
    if failure == 'outside':
        node._polygon = np.array([[[0, 0]], [[40, 0]], [[40, 40]], [[0, 40]]], np.float32)
    elif failure == 'clipped':
        message.bbox_center_y, message.bbox_height = 0.75, 0.5
    else:
        node._matrix = np.array([[1, 0, 0], [0, 1, 0], [0.01, 0, -1]])
    node._detection_callback(message)
    output = node._publisher.publish.call_args.args[0]
    assert output.detected and not output.map_valid
    assert output.target_position == TargetObservation().target_position


@pytest.mark.parametrize('field,value', [
    ('confidence', float('nan')), ('bbox_width', 0.0), ('bbox_height', float('inf')),
    ('bbox_center_x', 1.0), ('source', 'webcam2'), ('map_valid', True),
])
def test_bad_input_does_not_publish_or_poison_order(session, field, value):
    """Reject malformed input without blocking a corrected observation."""
    node, _, _ = session
    message = detection()
    setattr(message, field, value)
    node._detection_callback(message)
    node._publisher.publish.assert_not_called()
    node._detection_callback(detection())
    node._publisher.publish.assert_called_once()


def test_time_rejection_rewind_and_recovery(session):
    """Drop expired/future/duplicate stamps and discard the rewind frame."""
    node, timeline, _ = session
    for stamp in (8_000_000_000, 11_000_000_000):
        node._detection_callback(detection(stamp))
    node._publisher.publish.assert_not_called()
    node._detection_callback(detection())
    node._detection_callback(detection())
    node._detection_callback(detection(9_900_000_000))
    assert node._publisher.publish.call_count == 1
    timeline.now = 9_000_000_000
    node._detection_callback(detection(timeline.now))
    assert node._publisher.publish.call_count == 1
    node._detection_callback(detection(timeline.now))
    assert node._publisher.publish.call_count == 2


def test_expiration_during_calculation(session, monkeypatch):
    """Do not publish if coordinate calculation overruns the processing budget."""
    node, timeline, _ = session
    original = node._bbox_to_map

    def slow(message):
        point = original(message)
        timeline.mono += 2_000_000_000
        return point

    monkeypatch.setattr(node, '_bbox_to_map', slow)
    node._detection_callback(detection())
    node._publisher.publish.assert_not_called()


def test_clock_parameter_is_fixed(session):
    """Keep hardware observations on the real system clock during execution."""
    node, _, _ = session
    result = node.set_parameters([Parameter('use_sim_time', value=True)])[0]
    assert not result.successful
    assert not node.get_parameter('use_sim_time').value
    assert node.describe_parameter('camera_id').read_only


@pytest.mark.parametrize('field,value', [
    ('map_frame', 'odom'), ('map_units', 'px'), ('bbox_anchor', 'center'),
    ('homography', [[0, 0, 0]] * 3), ('homography', [[True, 0, 0]] * 3),
    ('homography', [[1, 0], [0, 1]]),
    ('valid_image_polygon_px', [[0, 0], [100, 100], [100, 0], [0, 100]]),
    ('valid_image_polygon_px', [[0, 0], [200, 0], [0, 100]]),
    ('valid_image_polygon_px', [[0, 0], [100, 0], [100, 0]]),
    ('image_size', {'width': 0, 'height': 120}),
    ('image_processing', {'crop': True}),
])
def test_incompatible_calibration_rejected(tmp_path, field, value):
    """Fail before running when stored geometry cannot describe this input."""
    data = calibration()
    data['cameras']['webcam1'][field] = value
    path = tmp_path / 'bad.yaml'
    path.write_text(yaml.safe_dump(data))
    with pytest.raises(ValueError):
        module._load_calibration(path, 'webcam1')


def test_homography_scale_does_not_change_result(tmp_path):
    """Normalize equivalent matrices without changing projective coordinates."""
    data = calibration()
    path = tmp_path / 'scaled.yaml'
    data['cameras']['webcam1']['homography'] = (
        np.asarray(data['cameras']['webcam1']['homography']) * 1e200).tolist()
    path.write_text(yaml.safe_dump(data))
    matrix = module._load_calibration(path, 'webcam1')[4]
    q = matrix @ [100, 84, 1]
    assert q[:2] / q[2] == pytest.approx([1, 0.52])


def test_real_detection_to_map_delivery(session):
    """Serialize a namespace input through DDS to the common output topic."""
    node, timeline, publisher = session
    node._publisher = publisher
    peer = Node('webcam_localization_peer', use_global_arguments=False)
    executor = SingleThreadedExecutor()
    executor.add_node(node)
    executor.add_node(peer)
    outputs = []
    evidence = peer.create_publisher(
        TargetObservation, '/tob/webcam1/perception/pumpkin_detection', publisher.qos_profile)
    subscription = peer.create_subscription(
        TargetObservation, '/tob/target/webcam_observation', outputs.append, publisher.qos_profile)
    try:
        deadline = time.monotonic() + 5
        while not evidence.get_subscription_count() or not subscription.get_publisher_count():
            executor.spin_once(timeout_sec=0.01)
            assert time.monotonic() < deadline
        evidence.publish(detection(timeline.now))
        while not outputs:
            executor.spin_once(timeout_sec=0.01)
            assert time.monotonic() < deadline
        assert outputs[0].map_valid and outputs[0].source == 'webcam1'
        assert outputs[0].target_position.point.y == pytest.approx(0.52, abs=1e-6)
        assert outputs[0].distance_m == 0
        assert len(list(node.subscriptions)) == 1
    finally:
        executor.shutdown()
        peer.destroy_node()


def test_polygon_boundary_is_accepted_without_clipping(session):
    """Accept a representative pixel exactly on a valid-region boundary."""
    node, _, _ = session
    node._polygon = np.array([[[0, 0]], [[199, 0]], [[199, 60]], [[0, 60]]], np.float32)
    message = detection()
    message.bbox_center_y, message.bbox_height = 0.25, 0.5
    node._detection_callback(message)
    output = node._publisher.publish.call_args.args[0]
    assert output.map_valid
    assert output.target_position.point.y == pytest.approx(-0.2)


def test_future_tolerance_is_explicitly_bounded(session):
    """Accept only configured clock skew while retaining the original stamp."""
    node, timeline, _ = session
    node._future_ns = 50_000_000
    accepted = detection(timeline.now + 40_000_000)
    node._detection_callback(accepted)
    assert node._publisher.publish.call_args.args[0].header == accepted.header
    node._detection_callback(detection(timeline.now + 60_000_000))
    assert node._publisher.publish.call_count == 1


@pytest.mark.parametrize('overrides', [
    {'camera_id': ''}, {'camera_id': 'unknown'}, {'calibration_file': '/missing-camera.yaml'},
    {'detection_timeout_s': 0.0}, {'future_tolerance_s': -1.0}, {'use_sim_time': True},
])
def test_startup_failure_does_not_leave_a_node(session, overrides):
    """Clean up partial initialization when required settings are invalid."""
    existing, _, _ = session
    params = {
        'camera_id': 'webcam1',
        'calibration_file': existing.get_parameter('calibration_file').value,
        'detection_timeout_s': 1.0,
    }
    params.update(overrides)
    with pytest.raises((ValueError, OSError)):
        module.WebcamLocalizerNode(use_global_arguments=False, parameter_overrides=[
            Parameter(k, value=v) for k, v in params.items()])
