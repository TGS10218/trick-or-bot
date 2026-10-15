# Bridge 추상 인터페이스. 게임 서버가 로봇·ROS 정보에 접근하는 유일한 통로이며,
# mock 과 ROS 구현이 같은 규칙(메서드)을 따른다.

from abc import ABC, abstractmethod
import math
from typing import Protocol

from ..protocol import Pose7


def pose_age_s(stamp_ns: int, now_ns: int) -> float | None:
    """위치(TF)의 나이 [초] = 지금 − 위치 시각. 음수는 미래 시각이다. 시각이 0 이하(정적 TF만 있는 사슬 등)면 나이를 알 수 없어 None."""
    return None if stamp_ns <= 0 else (now_ns - stamp_ns) / 1e9


def pose_from_tf(tf, now_ns: int) -> tuple[float, float, float, float] | None:
    """TF 변환(geometry_msgs/TransformStamped 모양) 하나를 (x, y, yaw, 나이_초)로 바꾼다. 시각을 모르거나 값이 유한하지 않으면 None."""
    stamp, t, q = tf.header.stamp, tf.transform.translation, tf.transform.rotation
    age = pose_age_s(stamp.sec * 1_000_000_000 + stamp.nanosec, now_ns)
    yaw = math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))  # _latest_pose와 같은 식
    if age is None or not all(math.isfinite(v) for v in (t.x, t.y, yaw)):
        return None
    return t.x, t.y, yaw, age


class VideoSink(Protocol):
    """영상을 받는 쪽(VideoHub)이 갖춰야 할 메서드."""

    def want_frame(self) -> bool:
        """지금 프레임을 받을지 (보는 화면이 있고 fps 간격이 지났는지)."""

    def has_viewers(self) -> bool:
        """보는 화면이 하나라도 있는지."""

    def push(self, stamp: float, pose: Pose7 | None, jpeg: bytes) -> None:
        """프레임 하나를 넘긴다 (촬영 시각, 카메라 자세 또는 None, JPEG)."""


class Bridge(ABC):
    """게임 서버가 로봇 정보에 접근하는 유일한 통로. ROS와 mock이 같은 인터페이스를 따른다."""

    # True면 게임 판정은 ROS game_manager가 하고, 서버는 game_state()를 화면에 옮기기만 한다
    remote_game = False

    def start(self) -> None:
        """로봇 연결을 시작한다 (노드·카메라 스레드 실행)."""
        pass

    def stop(self) -> None:
        """로봇을 정지시키고 연결을 닫는다."""
        pass

    @abstractmethod
    def camera_info(self) -> dict:
        """펌킨 1인칭 카메라 내부 파라미터: {w, h, fx, fy, cx, cy, frame}"""

    @abstractmethod
    def send_cmd(self, lin: float, ang: float) -> None:
        """펌킨 이동 요청 (m/s, rad/s). 호출한 쪽이 주기·워치독을 책임진다.

        ROS에서는 pumpkin_controller(게임 진행 확인) → velocity_gate(안전 상한)를 거쳐 cmd_vel이 된다.
        """

    async def request_start(self, level: int) -> tuple[bool, str]:
        """게임 관리자에게 회차 시작을 요청한다. (수락 여부, 거절 사유). mock은 항상 수락."""
        return True, ""

    async def request_reset(self, round_id: str) -> tuple[bool, str]:
        """게임 관리자에게 회차 초기화를 요청한다. (수락 여부, 거절 사유). mock은 항상 수락."""
        return True, ""

    async def request_pause(self, round_id: str) -> tuple[bool, str]:
        """게임 관리자에게 일시정지를 요청한다. (수락 여부, 거절 사유). mock은 항상 수락."""
        return True, ""

    async def request_resume(self, round_id: str) -> tuple[bool, str]:
        """게임 관리자에게 재개를 요청한다. (수락 여부, 거절 사유). mock은 항상 수락."""
        return True, ""

    async def request_use_item(self, round_id: str, kind: str = "hourglass") -> tuple[bool, str]:
        """게임 관리자에게 보유 아이템(kind = hourglass | cloak) 사용을 요청한다. (수락 여부, 거절 사유). mock은 서버가 직접 판정한다."""
        return False, "mock에서는 게임 서버가 직접 처리합니다"

    def game_state(self) -> dict | None:
        """game_manager의 마지막 GameState (remote_game일 때만). 아직 못 받았으면 None."""
        return None

    def reset_pumpkin(self) -> None:
        """펌킨을 시작 위치로 되돌린다. mock만 가능하고 실물 로봇은 아무것도 하지 않는다."""

    def configure_level(self, level: dict) -> None:
        """mock의 다음 회차 표시·지도 스냅샷 갱신. 실물에는 위치 명령을 보내지 않는다."""

    def set_boo_frozen(self, frozen: bool) -> None:
        """mock 부우를 멈추거나 풀어 준다 (모래시계). 실물 부우는 GameState를 직접 따른다."""

    def set_pumpkin_cloaked(self, cloaked: bool) -> None:
        """mock 펌킨의 망토 상태를 정한다. 실물 제어 노드는 GameState를 읽는다."""

    def pumpkin_pose(self) -> tuple[float, float, float] | None:
        """map 프레임 펌킨 위치 (x, y, yaw). 아직 모르면 None."""
        return None

    def boo_pose(self) -> tuple[float, float, float] | None:
        """map 프레임 부우 위치 (x, y, yaw). 아직 모르면 None."""
        return None

    pose_from_tf = staticmethod(pose_from_tf)  # ros_bridge가 임포트를 바꾸지 않고 Bridge.pose_from_tf로 쓴다 (병합 충돌 방지)

    def pumpkin_pose_checked(self) -> tuple[float, float, float, float] | None:
        """pumpkin_pose에 위치의 나이를 붙인 (x, y, yaw, age_s). 오래된 위치를 걸러야 하는 쪽(리플레이 기록 등)이 쓴다.
        기본은 나이 0(항상 최신으로 본다). ROS는 TF 시각으로 계산하고, 시각을 모르면 None."""
        pose = self.pumpkin_pose()
        return None if pose is None else (*pose, 0.0)

    def boo_pose_checked(self) -> tuple[float, float, float, float] | None:
        """boo_pose에 위치의 나이를 붙인 (x, y, yaw, age_s). 기본은 나이 0."""
        pose = self.boo_pose()
        return None if pose is None else (*pose, 0.0)

    def boo_detection(self) -> list[float] | None:
        """부우 카메라에서 펌킨을 감지한 상자 [cx, cy, w, h] (원본 영상 기준 0~1). 감지 없으면 None."""
        return None

    def webcam_observations(self) -> dict:
        """Fixed-camera UI snapshot keyed by explicitly mapped art zone ID.

        Values are {id, source, detected, target}; expired inputs are false/null.
        No position inference or Boo target tracking is performed. Mock input
        stays in its existing game path, so the default bridge returns no input.
        """
        return {}

    def reset_webcam_observations(self) -> None:
        """Require new captures after a round/level/phase/cloak boundary."""

    def boo_state(self, active: bool) -> dict | None:
        """부우 상태와 의심 게이지: {"bs": patrol|suspect|chase|search, "sg": 0~1, "round": 회차 ID 또는 None}.

        active는 게임 진행 중인지 (mock은 진행 중이 아니면 게이지를 비운다). 모르면 None.
        ROS에서는 boo_controller가 계산한 /tob/boo/state를 그대로 옮긴다 (웹에서 따로 판정하지 않는다).
        """
        return None

    def pumpkin_blocked(self) -> bool:
        """플레이어가 앞으로 가려는데 벽이 가까워 막히고 있으면 True (Collision Monitor 감속·정지)."""
        return False

    @abstractmethod
    def set_video_sink(self, sink: VideoSink) -> None:
        """펌킨 카메라 JPEG를 받을 곳. start() 전에 호출한다."""

    # ---- 관리자 제어 ----
    @abstractmethod
    def send_pumpkin_admin_cmd(self, lin: float, ang: float) -> None:
        """관리자 회수 중 펌킨 속도 명령. 게임 상태 검사(pumpkin_controller)를 거치지 않고 cmd_vel에 직접 발행한다."""

    @abstractmethod
    def send_boo_cmd(self, lin: float, ang: float) -> None:
        """관리자 회수 중 부우 속도 명령 (m/s, rad/s). 호출한 쪽이 주기·워치독을 책임진다."""

    @abstractmethod
    def set_boo_override(self, on: bool) -> None:
        """부우 자율 이동을 멈추라는 관리자 신호 (회수·비상 정지 중 True)."""

    @abstractmethod
    def set_boo_video_sink(self, sink: VideoSink) -> None:
        """부우 카메라 JPEG를 받을 곳 (포즈 없이 push). start() 전에 호출한다."""

    @abstractmethod
    def robot_status(self, robot: str) -> dict:
        """{docked: bool|None, battery: 0~1|None, dock_busy: "dock"|"undock"|None, start_ready: bool|None}.
        모르는 값은 None. start_ready는 <ns>/start_ready (초기 위치·언도킹 완료) 값이다."""

    @abstractmethod
    async def dock(self, robot: str, undock: bool = False) -> str | None:
        """도킹·언도킹 요청. 요청이 받아들여지면 None (완료는 robot_status의 dock_busy로 확인), 아니면 실패 이유."""
