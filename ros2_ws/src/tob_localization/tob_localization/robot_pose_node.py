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
# AMCL·오도메트리·TF로 구성된 위치추정 결과에서 로봇의 지도상 자세를 제공한다.
# [입출력]
# 입력: 해당 로봇의 TF와 필요한 위치추정 상태.
# 출력: 시각과 좌표계가 명확한 위치·방향 및 명세에서 정한 유효성 정보.
# [구현]
# 같은 코드를 펌킨용과 부우용으로 각각 실행한다.
# 로봇별 TF 연결과 프레임 이름을 설정으로 받고 지도상 자세를 조회한다.
# [실패 처리]
# TF 누락·조회 실패·데이터 만료 시 정상 위치로 취급하지 않는다.
# 실패했다고 원점이나 이전 위치를 새 유효 위치처럼 발행하지 않는다.
# [범위]
# AMCL을 새로 구현하거나 별도 센서 융합 필터를 추가하지 않는다.
# [완료 기준]
# 두 로봇 위치가 구분되고 TF 단절 시 해당 위치가 유효하지 않음을 알 수 있다.

"""Publish timestamped map poses from a robot's isolated TF tree."""

import math

from geometry_msgs.msg import PoseStamped

from rcl_interfaces.msg import ParameterDescriptor

import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import (
    DurabilityPolicy, HistoryPolicy, QoSProfile, ReliabilityPolicy,
)
from rclpy.time import Time

from tf2_ros import Buffer, TransformException, TransformListener


# 로봇의 TF에서 지도 기준 위치와 방향을 조회해 시각이 포함된 자세를 발행한다.
class RobotPoseNode(Node):
    """Query map-to-base TF at a configurable rate without waiting for TF."""

    # 시작 설정을 검증하고 TF 버퍼·리스너, 자세 발행기와 조회 타이머를 준비한다.
    def __init__(self):
        """Validate startup settings and create an independent TF buffer."""
        super().__init__('robot_pose_node')
        self._listener = None
        try:
            defaults = {
                'map_frame': 'map',
                'base_frame': 'base_link',
                'pose_topic': '',
                'publish_rate_hz': 10.0,
                'tf_max_age_s': 1.0,
                'tf_future_tolerance_s': 0.1,
            }
            settings = {
                name: self.declare_parameter(
                    name, value, ParameterDescriptor(read_only=True)
                ).value
                for name, value in defaults.items()
            }
            for name in ('map_frame', 'base_frame', 'pose_topic'):
                value = settings[name]
                if not isinstance(value, str) or not value.strip():
                    raise ValueError(f'{name} must be a nonempty string')
            for name in ('map_frame', 'base_frame'):
                if settings[name].startswith('/') or ' ' in settings[name]:
                    raise ValueError(f'{name} must be a TF frame without a leading slash')
            if settings['map_frame'] == settings['base_frame']:
                raise ValueError('map_frame and base_frame must differ')
            for name in ('publish_rate_hz', 'tf_max_age_s', 'tf_future_tolerance_s'):
                value = settings[name]
                if not math.isfinite(value) or value < 0:
                    raise ValueError(f'{name} must be finite and nonnegative')
            if settings['publish_rate_hz'] == 0 or settings['tf_max_age_s'] == 0:
                raise ValueError('publish_rate_hz and tf_max_age_s must be positive')

            self._map_frame = settings['map_frame']
            self._base_frame = settings['base_frame']
            self._max_age_ns = int(settings['tf_max_age_s'] * 1e9)
            self._future_ns = int(settings['tf_future_tolerance_s'] * 1e9)
            self._last_stamp_ns = None
            self._last_clock_ns = None
            self._buffer = Buffer(node=self)
            self._listener = TransformListener(self._buffer, self, spin_thread=False)
            qos = QoSProfile(
                reliability=ReliabilityPolicy.RELIABLE,
                durability=DurabilityPolicy.VOLATILE,
                history=HistoryPolicy.KEEP_LAST,
                depth=1,
            )
            self._publisher = self.create_publisher(PoseStamped, settings['pose_topic'], qos)
            self._timer = self.create_timer(
                1.0 / settings['publish_rate_hz'], self._publish_pose
            )
            pose_topic = settings['pose_topic']
            rate_hz = settings['publish_rate_hz']
            self.get_logger().info(
                f'{self._map_frame} -> {self._base_frame}: '
                f'{pose_topic} at up to {rate_hz} Hz'
            )
        except Exception:
            self.destroy_node()
            raise

    # TF의 시각과 좌표·회전을 검증하고 새로운 유효 자세만 원본 시각으로 발행한다.
    def _publish_pose(self):
        """Publish only fresh, finite TF poses with a new original timestamp."""
        now_ns = self.get_clock().now().nanoseconds
        if self._last_clock_ns is not None and now_ns < self._last_clock_ns:
            self._last_stamp_ns = None
        self._last_clock_ns = now_ns
        try:
            transform = self._buffer.lookup_transform(
                self._map_frame, self._base_frame, Time()
            )
            stamp = transform.header.stamp
            stamp_ns = stamp.sec * 1_000_000_000 + stamp.nanosec
            age_ns = now_ns - stamp_ns
            if stamp_ns <= 0 or age_ns > self._max_age_ns or age_ns < -self._future_ns:
                raise ValueError('TF timestamp is zero, expired, or too far in the future')
            if self._last_stamp_ns is not None and stamp_ns <= self._last_stamp_ns:
                return
            translation = transform.transform.translation
            rotation = transform.transform.rotation
            values = (
                translation.x, translation.y, translation.z,
                rotation.x, rotation.y, rotation.z, rotation.w,
            )
            if not all(math.isfinite(value) for value in values):
                raise ValueError('TF contains nonfinite coordinates')
            norm = math.sqrt(sum(value * value for value in values[3:]))
            if not math.isclose(norm, 1.0, rel_tol=1e-3):
                raise ValueError('TF rotation is not a unit quaternion')

            pose = PoseStamped()
            pose.header = transform.header
            pose.pose.position.x = translation.x
            pose.pose.position.y = translation.y
            pose.pose.position.z = translation.z
            pose.pose.orientation = rotation
            self._publisher.publish(pose)
            self._last_stamp_ns = stamp_ns
        except (TransformException, ValueError) as exc:
            self.get_logger().warning(f'Pose unavailable: {exc}', throttle_duration_sec=5.0)

    # TF 리스너의 구독을 해제한 뒤 ROS 노드 자원을 정리한다.
    def destroy_node(self):
        """Release TF subscriptions along with the node's own entities."""
        if self._listener is not None:
            self._listener.unregister()
            self._listener = None
        return super().destroy_node()


# ROS 자세 노드를 구동하고 종료 시 자원을 정리하며 종료 코드를 반환한다.
def main(args=None):
    """Run one pose process using namespace and TF remappings from ROS args."""
    rclpy.init(args=args)
    node = None
    try:
        node = RobotPoseNode()
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    except Exception as exc:
        rclpy.logging.get_logger('robot_pose_node').error(f'Pose node stopped: {exc}')
        return 1
    finally:
        if node is not None:
            node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
