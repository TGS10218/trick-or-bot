"""Verify USB acquisition contracts with real ROS messages and mocked hardware."""

# USB 캡처·GPU 추론을 모킹하여 탐지/미탐지, 오류·만료 처리와 장치 해제를 검증한다.
# 실제 ROS 메시지·격리된 DDS 통신으로 namespace별 출력과 설치 YAML 적용도 확인한다.
# 테스트별 호출 횟수·좌표 오차 등의 수치는 record_property로 JUnit 기록에 남긴다.

from importlib import import_module
import time
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import cv2
import numpy as np
import pytest
import rclpy
from rclpy.executors import SingleThreadedExecutor
from rclpy.node import Node
from rclpy.parameter import Parameter
from sensor_msgs.msg import CompressedImage
from tob_interfaces.msg import TargetObservation


@pytest.fixture
def webcam_graph(monkeypatch):
    """Keep all hardware fake and all ROS traffic on an isolated domain."""
    monkeypatch.setenv('ROS_AUTOMATIC_DISCOVERY_RANGE', 'LOCALHOST')
    module = import_module('tob_perception.webcam_detector_node')
    rclpy.init(args=[], domain_id=174)
    graphs = []

    def create(debug=False, overrides=None, namespace=None, startup=None, settings_path=None):
        capture = Mock()
        capture.isOpened.return_value = True
        capture.set.return_value = True
        capture.get.return_value = 30.0
        capture.getBackendName.return_value = 'V4L2'
        pixels = np.full((120, 200, 3), (20, 50, 90), np.uint8)
        capture.read.return_value = (True, pixels)
        if startup is not None:
            capture.read.return_value = startup
        inference = Mock()
        inference.confidence_threshold = 0.5
        inference._model = SimpleNamespace(names={0: 'pumpkin'})
        inference.detect.return_value = []
        loader = Mock(return_value=inference)
        opener = Mock(return_value=capture)
        monkeypatch.setattr(module, 'Detector', loader)
        monkeypatch.setattr(module.cv2, 'VideoCapture', opener)
        params = {
            'camera_device': '/dev/video-test',
            'camera_frame_id': 'test_camera_frame',
            'image_width': 200,
            'image_height': 120,
            'capture_rate_hz': 10.0,
            'image_timeout_s': 2.0,
            'model_path': 'models/web_cam.pt',
            'target_class_id': 0,
            'source': 'webcam-test',
        }
        params.update(overrides or {})
        if settings_path is not None:
            for key in ('source', 'camera_frame_id', 'model_path'):
                params.pop(key)
        graph = SimpleNamespace(capture=capture, loader=loader, opener=opener)
        create.last_graph = graph
        graphs.append(graph)
        node = module.WebcamDetectorNode(
            debug=debug, namespace=namespace or '/webcam_test_' + uuid4().hex,
            use_global_arguments=False,
            cli_args=(['--ros-args', '--params-file', str(settings_path)]
                      if settings_path is not None else None),
            parameter_overrides=[Parameter(k, value=v) for k, v in params.items()],
        )
        graph.node = node
        graph.module = module
        graph.inference = inference
        graph.pixels = pixels
        node._timer.cancel()
        graph.ros_publisher = node._publisher
        graph.ros_debug_publisher = node._debug_publisher
        node._publisher = Mock()
        if debug:
            node._debug_publisher = Mock()
        return graph

    yield create
    for graph in graphs:
        if hasattr(graph, 'node'):
            graph.node.destroy_node()
    if rclpy.ok():
        rclpy.shutdown()


def detection(bbox=(20, 30, 80, 90), confidence=0.9, class_id=0):
    """Represent the detector boundary without executing GPU inference."""
    return SimpleNamespace(bbox=bbox, confidence=confidence, class_id=class_id)


def test_capture_preserves_bgr_and_publishes_matching_debug(webcam_graph, record_property):
    """Pass original BGR pixels to inference and annotate the same observation."""
    graph = webcam_graph(debug=True)
    graph.inference.detect.return_value = [detection(confidence=0.7), detection()]
    graph.node._capture_callback()
    message = graph.node._publisher.publish.call_args.args[0]
    assert message.detected and not message.map_valid
    assert message.header.frame_id == 'test_camera_frame'
    assert message.header.stamp.sec > 0
    assert message.source == 'webcam-test'
    assert message.confidence == pytest.approx(0.9)
    assert (message.bbox_center_x, message.bbox_center_y,
            message.bbox_width, message.bbox_height) == pytest.approx((0.25, 0.5, 0.3, 0.5))
    assert message.target_position == TargetObservation().target_position
    assert message.distance_m == 0.0
    assert graph.inference.detect.call_args.args[0] is graph.pixels
    assert np.array_equal(graph.pixels[60, 20], [20, 50, 90])
    debug = graph.node._debug_publisher.publish.call_args.args[0]
    assert debug.header == message.header
    assert debug.format == 'bgr8; jpeg compressed bgr8'
    decoded = cv2.imdecode(np.frombuffer(debug.data, np.uint8), cv2.IMREAD_COLOR)
    assert decoded.shape == graph.pixels.shape
    blue, green, red = decoded[60, 20].astype(int)
    assert green > blue + 60 and green > red + 60
    assert graph.capture.read.call_count == 2  # Startup probe was not published.
    graph.opener.assert_called_once_with('/dev/video-test', cv2.CAP_V4L2)
    actual = (message.bbox_center_x, message.bbox_center_y,
              message.bbox_width, message.bbox_height)
    expected = (0.25, 0.5, 0.3, 0.5)
    record_property('bbox_max_absolute_error', max(abs(a - b) for a, b in zip(actual, expected)))
    record_property('confidence_absolute_error', abs(message.confidence - 0.9))
    record_property('capture_read_calls_including_probe', graph.capture.read.call_count)
    record_property('detection_publish_calls', graph.node._publisher.publish.call_count)
    record_property('debug_publish_calls', graph.node._debug_publisher.publish.call_count)
    record_property('jpeg_bytes', len(debug.data))
    record_property('decoded_width_px', decoded.shape[1])
    record_property('decoded_height_px', decoded.shape[0])
    record_property('box_green_channel_margin', int(min(green - blue, green - red)))
    record_property('header_matches', int(debug.header == message.header))


def test_absence_clears_fields_and_debug_off_skips_encoding(
    webcam_graph, monkeypatch, record_property,
):
    """Do not retain a target or perform JPEG work when debug is disabled."""
    graph = webcam_graph()
    encoder = Mock(side_effect=AssertionError('Debug encoder must not run'))
    monkeypatch.setattr(graph.module.cv2, 'imencode', encoder)
    graph.inference.detect.side_effect = [[detection()], []]
    graph.node._capture_callback()
    graph.node._capture_callback()
    message = graph.node._publisher.publish.call_args.args[0]
    assert not message.detected and not message.map_valid
    assert (message.confidence, message.bbox_center_x, message.bbox_center_y,
            message.bbox_width, message.bbox_height, message.distance_m) == (0,) * 6
    assert graph.node._publisher.publish.call_count == 2
    assert graph.node._debug_publisher is None
    encoder.assert_not_called()
    record_property('detection_publish_calls', graph.node._publisher.publish.call_count)
    record_property('debug_encode_calls', encoder.call_count)
    record_property('zeroed_detection_fields', 6)


@pytest.mark.parametrize('failure', ['false', 'empty', 'exception', 'closed', 'size'])
def test_device_fault_cancels_timer_and_never_republishes(
    failure, webcam_graph, record_property,
):
    """Stop acquisition on device errors and release it on destruction."""
    graph = webcam_graph(debug=True)
    if failure == 'false':
        graph.capture.read.return_value = (False, None)
    elif failure == 'empty':
        graph.capture.read.return_value = (True, np.empty((0, 0, 3), np.uint8))
    elif failure == 'exception':
        graph.capture.read.side_effect = RuntimeError('USB unplugged')
    elif failure == 'closed':
        graph.capture.isOpened.return_value = False
    else:
        graph.capture.read.return_value = (True, np.zeros((100, 200, 3), np.uint8))
    graph.node._capture_callback()
    assert graph.node.capture_fault
    assert graph.node._timer.is_canceled()
    reads = graph.capture.read.call_count
    graph.node._capture_callback()
    assert graph.capture.read.call_count == reads
    graph.node._publisher.publish.assert_not_called()
    graph.node._debug_publisher.publish.assert_not_called()
    graph.node.destroy_node()
    graph.capture.release.assert_called_once()
    record_property('detection_publish_calls', graph.node._publisher.publish.call_count)
    record_property('debug_publish_calls', graph.node._debug_publisher.publish.call_count)
    record_property('additional_reads_after_fault', graph.capture.read.call_count - reads)
    record_property('release_calls', graph.capture.release.call_count)
    del graph.node  # Avoid repeating ROS destruction in fixture cleanup.


@pytest.mark.parametrize('failure', ['array', 'inference', 'bbox', 'outside', 'class'])
def test_frame_error_does_not_become_absence_and_next_frame_recovers(failure, webcam_graph):
    """Skip processing errors while allowing a later valid frame to publish."""
    graph = webcam_graph(debug=True)
    if failure == 'array':
        graph.capture.read.return_value = (True, np.zeros((120, 200), np.uint8))
    elif failure == 'inference':
        graph.inference.detect.side_effect = RuntimeError('Inference failed')
    else:
        bad = {
            'bbox': detection(bbox=(80, 30, 20, 90)),
            'outside': detection(bbox=(220, 30, 260, 90)),
            'class': detection(class_id=1),
        }[failure]
        graph.inference.detect.return_value = [bad]
    graph.node._capture_callback()
    assert not graph.node.capture_fault
    graph.node._publisher.publish.assert_not_called()
    graph.node._debug_publisher.publish.assert_not_called()
    graph.capture.read.return_value = (True, graph.pixels)
    graph.inference.detect.side_effect = None
    graph.inference.detect.return_value = []
    graph.node._capture_callback()
    assert graph.node._publisher.publish.call_count == 1
    assert not graph.node._publisher.publish.call_args.args[0].detected


def test_debug_failure_keeps_detection(webcam_graph, monkeypatch):
    """Keep the detection when JPEG encoding fails independently."""
    graph = webcam_graph(debug=True)
    monkeypatch.setattr(graph.module.cv2, 'imencode', Mock(return_value=(False, None)))
    graph.node._capture_callback()
    graph.node._publisher.publish.assert_called_once()
    graph.node._debug_publisher.publish.assert_not_called()
    assert not graph.node.capture_fault


@pytest.mark.parametrize('moment', ['read', 'inference', 'debug'])
def test_processing_expiration_at_each_boundary(
    moment, webcam_graph, monkeypatch, record_property,
):
    """Respect read, inference and JPEG latency without refreshing the stamp."""
    graph = webcam_graph(debug=True)
    mono = Mock(return_value=0)
    monkeypatch.setattr(graph.module, 'monotonic_ns', mono)

    def expire_read():
        mono.return_value = 3_000_000_000
        return True, graph.pixels

    def expire_inference(frame):
        mono.return_value = 3_000_000_000
        return []

    encoder = cv2.imencode

    def expire_debug(*args):
        mono.return_value = 3_000_000_000
        return encoder(*args)

    if moment == 'read':
        graph.capture.read.side_effect = expire_read
    elif moment == 'inference':
        graph.inference.detect.side_effect = expire_inference
    else:
        monkeypatch.setattr(graph.module.cv2, 'imencode', expire_debug)
    graph.node._capture_callback()
    assert graph.node._publisher.publish.call_count == (1 if moment == 'debug' else 0)
    graph.node._debug_publisher.publish.assert_not_called()
    record_property('timeout_s', graph.node._timeout_ns / 1e9)
    record_property('injected_elapsed_s', 3.0)
    record_property('detection_publish_calls', graph.node._publisher.publish.call_count)
    record_property('debug_publish_calls', graph.node._debug_publisher.publish.call_count)


def test_clock_rewind_drops_frame_and_recovers(webcam_graph, monkeypatch):
    """Discard a read across a clock rewind and accept the next time interval."""
    graph = webcam_graph()
    now = Mock(side_effect=[
        10_000_000_000, 9_000_000_000,
        9_500_000_000, 9_600_000_000, 9_700_000_000,
    ])
    clock = SimpleNamespace(now=lambda: SimpleNamespace(nanoseconds=now()))
    monkeypatch.setattr(graph.node, 'get_clock', lambda: clock)
    graph.node._capture_callback()
    graph.node._publisher.publish.assert_not_called()
    graph.node._capture_callback()
    graph.node._publisher.publish.assert_called_once()


@pytest.mark.parametrize('overrides', [
    {'camera_device': ''}, {'camera_device': 'http://camera'},
    {'image_width': 0}, {'capture_rate_hz': 0.0}, {'image_timeout_s': -1.0},
    {'target_class_id': -1}, {'source': ''}, {'use_sim_time': True},
])
def test_required_configuration_is_rejected_before_capture(overrides, webcam_graph):
    """Reject missing hardware settings before attempting to open a camera."""
    with pytest.raises(ValueError):
        webcam_graph(overrides=overrides)
    webcam_graph.last_graph.opener.assert_not_called()


def test_startup_bad_resolution_releases_camera(webcam_graph):
    """Release the opened device if the first frame has a different size."""
    with pytest.raises(ValueError, match='resolution'):
        webcam_graph(startup=(True, np.zeros((60, 100, 3), np.uint8)))
    webcam_graph.last_graph.capture.release.assert_called_once()


def test_startup_read_failure_releases_camera(webcam_graph):
    """Release the opened device if its startup read fails."""
    with pytest.raises(RuntimeError, match='startup read'):
        webcam_graph(startup=(False, None))
    webcam_graph.last_graph.capture.release.assert_called_once()


@pytest.mark.parametrize('camera', [1, 2])
def test_installed_yaml_matches_namespaced_node(camera, webcam_graph, package_environment):
    """Apply installed settings by exact node name and resolve the webcam model."""
    graph = webcam_graph(namespace=f'/tob/webcam{camera}',
                         settings_path=package_environment / 'config/detectors.yaml')
    assert graph.node._source == f'webcam{camera}'
    assert graph.node._camera_frame == f'webcam{camera}_camera_frame'
    assert graph.ros_publisher.topic_name == (
        f'/tob/webcam{camera}/perception/pumpkin_detection')
    assert graph.loader.call_args.kwargs['model_path'] == str(
        package_environment / 'models/web_cam.pt')


@pytest.mark.parametrize('fault', [False, True])
def test_main_cli_and_fault_exit_cleanup(fault, monkeypatch):
    """Distinguish normal interruption from capture faults and always clean up."""
    module = import_module('tob_perception.webcam_detector_node')
    node = SimpleNamespace(capture_fault=False, destroy_node=Mock())
    constructor = Mock(return_value=node)
    monkeypatch.setattr(module, 'WebcamDetectorNode', constructor)
    init, shutdown = Mock(), Mock()
    monkeypatch.setattr(module.rclpy, 'init', init)
    monkeypatch.setattr(module.rclpy, 'shutdown', shutdown)
    monkeypatch.setattr(module.rclpy, 'ok', lambda: True)

    def spin_once(target):
        if fault:
            target.capture_fault = True
        else:
            raise KeyboardInterrupt()

    monkeypatch.setattr(module.rclpy, 'spin_once', spin_once)
    args = ['--debug', '--ros-args', '-r', '__ns:=/tob/webcam1']
    if fault:
        with pytest.raises(SystemExit) as error:
            module.main(args)
        assert error.value.code == 1
    else:
        module.main(args)
    constructor.assert_called_once_with(debug=True)
    init.assert_called_once_with(args=['webcam_detector_node', *args])
    node.destroy_node.assert_called_once()
    shutdown.assert_called_once()


def test_two_namespaces_deliver_real_ros_outputs(webcam_graph, record_property):
    """Deliver two isolated detection streams and one JPEG through DDS."""
    root = '/usb_test_' + uuid4().hex
    first = webcam_graph(debug=True, namespace=root + '/webcam1',
                         overrides={'source': 'webcam1', 'camera_device': '/dev/video-test1'})
    second = webcam_graph(namespace=root + '/webcam2',
                          overrides={'source': 'webcam2', 'camera_device': '/dev/video-test2'})
    peer = Node('usb_output_peer', use_global_arguments=False)
    executor = SingleThreadedExecutor()
    observations, images = [], []
    subscriptions = []
    try:
        for graph in (first, second):
            graph.node._publisher = graph.ros_publisher
            executor.add_node(graph.node)
            subscriptions.append(peer.create_subscription(
                TargetObservation, graph.ros_publisher.topic_name, observations.append, 1))
            assert not graph.node.get_subscriptions_info_by_topic(root + '/image')
        first.node._debug_publisher = first.ros_debug_publisher
        subscriptions.append(peer.create_subscription(
            CompressedImage, first.ros_debug_publisher.topic_name, images.append, 1))
        executor.add_node(peer)
        deadline = time.monotonic() + 5.0
        while not all(sub.get_publisher_count() for sub in subscriptions):
            executor.spin_once(timeout_sec=0.02)
            assert time.monotonic() < deadline
        delivery_start = time.perf_counter()
        first.node._capture_callback()
        second.node._capture_callback()
        while len(observations) < 2 or len(images) < 1:
            executor.spin_once(timeout_sec=0.02)
            assert time.monotonic() < deadline
        assert {message.source for message in observations} == {'webcam1', 'webcam2'}
        assert first.ros_publisher.topic_name == root + '/webcam1/perception/pumpkin_detection'
        assert second.ros_publisher.topic_name == root + '/webcam2/perception/pumpkin_detection'
        assert first.ros_debug_publisher.topic_name == root + '/webcam1/debug/image/compressed'
        assert images[0].header == next(m.header for m in observations if m.source == 'webcam1')
        record_property('mock_frame_to_dds_completion_ms',
                        (time.perf_counter() - delivery_start) * 1000)
        record_property('received_detection_messages', len(observations))
        record_property('received_debug_messages', len(images))
        record_property('distinct_sources', len({message.source for message in observations}))
        record_property('dds_deadline_s', 5.0)
    finally:
        executor.shutdown()
        peer.destroy_node()
