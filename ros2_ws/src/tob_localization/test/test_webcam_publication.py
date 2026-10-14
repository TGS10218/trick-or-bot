"""Validate each webcam publication contract with mocked pub/sub boundaries."""

from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest
from rclpy.time import Time
from tob_interfaces.msg import TargetObservation

from tob_localization import webcam_localizer_node as module


@pytest.fixture
def pubsub(monkeypatch):
    """Execute production callbacks without hardware, a ROS node or DDS."""
    node = object.__new__(module.WebcamLocalizerNode)
    timeline = SimpleNamespace(ros=10_000_000_000, mono=100_000_000_000)
    node.get_clock = lambda: SimpleNamespace(now=lambda: Time(nanoseconds=timeline.ros))
    node.get_logger = Mock(return_value=Mock())
    node._source, node._camera_frame = 'webcam1', 'webcam1_camera_frame'
    node._width, node._height = 200, 120
    node._matrix = np.array([[0.02, 0, -1], [0, 0.03, -2], [0, 0, 1]], float)
    node._polygon = np.array([[[0, 0]], [[199, 0]], [[199, 119]], [[0, 119]]], np.float32)
    node._timeout_ns, node._future_ns = 1_000_000_000, 0
    node._last_clock_ns = node._last_detection_ns = None
    subscriber = Mock()
    node._publisher = Mock()
    # Simulate delivery of an independent message, not shared mutable publisher state.
    node._publisher.publish.side_effect = lambda message: subscriber(deepcopy(message))
    monkeypatch.setattr(module, 'monotonic_ns', lambda: timeline.mono)
    return node, timeline, subscriber


def evidence(stamp=10_000_000_000):
    """Create detector-stage evidence with a known bottom-center map coordinate."""
    message = TargetObservation(source='webcam1', detected=True, confidence=0.9)
    message.header.stamp = Time(nanoseconds=stamp).to_msg()
    message.header.frame_id = 'webcam1_camera_frame'
    message.bbox_center_x = message.bbox_center_y = 0.5
    message.bbox_width, message.bbox_height = 0.2, 0.4
    return message


@pytest.mark.parametrize('case', ['detected', 'absent', 'outside', 'clipped', 'unstable'])
def test_published_fields_for_each_result(pubsub, case):
    """Check complete subscriber-visible fields, including fresh invalid defaults."""
    node, timeline, subscriber = pubsub
    node._detection_callback(evidence())
    previous = subscriber.call_args.args[0]
    assert previous.map_valid
    node._publisher.publish.reset_mock()
    subscriber.reset_mock()
    timeline.ros += 1
    message = evidence(timeline.ros)
    if case == 'absent':
        message = TargetObservation(source=node._source)
        message.header = deepcopy(evidence(timeline.ros).header)
    elif case == 'outside':
        node._polygon = np.array([[[0, 0]], [[40, 0]], [[40, 40]], [[0, 40]]], np.float32)
    elif case == 'clipped':
        message.bbox_center_y, message.bbox_height = 0.75, 0.5
    elif case == 'unstable':
        node._matrix = np.array([[1, 0, 0], [0, 1, 0], [0.01, 0, -1]], float)
    original = deepcopy(message)
    node._detection_callback(message)
    node._publisher.publish.assert_called_once()
    subscriber.assert_called_once()
    output = subscriber.call_args.args[0]
    assert isinstance(output, TargetObservation)
    assert output is not previous and message == original
    assert output.header == message.header and output.source == message.source
    assert output.detected == message.detected
    for field in ('confidence', 'bbox_center_x', 'bbox_center_y', 'bbox_width', 'bbox_height'):
        assert getattr(output, field) == getattr(message, field)
    assert output.distance_m == 0.0  # Unprovided on the webcam topic, never a range.
    assert output.map_valid == (case == 'detected')
    if output.map_valid:
        assert output.target_position.header.frame_id == 'map'
        assert output.target_position.header.stamp == message.header.stamp
        point = output.target_position.point
        assert (point.x, point.y, point.z) == pytest.approx((1, 0.52, 0), abs=1e-6)
    else:
        assert output.target_position == TargetObservation().target_position


@pytest.mark.parametrize('case', [
    'source', 'frame', 'map_input', 'bad_bbox', 'bad_absence', 'old', 'future',
    'duplicate', 'reordered', 'malformed_stamp', 'rewind',
])
def test_invalid_input_never_reaches_subscriber(pubsub, case):
    """Distinguish dropped inputs from normal absent or unmappable observations."""
    node, timeline, subscriber = pubsub
    message = evidence()
    if case == 'source':
        message.source = 'webcam2'
    elif case == 'frame':
        message.header.frame_id = 'other_frame'
    elif case == 'map_input':
        message.map_valid = True
    elif case == 'bad_bbox':
        message.bbox_width = float('nan')
    elif case == 'bad_absence':
        message.detected = False
    elif case == 'old':
        message.header.stamp = Time(nanoseconds=8_000_000_000).to_msg()
    elif case == 'future':
        message.header.stamp = Time(nanoseconds=11_000_000_000).to_msg()
    elif case == 'malformed_stamp':
        message.header.stamp.nanosec = 1_000_000_000
    elif case in ('duplicate', 'reordered'):
        node._last_detection_ns = timeline.ros + (1 if case == 'reordered' else 0)
    else:
        node._last_clock_ns = timeline.ros + 1
    node._detection_callback(message)
    node._publisher.publish.assert_not_called()
    subscriber.assert_not_called()


@pytest.mark.parametrize('clock', ['ros', 'mono'])
def test_processing_expiration_drops_output(pubsub, monkeypatch, clock):
    """Reject a message that becomes stale while its coordinates are calculated."""
    node, timeline, subscriber = pubsub
    transform = node._bbox_to_map

    def delayed(message):
        point = transform(message)
        setattr(timeline, clock, getattr(timeline, clock) + 2_000_000_000)
        return point

    monkeypatch.setattr(node, '_bbox_to_map', delayed)
    node._detection_callback(evidence())
    node._publisher.publish.assert_not_called()
    subscriber.assert_not_called()


def test_publish_failure_is_not_retried_and_next_observation_recovers(pubsub):
    """Keep failed delivery from triggering replays or blocking later frames."""
    node, timeline, subscriber = pubsub
    delivery = node._publisher.publish.side_effect
    node._publisher.publish.side_effect = RuntimeError('publisher unavailable')
    node._detection_callback(evidence())
    node._publisher.publish.assert_called_once()
    subscriber.assert_not_called()
    node.get_logger.return_value.error.assert_called_once()
    node._publisher.publish.side_effect = delivery
    timeline.ros += 1
    node._detection_callback(evidence(timeline.ros))
    assert node._publisher.publish.call_count == 2
    subscriber.assert_called_once()
    assert subscriber.call_args.args[0].map_valid
