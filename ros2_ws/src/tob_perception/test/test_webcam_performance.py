"""Opt-in timing experiment using the production Detector and actual USB frames."""

# --run-webcam 지정 시 선택한 웹캠의 실제 USB 캡처·CUDA 추론 성능을 측정한다.
# 워밍업 후 캡처 단독·반복 추론·캡처+추론의 FPS와 지연 분포를 CSV·JSON에 기록한다.
# ROS/JPEG 출력·탐지 정확도는 측정하지 않으며, 최소 FPS 기준이 0이면 실행 성공만 검증한다.

import csv
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import time

from conftest import PACKAGE_DIR
import cv2
import numpy as np
import pytest
import torch
import yaml


def distribution(values):
    """Summarize timings in milliseconds without treating them as accuracy."""
    array = np.asarray(values, dtype=float)
    return {
        'samples': len(values), 'mean': float(array.mean()),
        'std': float(array.std()), 'min': float(array.min()),
        'p50': float(np.percentile(array, 50)),
        'p95': float(np.percentile(array, 95)),
        'p99': float(np.percentile(array, 99)), 'max': float(array.max()),
    }


@pytest.mark.webcam
def test_real_webcam_detector_timing(request, detector_module, record_property):
    """Record warmed inference throughput and live capture plus detection timings."""
    if not request.config.getoption('--run-webcam'):
        pytest.skip('Real USB/CUDA timing requires --run-webcam')
    seconds = request.config.getoption('--webcam-seconds')
    capture_seconds = request.config.getoption('--webcam-capture-seconds')
    warmup = request.config.getoption('--webcam-warmup')
    repetitions = request.config.getoption('--webcam-inference-samples')
    minimum_fps = request.config.getoption('--webcam-min-fps')
    camera = request.config.getoption('--webcam-camera')
    assert math.isfinite(seconds) and seconds > 0
    assert math.isfinite(capture_seconds) and capture_seconds > 0
    assert warmup >= 1 and repetitions >= 1
    assert math.isfinite(minimum_fps) and minimum_fps >= 0
    params_path = PACKAGE_DIR / 'config/detectors.yaml'
    config_key = f'/tob/{camera}/webcam_detector_node'
    params = yaml.safe_load(params_path.read_text())[config_key]['ros__parameters']
    width, height = params['image_width'], params['image_height']
    assert width > 0 and height > 0 and params['capture_rate_hz'] > 0
    assert params['camera_device'], 'Configure the actual USB camera before measuring'
    output_value = request.config.getoption('--webcam-output')
    output = (Path(output_value) if output_value else PACKAGE_DIR / 'test_reports' /
              (datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ-') + camera))
    output.mkdir(parents=True, exist_ok=True)
    model_path = PACKAGE_DIR / params['model_path']
    detector = detector_module.Detector(
        str(model_path), confidence_threshold=params['confidence_threshold'],
        device=params['device'], target_class_id=params['target_class_id'])
    assert next(detector._model.parameters()).is_cuda
    rows = []
    capture = cv2.VideoCapture(params['camera_device'], cv2.CAP_V4L2)
    try:
        assert capture.isOpened(), f'Cannot open {params["camera_device"]}'
        for prop, value in ((cv2.CAP_PROP_FRAME_WIDTH, width),
                            (cv2.CAP_PROP_FRAME_HEIGHT, height),
                            (cv2.CAP_PROP_BUFFERSIZE, 1)):
            capture.set(prop, value)
        if params['camera_fps'] > 0:
            capture.set(cv2.CAP_PROP_FPS, params['camera_fps'])
        reported_fps = capture.get(cv2.CAP_PROP_FPS)

        def read_frame():
            ret, frame = capture.read()
            assert ret and frame is not None, 'USB read failed'
            assert frame.shape == (height, width, 3) and frame.dtype == np.uint8
            return frame

        def timed_detection(frame):
            torch.cuda.synchronize(params['device'])
            start = time.perf_counter()
            found = detector.detect(frame)
            torch.cuda.synchronize(params['device'])
            return found, (time.perf_counter() - start) * 1000

        for _ in range(warmup):
            read_frame()
        print(f'Capture-only measurement: {capture_seconds:g} seconds', flush=True)
        capture_start = time.perf_counter()
        capture_index = 0
        while time.perf_counter() - capture_start < capture_seconds:
            start = time.perf_counter()
            read_frame()
            elapsed_ms = (time.perf_counter() - start) * 1000
            rows.append({'phase': 'capture_only', 'index': capture_index,
                         'capture_ms': elapsed_ms, 'detect_ms': 0.0,
                         'cycle_ms': elapsed_ms, 'detections': -1})
            capture_index += 1
        capture_wall = time.perf_counter() - capture_start
        for _ in range(warmup):
            sample = read_frame()
            timed_detection(sample)
        print(f'Warmup complete: {warmup} frames', flush=True)
        baseline_start = time.perf_counter()
        for index in range(repetitions):
            found, elapsed_ms = timed_detection(sample)
            rows.append({'phase': 'inference_only', 'index': index,
                         'capture_ms': 0.0, 'detect_ms': elapsed_ms,
                         'cycle_ms': elapsed_ms, 'detections': len(found)})
        baseline_wall = time.perf_counter() - baseline_start
        # Re-warm live acquisition after reusing one frame in the baseline.
        for _ in range(warmup):
            timed_detection(read_frame())
        print(f'Live capture measurement: {seconds:g} seconds', flush=True)
        live_start = time.perf_counter()
        progress_at = live_start + 10
        index = 0
        while time.perf_counter() - live_start < seconds:
            cycle_start = time.perf_counter()
            frame = read_frame()
            read_end = time.perf_counter()
            found, elapsed_ms = timed_detection(frame)
            cycle_ms = (time.perf_counter() - cycle_start) * 1000
            rows.append({'phase': 'live_capture', 'index': index,
                         'capture_ms': (read_end - cycle_start) * 1000,
                         'detect_ms': elapsed_ms, 'cycle_ms': cycle_ms,
                         'detections': len(found)})
            index += 1
            if time.perf_counter() >= progress_at:
                print(f'Live samples: {index}', flush=True)
                progress_at += 10
        live_wall = time.perf_counter() - live_start
    finally:
        capture.release()
        with (output / 'webcam_timings.csv').open('w', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=[
                'phase', 'index', 'capture_ms', 'detect_ms', 'cycle_ms', 'detections'])
            writer.writeheader()
            writer.writerows(rows)
    baseline = [row for row in rows if row['phase'] == 'inference_only']
    capture_only = [row for row in rows if row['phase'] == 'capture_only']
    live = [row for row in rows if row['phase'] == 'live_capture']
    assert live and baseline
    target_fps = float(params['capture_rate_hz'])
    budget_ms = 1000 / target_fps
    summary = {
        'timestamp_utc': datetime.now(timezone.utc).isoformat(),
        'camera_name': camera, 'config_key': config_key,
        'source': params['source'], 'camera_frame_id': params['camera_frame_id'],
        'camera_device': params['camera_device'], 'width': width, 'height': height,
        'camera_fps_requested': params['camera_fps'], 'camera_fps_reported': reported_fps,
        'target_fps': target_fps, 'cycle_budget_ms': budget_ms,
        'warmup_frames_per_phase': warmup, 'requested_live_seconds': seconds,
        'model_path': str(model_path),
        'model_sha256': hashlib.sha256(model_path.read_bytes()).hexdigest(),
        'settings_sha256': hashlib.sha256(params_path.read_bytes()).hexdigest(),
        'gpu_name': torch.cuda.get_device_name(params['device']),
        'gpu_index': params['device'], 'torch': torch.__version__,
        'cuda_runtime': torch.version.cuda, 'opencv': cv2.__version__,
        'model_parameter_dtype': str(next(detector._model.parameters()).dtype),
        'predictor_imgsz_setting': list(detector._model.predictor.imgsz),
        'target_class_id': params['target_class_id'],
        'confidence_threshold': params['confidence_threshold'],
        'baseline_samples': len(baseline), 'baseline_seconds': baseline_wall,
        'capture_only_samples': len(capture_only), 'capture_only_seconds': capture_wall,
        'capture_only_fps': len(capture_only) / capture_wall,
        'capture_only_ms': distribution([row['capture_ms'] for row in capture_only]),
        'baseline_inference_fps': len(baseline) / baseline_wall,
        'baseline_detect_ms': distribution([row['detect_ms'] for row in baseline]),
        'live_samples': len(live), 'live_seconds': live_wall,
        'live_fps': len(live) / live_wall,
        'live_capture_ms': distribution([row['capture_ms'] for row in live]),
        'live_detect_ms': distribution([row['detect_ms'] for row in live]),
        'live_cycle_ms': distribution([row['cycle_ms'] for row in live]),
        'cycles_over_budget': sum(row['cycle_ms'] > budget_ms for row in live),
        'over_budget_percent': 100 * sum(row['cycle_ms'] > budget_ms for row in live) / len(live),
        'frames_with_candidates': sum(row['detections'] > 0 for row in live),
        'minimum_live_fps_criterion': minimum_fps,
        'criterion_met': len(live) / live_wall >= minimum_fps,
        'limitations': [
            'Timing includes Detector preprocessing, GPU inference and postprocessing.',
            'Baseline reuses one captured frame; its FPS is not the camera FPS.',
            'Live loop is unthrottled, without ROS publication or JPEG debug work.',
            'No exposure timestamp; sensor/driver buffer delay is not measured.',
            'No ground truth: candidate frequency is not accuracy or recall.',
            'Default minimum FPS=0 checks execution, not a realtime SLA.',
        ],
    }
    (output / 'webcam_performance.json').write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + '\n')
    for key in ('capture_only_fps', 'baseline_samples', 'baseline_inference_fps',
                'live_samples', 'live_fps',
                'over_budget_percent', 'frames_with_candidates'):
        record_property(key, summary[key])
    record_property('live_detect_p95_ms', summary['live_detect_ms']['p95'])
    record_property('camera_name', camera)
    record_property('config_key', config_key)
    record_property('live_cycle_p95_ms', summary['live_cycle_ms']['p95'])
    printable = ('capture_only_fps', 'live_fps', 'baseline_inference_fps', 'over_budget_percent')
    print(json.dumps({key: summary[key] for key in printable}, indent=2))
    assert summary['criterion_met'], f'Live FPS below required {minimum_fps}'
