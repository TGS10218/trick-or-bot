# TrickOrBot 구현 지침 v2
# [공통 구현 원칙]
# - 아래 내용은 구현할 기능의 설명이며, 현재 기능이 구현되어 있다는 뜻은 아니다.
# - ROS 2 Jazzy와 현재 패키지 구조를 기준으로 최소한의 구현을 작성한다.
# - docs/interfaces.md와 관련 .msg/.srv 파일을 확인하고 공통 규격을 따른다.
# - 필수 규격이나 게임 규칙이 미정이면 필요한 결정 사항을 먼저 명시한다.
# - 미정인 값을 실제 장비에서 확인한 값처럼 사용하지 않는다.
# - 기존 ROS/Nav2 기능과 공통 모듈을 재사용하고 같은 기능을 중복 구현하지 않는다.
# - 요청하지 않은 패키지, 외부 서버, DB, 플러그인 구조는 추가하지 않는다.
# - 단순한 기능을 불필요한 클래스 계층이나 여러 보조 파일로 나누지 않는다.
# - 필요한 입력 검사와 안전 처리는 구현하되 자동 복구 기능을 임의로 확대하지 않는다.
# - 이 파일의 완료 기준을 만족하면 추가 기능 구현을 멈춘다.
#
# [역할]
# 고정 웹캠의 픽셀과 지도 좌표 사이 호모그래피를 계산하는 보정 도구.
# [입출력]
# 입력: 카메라 영상의 기준점과 대응하는 지도 기준점.
# 출력: camera_mapping.yaml 형식의 보정 정보.
# [구현]
# OpenCV의 기존 함수를 사용하고 해상도·카메라 ID·기준점·변환을 저장한다.
# 기준점 배치와 계산 결과가 유효한지 검사한다.
# 보정에 사용하지 않은 검증점에서 오차를 확인할 수 있게 한다.
# [실패 처리]
# 점 부족·잘못된 배치·비정상 변환은 저장하지 않고 원인을 알린다.
# 기존 보정 파일을 덮어쓸 때는 저장 경로와 처리 방식을 명시한다.
# [범위]
# 미리 측정한 픽셀/map 좌표 YAML을 읽어 계산하며 GUI·ROS 구독은 사용하지 않는다.
# 자동 마커 지도 작성, 전용 웹 UI, 실시간 자동 보정 시스템은 만들지 않는다.
# [완료 기준]
# 저장 파일을 webcam_localizer가 읽을 수 있고 검증점 오차를 확인할 수 있다.

"""Calculate image-to-map homography from coordinate pairs stored in YAML.

python3 tools/calibrate_webcam.py \
  --points tools/webcam_map_points.yaml \
  --camera webcam2"
"""

import argparse
from datetime import datetime, timezone
import hashlib
import math
import os
from pathlib import Path
import sys
import tempfile

import cv2
import numpy as np
import yaml


DEFAULT_POINTS = Path(__file__).with_name('webcam_map_points.yaml')


def read_points(entries, label, axes=('x', 'y')):
    """Parse unique IDs and finite coordinates using the requested axis names."""
    if not isinstance(entries, list) or not entries:
        raise ValueError(f'{label} must be a nonempty list')
    points = {}
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError(f'{label}: each point must contain id, {axes[0]} and {axes[1]}')
        point_id = entry.get('id')
        if not isinstance(point_id, str) or not point_id.strip() or point_id in points:
            raise ValueError(f'{label}: point IDs must be unique nonempty strings')
        xy = []
        for axis in axes:
            value = entry.get(axis)
            if (
                isinstance(value, bool) or not isinstance(value, (int, float))
                or not math.isfinite(value)
            ):
                raise ValueError(f'{label}.{point_id}.{axis}: enter a measured numeric value')
            xy.append(float(value))
        role = entry.get('role', 'calibration')
        if role not in ('calibration', 'validation'):
            raise ValueError(f'{label}.{point_id}: invalid point role')
        points[point_id] = {'xy': xy, 'role': role}
    return points


def load_correspondences(path, camera):
    """Match map_points_01/02 and cam_points_01/02 by ID, not array order."""
    content = Path(path).read_bytes()
    data = yaml.safe_load(content)
    if not isinstance(data, dict):
        raise ValueError('Coordinate file must contain a YAML mapping')
    if data.get('units') != 'm':
        raise ValueError('units must be m for the map coordinates')
    frame = data.get('frame_id')
    if not isinstance(frame, str) or not frame.strip():
        raise ValueError('frame_id is required')
    width, height = data.get('image_width'), data.get('image_height')
    if any(type(value) is not int or value <= 0 for value in (width, height)):
        raise ValueError('image_width and image_height must be positive integers')
    suffix = {'webcam1': '01', 'webcam2': '02'}[camera]
    world = read_points(data.get('map_points_' + suffix), 'map_points_' + suffix)
    pixels = read_points(data.get('cam_points_' + suffix), 'cam_points_' + suffix,
                         axes=('u', 'v'))
    if world.keys() != pixels.keys():
        raise ValueError('Camera and map point IDs must match exactly')
    ids = list(world)
    for point_id in ids:
        if world[point_id]['role'] != pixels[point_id]['role']:
            raise ValueError(f'{point_id}: camera and map roles must match')
    image_points = np.array([pixels[point_id]['xy'] for point_id in ids], dtype=np.float64)
    map_points = np.array([world[point_id]['xy'] for point_id in ids], dtype=np.float64)
    if np.any(image_points < 0) or np.any(image_points >= [width, height]):
        raise ValueError(
            f'Camera u/v must be original-image pixels: 0<=u<{width}, 0<=v<{height}; '
            'do not copy metre-valued map coordinates into cam_points'
        )
    fitting = np.array([world[point_id]['role'] == 'calibration' for point_id in ids])
    if fitting.sum() < 4:
        raise ValueError('At least four calibration pairs are required')
    if (
        len(np.unique(image_points, axis=0)) != len(ids)
        or len(np.unique(map_points, axis=0)) != len(ids)
    ):
        raise ValueError('Points must describe distinct image and map positions')
    return data, ids, image_points, map_points, fitting, hashlib.sha256(content).hexdigest()


def calculate_homography(path, camera='webcam1'):
    """Fit H from all calibration pairs and report held-out errors separately."""
    data, ids, pixels, world, fitting, source_hash = load_correspondences(path, camera)
    source, target = pixels[fitting], world[fitting]
    for label, points in (('Camera', source), ('Map', target)):
        if np.linalg.matrix_rank(points - points.mean(axis=0)) < 2:
            raise ValueError(f'{label} calibration points are collinear')
    h, _ = cv2.findHomography(source, target, method=0)
    if h is None or not np.isfinite(h).all() or np.linalg.matrix_rank(h) != 3:
        raise ValueError('Cannot calculate a finite, nonsingular homography')
    # Normalize scale for readable storage without changing the transformation.
    h /= h[2, 2] if abs(h[2, 2]) > 1e-12 else np.linalg.norm(h)
    homogeneous = np.column_stack((pixels, np.ones(len(pixels))))
    projected = homogeneous @ h.T
    tolerance = 1e-12 * np.linalg.norm(h[2]) * np.linalg.norm(homogeneous, axis=1)
    if np.any(np.abs(projected[:, 2]) <= tolerance):
        raise ValueError('Homography denominator is zero or numerically unstable')
    estimates = projected[:, :2] / projected[:, 2, None]
    errors = np.linalg.norm(estimates - world, axis=1)
    if not np.isfinite(estimates).all() or not np.isfinite(errors).all():
        raise ValueError('Homography produced invalid coordinates or errors')

    def statistics(values):
        if not len(values):
            return None
        return {
            'count': len(values), 'mean_m': float(values.mean()),
            'rmse_m': float(np.sqrt(np.mean(values ** 2))),
            'max_m': float(values.max()),
        }

    return {
        'camera_id': camera, 'source': camera, 'camera_frame_id': f'{camera}_camera_frame',
        'map_frame': data['frame_id'], 'map_units': 'm',
        'map_reference': data.get('map_reference'), 'plane': 'ground',
        'image_size': {'width': data['image_width'], 'height': data['image_height']},
        'image_processing': {'crop': False, 'resize': False,
                             'flip': False, 'undistort': False},
        'transform_direction': 'image_pixels_to_map_metres', 'homography': h.tolist(),
        'valid_image_polygon_px': (
            cv2.convexHull(source.astype(np.float32)).reshape(-1, 2).tolist()),
        'correspondences': [
            {'id': point_id, 'role': 'calibration' if is_fit else 'validation',
             'image_uv_px': pixel.tolist(), 'map_xy_m': xy.tolist(),
             'estimated_map_xy_m': estimate.tolist(), 'error_m': float(error)}
            for point_id, is_fit, pixel, xy, estimate, error in zip(
                ids, fitting, pixels, world, estimates, errors, strict=True)
        ],
        'fit_error': statistics(errors[fitting]),
        'validation': {'status': 'measured' if np.any(~fitting) else 'not_provided',
                       'statistics': statistics(errors[~fitting])},
        'bbox_anchor': None,
        'points_file': str(Path(path).resolve()), 'points_sha256': source_hash,
        'calibrated_at_utc': datetime.now(timezone.utc).isoformat(),
    }


def save_calibration(path, entry, overwrite=False):
    """Atomically store only the selected camera while preserving other entries."""
    path = Path(path)
    before = path.read_bytes() if path.exists() else None
    data = yaml.safe_load(before) if before is not None else None
    if data is None:
        data = {'schema_version': 1, 'cameras': {}}
    if (
        not isinstance(data, dict) or type(data.get('schema_version')) is not int
        or data['schema_version'] != 1 or not isinstance(data.get('cameras'), dict)
    ):
        raise ValueError('Output must have schema_version: 1 and a cameras mapping')
    camera = entry['camera_id']
    if camera in data['cameras'] and not overwrite:
        raise ValueError(f'{camera} already exists; use --overwrite to replace it')
    data['cameras'][camera] = entry
    prefix = []
    if before is not None:
        for line in before.decode('utf-8').splitlines():
            if line.strip() and not line.lstrip().startswith('#'):
                break
            prefix.append(line)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode='w', encoding='utf-8', dir=path.parent,
            prefix=f'.{path.name}.', delete=False,
        ) as stream:
            temporary = Path(stream.name)
            if prefix:
                stream.write('\n'.join(prefix) + '\n')
            yaml.safe_dump(data, stream, allow_unicode=True, sort_keys=False)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.chmod(path.stat().st_mode & 0o777 if path.exists() else 0o644)
        current = path.read_bytes() if path.exists() else None
        if current != before:
            raise ValueError('Output changed during save; existing values were preserved')
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main(argv=None):
    """Print H from the coordinate file; save only when --output is supplied."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--points', type=Path, default=DEFAULT_POINTS)
    parser.add_argument('--camera', choices=('webcam1', 'webcam2'), default='webcam1')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--overwrite', action='store_true')
    args = parser.parse_args(argv)
    try:
        entry = calculate_homography(args.points, args.camera)
        print(f'{args.camera}: image pixels -> {entry["map_frame"]} metres')
        print(np.array(entry['homography']))
        print('Fit error (not independent validation):')
        print(yaml.safe_dump(entry['fit_error'], sort_keys=False).strip())
        print('Independent validation:')
        print(yaml.safe_dump(entry['validation'], sort_keys=False).strip())
        if args.output is not None:
            save_calibration(args.output, entry, overwrite=args.overwrite)
            print(f'Saved {args.camera} to {args.output.resolve()}')
        return 0
    except (ValueError, OSError, cv2.error, yaml.YAMLError) as exc:
        print(f'Calibration failed: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
