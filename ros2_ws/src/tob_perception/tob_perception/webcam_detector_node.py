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
# 고정 웹캠 영상에서 펌킨을 찾는 ROS 노드.
# [입출력]
# 입력: camera_device로 지정한 USB 웹캠을 OpenCV로 직접 읽는다.
# 출력: 카메라 출처와 촬영 시각을 유지한 탐지 결과.
# [구현]
# detector.py를 재사용하고 웹캠별 장치·해상도·처리 주기를 설정으로 받는다.
# 여러 웹캠은 같은 코드를 서로 다른 설정으로 실행한다.
# [실패 처리]
# 장치 열기·프레임 읽기 실패를 알리고 실패 프레임을 정상 관측으로 발행하지 않는다.
# [범위]
# 지도 좌표 계산과 부우 행동은 담당하지 않는다.
# 사용하지 않는 카메라 입력 방식이나 자동 장치 검색 기능까지 만들지 않는다.
# [완료 기준]
# 카메라별 출처, 탐지 있음·없음, 촬영 시각을 구분할 수 있다.

"""Capture a USB webcam and publish Pumpkin detections and optional JPEGs."""

import argparse
from copy import deepcopy
import math
from pathlib import Path
import sys
from time import monotonic_ns

from ament_index_python.packages import (
    get_package_share_directory,
    PackageNotFoundError,
)
import cv2
import numpy as np
from rcl_interfaces.msg import ParameterDescriptor
import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import (
    DurabilityPolicy,
    HistoryPolicy,
    QoSProfile,
    ReliabilityPolicy,
)
from rclpy.utilities import remove_ros_args
from sensor_msgs.msg import CompressedImage
from std_msgs.msg import Header
from tob_interfaces.msg import TargetObservation

from tob_perception.detector import Detector


# USB 웹캠을 직접 읽어 펌킨 관측과 선택적 디버그 영상을 발행한다.
class WebcamDetectorNode(Node):
    """Own one USB capture and one detector in a configurable ROS namespace."""

    # 설정과 모델을 검증하고 웹캠 장치, 발행기, 주기적 캡처 타이머를 준비한다.
    def __init__(self, debug=False, **node_options):
        """Validate startup settings before opening the device and timer."""
        super().__init__('webcam_detector_node', **node_options)
        self._capture = None
        self._timer = None
        self._debug_publisher = None
        self.capture_fault = False
        self._last_clock_ns = None
        self._last_acquired_ns = None
        try:
            defaults = {
                'camera_device': '',
                'camera_frame_id': '',
                'image_width': 0,
                'image_height': 0,
                'camera_fps': 0.0,
                'capture_rate_hz': 0.0,
                'image_timeout_s': 0.0,
                'model_path': '',
                'device': 0,
                'target_class_id': -1,
                'confidence_threshold': 0.5,
                'source': '',
                'detection_topic': 'perception/pumpkin_detection',
                'debug_image_topic': 'debug/image/compressed',
            }
            params = {
                name: self.declare_parameter(
                    name, default, ParameterDescriptor(read_only=True)
                ).value for name, default in defaults.items()
            }
            for name in (
                'camera_device', 'camera_frame_id', 'model_path', 'source',
                'detection_topic', 'debug_image_topic',
            ):
                if not isinstance(params[name], str) or not params[name].strip():
                    raise ValueError(f'{name} must be a nonempty string')
            camera_path = Path(params['camera_device'])
            if (
                not camera_path.is_absolute()
                or '..' in camera_path.parts
                or not str(camera_path).startswith('/dev/')
            ):
                raise ValueError('camera_device must be a local /dev/ device path')
            for name in ('image_width', 'image_height', 'target_class_id', 'device'):
                value = params[name]
                minimum = 1 if name in ('image_width', 'image_height') else 0
                if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
                    raise ValueError(f'{name} must be an integer >= {minimum}')
            for name in ('camera_fps', 'capture_rate_hz', 'image_timeout_s'):
                value = params[name]
                if (
                    isinstance(value, bool)
                    or not isinstance(value, (int, float))
                    or not math.isfinite(value)
                    or value < 0
                    or (name != 'camera_fps' and value == 0)
                ):
                    raise ValueError(f'{name} has an invalid rate or duration')
            if self.get_parameter('use_sim_time').value:
                raise ValueError('USB capture requires use_sim_time=false')

            try:
                package_dir = Path(get_package_share_directory('tob_perception'))
            except PackageNotFoundError:
                package_dir = Path(__file__).resolve().parents[1]
            model_path = Path(params['model_path']).expanduser()
            if not model_path.is_absolute():
                model_path = package_dir / model_path
            self._source = params['source']
            self._camera_frame = params['camera_frame_id']
            self._width = params['image_width']
            self._height = params['image_height']
            self._timeout_ns = int(params['image_timeout_s'] * 1e9)
            if self._timeout_ns < 1:
                raise ValueError('image_timeout_s must represent at least one nanosecond')
            self._detector = Detector(
                model_path=str(model_path),
                confidence_threshold=params['confidence_threshold'],
                device=params['device'],
                target_class_id=params['target_class_id'],
            )
            self._class_id = params['target_class_id']
            self._confidence_threshold = self._detector.confidence_threshold
            if debug:
                self._debug_class_name = str(self._detector._model.names[self._class_id])

            self._capture = cv2.VideoCapture(str(camera_path), cv2.CAP_V4L2)
            if not self._capture.isOpened():
                raise RuntimeError(f'Cannot open USB camera: {camera_path}')
            properties = [
                (cv2.CAP_PROP_FRAME_WIDTH, self._width, 'width'),
                (cv2.CAP_PROP_FRAME_HEIGHT, self._height, 'height'),
                (cv2.CAP_PROP_BUFFERSIZE, 1, 'buffer size'),
            ]
            if params['camera_fps'] > 0:
                properties.append((cv2.CAP_PROP_FPS, params['camera_fps'], 'FPS'))
            for property_id, value, label in properties:
                if not self._capture.set(property_id, value):
                    self.get_logger().warning(f'Camera did not accept requested {label}={value}')
            ret, frame = self._capture.read()
            if not ret:
                raise RuntimeError('USB camera startup read failed')
            width, height = self._validate_frame(frame)
            if (width, height) != (self._width, self._height):
                raise ValueError(f'Camera resolution {width}x{height} differs from requested size')

            qos = QoSProfile(
                reliability=ReliabilityPolicy.RELIABLE,
                durability=DurabilityPolicy.VOLATILE,
                history=HistoryPolicy.KEEP_LAST,
                depth=1,
            )
            self._publisher = self.create_publisher(
                TargetObservation, params['detection_topic'], qos
            )
            if debug:
                self._debug_publisher = self.create_publisher(
                    CompressedImage, params['debug_image_topic'], qos
                )
            self._timer = self.create_timer(
                1.0 / params['capture_rate_hz'], self._capture_callback
            )
            self.get_logger().info(
                f'{self.get_fully_qualified_name()}: {camera_path}, '
                f'backend={self._capture.getBackendName()}, '
                f'source={self._source}, frame={self._camera_frame}, '
                f'size={width}x{height}, '
                f'FPS requested={params["camera_fps"]} '
                f'reported={self._capture.get(cv2.CAP_PROP_FPS)}, '
                f'GPU={params["device"]}, model={model_path}, '
                f'detection={self._publisher.topic_name}, '
                f'debug={self._debug_publisher.topic_name if debug else "off"}'
            )
        except Exception:
            self.destroy_node()
            raise

    # 프레임이 유효한 uint8 BGR 이미지인지 검사하고 너비와 높이를 반환한다.
    @staticmethod
    def _validate_frame(frame):
        """Return actual dimensions only for a nonempty uint8 BGR array."""
        if (
            not isinstance(frame, np.ndarray)
            or frame.dtype != np.uint8
            or frame.ndim != 3
            or frame.shape[2] != 3
            or frame.shape[0] == 0
            or frame.shape[1] == 0
        ):
            raise ValueError('Camera frame must be a nonempty HxWx3 uint8 BGR array')
        return frame.shape[1], frame.shape[0]

    # ROS 시각의 역행을 감지해 이전 획득 시각을 초기화하고 현재 시각과 역행 여부를 반환한다.
    def _observe_clock(self):
        now = self.get_clock().now().nanoseconds
        rewound = self._last_clock_ns is not None and now < self._last_clock_ns
        self._last_clock_ns = now
        if rewound:
            self._last_acquired_ns = None
        return now, rewound

    # ROS 시각과 단조 시각을 기준으로 프레임이 유효 시간 안에 있는지 확인한다.
    def _fresh(self, stamp_ns, acquired_mono):
        now, rewound = self._observe_clock()
        return (
            not rewound
            and 0 <= now - stamp_ns <= self._timeout_ns
            and 0 <= monotonic_ns() - acquired_mono <= self._timeout_ns
        )

    # 카메라 장애 상태를 설정하고 캡처 타이머를 중단한 뒤 오류 원인을 기록한다.
    def _capture_failed(self, reason):
        self.capture_fault = True
        if self._timer is not None:
            self._timer.cancel()
        self.get_logger().error(f'USB camera failure: {reason}')

    # 새 프레임의 시각·해상도를 검증하고 추론한 뒤 유효 시간 안의 관측만 발행한다.
    def _capture_callback(self):
        """Read a new frame; never refresh or republish an old observation."""
        if self.capture_fault:
            return
        start_ros, _ = self._observe_clock()
        start_mono = monotonic_ns()
        try:
            if not self._capture.isOpened():
                raise RuntimeError('Camera closed')
            ret, frame = self._capture.read()
        except Exception as exc:
            self._capture_failed(str(exc))
            return
        acquired_ros, rewound = self._observe_clock()
        acquired_mono = monotonic_ns()
        if not ret or frame is None or (isinstance(frame, np.ndarray) and frame.size == 0):
            self._capture_failed('Frame read failed or returned an empty frame')
            return
        if (
            rewound or acquired_ros < start_ros or acquired_ros <= 0
            or acquired_mono - start_mono > self._timeout_ns
            or (self._last_acquired_ns is not None and acquired_ros <= self._last_acquired_ns)
        ):
            self.get_logger().debug('Frame skipped: clock or read duration invalid')
            return
        self._last_acquired_ns = acquired_ros
        header = Header()
        header.stamp.sec, header.stamp.nanosec = divmod(acquired_ros, 1_000_000_000)
        header.frame_id = self._camera_frame
        try:
            width, height = self._validate_frame(frame)
            if (width, height) != (self._width, self._height):
                self._capture_failed(f'Resolution changed to {width}x{height}')
                return
            candidates = self._detector.detect(frame)
            observation = TargetObservation()
            observation.header = deepcopy(header)
            observation.source = self._source
            if candidates:
                best = max(candidates, key=lambda item: item.confidence)
                if (
                    best.class_id != self._class_id
                    or not math.isfinite(best.confidence)
                    or not self._confidence_threshold <= best.confidence <= 1.0
                    or len(best.bbox) != 4
                    or not all(math.isfinite(value) for value in best.bbox)
                ):
                    raise ValueError('Invalid detection class, confidence or bbox')
                x1, y1, x2, y2 = best.bbox
                if x2 <= x1 or y2 <= y1:
                    raise ValueError('Detection bbox is reversed or empty')
                x1, x2 = np.clip([x1, x2], 0, width).tolist()
                y1, y2 = np.clip([y1, y2], 0, height).tolist()
                if x2 <= x1 or y2 <= y1:
                    raise ValueError('Detection bbox is outside the image')
                observation.detected = True
                observation.confidence = float(best.confidence)
                observation.bbox_center_x = (x1 + x2) / (2 * width)
                observation.bbox_center_y = (y1 + y2) / (2 * height)
                observation.bbox_width = (x2 - x1) / width
                observation.bbox_height = (y2 - y1) / height
            if not self._fresh(acquired_ros, acquired_mono):
                self.get_logger().debug('Frame expired before detection publication')
                return
            self._publisher.publish(observation)
        except Exception as exc:
            self.get_logger().error(f'Frame processing failed: {exc}')
            return
        if self._debug_publisher is not None:
            self._publish_debug(frame, observation, acquired_ros, acquired_mono)

    # 탐지 정보를 그린 JPEG를 생성하고 프레임이 아직 유효할 때 디버그 영상으로 발행한다.
    def _publish_debug(self, frame, observation, stamp_ns, acquired_mono):
        try:
            annotated = frame.copy()
            if observation.detected:
                height, width = annotated.shape[:2]
                cx = observation.bbox_center_x * width
                cy = observation.bbox_center_y * height
                bw = observation.bbox_width * width
                bh = observation.bbox_height * height
                x1 = max(0, min(width - 1, round(cx - bw / 2)))
                y1 = max(0, min(height - 1, round(cy - bh / 2)))
                x2 = max(0, min(width - 1, round(cx + bw / 2)))
                y2 = max(0, min(height - 1, round(cy + bh / 2)))
                cv2.rectangle(annotated, (x1, y1), (x2, y2), (0, 255, 0), 2)
                cv2.putText(
                    annotated,
                    f'{self._debug_class_name} {observation.confidence:.2f}',
                    (x1, max(15, y1 - 8)), cv2.FONT_HERSHEY_SIMPLEX,
                    0.5, (0, 255, 0), 1, cv2.LINE_AA,
                )
            success, encoded = cv2.imencode('.jpg', annotated)
            if not success or encoded is None or encoded.size == 0:
                raise RuntimeError('Debug JPEG encoding failed')
            message = CompressedImage()
            message.header = deepcopy(observation.header)
            message.format = 'bgr8; jpeg compressed bgr8'
            message.data = encoded.tobytes()
            if self._fresh(stamp_ns, acquired_mono):
                self._debug_publisher.publish(message)
        except Exception as exc:
            self.get_logger().error(f'Debug image processing failed: {exc}')

    # 캡처 타이머를 중단하고 웹캠 장치를 해제한 뒤 ROS 노드를 정리한다.
    def destroy_node(self):
        """Cancel capture scheduling and release the device on every exit."""
        if self._timer is not None:
            self._timer.cancel()
        if self._capture is not None:
            capture, self._capture = self._capture, None
            try:
                capture.release()
            except Exception as exc:
                self.get_logger().error(f'Camera release failed: {exc}')
        return super().destroy_node()


# ROS 노드를 실행하고 카메라 장애를 프로세스 실패로 처리하며 종료 시 자원을 정리한다.
def main(args=None):
    """Run USB capture and report device faults as process failures."""
    argv = sys.argv if args is None else ['webcam_detector_node', *args]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--debug', action='store_true', help='publish annotated JPEG frames')
    options = parser.parse_args(remove_ros_args(args=argv)[1:])
    rclpy.init(args=argv)
    node = None
    try:
        node = WebcamDetectorNode(debug=options.debug)
        while rclpy.ok() and not node.capture_fault:
            rclpy.spin_once(node)
        if node.capture_fault:
            raise RuntimeError('USB capture stopped after a device fault')
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    except Exception as exc:
        rclpy.logging.get_logger('webcam_detector_node').error(str(exc))
        raise SystemExit(1) from exc
    finally:
        if node is not None:
            node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
