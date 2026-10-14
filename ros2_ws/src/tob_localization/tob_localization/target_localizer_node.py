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
# 탐지 시각에 가까운 두 로봇의 지도 위치를 결합한다.
# [입출력]
# 입력: 탐지 결과, Pumpkin 및 Boo의 PoseStamped.
# 출력: Pumpkin 위치와 두 기준점 사이 평면 거리를 포함한 TargetObservation.
# [구현]
# 제한된 두 위치 버퍼에서 촬영 시각에 가장 가까운 샘플을 선택한다.
# 시각, 최신성, 좌표계와 유한값을 확인한 경우만 위치 및 거리를 유효하게 발행한다.
# [실패 처리]
# 위치 누락·만료·시각 불일치·잘못된 좌표는 map_valid=false로 전달한다.
# [범위]
# 탐지가 없으면 위치를 새 추격 관측으로 제공하지 않는다.
# 영상·깊이·TF 처리, 보간·외삽 및 센서 융합을 추가하지 않는다.
# [완료 기준]
# 감지와 위치 결합 성공을 구분하고 원본 시각과 평면 거리 의미를 유지한다.

"""Join visual detections with bounded histories of two robot map poses."""

import math
from collections import deque
from copy import deepcopy
from time import monotonic_ns

from geometry_msgs.msg import PoseStamped

from rcl_interfaces.msg import ParameterDescriptor

import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import (
    DurabilityPolicy, HistoryPolicy, QoSProfile, ReliabilityPolicy,
)

from tob_interfaces.msg import TargetObservation


# ROS 타임스탬프의 초와 나노초를 하나의 나노초 값으로 변환한다.
def _stamp_ns(stamp):
    return stamp.sec * 1_000_000_000 + stamp.nanosec


# 탐지 시각에 가까운 두 로봇의 자세를 결합해 펌킨 위치와 평면 거리를 발행한다.
class TargetLocalizerNode(Node):
    """Compute map observations only when a fresh detection is received."""

    # 시간 제한과 자세 버퍼를 설정하고 두 로봇의 자세 및 탐지 결과를 구독한다.
    def __init__(self):
        """Configure fixed-size pose histories and three input subscriptions."""
        super().__init__('target_localizer_node')
        try:
            defaults = {
                'detection_topic': '/tob/perception/pumpkin_detection',
                'boo_pose_topic': '/tob/boo/pose',
                'pumpkin_pose_topic': '/tob/pumpkin/pose',
                'observation_topic': '/tob/target/observation',
                'map_frame': 'map',
                'pose_buffer_duration_s': 5.0,
                'pose_buffer_max_samples': 100,
                'detection_timeout_s': 1.0,
                'pose_timeout_s': 1.0,
                'max_detection_pose_delta_s': 0.5,
                'max_pose_pair_delta_s': 0.3,
                'future_tolerance_s': 0.1,
            }
            params = {
                key: self.declare_parameter(
                    key, value, ParameterDescriptor(read_only=True)
                ).value
                for key, value in defaults.items()
            }
            for name in (
                'detection_topic', 'boo_pose_topic', 'pumpkin_pose_topic',
                'observation_topic', 'map_frame',
            ):
                if not isinstance(params[name], str) or not params[name].strip():
                    raise ValueError(f'{name} must be a nonempty string')
            count = params['pose_buffer_max_samples']
            if isinstance(count, bool) or not isinstance(count, int) or count <= 0:
                raise ValueError('pose_buffer_max_samples must be a positive integer')
            self._limits = {}
            for name, value in params.items():
                if name.endswith('_s'):
                    if not math.isfinite(value) or value < 0:
                        raise ValueError(f'{name} must be finite and nonnegative')
                    if name in (
                        'pose_buffer_duration_s', 'detection_timeout_s', 'pose_timeout_s'
                    ) and value == 0:
                        raise ValueError(f'{name} must be positive')
                    self._limits[name] = int(value * 1e9)
            self._map_frame = params['map_frame']
            self._poses = {'boo': deque(maxlen=count), 'pumpkin': deque(maxlen=count)}
            self._last_clock_ns = None
            self._last_detection_ns = None
            qos = QoSProfile(
                reliability=ReliabilityPolicy.RELIABLE,
                durability=DurabilityPolicy.VOLATILE,
                history=HistoryPolicy.KEEP_LAST,
                depth=1,
            )
            self._publisher = self.create_publisher(
                TargetObservation, params['observation_topic'], qos
            )
            self._input_subscriptions = [
                self.create_subscription(
                    PoseStamped, params['boo_pose_topic'],
                    lambda message: self._pose_callback('boo', message), qos
                ),
                self.create_subscription(
                    PoseStamped, params['pumpkin_pose_topic'],
                    lambda message: self._pose_callback('pumpkin', message), qos
                ),
                self.create_subscription(
                    TargetObservation, params['detection_topic'],
                    self._detection_callback, qos
                ),
            ]
        except Exception:
            self.destroy_node()
            raise

    # 현재 ROS 시각을 반환하고 시각이 역행하면 자세 이력과 마지막 탐지 시각을 초기화한다.
    def _now_ns(self):
        now = self.get_clock().now().nanoseconds
        if self._last_clock_ns is not None and now < self._last_clock_ns:
            for buffer in self._poses.values():
                buffer.clear()
            self._last_detection_ns = None
        self._last_clock_ns = now
        return now

    # 타임스탬프가 양수이고 미래 허용 범위와 유효 시간 안에 있는지 확인한다.
    def _fresh(self, stamp, now, timeout):
        return stamp > 0 and -self._limits['future_tolerance_s'] <= now - stamp <= timeout

    # 자세의 좌표계가 지정된 지도 프레임이고 위치·회전 값이 모두 유한한지 확인한다.
    def _valid_pose(self, pose):
        point = pose.pose.position
        rotation = pose.pose.orientation
        return pose.header.frame_id == self._map_frame and all(
            math.isfinite(value) for value in (
                point.x, point.y, point.z,
                rotation.x, rotation.y, rotation.z, rotation.w,
            )
        )

    # 촬영 시각 또는 수신 후 경과 시간이 보관 기간을 넘은 자세 샘플을 제거한다.
    def _prune(self, robot, now, received):
        buffer = self._poses[robot]
        duration = self._limits['pose_buffer_duration_s']
        kept = [sample for sample in buffer if (
            now - sample[0] <= duration and received - sample[1] <= duration
        )]
        buffer.clear()
        buffer.extend(kept)

    # 유효한 새 자세를 로봇별 버퍼에 저장하고 잘못된 입력이면 해당 이력을 비운다.
    def _pose_callback(self, robot, message):
        now = self._now_ns()
        received = monotonic_ns()
        stamp = _stamp_ns(message.header.stamp)
        if not self._valid_pose(message) or not self._fresh(
            stamp, now, self._limits['pose_timeout_s']
        ):
            # An invalid current input must not silently reuse earlier valid poses.
            self._poses[robot].clear()
            return
        self._prune(robot, now, received)
        buffer = self._poses[robot]
        if any(sample[0] == stamp for sample in buffer):
            return  # Repeated stamps must not refresh receipt-based validity.
        buffer.append((stamp, received, deepcopy(message)))

    # 최신성과 시각 차이 조건을 만족하는 자세 중 탐지 시각에 가장 가까운 샘플을 선택한다.
    def _select_pose(self, robot, detection_stamp, now, received):
        self._prune(robot, now, received)
        eligible = [sample for sample in self._poses[robot] if (
            self._fresh(sample[0], now, self._limits['pose_timeout_s'])
            and received - sample[1] <= self._limits['pose_timeout_s']
            and abs(sample[0] - detection_stamp)
            <= self._limits['max_detection_pose_delta_s']
        )]
        if not eligible:
            return None
        return min(eligible, key=lambda sample: (
            abs(sample[0] - detection_stamp), sample[0] > detection_stamp
        ))

    # 새로운 탐지에 두 자세를 결합하고 조건을 만족하면 펌킨 지도 위치와 거리를 발행한다.
    def _detection_callback(self, message):
        now = self._now_ns()
        received = monotonic_ns()
        stamp = _stamp_ns(message.header.stamp)
        if not self._fresh(stamp, now, self._limits['detection_timeout_s']):
            return
        if self._last_detection_ns is not None and stamp <= self._last_detection_ns:
            return
        self._last_detection_ns = stamp
        output = TargetObservation()
        output.header = deepcopy(message.header)
        output.source = message.source
        output.detected = message.detected
        if message.detected:
            for field in (
                'confidence', 'bbox_center_x', 'bbox_center_y', 'bbox_width', 'bbox_height'
            ):
                setattr(output, field, getattr(message, field))
            boo = self._select_pose('boo', stamp, now, received)
            pumpkin = self._select_pose('pumpkin', stamp, now, received)
            if boo is not None and pumpkin is not None and (
                abs(boo[0] - pumpkin[0]) <= self._limits['max_pose_pair_delta_s']
            ):
                point = pumpkin[2].pose.position
                origin = boo[2].pose.position
                distance = math.hypot(point.x - origin.x, point.y - origin.y)
                # The wire field is float32 even though calculation uses doubles.
                if math.isfinite(distance) and distance <= 3.4028234663852886e38:
                    output.target_position.header = deepcopy(pumpkin[2].header)
                    output.target_position.point = deepcopy(point)
                    output.distance_m = distance
                    output.map_valid = True
        self._publisher.publish(output)


# ROS 위치 결합 노드를 구동하고 종료 시 자원을 정리하며 종료 코드를 반환한다.
def main(args=None):
    """Run the localizer without a periodic observation publishing timer."""
    rclpy.init(args=args)
    node = None
    try:
        node = TargetLocalizerNode()
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    except Exception as exc:
        rclpy.logging.get_logger('target_localizer_node').error(f'Localizer stopped: {exc}')
        return 1
    finally:
        if node is not None:
            node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
