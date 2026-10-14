"""Nav2 NavigateToPose 목표 전송·취소·결과 확인.

[역할]
Nav2 목표 하나를 보내고, 진행 중 거리와 최종 결과를 호출자에게 알린다.
[구현]
- 액션 클라이언트 하나(NavigateToPose)만 쓴다. 콜백에서 서버 응답을 기다리지 않는다.
- 목표마다 번호(token)를 붙여, 교체된 이전 목표의 늦은 결과가 새 목표 결과와 섞이지 않게 한다.
- 수락 전에 취소를 요청하면 수락 직후에 취소한다.
[범위]
자동 서버 재시작, 무한 재시도, 자체 경로 계획은 하지 않는다.

[제자리 동작: GestureClient]
수색 때 두리번거리기, 피격 때 몸 흔들기처럼 제자리에서 돌기만 하는 동작은 Nav2 behavior_server의 spin 액션
(nav2_msgs/Spin)으로 한다. 각도 목록을 차례로 보내고(각 값은 지금 자세 기준 상대 각도 [rad]), 끝나면 한 번 알린다.
Nav2 주행 목표와 동시에 쓰지 않는다(둘 다 속도 명령을 내므로 호출자가 주행 목표를 끝낸 뒤 시작한다).
"""

import math
from enum import Enum
from typing import Callable, Optional

from action_msgs.msg import GoalStatus
from geometry_msgs.msg import PoseStamped
from builtin_interfaces.msg import Duration
from nav2_msgs.action import NavigateToPose, Spin
from rclpy.action import ActionClient
from rclpy.duration import Duration as RclDuration
from rclpy.node import Node


class Nav2State(str, Enum):
    """목표 하나의 진행 상태."""

    IDLE = 'IDLE'              # 보낸 목표 없음
    PENDING = 'PENDING'        # 전송했고 서버 응답 대기
    ACTIVE = 'ACTIVE'          # 수락되어 주행 중
    SUCCEEDED = 'SUCCEEDED'    # 도착
    FAILED = 'FAILED'          # Nav2가 중단(ABORTED)
    CANCELED = 'CANCELED'      # 우리가 취소했거나 Nav2가 취소
    REJECTED = 'REJECTED'      # 서버가 목표를 거절
    NO_SERVER = 'NO_SERVER'    # 서버가 준비되지 않아 보내지 못함


_FINAL = (Nav2State.SUCCEEDED, Nav2State.FAILED, Nav2State.CANCELED,
          Nav2State.REJECTED, Nav2State.NO_SERVER)


class Nav2Client:
    """NavigateToPose 목표를 하나씩 관리하는 작은 클라이언트."""

    def __init__(self, node: Node, action_name: str = 'navigate_to_pose',
                 frame_id: str = 'map',
                 on_result: Optional[Callable[[int, Nav2State], None]] = None,
                 reject_backoff_s: float = 3.0):
        """node 네임스페이스 기준의 action_name으로 클라이언트를 만든다.

        on_result(token, state)는 목표가 끝났을 때(최종 상태) 한 번 불린다.
        """
        self._node = node
        self._frame_id = frame_id
        self._on_result = on_result
        self._reject_backoff = RclDuration(seconds=reject_backoff_s)
        self._reject_until = None
        self._client = ActionClient(node, NavigateToPose, action_name)
        self._token = 0                       # 목표 번호. 새 목표를 보낼 때마다 1씩 늘어난다
        self._state = Nav2State.IDLE
        self._handle = None                   # 수락된 목표의 핸들(취소할 때 쓴다)
        self._cancel_requested = False        # 수락 전에 취소 요청이 들어왔는지
        self._remaining_m: Optional[float] = None
        self._current_pose: Optional[PoseStamped] = None

    # ---- 읽기 전용 상태 ----
    @property
    def state(self) -> Nav2State:
        """Nav2 목표의 현재 진행 상태를 돌려준다."""
        return self._state

    @property
    def token(self) -> int:
        """가장 최근에 보낸 목표의 번호."""
        return self._token

    @property
    def busy(self) -> bool:
        """목표가 전송 중이거나 주행 중이면 True."""
        return self._state in (Nav2State.PENDING, Nav2State.ACTIVE)

    @property
    def remaining_m(self) -> Optional[float]:
        """Nav2 feedback의 남은 경로 길이[m]. 목표가 끝나면 None."""
        return self._remaining_m

    @property
    def current_pose(self) -> Optional[PoseStamped]:
        """Nav2 feedback의 현재 로봇 자세. 아직 없으면 None."""
        return self._current_pose

    def server_ready(self) -> bool:
        """Nav2의 NavigateToPose 서버가 떠 있으면 True. 켜지기 전에는 목표를 보내지 않기 위해 호출자가 확인한다.

        서버가 거절(REJECTED)한 직후 reject_backoff_s 동안은 False다. 서버는 보이지만 아직 활성이 아닌 Nav2에 목표를 0.5초마다
        퍼붓지 않기 위해서다(2026-10-12 실측: bt_navigator가 활성이 안 된 채 목표 35개가 연달아 거절됐다).
        """
        if self._reject_until is not None and self._node.get_clock().now() < self._reject_until:
            return False
        return self._client.server_is_ready()

    # ---- 목표 전송·취소 ----
    def send_goal(self, x: float, y: float, yaw: float = 0.0) -> int:
        """새 목표를 보낸다. 진행 중인 목표가 있으면 교체하고, 새 목표 번호를 돌려준다.

        서버가 없으면 NO_SERVER로 바로 끝낸다(기다리지 않는다).
        """
        self._release_old_goal()
        self._token += 1
        token = self._token
        self._remaining_m = None
        self._cancel_requested = False
        if not self._client.server_is_ready():
            self._finish(token, Nav2State.NO_SERVER)
            return token
        goal = NavigateToPose.Goal()
        goal.pose = self._make_pose(x, y, yaw)
        self._state = Nav2State.PENDING
        future = self._client.send_goal_async(
            goal, feedback_callback=lambda msg, t=token: self._on_feedback(t, msg))
        future.add_done_callback(lambda f, t=token: self._on_response(t, f))
        return token

    def cancel(self) -> None:
        """진행 중인 목표를 취소한다. 목표가 없으면 아무것도 하지 않는다."""
        if self._state == Nav2State.PENDING:
            self._cancel_requested = True   # 수락되면 바로 취소
        elif self._state == Nav2State.ACTIVE and self._handle is not None:
            self._cancel_requested = True
            self._handle.cancel_goal_async()

    def abandon(self) -> None:
        """진행 중인 목표를 취소하고, 이전 목표의 이후 응답·결과·feedback을 모두 무시하게 만든다.

        라운드가 바뀔 때처럼 "이전 목표는 없던 일"로 해야 할 때 쓴다. cancel()과 달리 on_result를 부르지 않고,
        목표 번호를 올려서 취소가 거절되거나 늦게 SUCCEEDED로 끝난 이전 목표의 결과가 와도 새 목표와 섞이지 않는다.
        """
        self._release_old_goal()      # 주행 중이면 취소 요청, 핸들 버림
        self._token += 1              # 이전 목표의 늦은 콜백은 번호가 달라 모두 버려진다
        self._state = Nav2State.IDLE
        self._remaining_m = None
        self._current_pose = None
        self._cancel_requested = False

    # ---- 내부 ----
    def _release_old_goal(self) -> None:
        """교체되는 이전 목표를 최선으로 취소하고 결과 수신 대상에서 뺀다."""
        if self._handle is not None and self._state == Nav2State.ACTIVE:
            self._handle.cancel_goal_async()
        self._handle = None
        if self.busy:
            self._state = Nav2State.IDLE   # 이전 목표의 늦은 결과는 token으로 걸러진다

    def _make_pose(self, x: float, y: float, yaw: float) -> PoseStamped:
        """지도 좌표 (x, y)와 yaw[rad]로 PoseStamped를 만든다. 시각은 지금 시각, 방향은 z축 회전 quaternion으로 채운다."""
        pose = PoseStamped()
        pose.header.frame_id = self._frame_id
        pose.header.stamp = self._node.get_clock().now().to_msg()
        pose.pose.position.x = float(x)
        pose.pose.position.y = float(y)
        pose.pose.orientation.z = math.sin(yaw / 2.0)
        pose.pose.orientation.w = math.cos(yaw / 2.0)
        return pose

    def _on_response(self, token: int, future) -> None:
        """서버가 목표를 수락·거절했을 때 불린다. 거절이면 REJECTED로 끝내고, 수락이면 주행 중(ACTIVE)으로 바꾼다."""
        if token != self._token:
            # 이미 교체된 목표: 수락됐다면 취소만 한다.
            handle = future.result()
            if handle is not None and handle.accepted:
                handle.cancel_goal_async()
            return
        handle = future.result()
        if handle is None or not handle.accepted:
            self._finish(token, Nav2State.REJECTED)
            return
        self._handle = handle
        self._state = Nav2State.ACTIVE
        if self._cancel_requested:
            handle.cancel_goal_async()
        handle.get_result_async().add_done_callback(
            lambda f, t=token: self._on_done(t, f))

    def _on_feedback(self, token: int, msg) -> None:
        """주행 중 Nav2가 보내는 진행 정보(남은 경로 길이, 현재 자세)를 저장한다. 교체된 목표의 것은 버린다."""
        if token != self._token:
            return
        feedback = msg.feedback
        self._remaining_m = float(feedback.distance_remaining)
        self._current_pose = feedback.current_pose

    def _on_done(self, token: int, future) -> None:
        """목표가 끝났을 때 불린다. Nav2 종료 코드를 SUCCEEDED / CANCELED / FAILED로 옮긴다."""
        if token != self._token:   # 교체된 이전 목표의 늦은 결과는 무시한다
            return
        status = future.result().status
        if status == GoalStatus.STATUS_SUCCEEDED:
            state = Nav2State.SUCCEEDED
        elif status == GoalStatus.STATUS_CANCELED:
            state = Nav2State.CANCELED
        else:
            state = Nav2State.FAILED
        self._finish(token, state)

    def _finish(self, token: int, state: Nav2State) -> None:
        """최종 상태를 저장하고 호출자(on_result)에게 한 번 알린다."""
        self._state = state
        self._handle = None
        self._remaining_m = None
        if state == Nav2State.REJECTED:
            self._reject_until = self._node.get_clock().now() + self._reject_backoff
        if self._on_result is not None:
            self._on_result(token, state)


class GestureClient:
    """제자리 회전 동작(여러 번의 상대 회전)을 차례로 실행하는 작은 클라이언트. 한 번에 동작 하나만 한다."""

    def __init__(self, node: Node, action_name: str = 'spin',
                 on_done: Optional[Callable[[str, bool], None]] = None,
                 step_timeout_s: float = 10.0):
        """on_done(name, ok)는 동작이 끝났을 때 한 번 불린다(ok: 모든 회전이 성공). cancel()로 멈춘 경우에는 부르지 않는다."""
        self._node = node
        self._on_done = on_done
        self._timeout_s = step_timeout_s
        self._client = ActionClient(node, Spin, action_name)
        self._token = 0
        self._name = ''
        self._angles: list = []
        self._index = 0
        self._active = False
        self._handle = None

    @property
    def active(self) -> bool:
        """회전 동작이 진행 중이면 True."""
        return self._active

    @property
    def name(self) -> str:
        """지금(또는 마지막으로) 실행한 동작의 이름."""
        return self._name

    def server_ready(self) -> bool:
        """Spin action 서버가 준비되었는지 돌려준다."""
        return self._client.server_is_ready()

    def start(self, name: str, angles_rad) -> bool:
        """동작을 시작한다. 서버가 없거나 각도가 비어 있으면 시작하지 않고 False를 돌려준다(on_done도 부르지 않는다)."""
        angles = [float(a) for a in angles_rad if abs(float(a)) > 1e-3]
        if not angles or not self._client.server_is_ready():
            return False
        self.cancel()
        self._token += 1
        self._name, self._angles, self._index, self._active = name, angles, 0, True
        self._send_next(self._token)
        return True

    def cancel(self) -> None:
        """진행 중인 동작을 멈춘다(on_done을 부르지 않는다). 이전 동작의 늦은 응답은 번호로 걸러진다."""
        if self._handle is not None:
            self._handle.cancel_goal_async()
        self._handle = None
        self._active = False
        self._token += 1

    def _send_next(self, token: int) -> None:
        """현재 순서(index)의 각도로 Spin 목표를 보내고, 서버의 수락 응답이 오면 _on_response가 불리게 한다."""
        goal = Spin.Goal()
        goal.target_yaw = self._angles[self._index]
        goal.time_allowance = Duration(sec=int(self._timeout_s), nanosec=0)
        self._client.send_goal_async(goal).add_done_callback(lambda f, t=token: self._on_response(t, f))

    def _on_response(self, token: int, future) -> None:
        """서버가 회전 목표를 수락·거절했을 때 불린다. 교체된 동작이면 수락된 회전을 취소하고, 거절이면 실패로 끝내며, 수락이면 결과를 기다린다."""
        handle = future.result()
        if token != self._token:
            if handle is not None and handle.accepted:
                handle.cancel_goal_async()   # 이미 취소된 동작에 늦게 수락된 회전은 바로 멈춘다
            return
        if handle is None or not handle.accepted:
            self._finish(token, False)
            return
        self._handle = handle
        handle.get_result_async().add_done_callback(lambda f, t=token: self._on_result(t, f))

    def _on_result(self, token: int, future) -> None:
        """회전 결과가 오면 불린다. 성공하지 못했으면 실패로 끝내고, 성공이면 다음 각도를 보내거나 모두 끝났을 때 성공으로 끝낸다."""
        if token != self._token:
            return
        self._handle = None
        if future.result().status != GoalStatus.STATUS_SUCCEEDED:
            self._finish(token, False)   # 충돌 위험 등으로 중단되면 남은 회전은 하지 않는다
            return
        self._index += 1
        if self._index >= len(self._angles):
            self._finish(token, True)
        else:
            self._send_next(token)

    def _finish(self, token: int, ok: bool) -> None:
        """동작을 끝내고 on_done(이름, 성공 여부)을 부른다. 이미 교체·취소된 동작의 token이면 무시한다."""
        if token != self._token:
            return
        self._active = False
        if self._on_done is not None:
            self._on_done(self._name, ok)


def is_final(state: Nav2State) -> bool:
    """목표가 끝난 상태(성공·실패·취소·거절·서버 없음)인지."""
    return state in _FINAL
