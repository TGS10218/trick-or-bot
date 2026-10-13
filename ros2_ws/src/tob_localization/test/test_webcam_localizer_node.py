"""Test coordinate-only localization using synthetic geometry and real ROS messages."""

from pathlib import Path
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
        'map_frame': 'map', 'map_units': 'm', 'plane': 'parallel_to_ground',
        'target_plane_height_m': 0.35, 'map_position_reference': 'base_link',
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


@pytest.mark.parametrize('height', [0.35, 1])
@pytest.mark.parametrize('camera', ['webcam1', 'webcam2'])
def test_elevated_plane_keeps_the_calibrated_xy_transform(tmp_path, height, camera):
    """Treat height as calibration metadata without adding a second XY correction."""
    data = calibration()
    entry = data['cameras'].pop('webcam1')
    entry.update(camera_id=camera, source=camera, camera_frame_id=f'{camera}_camera_frame',
                 plane='parallel_to_ground', target_plane_height_m=height,
                 map_position_reference='base_link', bbox_anchor='bottom_center')
    data['cameras'][camera] = entry
    path = tmp_path / 'elevated.yaml'
    path.write_text(yaml.safe_dump(data))
    loaded = module._load_calibration(path, camera)
    projected = loaded[4] @ [100, 84, 1]
    assert projected[:2] / projected[2] == pytest.approx([1, 0.52])


@pytest.mark.parametrize('field,value', [
    ('target_plane_height_m', None), ('target_plane_height_m', False),
    ('target_plane_height_m', '0.35'), ('target_plane_height_m', 0),
    ('target_plane_height_m', -0.35), ('target_plane_height_m', float('nan')),
    ('target_plane_height_m', float('inf')), ('map_position_reference', None),
    ('map_position_reference', 'camera'), ('map_position_reference', 1),
])
def test_elevated_plane_rejects_incompatible_metadata(tmp_path, field, value):
    """Reject missing, invalid or unsupported elevated-plane geometry."""
    data = calibration()
    entry = data['cameras']['webcam1']
    entry.update(plane='parallel_to_ground', target_plane_height_m=0.35,
                 map_position_reference='base_link')
    entry[field] = value
    path = tmp_path / 'invalid_elevated.yaml'
    path.write_text(yaml.safe_dump(data))
    with pytest.raises(ValueError):
        module._load_calibration(path, 'webcam1')


def test_elevated_plane_requires_an_explicit_height(tmp_path):
    """Do not silently interpret missing elevated-plane height as ground."""
    data = calibration()
    data['cameras']['webcam1'].update(
        plane='parallel_to_ground', map_position_reference='base_link')
    data['cameras']['webcam1'].pop('target_plane_height_m')
    path = tmp_path / 'missing_height.yaml'
    path.write_text(yaml.safe_dump(data))
    with pytest.raises(ValueError):
        module._load_calibration(path, 'webcam1')


def test_incompatible_ground_plane_is_rejected(tmp_path):
    """Require the same elevated-plane schema for every selected camera."""
    data = calibration()
    data['cameras']['webcam1'].update(plane='ground', target_plane_height_m=0)
    path = tmp_path / 'ground_height.yaml'
    path.write_text(yaml.safe_dump(data))
    with pytest.raises(ValueError):
        module._load_calibration(path, 'webcam1')


def test_webcam2_measured_holdouts_through_bottom_center_callback(record_property):
    """Reproduce T1-T4 XY and errors using the unchanged observation contract."""
    path = Path(__file__).resolve().parents[1] / 'config/camera_mapping.yaml'
    entry = yaml.safe_load(path.read_text())['cameras']['webcam2']
    rclpy.init(args=[], domain_id=178)
    node = None
    try:
        node = module.WebcamLocalizerNode(
            namespace='/tob/webcam2', use_global_arguments=False,
            parameter_overrides=[Parameter(k, value=v) for k, v in {
                'camera_id': 'webcam2', 'calibration_file': str(path),
                'detection_timeout_s': 1.0,
            }.items()])
        node._publisher = Mock()
        errors = []
        for point in entry['correspondences']:
            if point['role'] != 'validation':
                continue
            u, v = point['image_uv_px']
            message = TargetObservation(source='webcam2', detected=True, confidence=0.9)
            message.header.stamp = node.get_clock().now().to_msg()
            message.header.frame_id = 'webcam2_camera_frame'
            message.bbox_center_x = u / 640
            message.bbox_height = 0.004
            message.bbox_width = 0.01
            message.bbox_center_y = v / 480 - message.bbox_height / 2
            node._publisher.publish.reset_mock()
            node._detection_callback(message)
            node._publisher.publish.assert_called_once()
            output = node._publisher.publish.call_args.args[0]
            xy = [output.target_position.point.x, output.target_position.point.y]
            assert output.detected and output.map_valid and output.source == 'webcam2'
            assert output.header == message.header
            assert output.target_position.header.stamp == message.header.stamp
            assert output.target_position.header.frame_id == 'map'
            assert output.target_position.point.z == output.distance_m == 0
            for field in ('confidence', 'bbox_center_x', 'bbox_center_y',
                          'bbox_width', 'bbox_height'):
                assert getattr(output, field) == getattr(message, field)
            assert xy == pytest.approx(point['estimated_map_xy_m'], abs=1e-6)
            error = float(np.linalg.norm(np.array(xy) - point['map_xy_m']))
            assert error == pytest.approx(point['error_m'], abs=1e-6)
            errors.append(error)
            record_property('input', message)
            record_property('output', output)
            record_property('holdout', {'id': point['id'], 'error_m': error})
        assert len(errors) == 4
        assert np.sqrt(np.mean(np.square(errors))) == pytest.approx(
            entry['validation']['statistics']['rmse_m'], abs=1e-6)
    finally:
        if node is not None:
            node.destroy_node()
        rclpy.shutdown()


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


def invalid_calibrations():
    """Enumerate schema and numeric variants using independent invalid files."""
    variants = []

    def add(case_id, transform):
        data = calibration()
        transform(data)
        variants.append(pytest.param(data, id=case_id))

    for label, value in [('missing', None), ('version', 2), ('bool', True)]:
        add('C01-schema-' + label, lambda d, v=value: d.update(schema_version=v))
    add('C01-cameras-list', lambda d: d.update(cameras=[]))
    for value in (None, []):
        variants.append(pytest.param(value, id='C01-root-' + str(value)))
    add('C02-entry-list', lambda d: d['cameras'].update(webcam1=[]))
    add('C02-key-mismatch', lambda d: d['cameras']['webcam1'].update(camera_id='other'))
    for field in ('source', 'camera_frame_id'):
        for label, value in [('missing', None), ('empty', ''), ('number', 1)]:
            add('C03-' + field + '-' + label,
                lambda d, f=field, v=value: d['cameras']['webcam1'].update({f: v}))
    for field, value in [('map_frame', 'odom'), ('map_units', 'px'), ('plane', 'wall'),
                         ('transform_direction', 'map_to_pixels')]:
        add('C04-' + field, lambda d, f=field, v=value: d['cameras']['webcam1'].update({f: v}))
    for field in ('crop', 'resize', 'flip', 'undistort'):
        for label, value in [('true', True), ('missing', None), ('zero', 0)]:
            add('C05-' + field + '-' + label,
                lambda d, f=field, v=value: d['cameras']['webcam1']['image_processing']
                .update({f: v}))
    for field in ('width', 'height'):
        for label, value in [('zero', 0), ('negative', -1), ('bool', True), ('float', 120.0)]:
            add('C06-' + field + '-' + label,
                lambda d, f=field, v=value: d['cameras']['webcam1']['image_size'].update({f: v}))
    add('C06-missing-size', lambda d: d['cameras']['webcam1'].pop('image_size'))
    for label, value in [
        ('shape', [[1, 0], [0, 1]]), ('ragged', [[1], [0, 1], [0, 0, 1]]),
        ('string', [['x', 0, 0], [0, 1, 0], [0, 0, 1]]),
        ('bool', [[True, 0, 0], [0, 1, 0], [0, 0, 1]]),
        ('nan', [[float('nan'), 0, 0], [0, 1, 0], [0, 0, 1]]),
        ('inf', [[float('inf'), 0, 0], [0, 1, 0], [0, 0, 1]]),
    ]:
        add('C07-' + label, lambda d, v=value: d['cameras']['webcam1'].update(homography=v))
    for label, value in [('zero', [[0, 0, 0]] * 3),
                         ('singular', [[1, 0, 0], [0, 1, 0], [1, 1, 0]])]:
        add('C08-' + label, lambda d, v=value: d['cameras']['webcam1'].update(homography=v))
    for label, value in [
        ('short', [[0, 0], [100, 100]]), ('duplicate', [[0, 0], [100, 0], [100, 0]]),
        ('bounds', [[0, 0], [200, 0], [0, 100]]),
        ('negative', [[-1, 0], [100, 0], [0, 100]]),
        ('nan', [[0, 0], [float('nan'), 0], [0, 100]]),
        ('shape', [[0], [100], [100]]),
    ]:
        add('C10-' + label,
            lambda d, v=value: d['cameras']['webcam1'].update(valid_image_polygon_px=v))
    for label, value in [
        ('collinear', [[0, 0], [50, 50], [100, 100]]),
        ('concave', [[0, 0], [100, 0], [50, 20], [100, 100], [0, 100]]),
        ('crossed', [[0, 0], [100, 100], [100, 0], [0, 100]]),
    ]:
        add('C11-' + label,
            lambda d, v=value: d['cameras']['webcam1'].update(valid_image_polygon_px=v))
    add('C12-anchor', lambda d: d['cameras']['webcam1'].update(bbox_anchor='center'))
    for field, value in [('target_plane_height_m', None),
                         ('target_plane_height_m', float('nan')),
                         ('map_position_reference', 'camera')]:
        add('C04-elevated-' + field + '-' + str(value),
            lambda d, f=field, v=value: d['cameras']['webcam1'].update({
                'plane': 'parallel_to_ground', 'target_plane_height_m': 0.35,
                'map_position_reference': 'base_link', f: v}))
    return variants


@pytest.mark.parametrize('data', invalid_calibrations())
def test_C01_C02_C03_C04_C05_C06_C07_C08_C10_C11_C12_file_variants(
    tmp_path, data, record_property,
):
    """Reject each invalid calibration independently and preserve its evidence."""
    path = tmp_path / 'invalid.yaml'
    content = yaml.safe_dump(data)
    path.write_text(content)
    record_property('calibration_yaml', content)
    with pytest.raises((ValueError, TypeError)):
        module._load_calibration(path, 'webcam1')


@pytest.mark.parametrize('anchor', [None, 'bottom_center'])
@pytest.mark.parametrize('scale', [1.0, -1.0, 1e200])
@pytest.mark.parametrize('reverse', [False, True])
def test_C09_C11_C12_C13_valid_file_variants(tmp_path, anchor, scale, reverse, record_property):
    """Accept legacy metadata and equivalent matrix/polygon representations."""
    data = calibration()
    entry = data['cameras']['webcam1']
    entry.update(bbox_anchor=anchor, map_reference=None,
                 validation={'status': 'not_provided', 'statistics': None})
    entry['homography'] = (np.array(entry['homography']) * scale).tolist()
    if reverse:
        entry['valid_image_polygon_px'].reverse()
    path = tmp_path / 'valid.yaml'
    path.write_text(yaml.safe_dump(data))
    record_property('calibration_yaml', path.read_text())
    matrix = module._load_calibration(path, 'webcam1')[4]
    q = matrix @ [100, 84, 1]
    assert q[:2] / q[2] == pytest.approx([1, 0.52])


@pytest.mark.parametrize('overrides', [
    {'camera_id': ' '}, {'calibration_file': ''}, {'detection_timeout_s': -1.0},
    {'detection_timeout_s': float('nan')}, {'detection_timeout_s': float('inf')},
    {'detection_timeout_s': 1e-10}, {'future_tolerance_s': float('nan')},
    {'future_tolerance_s': float('inf')},
])
def test_S02_S03_S04_S05_bad_parameters(session, overrides, record_property):
    """Reject remaining parameter variants before connecting data topics."""
    node, _, _ = session
    params = {'camera_id': 'webcam1',
              'calibration_file': node.get_parameter('calibration_file').value,
              'detection_timeout_s': 1.0}
    params.update(overrides)
    record_property('parameter_overrides', str(overrides))
    with pytest.raises(ValueError):
        module.WebcamLocalizerNode(use_global_arguments=False, parameter_overrides=[
            Parameter(k, value=v) for k, v in params.items()])


@pytest.mark.parametrize('name,value', [
    ('camera_id', 'webcam2'), ('calibration_file', '/other.yaml'),
    ('detection_timeout_s', 2.0), ('future_tolerance_s', 0.1),
])
def test_S09_readonly_rejects_changes_and_keeps_processing(session, name, value):
    """Each declared parameter rejects runtime changes without breaking capture."""
    node, timeline, _ = session
    result = node.set_parameters([Parameter(name, value=value)])[0]
    assert not result.successful
    node._detection_callback(detection(timeline.now))
    assert node._publisher.publish.call_args.args[0].map_valid


def test_S03_invalid_yaml_and_E06_cleanup(session, tmp_path, monkeypatch):
    """Propagate parse failures while destroying the partially created ROS node."""
    path = tmp_path / 'syntax.yaml'
    path.write_text('cameras: [')
    destroyed = []
    original = module.WebcamLocalizerNode.destroy_node

    def destroy(node):
        destroyed.append(node)
        return original(node)

    monkeypatch.setattr(module.WebcamLocalizerNode, 'destroy_node', destroy)
    with pytest.raises(yaml.YAMLError):
        module.WebcamLocalizerNode(use_global_arguments=False, parameter_overrides=[
            Parameter('camera_id', value='webcam1'),
            Parameter('calibration_file', value=str(path)),
            Parameter('detection_timeout_s', value=1.0)])
    assert len(destroyed) == 1
