"""상대 로봇의 몸 크기만큼 가상 장애물(점 고리)을 만들어 비용 지도에 알리는 노드.

[왜 필요한가]
2D 라이다는 상대 로봇의 몸(범퍼 높이)을 보지 못하고 위쪽 구조물만 본다. 2026-10-15 통합 시험 기록에서 Boo의 /robot1/scan에는 Pumpkin이
점 4~7개, 지름 0.03~0.04 m의 가는 기둥으로만 찍혔고(0.6 m 안에서야 지름 0.23 m), Pumpkin의 /robot2/scan에서도 Boo가 0.04~0.24 m 폭으로만
보였다. 몸 지름은 0.378 m다. 그래서 Nav2는 상대를 가는 기둥으로 보고 몸이 닿는 거리(중심 간 0.378 m)보다 가까이 다가가 서로 밀었다
(19:32 중앙 통로 정면 충돌, 18:24 게임 종료 직후 근접 회전).
[역할]
상대 로봇의 위치(PoseStamped)를 중심으로 반지름 ring_radius_m인 원 둘레에 점 ring_points개를 찍어 PointCloud2로 낸다.
이 점을 Nav2 local costmap의 관측 출처로 쓰면 DWB가 상대 몸 안으로 들어가는 궤적을 막는다.
[입출력]
입력: peer_pose_topic(PoseStamped, map 프레임), /tob/game/state(GameState).
출력: 상대 경로의 peer_obstacles(PointCloud2, frame_id = map). 노드 네임스페이스 기준 상대 이름이다.
[규칙]
- 게임이 RUNNING이면 점을 내지 않는다(빈 구름을 낸다). Boo의 추격·돌진 목표가 Pumpkin 위치라서, 켜 두면 추격이 막힌다.
  게임 시작 전, 종료 뒤(복귀), 일시정지에서만 상대를 장애물로 본다.
- 상대 위치를 pose_timeout_s 안에 못 받았으면 낡은 위치에 점을 남기지 않도록 빈 구름을 낸다.
- 점의 높이 ring_z_m(0.19 m)는 라이다 면의 높이(base_link에서 rplidar_link까지 z 0.193 m)와 맞춘다. voxel 층은 3차원이라 높이가 다르면 scan 광선이
  그 칸을 지나지 않아 한 번 찍힌 표시가 지워지지 않는다.
- 빈 구름도 계속 낸다. 비용 지도의 관측 버퍼는 마지막 관측을 유지하므로, 내지 않으면 마지막 고리가 계속 남는다.
[범위]
global costmap에는 쓰지 않는다. 상대가 떠난 자리가 시야 밖이면 표시가 지워지지 않아 경로 계획을 막을 수 있기 때문이다.
Collision Monitor의 관측 출처로도 넣지 않는다. 출처가 없으면 정지하는 설정이라 이 노드가 죽으면 로봇이 멈춘다.
"""

import math
from typing import Iterable, List, Optional, Tuple

import rclpy
from geometry_msgs.msg import PoseStamped
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import QoSDurabilityPolicy, QoSProfile, QoSReliabilityPolicy
from sensor_msgs.msg import PointCloud2
from sensor_msgs_py import point_cloud2
from std_msgs.msg import Header
from tob_interfaces.msg import GameState

Point3 = Tuple[float, float, float]


def ring_points(cx: float, cy: float, radius: float, n: int, z: float = 0.19) -> List[Point3]:
    """중심 (cx, cy), 반지름 radius인 원 둘레의 점 n개(x, y, z). n이 3보다 작으면 3개로 한다."""
    n = max(int(n), 3)
    return [(cx + radius * math.cos(2.0 * math.pi * i / n), cy + radius * math.sin(2.0 * math.pi * i / n), z) for i in range(n)]


def should_publish_ring(phase: Optional[int], game_age_s: float, game_timeout_s: float, running_phase: int) -> bool:
    """고리를 낼 때인가: 게임 상태를 최근에 받았고 RUNNING이 아닐 때. 상태를 못 받았으면 게임 밖이므로 낸다."""
    if phase is None or game_age_s > game_timeout_s:
        return True
    return phase != running_phase


class PeerObstacleNode(Node):
    """상대 로봇 위치를 가상 장애물 고리(PointCloud2)로 바꿔 주기적으로 발행한다."""

    def __init__(self):
        super().__init__('peer_obstacle')
        self.declare_parameter('peer_pose_topic', '/tob/pumpkin/pose')
        self.declare_parameter('ring_radius_m', 0.26)
        self.declare_parameter('ring_points', 36)
        self.declare_parameter('ring_z_m', 0.19)
        self.declare_parameter('rate_hz', 10.0)
        self.declare_parameter('pose_timeout_s', 1.0)
        self.declare_parameter('game_state_timeout_s', 2.0)
        self.declare_parameter('frame_id', 'map')
        self._radius = float(self.get_parameter('ring_radius_m').value)
        self._n = int(self.get_parameter('ring_points').value)
        self._z = float(self.get_parameter('ring_z_m').value)
        self._pose_timeout = float(self.get_parameter('pose_timeout_s').value)
        self._game_timeout = float(self.get_parameter('game_state_timeout_s').value)
        self._frame = str(self.get_parameter('frame_id').value)
        self._peer: Optional[Tuple[float, float]] = None
        self._peer_rx = None
        self._phase: Optional[int] = None
        self._game_rx = None
        state_qos = QoSProfile(depth=1, reliability=QoSReliabilityPolicy.RELIABLE, durability=QoSDurabilityPolicy.VOLATILE)
        self.create_subscription(PoseStamped, self.get_parameter('peer_pose_topic').value, self._on_peer, 10)
        self.create_subscription(GameState, '/tob/game/state', self._on_game, state_qos)
        self._pub = self.create_publisher(PointCloud2, 'peer_obstacles', 10)
        self.create_timer(1.0 / float(self.get_parameter('rate_hz').value), self._tick)
        self.get_logger().info(
            f'peer_obstacle_node 시작: 상대 위치 {self.get_parameter("peer_pose_topic").value}, 고리 반지름 {self._radius:.2f} m, '
            f'점 {self._n}개. 게임 RUNNING에서는 빈 구름을 낸다')

    def _age_s(self, rx) -> float:
        return float('inf') if rx is None else (self.get_clock().now() - rx).nanoseconds / 1e9

    def _on_peer(self, msg: PoseStamped) -> None:
        self._peer = (msg.pose.position.x, msg.pose.position.y)
        self._peer_rx = self.get_clock().now()

    def _on_game(self, msg: GameState) -> None:
        self._phase = int(msg.phase)
        self._game_rx = self.get_clock().now()

    def _cloud(self, pts: Iterable[Point3]) -> PointCloud2:
        header = Header()
        header.stamp = self.get_clock().now().to_msg()
        header.frame_id = self._frame
        return point_cloud2.create_cloud_xyz32(header, list(pts))

    def _tick(self) -> None:
        active = should_publish_ring(self._phase, self._age_s(self._game_rx), self._game_timeout, GameState.RUNNING)
        fresh = self._peer is not None and self._age_s(self._peer_rx) <= self._pose_timeout
        pts = ring_points(self._peer[0], self._peer[1], self._radius, self._n, self._z) if (active and fresh) else []
        self._pub.publish(self._cloud(pts))


def main(args=None):
    rclpy.init(args=args)
    node = PeerObstacleNode()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
