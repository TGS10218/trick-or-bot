# 실제 ROS 2 브리지(rclpy). 카메라·TF·부우 상태·GameState를 구독하고,
# 이동 요청과 GameCommand(시작·일시정지·재개·초기화·아이템 사용), 도킹 액션을 보낸다.

import asyncio
import math
import threading
import time

import rclpy
from geometry_msgs.msg import Twist, TwistStamped
from rclpy.action import ActionClient
from rclpy.duration import Duration
from rclpy.executors import ExternalShutdownException, SingleThreadedExecutor
from rclpy.node import Node
from rclpy.parameter import Parameter
from rclpy.qos import DurabilityPolicy, HistoryPolicy, QoSProfile, ReliabilityPolicy
from rclpy.signals import SignalHandlerOptions
from rclpy.time import Time
from sensor_msgs.msg import BatteryState, CameraInfo, CompressedImage
from std_msgs.msg import Bool
from tf2_ros import Buffer, ExtrapolationException, TransformException, TransformListener
from tob_interfaces.msg import BooState, GameState, TargetObservation
from tob_interfaces.srv import GameCommand

from ..protocol import Pose7
from ..settings import ROBOT
from .base import Bridge, VideoSink
from .webcam_observations import WebcamObservationCache

try:  # TurtleBot4(Create 3) 메시지. 없으면 도킹 기능만 끈다
    from irobot_create_msgs.action import Dock, Undock
    from irobot_create_msgs.msg import DockStatus
except ImportError:
    Dock = Undock = DockStatus = None

try:  # Nav2 Collision Monitor 상태. 없으면 벽 안내만 끈다
    from nav2_msgs.msg import CollisionMonitorState
except ImportError:
    CollisionMonitorState = None

COMMAND_TIMEOUT_S = 2.0  # game_manager 서비스 응답을 기다리는 최대 시간

IMAGE_QOS = QoSProfile(reliability=ReliabilityPolicy.BEST_EFFORT, history=HistoryPolicy.KEEP_LAST, depth=1)
# docs/interfaces.md 10.1 상태 메시지 권장 QoS
STATE_QOS = QoSProfile(reliability=ReliabilityPolicy.RELIABLE, durability=DurabilityPolicy.VOLATILE,
                       history=HistoryPolicy.KEEP_LAST, depth=1)
# 로봇 센서 상태(배터리·도크): best effort 구독은 reliable 발행자와도 연결된다
SENSOR_QOS = QoSProfile(reliability=ReliabilityPolicy.BEST_EFFORT, history=HistoryPolicy.KEEP_LAST, depth=1)
# 관리자 회수 신호: 늦게 뜬 부우 노드도 현재 값을 받아야 한다
LATCHED_QOS = QoSProfile(reliability=ReliabilityPolicy.RELIABLE, durability=DurabilityPolicy.TRANSIENT_LOCAL,
                         history=HistoryPolicy.KEEP_LAST, depth=1)
ROBOTS = ("pumpkin", "boo")
# BooState.behavior → 화면 부우 상태. IDLE(게임 진행 전·후)은 순찰로 보인다
BEHAVIOR_TO_WEB = {BooState.IDLE: "patrol", BooState.PATROL: "patrol", BooState.SUSPECT: "suspect",
                   BooState.CHASE: "chase", BooState.SEARCH: "search"}
DETECTION_TIMEOUT_S = 0.5  # 이보다 오래된 감지 상자는 버린다 (화면에 지난 상자가 남지 않게)
BOO_STATE_TIMEOUT_S = 1.0  # boo_controller는 10 Hz로 보낸다. 이만큼 끊기면 모르는 것으로 본다
# 플레이어가 마지막으로 전진 명령을 보낸 뒤 이 시간 안에만 벽 안내를 띄운다.
# Collision Monitor 상태는 바뀔 때만 오므로, 노드가 꺼져 마지막 값이 남아도 안내가 계속 뜨지 않게 하기 위함
BLOCKED_HOLD_S = 0.5
# 부우 영상은 관리자 화면이 열려 있을 때만 구독한다 (로봇 Wi-Fi 송신량을 줄이기 위함).
# 마지막 화면이 닫힌 뒤 이만큼 지나야 구독을 끊는다. 새로고침할 때마다 구독이 끊겼다 붙지 않게 하기 위함
BOO_VIDEO_IDLE_S = 5.0


class RosBridge(Bridge):
    """rclpy 노드를 별도 스레드 executor로 돌린다."""

    remote_game = True

    def __init__(self):
        """노드·구독·발행·TF 리스너·도킹 액션 클라이언트를 만든다. spin은 start()에서 시작한다."""
        cfg = ROBOT["pumpkin"]
        self._map_frame = cfg["map_frame"]
        self._base_frame = cfg["base_frame"]
        self._camera_frame = cfg.get("camera_frame") or None  # 비우면 영상 header.frame_id 사용
        self._tf_timeout = Duration(seconds=float(cfg["tf_timeout_s"]))
        self._sink: VideoSink | None = None
        self._tf_fail = 0

        # 시그널은 uvicorn이 받는다. rclpy가 먼저 종료하면 마지막 정지 명령을 못 보낸다
        rclpy.init(signal_handler_options=SignalHandlerOptions.NO)
        # Gazebo에서는 시뮬레이션 시간을 써야 이동 요청 시각이 pumpkin_controller와 맞는다
        sim_time = [Parameter("use_sim_time", value=bool(ROBOT.get("use_sim_time", False)))]
        self._node = Node("trick_or_bot_game_server", parameter_overrides=sim_time)
        # 이동 요청은 pumpkin_controller → velocity_gate를 거쳐 로봇 cmd_vel이 된다 (직접 발행하지 않는다)
        self._cmd_pub = self._node.create_publisher(TwistStamped, cfg["cmd_request_topic"], 10)
        # 회차 시작은 game_manager가 판정한다 (docs/interfaces.md 5.6 GameCommand)
        self._game_cmd = self._node.create_client(GameCommand, "/tob/game/command")
        self._game_state: dict | None = None
        # 부우 행동·의심 게이지: boo_controller가 탐지 결과로 계산한 값을 화면에 그대로 옮긴다
        self._boo_state: tuple[dict, float] | None = None  # (값, 받은 시각 monotonic)
        self._node.create_subscription(BooState, ROBOT["boo"]["state_topic"], self._on_boo_state, STATE_QOS)
        # 부우 카메라 화면의 펌킨 감지 상자 (boo_detector_node 출력)
        self._detection_after_ns = 0
        self._boo_det: tuple[list[float], float] | None = None  # (상자, 받은 시각 monotonic)
        self._node.create_subscription(TargetObservation, ROBOT["boo"]["detection_topic"],
                                       self._on_boo_detection, STATE_QOS)
        self._setup_webcam_observations()
        self._node.create_subscription(GameState, "/tob/game/state", self._on_game_state, STATE_QOS)
        self._node.create_subscription(CompressedImage, cfg["image_topic"], self._on_image, IMAGE_QOS)
        # 카메라 내부 파라미터: camera_info가 오면 그 값, 아직 없으면 자리표시 값
        self._cam: dict | None = None
        if cfg.get("camera_info_topic"):
            self._node.create_subscription(CameraInfo, cfg["camera_info_topic"], self._on_camera_info, IMAGE_QOS)

        # TF는 로봇마다 전용 노드·스레드에서 받는다. 영상 콜백이 TF 도착을 잠깐 기다려도 막히지 않게 하기 위함
        # 로봇 TF가 네임스페이스 아래(/robot2/tf)에 있으면 /tf를 리매핑한다
        self._tf_buffer, self._tf_node, self._tf_listener = self._make_tf("trick_or_bot_tf_pumpkin", cfg)
        boo = ROBOT["boo"]
        self._boo_map, self._boo_base = boo["map_frame"], boo["base_frame"]
        self._boo_tf, self._boo_tf_node, self._boo_tf_listener = self._make_tf("trick_or_bot_tf_boo", boo)

        # 관리자 회수: 두 로봇 모두 cmd_vel에 직접 발행한다 (펌킨은 pumpkin_controller의 게임 상태 검사를 거치지 않는다).
        # 부우 자율 이동 정지는 override 신호를 받은 부우 쪽 노드가 맡는다
        self._pumpkin_admin_pub = self._cmd_vel_pub("pumpkin", cfg["admin_cmd_vel_topic"], cfg["admin_cmd_vel_type"])
        self._boo_cmd_pub = self._cmd_vel_pub("boo", boo["cmd_vel_topic"], boo["cmd_vel_type"])
        self._override_pub = self._node.create_publisher(Bool, boo["override_topic"], LATCHED_QOS)
        self._boo_override = False
        self._boo_sink: VideoSink | None = None
        self._boo_image_sub = None
        self._boo_viewed_at = 0.0  # 관리자 화면이 마지막으로 열려 있던 시각 (monotonic)
        self._node.create_timer(1.0, self._update_boo_image_sub)

        # 로봇별 배터리·도킹 상태와 도킹 액션
        self._status = {r: {"docked": None, "battery": None, "dock_busy": None, "start_ready": None} for r in ROBOTS}
        self._dock_clients: dict[str, dict[str, ActionClient]] = {}
        for r in ROBOTS:
            c = ROBOT[r]
            self._node.create_subscription(
                BatteryState, c["battery_topic"], lambda m, r=r: self._on_battery(r, m), SENSOR_QOS)
            # return_home_node가 TRANSIENT_LOCAL로 발행한다. 늦게 켜진 게임 서버도 마지막 값을 받는다
            self._node.create_subscription(
                Bool, c["start_ready_topic"], lambda m, r=r: self._on_start_ready(r, m), LATCHED_QOS)
            if Dock is not None:
                self._node.create_subscription(
                    DockStatus, c["dock_status_topic"], lambda m, r=r: self._on_dock_status(r, m), SENSOR_QOS)
                self._dock_clients[r] = {"dock": ActionClient(self._node, Dock, c["dock_action"]),
                                         "undock": ActionClient(self._node, Undock, c["undock_action"])}

        # 벽 안내: collision_monitor가 전방 영역 때문에 펌킨 명령을 막는 중인지
        self._cm_wall = False
        self._forward_at = 0.0  # 플레이어가 마지막으로 전진(lin > 0)을 요청한 시각 (monotonic)
        if CollisionMonitorState is not None and cfg.get("collision_state_topic"):
            self._node.create_subscription(CollisionMonitorState, cfg["collision_state_topic"],
                                           self._on_collision_state, 10)

        self._executor = SingleThreadedExecutor()
        self._executor.add_node(self._node)
        self._thread = threading.Thread(target=self._spin, daemon=True)

    def _cmd_vel_pub(self, robot: str, topic: str, msg_type: str):
        """robot.yaml에 적힌 타입(Twist 또는 TwistStamped)으로 cmd_vel 발행자를 만든다."""
        if msg_type not in ("Twist", "TwistStamped"):
            raise ValueError(f"{robot} cmd_vel 타입 {msg_type} 는 Twist 또는 TwistStamped여야 합니다 (robot.yaml)")
        return self._node.create_publisher(TwistStamped if msg_type == "TwistStamped" else Twist, topic, 10)

    def _setup_webcam_observations(self) -> None:
        self._webcam_cache = WebcamObservationCache(
            ROBOT.get('webcam_ui'), lambda: self._node.get_clock().now().nanoseconds,
            map_frame=self._map_frame)
        self._webcam_subscriptions = []
        for binding in self._webcam_cache.bindings.values():
            # Raw detector output only. BEST_EFFORT is compatible with the
            # current RELIABLE/VOLATILE publisher and avoids queued old frames.
            self._webcam_subscriptions.append(self._node.create_subscription(
                TargetObservation, binding.topic,
                lambda msg, source=binding.source: self._on_webcam_detection(source, msg), SENSOR_QOS))

    def _on_webcam_detection(self, source: str, msg: TargetObservation) -> None:
        self._webcam_cache.receive(source, msg)

    def reset_webcam_observations(self) -> None:
        cache = getattr(self, '_webcam_cache', None)
        if cache is not None:
            cache.reset()

    def webcam_observations(self) -> dict:
        state = self._game_state
        snapshot = self._webcam_cache.snapshot()
        # Cache raw observations separately. UI gating never mutates their
        # payload and does not enable Boo target tracking.
        if (state is None or state is not self._game_state or state['phase'] != GameState.RUNNING
                or (state.get('pumpkin_cloaked', False) and state.get('cloak_blocks_webcams', False))):
            for observation in snapshot.values():
                observation.update(detected=False, target=None)
        return snapshot

    def _publish_twist(self, pub, frame: str, lin: float, ang: float) -> None:
        """발행자 타입에 맞춰 Twist 또는 TwistStamped로 속도를 보낸다."""
        if pub.msg_type is TwistStamped:
            msg = TwistStamped()
            msg.header.stamp = self._node.get_clock().now().to_msg()
            msg.header.frame_id = frame
            twist = msg.twist
        else:
            msg = twist = Twist()
        twist.linear.x = lin
        twist.angular.z = ang
        pub.publish(msg)

    @staticmethod
    def _make_tf(name: str, cfg: dict):
        """로봇 하나의 TF만 받는 전용 노드와 버퍼. /tf를 로봇 네임스페이스 토픽으로 리매핑한다."""
        node = Node(name, cli_args=[
            "--ros-args", "-r", f"/tf:={cfg['tf_topic']}", "-r", f"/tf_static:={cfg['tf_static_topic']}"])
        buffer = Buffer()
        return buffer, node, TransformListener(buffer, node, spin_thread=True)

    def _spin(self) -> None:
        """executor 스레드 본체. 종료 중에 나는 예외는 무시한다."""
        try:
            self._executor.spin()
        except ExternalShutdownException:
            pass

    def start(self) -> None:
        """executor 스레드를 시작하고, 이전 서버가 남긴 부우 회수 신호를 지운다."""
        self._thread.start()
        cfg = ROBOT["pumpkin"]
        self._node.get_logger().info(
            f"이동 요청 → {self._cmd_pub.topic_name}, "
            f"image ← {cfg['image_topic']}, tf ← {cfg['tf_topic']}")
        self.set_boo_override(False)  # 이전 서버가 남긴 회수 신호를 지운다
        if Dock is None:
            self._node.get_logger().warning("irobot_create_msgs가 없어 도킹 기능을 끕니다")

    def stop(self) -> None:
        """로봇에 정지 명령을 보낸 뒤 노드를 정리하고 rclpy를 닫는다."""
        self.send_cmd(0.0, 0.0)
        if self._boo_override:
            self.send_boo_cmd(0.0, 0.0)
        self._executor.shutdown()
        for listener, node in ((self._tf_listener, self._tf_node), (self._boo_tf_listener, self._boo_tf_node)):
            listener.unregister()
            node.destroy_node()
        self._node.destroy_node()
        rclpy.try_shutdown()

    def set_video_sink(self, sink: VideoSink) -> None:
        """펌킨 영상을 받을 곳을 정한다."""
        self._sink = sink

    def set_boo_video_sink(self, sink: VideoSink) -> None:
        """부우 영상을 받을 곳을 정한다."""
        self._boo_sink = sink

    def camera_info(self) -> dict:
        """camera_info를 받았으면 그 값, 아직이면 robot.yaml의 자리표시 값."""
        return dict(self._cam) if self._cam else dict(ROBOT["camera_placeholder"])

    def _on_camera_info(self, msg: CameraInfo) -> None:
        """카메라 내부 파라미터를 저장한다. 처음 받을 때만 로그를 남긴다."""
        if self._cam is None:
            self._node.get_logger().info(f"camera_info 수신: {msg.width}×{msg.height}, fx={msg.k[0]:.1f}, frame={msg.header.frame_id}")
        self._cam = {"w": msg.width, "h": msg.height, "fx": msg.k[0], "fy": msg.k[4], "cx": msg.k[2], "cy": msg.k[5],
                     "frame": msg.header.frame_id, "src": "camera_info"}

    def send_cmd(self, lin: float, ang: float) -> None:
        """펌킨 이동 요청을 발행한다. 전진이면 벽 안내 판단에 쓰려고 시각을 기록한다."""
        msg = TwistStamped()
        msg.header.stamp = self._node.get_clock().now().to_msg()
        msg.header.frame_id = self._base_frame
        msg.twist.linear.x = lin
        msg.twist.angular.z = ang
        self._cmd_pub.publish(msg)
        if lin > 0:
            self._forward_at = time.monotonic()

    def _on_collision_state(self, msg) -> None:
        """Collision Monitor가 펌킨을 막고 있는지 기록한다."""
        # 라이다가 끊기면 polygon_name이 "invalid source"로 온다. 그때는 벽이 아니므로 안내하지 않는다
        self._cm_wall = (msg.action_type != CollisionMonitorState.DO_NOTHING
                         and msg.polygon_name not in ("", "invalid source"))

    def pumpkin_blocked(self) -> bool:
        """막힌 상태이고, 최근 BLOCKED_HOLD_S 안에 전진을 요청했을 때만 True."""
        return self._cm_wall and time.monotonic() - self._forward_at < BLOCKED_HOLD_S

    # ---- 관리자 제어 ----
    def send_pumpkin_admin_cmd(self, lin: float, ang: float) -> None:
        """관리자 회수: 펌킨 cmd_vel에 직접 발행한다."""
        self._publish_twist(self._pumpkin_admin_pub, self._base_frame, lin, ang)

    def send_boo_cmd(self, lin: float, ang: float) -> None:
        """관리자 회수: 부우 cmd_vel에 직접 발행한다."""
        self._publish_twist(self._boo_cmd_pub, self._boo_base, lin, ang)

    def set_boo_override(self, on: bool) -> None:
        """부우 자율 이동 정지 신호를 발행한다 (래치 QoS라 늦게 뜬 노드도 받는다)."""
        self._boo_override = on
        self._override_pub.publish(Bool(data=on))

    def robot_status(self, robot: str) -> dict:
        """로봇 하나의 배터리·도킹·시작 준비 상태 (사본)."""
        return dict(self._status[robot])

    def _on_battery(self, robot: str, msg: BatteryState) -> None:
        """배터리 비율(0~1)을 저장한다. 값이 이상하면 None."""
        p = float(msg.percentage)
        self._status[robot]["battery"] = min(1.0, max(0.0, p)) if math.isfinite(p) else None

    def _on_start_ready(self, robot: str, msg: Bool) -> None:
        """return_home_node가 보낸 시작 준비 값을 저장한다."""
        self._status[robot]["start_ready"] = bool(msg.data)

    def _on_dock_status(self, robot: str, msg) -> None:
        """도킹 여부를 저장한다."""
        self._status[robot]["docked"] = bool(msg.is_docked)

    async def dock(self, robot: str, undock: bool = False) -> str | None:
        """도킹·언도킹 액션 목표를 보낸다. 받아들여지면 None, 아니면 실패 사유."""
        if robot not in self._status:
            return f"알 수 없는 로봇: {robot}"
        if Dock is None:
            return "irobot_create_msgs가 없어 도킹 기능을 쓸 수 없습니다"
        status = self._status[robot]
        if status["dock_busy"]:
            return f"이미 {status['dock_busy']} 동작 중입니다"
        kind = "undock" if undock else "dock"
        client = self._dock_clients[robot][kind]
        if not client.server_is_ready():
            return f"{ROBOT[robot][kind + '_action']} 액션 서버에 연결되지 않았습니다"
        status["dock_busy"] = kind
        handle = await self._await_ros(client.send_goal_async((Undock if undock else Dock).Goal()))
        if handle is None or not handle.accepted:
            status["dock_busy"] = None
            return f"{kind} 요청이 {'응답 없이 만료' if handle is None else '거절'}되었습니다"
        handle.get_result_async().add_done_callback(lambda f: self._dock_done(robot, kind, f))
        return None

    def _dock_done(self, robot: str, kind: str, future) -> None:
        """액션 결과가 오면 로그를 남기고 진행 중 표시를 지운다."""
        try:
            result = future.result()
            self._node.get_logger().info(f"{robot} {kind} 종료: status={result.status}")
        except Exception as e:  # executor 스레드에서 예외를 삼키지 않으면 spin이 멈춘다
            self._node.get_logger().warning(f"{robot} {kind} 결과 수신 실패: {e}")
        self._status[robot]["dock_busy"] = None

    async def _await_ros(self, ros_future):
        """rclpy future를 asyncio에서 기다린다. COMMAND_TIMEOUT_S 안에 결과가 없으면 None."""
        loop = asyncio.get_running_loop()
        done = loop.create_future()
        ros_future.add_done_callback(
            lambda f: loop.call_soon_threadsafe(lambda: done.done() or done.set_result(f.result())))
        try:
            return await asyncio.wait_for(done, COMMAND_TIMEOUT_S)
        except asyncio.TimeoutError:
            return None

    def _on_game_state(self, msg: GameState) -> None:
        """GameState를 화면용 dict로 바꿔 저장한다. 회차·단계·망토가 바뀌면 이전 감지 결과를 버린다."""
        # executor 스레드에서 dict 하나로 바꿔 끼운다. 게임 루프(asyncio)는 game_state()로 읽기만 한다
        previous = self._game_state
        cloaked = bool(getattr(msg, 'pumpkin_cloaked', False))
        webcam_blocked = cloaked and bool(getattr(msg, 'cloak_blocks_webcams', False))
        webcam_boundary = (previous is None or previous['round_id'] != msg.round_id
                           or previous['level'] != msg.level or previous['phase'] != msg.phase
                           or (previous.get('pumpkin_cloaked', False)
                               and previous.get('cloak_blocks_webcams', False)) != webcam_blocked)
        if webcam_boundary:
            # Callback-side reset also sees short pause/cloak/round transitions
            # that may occur entirely between two asyncio game-loop ticks.
            self.reset_webcam_observations()
        boundary = (previous is None or previous['round_id'] != msg.round_id
                    or previous.get('pumpkin_cloaked', False) != cloaked
                    or previous['phase'] != msg.phase)
        if boundary:
            # 이 경계 뒤에 받고, 이 경계 뒤에 촬영된 관측만 쓴다.
            # 망토 중에 밀려 있던 영상 때문에 효과가 끝나는 순간 감지 상자나 추격 HUD가 깜빡이지 않게 하기 위함
            self._detection_after_ns = max(self._node.get_clock().now().nanoseconds,
                                           msg.stamp.sec * 1_000_000_000 + msg.stamp.nanosec)
            self._boo_det = None
            self._boo_state = None
        self._game_state = {
            "round_id": msg.round_id, "level": msg.level, "phase": msg.phase,
            "elapsed_s": float(msg.elapsed_s), "remaining_s": float(msg.remaining_s),
            "hp": msg.hp, "max_hp": msg.max_hp, "candy_total": msg.candy_total,
            "collected": list(msg.collected_candy_ids), "exit_enabled": msg.exit_enabled,
            "treat_total": getattr(msg, 'treat_total', 0), "treats": list(getattr(msg, 'completed_treat_ids', [])),
            "reason": msg.reason,
            # 옛 tob_interfaces로 빌드돼 필드가 없으면 아이템 연동을 끈다 (다시 빌드하면 켜진다)
            "interactions_linked": all(hasattr(msg, key) for key in
                                       ('treat_zone_ids', 'treat_elapsed_ms', 'collected_item_ids',
                                        'held_item_ids', 'boo_frozen', 'freeze_remaining_s',
                                        'pumpkin_cloaked', 'cloak_remaining_s', 'cloak_blocks_webcams')),
            "treat_ms": dict(zip(getattr(msg, 'treat_zone_ids', []), getattr(msg, 'treat_elapsed_ms', []))),
            "collected_items": list(getattr(msg, 'collected_item_ids', [])),
            "held_items": list(getattr(msg, 'held_item_ids', [])),
            "freeze_remaining_s": float(getattr(msg, 'freeze_remaining_s', 0.0)),
            "boo_frozen": bool(getattr(msg, 'boo_frozen', False)),
            "pumpkin_cloaked": cloaked,
            "cloak_remaining_s": float(getattr(msg, 'cloak_remaining_s', 0.0)),
            "cloak_blocks_webcams": bool(getattr(msg, 'cloak_blocks_webcams', False)),
        }

    def game_state(self) -> dict | None:
        """마지막 GameState (dict). 아직 못 받았으면 None."""
        return self._game_state

    def _on_boo_state(self, msg: BooState) -> None:
        """BooState를 화면 값으로 바꿔 저장한다. 다른 회차, 경계 이전, 망토 중 추격·의심 값은 버린다."""
        stamp = msg.header.stamp.sec * 1_000_000_000 + msg.header.stamp.nanosec
        if (self._game_state is None or msg.round_id != self._game_state['round_id']
                or stamp <= self._detection_after_ns):
            return
        if (self._game_state.get('pumpkin_cloaked', False)
                and BEHAVIOR_TO_WEB.get(msg.behavior) in ('chase', 'suspect')):
            return
        state = {"bs": BEHAVIOR_TO_WEB.get(msg.behavior, "patrol"),
                 "sg": round(min(1.0, max(0.0, float(msg.suspicion))), 3), "round": msg.round_id,
                 # 돌진(Lv5): 부우 제어 노드는 수색(SEARCH) 상태로 두고 reason을 "돌진: ..."으로 보낸다
                 "dash": msg.behavior == BooState.SEARCH and msg.reason.startswith('돌진')}
        self._boo_state = (state, time.monotonic())

    def _on_boo_detection(self, msg: TargetObservation) -> None:
        """부우 카메라의 펌킨 감지 상자를 저장한다. 진행 중이 아니거나, 망토 중이거나, 오래된 값이면 지운다."""
        # 부우 자체 카메라의 관측만 받는다. 고정 웹캠은 다른 source로 오고 망토 규칙도 따로 적용한다
        if msg.source != 'boo_camera':
            return
        stamp = msg.header.stamp.sec * 1_000_000_000 + msg.header.stamp.nanosec
        age = (self._node.get_clock().now().nanoseconds - stamp) / 1e9
        if (self._game_state is None or self._game_state['phase'] != 1
                or self._game_state.get('pumpkin_cloaked', False)
                or stamp <= self._detection_after_ns or not 0 <= age <= DETECTION_TIMEOUT_S
                or not msg.detected):
            self._boo_det = None
            return
        box = [msg.bbox_center_x, msg.bbox_center_y, msg.bbox_width, msg.bbox_height]
        if not all(math.isfinite(v) for v in box):
            self._boo_det = None
            return
        self._boo_det = ([round(min(1.0, max(0.0, float(v))), 3) for v in box], time.monotonic())

    def boo_detection(self) -> list[float] | None:
        """최근 DETECTION_TIMEOUT_S 안의 감지 상자. 없으면 None."""
        if (self._boo_det is None or self._game_state is None or self._game_state['phase'] != 1
                or self._game_state.get('pumpkin_cloaked', False)):
            return None
        box, rx = self._boo_det
        return box if time.monotonic() - rx < DETECTION_TIMEOUT_S else None

    def boo_state(self, active: bool) -> dict | None:
        """최근 BOO_STATE_TIMEOUT_S 안의 부우 상태. 끊겼으면 None."""
        if self._boo_state is None:
            return None
        state, rx = self._boo_state
        return state if time.monotonic() - rx < BOO_STATE_TIMEOUT_S else None

    async def request_start(self, level: int) -> tuple[bool, str]:
        """game_manager에 START(레벨 지정)를 요청한다."""
        return await self._game_command(GameCommand.Request.START, level, "")

    async def request_reset(self, round_id: str) -> tuple[bool, str]:
        """game_manager에 RESET을 요청한다."""
        return await self._game_command(GameCommand.Request.RESET, 0, round_id)

    async def request_pause(self, round_id: str) -> tuple[bool, str]:
        """game_manager에 PAUSE를 요청한다."""
        return await self._game_command(GameCommand.Request.PAUSE, 0, round_id)

    async def request_resume(self, round_id: str) -> tuple[bool, str]:
        """game_manager에 RESUME을 요청한다."""
        return await self._game_command(GameCommand.Request.RESUME, 0, round_id)

    async def request_use_item(self, round_id: str, kind: str = "hourglass") -> tuple[bool, str]:
        """game_manager에 아이템 사용(모래시계 USE_ITEM, 망토 USE_CLOAK)을 요청한다."""
        command = GameCommand.Request.USE_CLOAK if kind == "cloak" else GameCommand.Request.USE_ITEM
        return await self._game_command(command, 0, round_id)

    async def _game_command(self, command: int, level: int, round_id: str) -> tuple[bool, str]:
        """GameCommand 서비스를 호출하고 COMMAND_TIMEOUT_S까지 기다린다. (수락 여부, 메시지)를 돌려준다."""
        name = {GameCommand.Request.START: "START", GameCommand.Request.PAUSE: "PAUSE",
                GameCommand.Request.RESUME: "RESUME", GameCommand.Request.RESET: "RESET",
                GameCommand.Request.USE_ITEM: "USE_ITEM",
                GameCommand.Request.USE_CLOAK: "USE_CLOAK"}.get(command, str(command))
        if not self._game_cmd.service_is_ready():
            return False, "게임 관리자(game_manager)에 연결되지 않았습니다"
        req = GameCommand.Request(command=command, level=level, round_id=round_id)
        # rclpy 응답은 executor 스레드에서 오므로 asyncio 쪽 future로 옮겨 기다린다
        loop = asyncio.get_running_loop()
        done = loop.create_future()
        ros_future = self._game_cmd.call_async(req)
        ros_future.add_done_callback(
            lambda f: loop.call_soon_threadsafe(lambda: done.done() or done.set_result(f.result())))
        try:
            res = await asyncio.wait_for(done, COMMAND_TIMEOUT_S)
        except asyncio.TimeoutError:
            self._game_cmd.remove_pending_request(ros_future)
            return False, "게임 관리자 응답이 없습니다"
        if res is None:
            return False, "게임 관리자 응답이 없습니다"
        self._node.get_logger().info(
            f"{name} {'수락' if res.accepted else '거절'}: round_id={res.round_id or '-'} phase={res.phase} {res.message}")
        return res.accepted, res.message

    @staticmethod
    def _latest_pose(buffer: Buffer, map_frame: str, base_frame: str):
        """가장 최근 TF의 map → base_link (x, y, yaw). 아직 위치추정 전이면 None."""
        try:
            tf = buffer.lookup_transform(map_frame, base_frame, Time())
        except TransformException:
            return None
        t, q = tf.transform.translation, tf.transform.rotation
        yaw = math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))
        return t.x, t.y, yaw

    def pumpkin_pose(self):
        """펌킨의 최신 map 위치 (x, y, yaw)."""
        return self._latest_pose(self._tf_buffer, self._map_frame, self._base_frame)

    def boo_pose(self):
        """부우의 최신 map 위치 (x, y, yaw)."""
        return self._latest_pose(self._boo_tf, self._boo_map, self._boo_base)

    @staticmethod
    def _checked_pose(buffer: Buffer, node: Node, map_frame: str, base_frame: str):
        """_latest_pose와 같은 TF 조회에 위치의 나이를 붙인다 (x, y, yaw, age_s). 위치추정 전이거나 시각을 모르면 None."""
        try:
            tf = buffer.lookup_transform(map_frame, base_frame, Time())
        except TransformException:
            return None
        return Bridge.pose_from_tf(tf, node.get_clock().now().nanoseconds)

    def pumpkin_pose_checked(self):
        """펌킨의 최신 map 위치와 나이 (x, y, yaw, age_s)."""
        return self._checked_pose(self._tf_buffer, self._tf_node, self._map_frame, self._base_frame)

    def boo_pose_checked(self):
        """부우의 최신 map 위치와 나이 (x, y, yaw, age_s)."""
        return self._checked_pose(self._boo_tf, self._boo_tf_node, self._boo_map, self._boo_base)

    # ---- 영상 ----
    def _update_boo_image_sub(self) -> None:
        """관리자 화면이 열리면 부우 영상을 구독하고, 모두 닫히면 끊는다. executor 스레드에서 1초마다 돈다."""
        now = time.monotonic()
        if self._boo_sink is not None and self._boo_sink.has_viewers():
            self._boo_viewed_at = now
            if self._boo_image_sub is None:
                topic = ROBOT["boo"]["image_topic"]
                self._boo_image_sub = self._node.create_subscription(
                    CompressedImage, topic, self._on_boo_image, IMAGE_QOS)
                self._node.get_logger().info(f"관리자 화면 열림: 부우 영상 구독 시작 ({topic})")
        elif self._boo_image_sub is not None and now - self._boo_viewed_at >= BOO_VIDEO_IDLE_S:
            self._node.destroy_subscription(self._boo_image_sub)
            self._boo_image_sub = None
            self._node.get_logger().info("관리자 화면 닫힘: 부우 영상 구독 중지")

    def _on_boo_image(self, msg: CompressedImage) -> None:
        """부우 영상을 포즈 없이 관리자 화면 허브로 넘긴다."""
        sink = self._boo_sink
        if sink is None or not sink.want_frame():
            return
        stamp = msg.header.stamp
        sink.push(stamp.sec + stamp.nanosec * 1e-9, None, bytes(msg.data))  # 관리자 화면용, AR 없음

    def _on_image(self, msg: CompressedImage) -> None:
        """펌킨 영상에 촬영 시점의 카메라 자세를 붙여 플레이어 화면 허브로 넘긴다."""
        sink = self._sink
        if sink is None or not sink.want_frame():
            return  # fps 제한·시청자 없음: TF 조회도 하지 않고 버린다
        stamp = msg.header.stamp
        pose = self._camera_pose(msg.header.frame_id, stamp)
        # JPEG 바이트를 그대로 넘긴다 (디코딩·재인코딩 없음)
        sink.push(stamp.sec + stamp.nanosec * 1e-9, pose, bytes(msg.data))

    def _camera_pose(self, image_frame: str, stamp) -> Pose7 | None:
        """촬영 시각의 map → 카메라 광학 프레임 변환. 실패하면 None (그 프레임은 AR을 그리지 않는다)."""
        source, t = self._camera_frame or image_frame, Time.from_msg(stamp)
        try:
            try:
                tf = self._tf_buffer.lookup_transform(self._map_frame, source, t)
            except ExtrapolationException:
                # 영상이 TF보다 먼저 도착한 경우만 잠깐 기다린다. 프레임 자체가 없으면 기다리지 않는다
                tf = self._tf_buffer.lookup_transform(self._map_frame, source, t, self._tf_timeout)
        except TransformException as e:
            self._tf_fail += 1
            if self._tf_fail in (1, 10, 100) or self._tf_fail % 1000 == 0:
                self._node.get_logger().warning(f"TF 조회 실패 {self._tf_fail}회: {e}")
            return None
        t, q = tf.transform.translation, tf.transform.rotation
        return t.x, t.y, t.z, q.x, q.y, q.z, q.w
