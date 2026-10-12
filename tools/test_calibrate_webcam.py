"""Verify file-based homography fitting, ID matching and camera-specific saving."""

# 합성 6점으로 실제 OpenCV 변환을 계산하고 ID 순서와 입력 오류를 검증한다.
# 계산점 오차와 별도 검증점 오차를 구분하며 USB·ROS·GUI는 사용하지 않는다.
# YAML 저장은 임시 경로에서 다른 카메라 보존과 덮어쓰기 거부를 확인한다.

from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import cv2
import numpy as np
import pytest
import yaml


spec = spec_from_file_location('calibrate_webcam', Path(__file__).with_name('calibrate_webcam.py'))
calibration = module_from_spec(spec)
spec.loader.exec_module(calibration)
PIXELS = np.array([[20, 20], [500, 20], [500, 300], [20, 300], [180, 100], [420, 240]], float)
KNOWN_H = np.array([[0.02, 0.002, -2], [-0.001, -0.018, 1.5], [0.0001, -0.0002, 1]])
WORLD = cv2.perspectiveTransform(PIXELS.reshape(-1, 1, 2), KNOWN_H).reshape(-1, 2)


def point_data(suffix='01'):
    """Make measured synthetic pixel/metre pairs using the user's YAML schema."""
    data = {'frame_id': 'map', 'units': 'm', 'image_width': 640, 'image_height': 480}
    groups = (
        ('map_points_', WORLD, ('x', 'y')),
        ('cam_points_', PIXELS, ('u', 'v')),
    )
    for key, points, axes in groups:
        data[key + suffix] = [
            {'id': f'p{i + 1}', axes[0]: float(x), axes[1]: float(y), 'role': 'calibration'}
            for i, (x, y) in enumerate(points)
        ]
    return data


def write_points(tmp_path, data):
    """Write an isolated coordinate file for the production loader."""
    path = tmp_path / 'points.yaml'
    path.write_text(yaml.safe_dump(data))
    return path


@pytest.mark.parametrize(('camera', 'suffix'), [('webcam1', '01'), ('webcam2', '02')])
def test_six_point_fit_matches_ids_instead_of_list_order(camera, suffix, tmp_path):
    """Recover the map transform even when camera entries are reordered."""
    data = point_data(suffix)
    data['cam_points_' + suffix].reverse()
    entry = calibration.calculate_homography(write_points(tmp_path, data), camera)
    actual = cv2.perspectiveTransform(
        PIXELS.reshape(-1, 1, 2), np.array(entry['homography'])).reshape(-1, 2)
    assert np.max(np.linalg.norm(actual - WORLD, axis=1)) < 1e-6
    assert entry['camera_id'] == camera
    assert entry['fit_error']['count'] == 6
    assert entry['validation'] == {'status': 'not_provided', 'statistics': None}
    assert entry['bbox_anchor'] is None


@pytest.mark.parametrize('failure', [
    'null', 'negative_pixel', 'missing_id', 'duplicate_id', 'duplicate_pixel',
    'nonfinite', 'bool', 'wrong_units', 'role_mismatch', 'collinear', 'bounds',
    'missing_u', 'missing_v', 'legacy_xy',
])
def test_invalid_coordinate_files_are_rejected(failure, tmp_path):
    """Reject placeholders and coordinates that cannot safely define H."""
    data = point_data()
    camera, world = data['cam_points_01'], data['map_points_01']
    if failure == 'null':
        camera[0]['u'] = None
    elif failure == 'negative_pixel':
        camera[0]['u'] = -1.089
    elif failure == 'missing_id':
        camera.pop()
    elif failure == 'duplicate_id':
        camera[1]['id'] = camera[0]['id']
    elif failure == 'duplicate_pixel':
        camera[1].update(u=camera[0]['u'], v=camera[0]['v'])
    elif failure == 'nonfinite':
        world[0]['x'] = float('nan')
    elif failure == 'bool':
        camera[0]['u'] = True
    elif failure == 'wrong_units':
        data['units'] = 'px'
    elif failure == 'role_mismatch':
        camera[0]['role'] = 'validation'
    elif failure == 'collinear':
        for i, point in enumerate(world):
            point.update(x=i, y=i)
    elif failure == 'bounds':
        camera[0]['u'] = 640
    elif failure in ('missing_u', 'missing_v'):
        camera[0].pop(failure.split('_')[1])
    else:
        camera[0]['x'] = camera[0].pop('u')
        camera[0]['y'] = camera[0].pop('v')
    with pytest.raises(ValueError):
        calibration.calculate_homography(write_points(tmp_path, data))


def test_holdout_error_is_separate_from_fit_error(tmp_path):
    """Exclude validation pairs from H and measure their independent discrepancy."""
    data = point_data()
    for key in ('map_points_01', 'cam_points_01'):
        for point in data[key][4:]:
            point['role'] = 'validation'
    data['map_points_01'][4]['x'] += 0.5
    entry = calibration.calculate_homography(write_points(tmp_path, data))
    assert entry['fit_error']['count'] == 4
    assert entry['fit_error']['max_m'] < 1e-6
    assert entry['validation']['statistics']['count'] == 2
    assert entry['validation']['statistics']['max_m'] == pytest.approx(0.5, abs=1e-6)


def test_cli_prints_and_optionally_saves_without_replacing_other_camera(tmp_path, capsys):
    """Compute without output, then save and require an explicit overwrite flag."""
    path = write_points(tmp_path, point_data())
    output = tmp_path / 'mapping.yaml'
    output.write_text('# header\nschema_version: 1\ncameras:\n  webcam2:\n    note: keep\n')
    before = output.read_bytes()
    assert calibration.main(['--points', str(path)]) == 0
    assert output.read_bytes() == before
    assert 'Fit error (not independent validation)' in capsys.readouterr().out
    args = ['--points', str(path), '--output', str(output)]
    assert calibration.main(args) == 0
    saved = yaml.safe_load(output.read_text())
    assert saved['cameras']['webcam2'] == {'note': 'keep'}
    assert saved['cameras']['webcam1']['image_size'] == {'width': 640, 'height': 480}
    assert output.read_text().startswith('# header\n')
    unchanged = output.read_bytes()
    assert calibration.main(args) == 1
    assert output.read_bytes() == unchanged
    assert calibration.main([*args, '--overwrite']) == 0


def test_invalid_input_never_creates_output(tmp_path):
    """Leave calibration files untouched while camera measurements are absent."""
    data = point_data()
    data['cam_points_01'][0]['u'] = None
    path = write_points(tmp_path, data)
    output = tmp_path / 'mapping.yaml'
    assert calibration.main(['--points', str(path), '--output', str(output)]) == 1
    assert not output.exists()
