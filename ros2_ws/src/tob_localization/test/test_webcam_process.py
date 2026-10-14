"""Publish test inputs to actual installed localizer processes and record outputs."""

from copy import deepcopy
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from types import SimpleNamespace

from conftest import json_value
import numpy as np
import pytest
from rcl_interfaces.srv import SetParameters
import rclpy
from rclpy.node import Node
from rclpy.parameter import Parameter
from rclpy.qos import DurabilityPolicy, HistoryPolicy, QoSProfile, ReliabilityPolicy
from rosidl_runtime_py.convert import message_to_ordereddict
from test_webcam_localizer_node import calibration, invalid_calibrations
from tob_interfaces.msg import TargetObservation
import yaml


def stop_process(process):
    """Terminate only our own session, including children of ros2 launch wrappers."""
    if process.poll() is None:
        os.killpg(process.pid, signal.SIGINT)
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait(timeout=2)
    return process.returncode


def launch(path, camera, namespace, log, extra=()):
    """Execute the installed console script with installed Python modules."""
    prefix = Path(os.environ['TOB_WEBCAM_INSTALL_PREFIX'])
    env = dict(os.environ)
    source = str(Path(__file__).resolve().parents[1])
    paths = [p for p in env.get('PYTHONPATH', '').split(os.pathsep) if p and p != source]
    site = prefix / f'lib/python{sys.version_info.major}.{sys.version_info.minor}/site-packages'
    env['PYTHONPATH'] = os.pathsep.join([str(site), *paths])
    env['AMENT_PREFIX_PATH'] = os.pathsep.join([str(prefix), env.get('AMENT_PREFIX_PATH', '')])
    args = [sys.executable, str(prefix / 'lib/tob_localization/webcam_localizer_node'),
            '--ros-args', '-r', '__ns:=' + namespace, '-p', 'camera_id:=' + camera,
            '-p', 'calibration_file:=' + str(path), '-p', 'detection_timeout_s:=0.5', *extra]
    process = subprocess.Popen(args, stdout=log, stderr=subprocess.STDOUT,
                               env=env, start_new_session=True)
    directory = env.get('TOB_WEBCAM_RECORD_DIR')
    if directory:
        stat = Path(f'/proc/{process.pid}/stat')
        start_ticks = stat.read_text().split(') ', 1)[1].split()[19] if stat.exists() else None
        with (Path(directory) / 'launched_processes.jsonl').open('a') as stream:
            stream.write(json.dumps({'pid': process.pid, 'start_ticks': start_ticks,
                                     'command': args}) + '\n')
    return process


def spin_until(peer, condition, timeout=5):
    """Observe discovery/results until a condition or monotonic deadline."""
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, 'Discovery or response timed out'
        rclpy.spin_once(peer, timeout_sec=0.02)


def observe(peer, seconds=1.0):
    """Wait the full observation interval, including unexpected extra messages."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        rclpy.spin_once(peer, timeout_sec=min(0.02, max(0, deadline - time.monotonic())))


@pytest.fixture(scope='module')
def process_graph(request, tmp_path_factory):
    """Launch synthetic cameras in a private domain; never open USB or GPU."""
    if not request.config.getoption('--webcam-process'):
        pytest.skip('Use the recording runner for installed-process tests')
    directory = Path(request.config.getoption('--webcam-record-dir') or
                     tmp_path_factory.mktemp('webcam-process'))
    directory.mkdir(parents=True, exist_ok=True)
    data = calibration()
    data['cameras']['webcam1']['valid_image_polygon_px'] = [
        [10, 10], [190, 10], [190, 110], [10, 110]]
    second = deepcopy(data['cameras']['webcam1'])
    second.update(camera_id='webcam2', source='webcam2', camera_frame_id='webcam2_camera_frame')
    data['cameras']['webcam2'] = second
    path = directory / 'synthetic_calibration.yaml'
    path.write_text(yaml.safe_dump(data))
    log = (directory / 'node.log').open('a', buffering=1)
    rclpy.init(args=[], domain_id=int(os.environ.get('ROS_DOMAIN_ID', '183')))
    peer = Node('webcam_test_sender_receiver', use_global_arguments=False)
    qos = QoSProfile(depth=20, reliability=ReliabilityPolicy.RELIABLE,
                     durability=DurabilityPolicy.VOLATILE, history=HistoryPolicy.KEEP_LAST)
    outputs, receipts = [], []

    def receive(msg):
        outputs.append(msg)
        receipts.append({'ros_ns': peer.get_clock().now().nanoseconds,
                         'mono_ns': time.monotonic_ns()})

    subscription = peer.create_subscription(
        TargetObservation, '/tob/target/webcam_observation', receive, qos)
    first = launch(path, 'webcam1', '/test/webcam1', log)
    publisher = peer.create_publisher(
        TargetObservation, '/test/webcam1/perception/pumpkin_detection', qos)
    graph = SimpleNamespace(peer=peer, outputs=outputs, receipts=receipts, pub=publisher,
                            sub=subscription,
                            processes=[first], log=log, directory=directory, path=path)
    try:
        spin_until(peer, lambda: publisher.get_subscription_count() == 1
                   and subscription.get_publisher_count() == 1)
        assert first.poll() is None
        yield graph
    finally:
        stops = [{'pid': p.pid, 'exit_code': stop_process(p)} for p in graph.processes]
        (directory / 'process_cleanup.json').write_text(json.dumps(stops, indent=2))
        peer.destroy_node()
        rclpy.shutdown()
        log.close()


def message(peer, source='webcam1'):
    """Generate fresh detector evidence for a known affine calibration."""
    result = TargetObservation(source=source, detected=True, confidence=0.9)
    result.header.stamp = peer.get_clock().now().to_msg()
    result.header.frame_id = source + '_camera_frame'
    result.bbox_center_x = result.bbox_center_y = 0.5
    result.bbox_width, result.bbox_height = 0.2, 0.4
    return result


def check_output(input_message, output, expected):
    """Assert all wire fields, not only map_valid or receipt of any message."""
    assert output.header == input_message.header and output.source == input_message.source
    assert output.detected == input_message.detected
    assert output.map_valid == (expected == 'V')
    for field in ('confidence', 'bbox_center_x', 'bbox_center_y', 'bbox_width', 'bbox_height'):
        assert getattr(output, field) == float(np.float32(getattr(input_message, field)))
    assert output.distance_m == 0
    if expected == 'V':
        position = output.target_position
        assert position.header.frame_id == 'map'
        assert position.header.stamp == input_message.header.stamp
        assert (position.point.x, position.point.y, position.point.z) == pytest.approx(
            (input_message.bbox_center_x * 4 - 1,
             (input_message.bbox_center_y + input_message.bbox_height / 2) * 3.6 - 2, 0),
            abs=1e-6)
    else:
        assert output.target_position == TargetObservation().target_position


def publish_check(graph, msg, expected, record_property):
    """Correlate a single input with outputs and retain complete wire evidence."""
    observe(graph.peer, 0.02)
    graph.outputs.clear()
    graph.receipts.clear()
    sent = {'ros_ns': graph.peer.get_clock().now().nanoseconds, 'mono_ns': time.monotonic_ns()}
    record_property('input', json_value(message_to_ordereddict(msg)))
    record_property('expected', expected)
    record_property('send_time', sent)
    graph.pub.publish(msg)
    if expected != 'D':
        spin_until(graph.peer, lambda: bool(graph.outputs), timeout=2)
        observe(graph.peer, 0.03)
    else:
        observe(graph.peer)
    outputs = list(graph.outputs)
    record_property('receive_times', list(graph.receipts))
    record_property('outputs', json_value(outputs))
    record_property('observed_count', len(outputs))
    if expected == 'D':
        assert not outputs
        recovery = message(graph.peer)
        graph.pub.publish(recovery)
        spin_until(graph.peer, lambda: bool(graph.outputs), timeout=2)
        check_output(recovery, graph.outputs[0], 'V')
        record_property('recovery_output', json_value(graph.outputs[0]))
    else:
        assert len(outputs) == 1
        check_output(msg, outputs[0], expected)


WIRE_CASES = [
    ('M01-normal', None, None, 'V'), ('M02-absent', 'absent', None, 'N'),
    ('M03-source', 'source', 'webcam2', 'D'), ('M03-empty', 'source', '', 'D'),
    ('M04-frame', 'frame', 'wrong', 'D'), ('M04-empty', 'frame', '', 'D'),
    ('M05-map-input', 'map_valid', True, 'D'),
    *[('M06-confidence-' + str(v), 'confidence', v, 'D')
      for v in (-0.1, 1.1, float('nan'), float('inf'), -float('inf'))],
    ('M06-zero', 'confidence', 0.0, 'V'), ('M06-one', 'confidence', 1.0, 'V'),
    *[('M07-' + f + '-' + str(v), f, v, 'D')
      for f in ('bbox_center_x', 'bbox_center_y', 'bbox_width', 'bbox_height')
      for v in (float('nan'), float('inf'), -float('inf'))],
    *[('M08-' + f + '-' + str(v), f, v, 'D')
      for f in ('bbox_center_x', 'bbox_center_y') for v in (-0.1, 1.1)],
    *[('M08-' + f + '-' + str(v), f, v, 'D')
      for f in ('bbox_width', 'bbox_height') for v in (-0.1, 0.0, 1.1)],
    *[('M09-' + f + '-' + str(v), f, v, 'D')
      for f, v in [('bbox_center_x', 0.05), ('bbox_center_x', 0.95),
                   ('bbox_center_y', 0.1), ('bbox_center_y', 0.9)]],
    *[('M11-' + f, 'absent-' + f, 0.1, 'D')
      for f in ('confidence', 'bbox_center_x', 'bbox_center_y', 'bbox_width', 'bbox_height')],
    ('M12-map-fields', 'map_fields', None, 'V'),
    ('G05-clipped-bottom', 'clipped', None, 'I'),
    ('G03-outside-polygon', 'outside', None, 'I'),
    ('G03-boundary', 'boundary', None, 'V'),
    ('G04-anchor-region', 'anchor', None, 'I'),
    ('G06-fractional', 'bbox_center_x', 0.503, 'V'),
    ('T01-zero', 'stamp', 0, 'D'), ('T01-negative', 'stamp', -1_000_000_000, 'D'),
    ('T01-malformed', 'malformed', None, 'D'), ('T02-expired', 'age', 2_000_000_000, 'D'),
    ('T03-future', 'age', -5_000_000_000, 'D'),
]


@pytest.mark.parametrize('case_id,field,value,expected', WIRE_CASES,
                         ids=[c[0] for c in WIRE_CASES])
def test_P02_wire_variants(process_graph, case_id, field, value, expected, record_property):
    """Feed each normal/error case through an actual installed process and DDS."""
    graph = process_graph
    msg = message(graph.peer)
    if field == 'absent' or (field and field.startswith('absent-')):
        header = msg.header
        msg = TargetObservation(source='webcam1')
        msg.header = header
        if field != 'absent':
            setattr(msg, field[7:], value)
    elif field == 'frame':
        msg.header.frame_id = value
    elif field in ('stamp', 'age'):
        stamp = value if field == 'stamp' else graph.peer.get_clock().now().nanoseconds - value
        msg.header.stamp.sec, msg.header.stamp.nanosec = divmod(stamp, 1_000_000_000)
    elif field == 'malformed':
        msg.header.stamp.nanosec = 1_000_000_000
    elif field == 'clipped':
        msg.bbox_center_y, msg.bbox_height = 0.75, 0.5
    elif field == 'boundary':
        msg.bbox_center_x, msg.bbox_width = 0.95, 0.1
    elif field == 'anchor':
        msg.bbox_center_y, msg.bbox_height = 0.8, 0.3
    elif field == 'outside':
        msg.bbox_center_x, msg.bbox_width = 0.99, 0.01
    elif field == 'map_fields':
        msg.target_position.point.x = msg.distance_m = 999.0
    elif field:
        setattr(msg, field, value)
    record_property('case_id', case_id)
    publish_check(graph, msg, expected, record_property)


@pytest.mark.parametrize('kind', ['duplicate', 'reordered', 'absence', 'outside'])
def test_T04_T05_T07_sequence(process_graph, kind, record_property):
    """Replay source times without allowing old evidence to become a new observation."""
    graph = process_graph
    first = message(graph.peer)
    if kind == 'absence':
        header = first.header
        first = TargetObservation(source='webcam1')
        first.header = header
    elif kind == 'outside':
        first.bbox_center_x, first.bbox_width = 0.99, 0.01
    expected = 'N' if kind == 'absence' else 'I' if kind == 'outside' else 'V'
    publish_check(graph, first, expected, record_property)
    repeated = message(graph.peer)
    repeated.header.stamp = deepcopy(first.header.stamp)
    if kind == 'reordered':
        stamp = first.header.stamp.sec * 1_000_000_000 + first.header.stamp.nanosec - 1
        repeated.header.stamp.sec, repeated.header.stamp.nanosec = divmod(stamp, 1_000_000_000)
    publish_check(graph, repeated, 'D', record_property)


def test_S08_S09_runtime_parameters(process_graph, record_property):
    """Ask the real parameter service to change fixed settings, then verify recovery."""
    graph = process_graph
    client = graph.peer.create_client(
        SetParameters, '/test/webcam1/webcam_localizer_node/set_parameters')
    try:
        assert client.wait_for_service(timeout_sec=5)
        params = [('use_sim_time', True), ('camera_id', 'webcam2'),
                  ('calibration_file', '/other.yaml'), ('detection_timeout_s', 1.0),
                  ('future_tolerance_s', 0.1)]
        responses = []
        for name, value in params:
            request = SetParameters.Request(
                parameters=[Parameter(name, value=value).to_parameter_msg()])
            future = client.call_async(request)
            spin_until(graph.peer, future.done)
            result = future.result().results[0]
            responses.append(
                {'name': name, 'successful': result.successful, 'reason': result.reason})
            assert not result.successful
        record_property('parameter_responses', responses)
        publish_check(graph, message(graph.peer), 'V', record_property)
    finally:
        graph.peer.destroy_client(client)


def test_P04_wrong_namespace_and_E08_input_silence(process_graph, record_property):
    """Avoid cross-input subscriptions and do not emit anything during silence."""
    graph = process_graph
    publisher = graph.peer.create_publisher(
        TargetObservation, '/wrong/perception/pumpkin_detection', 1)
    try:
        graph.outputs.clear()
        publisher.publish(message(graph.peer))
        observe(graph.peer)
        assert publisher.get_subscription_count() == 0 and not graph.outputs
        record_property('wrong_namespace_output_count', len(graph.outputs))
        publish_check(graph, message(graph.peer), 'V', record_property)
        graph.outputs.clear()
        observe(graph.peer)
        assert not graph.outputs
        record_property('silence_output_count', len(graph.outputs))
    finally:
        graph.peer.destroy_publisher(publisher)


def test_P05_P06_continuous_and_transitions(process_graph, record_property):
    """Process 5Hz inputs and a sequence without leaking prior target fields."""
    graph = process_graph
    transcript = []
    for _ in range(10):
        start = time.monotonic()
        msg = message(graph.peer)
        publish_check(graph, msg, 'V', record_property)
        transcript.append(json_value(graph.outputs[0]))
        observe(graph.peer, max(0, 0.2 - (time.monotonic() - start)))
    record_property('continuous_outputs', transcript)
    for expected in ('N', 'V', 'I', 'V'):
        msg = message(graph.peer)
        if expected == 'N':
            header = msg.header
            msg = TargetObservation(source='webcam1')
            msg.header = header
        elif expected == 'I':
            msg.bbox_center_x, msg.bbox_width = 0.99, 0.01
        publish_check(graph, msg, expected, record_property)


def test_S01_P03_P07_two_sources(process_graph, record_property):
    """Receive separate synthetic cameras without using any physical devices."""
    graph = process_graph
    second = launch(graph.path, 'webcam2', '/test/webcam2', graph.log)
    graph.processes.append(second)
    publisher = graph.peer.create_publisher(
        TargetObservation, '/test/webcam2/perception/pumpkin_detection', graph.pub.qos_profile)
    try:
        spin_until(graph.peer, lambda: publisher.get_subscription_count() == 1
                   and graph.sub.get_publisher_count() == 2)
        publish_check(graph, message(graph.peer), 'V', record_property)
        msg = message(graph.peer, 'webcam2')
        original = graph.pub
        graph.pub = publisher
        try:
            publish_check(graph, msg, 'V', record_property)
        finally:
            graph.pub = original
    finally:
        stop_process(second)
        graph.peer.destroy_publisher(publisher)


@pytest.mark.parametrize('data', invalid_calibrations())
def test_C01_C02_C03_C04_C05_C06_C07_C08_C10_C11_C12_E06_process_start_failure(
    request, tmp_path, data, record_property,
):
    """Record real startup failure codes and logs for invalid stored geometry."""
    if not request.config.getoption('--webcam-process'):
        pytest.skip('Installed-process tests require the recording runner')
    path = tmp_path / 'invalid.yaml'
    path.write_text(yaml.safe_dump(data))
    with (tmp_path / 'failure.log').open('w+') as log:
        process = launch(path, 'webcam1', '/invalid/webcam', log)
        try:
            code = process.wait(timeout=5)
        finally:
            stop_process(process)
        log.seek(0)
        output = log.read()
    record_property('calibration_yaml', path.read_text())
    record_property('exit_code', code)
    record_property('node_log', output)
    assert code != 0 and output.strip()


def test_P02_webcam2_measured_holdouts(process_graph, record_property):
    """Load the installed elevated calibration and reproduce T1-T4 over DDS."""
    graph = process_graph
    prefix = Path(os.environ['TOB_WEBCAM_INSTALL_PREFIX'])
    path = prefix / 'share/tob_localization/config/camera_mapping.yaml'
    entry = yaml.safe_load(path.read_text())['cameras']['webcam2']
    process = launch('config/camera_mapping.yaml', 'webcam2', '/test/measured_webcam2',
                     graph.log)
    graph.processes.append(process)
    publisher = graph.peer.create_publisher(
        TargetObservation, '/test/measured_webcam2/perception/pumpkin_detection',
        graph.pub.qos_profile)
    try:
        spin_until(graph.peer, lambda: publisher.get_subscription_count() == 1
                   and graph.sub.get_publisher_count() == 2)
        assert process.poll() is None
        record_property('calibration_yaml', path.read_text())
        errors = []
        for point in entry['correspondences']:
            if point['role'] != 'validation':
                continue
            observe(graph.peer, 0.02)
            graph.outputs.clear()
            graph.receipts.clear()
            msg = message(graph.peer, 'webcam2')
            u, v = point['image_uv_px']
            msg.bbox_center_x = u / 640
            msg.bbox_height, msg.bbox_width = 0.004, 0.01
            msg.bbox_center_y = v / 480 - msg.bbox_height / 2
            publisher.publish(msg)
            spin_until(graph.peer, lambda: bool(graph.outputs), timeout=2)
            observe(graph.peer, 0.03)
            assert len(graph.outputs) == 1
            output = graph.outputs[0]
            assert output.header == msg.header and output.source == 'webcam2'
            assert output.detected and output.map_valid
            assert output.target_position.header.stamp == msg.header.stamp
            assert output.target_position.header.frame_id == 'map'
            assert output.target_position.point.z == output.distance_m == 0
            for field in ('confidence', 'bbox_center_x', 'bbox_center_y',
                          'bbox_width', 'bbox_height'):
                assert getattr(output, field) == float(np.float32(getattr(msg, field)))
            xy = [output.target_position.point.x, output.target_position.point.y]
            assert xy == pytest.approx(point['estimated_map_xy_m'], abs=1e-6)
            error = float(np.linalg.norm(np.array(xy) - point['map_xy_m']))
            assert error == pytest.approx(point['error_m'], abs=1e-6)
            errors.append(error)
            record_property('input', json_value(msg))
            record_property('output', json_value(output))
            record_property('holdout', {'id': point['id'], 'error_m': error})
            record_property('receive_times', list(graph.receipts))
        assert len(errors) == 4
        assert np.sqrt(np.mean(np.square(errors))) == pytest.approx(
            entry['validation']['statistics']['rmse_m'], abs=1e-6)
    finally:
        stop_process(process)
        graph.peer.destroy_publisher(publisher)


@pytest.mark.parametrize('name,value', [
    ('camera_id', ''), ('camera_id', ' '), ('camera_id', 'unknown'),
    ('calibration_file', ''), ('calibration_file', '/nonexistent.yaml'),
    ('detection_timeout_s', '0.0'), ('detection_timeout_s', '-1.0'),
    ('detection_timeout_s', '.nan'), ('detection_timeout_s', '.inf'),
    ('detection_timeout_s', '0.0000000001'),
    ('future_tolerance_s', '-1.0'), ('future_tolerance_s', '.nan'),
    ('future_tolerance_s', '.inf'), ('use_sim_time', 'true'),
])
def test_S02_S03_S04_S05_S07_E06_parameter_start_failure(
    process_graph, tmp_path, name, value, record_property,
):
    """Validate real process startup failures for each invalid parameter."""
    graph = process_graph
    with (tmp_path / 'startup.log').open('w+') as log:
        scalar = json.dumps(value) if name in ('camera_id', 'calibration_file') else value
        process = launch(graph.path, 'webcam1', '/test/invalid_parameter', log,
                         ['-p', name + ':=' + scalar])
        try:
            code = process.wait(timeout=5)
        finally:
            stop_process(process)
        log.seek(0)
        output = log.read()
    record_property('parameter', {'name': name, 'value': value})
    record_property('exit_code', code)
    record_property('node_log', output)
    assert code != 0 and output.strip()


def test_S10_S11_P08_installed_artifacts(process_graph, record_property):
    """Verify the tested executable/module/config really come from the staged install."""
    from hashlib import sha256
    graph = process_graph
    prefix = Path(os.environ['TOB_WEBCAM_INSTALL_PREFIX'])
    package = Path(__file__).resolve().parents[1]
    source = package / 'tob_localization/webcam_localizer_node.py'
    installed = prefix / f'lib/python{sys.version_info.major}.{sys.version_info.minor}'
    installed = installed / 'site-packages/tob_localization/webcam_localizer_node.py'
    assert sha256(source.read_bytes()).digest() == sha256(installed.read_bytes()).digest()
    assert (prefix / 'lib/tob_localization/webcam_localizer_node').is_file()
    assert (prefix / 'share/tob_localization/config/camera_mapping.yaml').is_file()
    record_property('installed_module', str(installed))
    process = launch('config/camera_mapping.yaml', 'webcam2', '/test/relative_path', graph.log)
    graph.processes.append(process)
    spin_until(graph.peer, lambda: bool(graph.peer.get_subscriptions_info_by_topic(
        '/test/relative_path/perception/pumpkin_detection')))
    assert process.poll() is None
    stop_process(process)


def test_E07_clean_sigint_shutdown(process_graph, record_property):
    """Check a graceful process exit and absence of our owned process group."""
    graph = process_graph
    process = launch(graph.path, 'webcam1', '/test/shutdown', graph.log)
    graph.processes.append(process)
    spin_until(graph.peer, lambda: bool(graph.peer.get_subscriptions_info_by_topic(
        '/test/shutdown/perception/pumpkin_detection')))
    code = stop_process(process)
    record_property('exit_code', code)
    assert code == 0
    with pytest.raises(ProcessLookupError):
        os.killpg(process.pid, 0)


def test_M13_sender_type_failures(process_graph, record_property):
    """Do not misreport a sender-side type error as node-side input rejection."""
    from rosidl_runtime_py.set_message import set_message_fields
    failures = []
    for data in ({'nonexistent_field': 1}, {'bbox_width': 'invalid'}):
        with pytest.raises((AttributeError, AssertionError, TypeError, ValueError)) as caught:
            set_message_fields(TargetObservation(), data)
        failures.append({'input': data, 'sender_error': str(caught.value)})
    record_property('sender_failures', failures)


@pytest.mark.parametrize('kind', ['projective', 'denominator', 'negative_scale', 'future'])
def test_G02_G07_C09_S06_T03_S12_custom_process(
    process_graph, tmp_path, kind, record_property,
):
    """Use alternate calibration/remapped topics without touching the running base node."""
    graph = process_graph
    data = calibration()
    if kind == 'projective':
        data['cameras']['webcam1']['homography'][2] = [0.001, 0.002, 1]
    elif kind == 'denominator':
        data['cameras']['webcam1']['homography'][2] = [0.01, 0, -1]
    elif kind == 'negative_scale':
        data['cameras']['webcam1']['homography'] = [
            [-v for v in row] for row in data['cameras']['webcam1']['homography']]
    path = tmp_path / 'custom.yaml'
    path.write_text(yaml.safe_dump(data))
    incoming, outgoing = '/test/custom/input', '/test/custom/output'
    extra = ['-r', 'perception/pumpkin_detection:=' + incoming,
             '-r', '/tob/target/webcam_observation:=' + outgoing]
    if kind == 'future':
        extra += ['-p', 'future_tolerance_s:=0.2']
    process = launch(path, 'webcam1', '/test/custom', graph.log, extra)
    graph.processes.append(process)
    outputs = []
    subscription = graph.peer.create_subscription(
        TargetObservation, outgoing, outputs.append, graph.pub.qos_profile)
    publisher = graph.peer.create_publisher(TargetObservation, incoming, graph.pub.qos_profile)
    try:
        spin_until(graph.peer, lambda: publisher.get_subscription_count() == 1
                   and subscription.get_publisher_count() == 1)
        msg = message(graph.peer)
        if kind == 'future':
            stamp = graph.peer.get_clock().now().nanoseconds + 100_000_000
            msg.header.stamp.sec, msg.header.stamp.nanosec = divmod(stamp, 1_000_000_000)
        record_property('input', json_value(msg))
        record_property('calibration_yaml', path.read_text())
        publisher.publish(msg)
        spin_until(graph.peer, lambda: bool(outputs), timeout=2)
        record_property('outputs', json_value(outputs))
        assert len(outputs) == 1
        output = outputs[0]
        if kind == 'denominator':
            check_output(msg, output, 'I')
        elif kind == 'projective':
            assert output.header == msg.header and output.map_valid
            assert output.target_position.header.frame_id == 'map'
            point = output.target_position.point
            assert (point.x, point.y) == pytest.approx(
                (1 / 1.268, 0.52 / 1.268), abs=1e-6)
            assert output.distance_m == output.target_position.point.z == 0
        else:
            check_output(msg, output, 'V')
    finally:
        stop_process(process)
        graph.peer.destroy_subscription(subscription)
        graph.peer.destroy_publisher(publisher)


def test_P01_discovery_and_qos(process_graph, record_property):
    """Record actual endpoint identities and reliability/durability from DDS."""
    graph = process_graph
    inputs = graph.peer.get_subscriptions_info_by_topic(
        '/test/webcam1/perception/pumpkin_detection')
    outputs = graph.peer.get_publishers_info_by_topic('/tob/target/webcam_observation')
    for infos in (inputs, outputs):
        matches = [i for i in infos if i.node_name == 'webcam_localizer_node'
                   and i.node_namespace == '/test/webcam1']
        assert len(matches) == 1
        info = matches[0]
        assert info.topic_type == 'tob_interfaces/msg/TargetObservation'
        assert info.qos_profile.reliability == ReliabilityPolicy.RELIABLE
        assert info.qos_profile.durability == DurabilityPolicy.VOLATILE
        record_property('endpoint', {
            'namespace': info.node_namespace, 'node': info.node_name,
            'type': info.topic_type, 'reliability': str(info.qos_profile.reliability),
            'durability': str(info.qos_profile.durability),
            'history': str(info.qos_profile.history), 'depth': info.qos_profile.depth,
        })
