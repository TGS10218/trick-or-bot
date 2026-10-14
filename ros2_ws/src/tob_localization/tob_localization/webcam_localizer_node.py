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
# 고정 웹캠의 펌킨 탐지 위치를 호모그래피로 지도 좌표로 변환한다.
# [입출력]
# 입력: 웹캠 탐지 결과, camera_mapping.yaml.
# 출력: 웹캠 제보 출처의 TargetObservation.
# [구현]
# 보정 해상도와 실제 영상 조건을 확인한다.
# 지도상의 바닥 위치를 대표하는 픽셀 선택 방법을 정하고 변환을 적용한다.
# 대표 픽셀과 보정 기준은 calibrate_webcam.py와 일치시킨다.
# [실패 처리]
# 보정 누락·해상도 불일치·변환 분모 이상·유한값 아닌 결과를 거부한다.
# 미탐지·오래된 입력을 새로운 유효 제보로 발행하지 않는다.
# [범위]
# 보정값을 실행 중 자동 재학습하지 않으며 부우의 직접 시야로 취급하지 않는다.
# [완료 기준]
# 검증점의 변환 오차를 확인하고 잘못된 입력에서 유효 좌표가 발행되지 않는다.
"""Convert one webcam's normalized detections to calibrated planar map XY."""

from copy import deepcopy
import math
from pathlib import Path
from time import monotonic_ns

from ament_index_python.packages import get_package_share_directory
import cv2
import numpy as np
from rcl_interfaces.msg import ParameterDescriptor, SetParametersResult
import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, HistoryPolicy, QoSProfile, ReliabilityPolicy
from tob_interfaces.msg import TargetObservation
import yaml


# 카메라 보정 파일의 규격·영상 조건·변환 행렬·유효 영역을 검증하고 보정값을 반환한다.
def _load_calibration(path, camera):
    """Read the existing calibration schema and reject incompatible geometry."""
    data = yaml.safe_load(path.read_text())
    if not isinstance(data, dict) or type(data.get('schema_version')) is not int:
        raise ValueError('Calibration requires schema_version: 1')
    if data['schema_version'] != 1 or not isinstance(data.get('cameras'), dict):
        raise ValueError('Unsupported calibration schema')
    entry = data['cameras'].get(camera)
    if not isinstance(entry, dict) or entry.get('camera_id') != camera:
        raise ValueError(f'Calibration missing camera {camera}')
    for name in ('source', 'camera_frame_id'):
        if not isinstance(entry.get(name), str) or not entry[name].strip():
            raise ValueError(f'Calibration requires {name}')
    for name, expected in (
        ('map_frame', 'map'), ('map_units', 'm'), ('plane', 'parallel_to_ground'),
        ('map_position_reference', 'base_link'),
        ('transform_direction', 'image_pixels_to_map_metres'),
    ):
        if entry.get(name) != expected:
            raise ValueError(f'Calibration {name} must be {expected}')
    plane_height = entry.get('target_plane_height_m')
    if (
        type(plane_height) not in (int, float) or not math.isfinite(plane_height)
        or plane_height <= 0
    ):
        raise ValueError('Calibration requires a finite positive target_plane_height_m')
    if entry.get('bbox_anchor') not in (None, 'bottom_center'):
        raise ValueError('Only bottom_center is supported')
    processing = entry.get('image_processing')
    if not isinstance(processing, dict) or any(
        processing.get(key) is not False for key in ('crop', 'resize', 'flip', 'undistort')
    ):
        raise ValueError('Calibration must use unmodified original images')
    size = entry.get('image_size')
    if not isinstance(size, dict) or any(
        type(size.get(key)) is not int or size[key] <= 0 for key in ('width', 'height')
    ):
        raise ValueError('Calibration image dimensions must be positive integers')
    width, height = size['width'], size['height']
    matrix = entry.get('homography')
    polygon = entry.get('valid_image_polygon_px')
    for name, values in (('homography', matrix), ('valid_image_polygon_px', polygon)):
        if not isinstance(values, list) or not values or any(
            not isinstance(row, list) or any(
                type(value) not in (int, float) or not math.isfinite(value) for value in row
            ) for row in values
        ):
            raise ValueError(f'Invalid numeric calibration {name}')
    matrix = np.asarray(matrix, dtype=np.float64)
    if matrix.shape != (3, 3):
        raise ValueError('Homography must be 3x3')
    scale = np.max(np.abs(matrix))
    if scale == 0:
        raise ValueError('Homography cannot be zero')
    matrix = matrix / scale
    if np.linalg.matrix_rank(matrix) != 3:
        raise ValueError('Homography must be nonsingular')
    polygon = np.asarray(polygon, dtype=np.float64)
    if (
        polygon.ndim != 2 or polygon.shape[1] != 2 or len(polygon) < 3
        or not np.isfinite(polygon.astype(np.float32)).all()
        or np.any(polygon < 0) or np.any(polygon >= [width, height])
        or len(np.unique(polygon, axis=0)) != len(polygon)
    ):
        raise ValueError('Invalid calibration polygon')
    contour = polygon.astype(np.float32).reshape(-1, 1, 2)
    if not cv2.isContourConvex(contour) or cv2.contourArea(contour) <= 0:
        raise ValueError('Calibration polygon must be simple, convex and nonempty')
    return entry['source'], entry['camera_frame_id'], width, height, matrix, contour


# 웹캠 탐지 박스의 하단 중앙을 보정된 지도 좌표로 변환해 관측을 발행한다.
class WebcamLocalizerNode(Node):
    """Own one calibration, one detection subscription and one map publisher."""

    # 고정 설정과 카메라 보정값을 로딩하고 탐지 구독 및 지도 관측 발행기를 준비한다.
    def __init__(self, **node_options):
        """Load fixed configuration before creating any ROS data connections."""
        super().__init__('webcam_localizer_node', **node_options)
        try:
            params = {
                key: self.declare_parameter(
                    key, default, ParameterDescriptor(read_only=True)).value
                for key, default in {
                    'camera_id': '', 'calibration_file': 'config/camera_mapping.yaml',
                    'detection_timeout_s': 0.0, 'future_tolerance_s': 0.0,
                }.items()
            }
            for name in ('camera_id', 'calibration_file'):
                if not isinstance(params[name], str) or not params[name].strip():
                    raise ValueError(f'{name} must be a nonempty string')
            for name in ('detection_timeout_s', 'future_tolerance_s'):
                value = params[name]
                if (
                    type(value) not in (int, float) or not math.isfinite(value)
                    or value < 0 or (name == 'detection_timeout_s' and value == 0)
                ):
                    raise ValueError(f'Invalid {name}')
            self._timeout_ns = int(params['detection_timeout_s'] * 1e9)
            self._future_ns = int(params['future_tolerance_s'] * 1e9)
            if self._timeout_ns < 1:
                raise ValueError('Timeout must represent at least one nanosecond')
            if self.get_parameter('use_sim_time').value:
                raise ValueError('Webcam localization requires use_sim_time=false')
            self.add_on_set_parameters_callback(self._validate_clock_parameter)
            path = Path(params['calibration_file']).expanduser()
            if not path.is_absolute():
                path = Path(get_package_share_directory('tob_localization')) / path
            (self._source, self._camera_frame, self._width, self._height,
             self._matrix, self._polygon) = _load_calibration(path, params['camera_id'])
            self._last_clock_ns = None
            self._last_detection_ns = None
            qos = QoSProfile(
                depth=1, reliability=ReliabilityPolicy.RELIABLE,
                durability=DurabilityPolicy.VOLATILE, history=HistoryPolicy.KEEP_LAST)
            self._publisher = self.create_publisher(
                TargetObservation, '/tob/target/webcam_observation', qos)
            self._subscription = self.create_subscription(
                TargetObservation, 'perception/pumpkin_detection',
                self._detection_callback, qos)
            self.get_logger().info(
                f'{self.get_fully_qualified_name()}: calibration={path}, '
                f'source={self._source}, frame={self._camera_frame}, '
                f'size={self._width}x{self._height}, map=map, anchor=bottom_center, '
                f'input={self._subscription.topic_name}, output={self._publisher.topic_name}')
        except Exception:
            self.destroy_node()
            raise

    # 실행 중 시뮬레이션 시각을 활성화하는 파라미터 변경을 거부한다.
    @staticmethod
    def _validate_clock_parameter(parameters):
        return SetParametersResult(
            successful=not any(p.name == 'use_sim_time' and p.value for p in parameters),
            reason='Webcam localization requires use_sim_time=false')

    # 현재 ROS 시각과 역행 여부를 반환하고 역행 시 마지막 탐지 시각을 초기화한다.
    def _observe_clock(self):
        now = self.get_clock().now().nanoseconds
        rewound = self._last_clock_ns is not None and now < self._last_clock_ns
        self._last_clock_ns = now
        if rewound:
            self._last_detection_ns = None
        return now, rewound

    # 탐지 박스를 검증하고 유효 영역 안의 하단 중앙 픽셀을 호모그래피로 지도 좌표에 변환한다.
    def _bbox_to_map(self, message):
        cx, cy, bw, bh = (
            message.bbox_center_x, message.bbox_center_y,
            message.bbox_width, message.bbox_height)
        if (
            not all(math.isfinite(v) for v in (message.confidence, cx, cy, bw, bh))
            or not 0 <= message.confidence <= 1 or not 0 <= cx <= 1 or not 0 <= cy <= 1
            or not 0 < bw <= 1 or not 0 < bh <= 1
            or cx - bw / 2 < -1e-6 or cy - bh / 2 < -1e-6
            or cx + bw / 2 > 1 + 1e-6 or cy + bh / 2 > 1 + 1e-6
        ):
            raise ValueError('Invalid confidence or normalized bbox')
        u, v = cx * self._width, (cy + bh / 2) * self._height
        if not (0 <= u < self._width and 0 <= v < self._height):
            return None
        if cv2.pointPolygonTest(self._polygon, (u, v), False) < 0:
            return None
        pixel = np.array([u, v, 1], dtype=np.float64)
        projected = self._matrix @ pixel
        tolerance = 1e-12 * np.linalg.norm(self._matrix[2]) * np.linalg.norm(pixel)
        if abs(projected[2]) <= tolerance:
            return None
        point = projected[:2] / projected[2]
        return point if np.isfinite(point).all() else None

    # 출처·시각이 유효한 새 탐지를 지도 좌표로 변환하고 위치 유효 여부를 포함해 발행한다.
    def _detection_callback(self, message):
        """Publish fresh coordinates or a fresh invalid map result, never a distance."""
        now, rewound = self._observe_clock()
        received = monotonic_ns()
        stamp = message.header.stamp.sec * 1_000_000_000 + message.header.stamp.nanosec
        if (
            rewound or message.source != self._source
            or message.header.frame_id != self._camera_frame or message.map_valid
            or not 0 <= message.header.stamp.nanosec < 1_000_000_000 or stamp <= 0
            or not -self._future_ns <= now - stamp <= self._timeout_ns
            or (self._last_detection_ns is not None and stamp <= self._last_detection_ns)
        ):
            return
        try:
            point = None
            if message.detected:
                point = self._bbox_to_map(message)
            elif any(getattr(message, name) != 0 for name in (
                'confidence', 'bbox_center_x', 'bbox_center_y', 'bbox_width', 'bbox_height'
            )):
                raise ValueError('Absent detection must have zero confidence and bbox')
            self._last_detection_ns = stamp
            output = TargetObservation()
            output.header = deepcopy(message.header)
            output.source = message.source
            output.detected = message.detected
            if message.detected:
                for name in (
                    'confidence', 'bbox_center_x', 'bbox_center_y', 'bbox_width', 'bbox_height'
                ):
                    setattr(output, name, getattr(message, name))
                if point is not None:
                    output.target_position.header.stamp = deepcopy(message.header.stamp)
                    output.target_position.header.frame_id = 'map'
                    output.target_position.point.x = float(point[0])
                    output.target_position.point.y = float(point[1])
                    output.map_valid = True
            now, rewound = self._observe_clock()
            if (
                rewound or not -self._future_ns <= now - stamp <= self._timeout_ns
                or not 0 <= monotonic_ns() - received <= self._timeout_ns
            ):
                return
            self._publisher.publish(output)
        except Exception as exc:
            self.get_logger().error(f'Webcam {message.source} stamp={stamp}: {exc}')


# ROS 웹캠 위치 변환 노드를 구동하고 시작 오류를 실패로 처리하며 종료 자원을 정리한다.
def main(args=None):
    """Run the coordinate-only localizer and return a failing exit code on startup errors."""
    rclpy.init(args=args)
    node = None
    try:
        node = WebcamLocalizerNode()
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    except Exception as exc:
        rclpy.logging.get_logger('webcam_localizer_node').error(str(exc))
        raise SystemExit(1) from exc
    finally:
        if node is not None:
            node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
