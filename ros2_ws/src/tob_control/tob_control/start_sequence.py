"""로봇 시작 절차(도크에서 위치추정까지)의 순서를 정하는 모듈(ROS 의존 없음).

[역할]
return_home_node가 시작할 때 "도킹 상태 확인 → 초기 위치 알림 → 언도킹 → 위치 검증"을 정해진 순서로 한 번씩만 하게 한다.
[왜 이 순서인가: TurtleBot4 표준 방식]
TurtleBot4 튜토리얼(turtlebot4_python_tutorials/nav_to_pose.py)은 "도크 위에서 setInitialPose(도크 자리) → undock → 이동" 순서다.
도크 자리는 늘 같은 기준점이라 초기 위치를 쉽게 정할 수 있고, 언도킹의 후진·180° 회전은 AMCL이 odom으로 따라가면 된다.
2026-10-10~13에 우리는 이 순서를 몰라 "언도킹 뒤 자리"를 도크 위에서 알렸고, 언도킹 회전 뒤 AMCL이 방향 180° 틀린 자세를 믿어
Boo가 순찰을 시작하지 못했다(트러블슈팅 사례, bag_real46_261013_183825). 그 문제를 이 모듈의 순서로 없앤다.
[입력]
tick(now_s, docked, pose_after_pub, latest_pose, still_s, pose_seen_before, busy)와 on_undock_result(ok).
[출력]
tick()이 돌려주는 StartAct(PUBLISH_DOCK_POSE, PUBLISH_START_POSE, SEND_UNDOCK, NONE), 그리고 phase·reason.
[절차]
도크 위(docked=True):
  ① dock_pose가 있으면 그 자리를 초기 위치로 알린다(AMCL이 되돌려 주면 확인). 없으면 ③으로 간다.
  ② 언도킹한다(do_undock). 끝나고 로봇이 settle_s 동안 가만히 있으면 AMCL 위치가 start_pose 근처인지 검증한다.
     어긋나 있으면 start_pose를 한 번 다시 알려 바로잡고(로봇은 언도킹 뒤 늘 그 자리에 선다), 그래도 어긋나면 FAILED.
  ③ dock_pose가 없으면 언도킹을 먼저 하고, 가만히 선 뒤 start_pose를 알린다(Pumpkin처럼 도크 자리를 아직 모르는 로봇).
도크 밖(docked=False):
  AMCL에 이미 위치가 있으면 건드리지 않는다. 없으면 start_pose를 알린다(로봇이 시작 자리에 있어야 한다).
[실패 처리]
dock_status를 status_timeout_s 안에 못 받으면 추측으로 진행하지 않고 FAILED로 멈춘다(도크 위인지 모르는 채 위치를 알리면 안 된다).
AMCL 확인이 confirm_timeout_s 안에 안 오거나 언도킹이 undock_timeout_s를 넘기면 FAILED.
[범위]
메시지 발행·액션 호출은 하지 않는다. 호출자(return_home_node)가 StartAct를 실행한다.
"""

import math
from dataclasses import dataclass
from enum import Enum
from typing import Optional, Tuple

Pose = Tuple[float, float, float]   # (x[m], y[m], 방향[rad])


class StartPhase(str, Enum):
    """시작 절차가 지금 어느 단계에 있는지를 나타낸다."""
    WAIT_STATUS = 'WAIT_STATUS'            # dock_status를 기다리는 중
    SET_DOCK_POSE = 'SET_DOCK_POSE'        # 도크 자리를 알리고 AMCL 확인을 기다리는 중
    UNDOCK = 'UNDOCK'                      # 언도킹 요청을 보낼 차례
    WAIT_UNDOCK = 'WAIT_UNDOCK'            # 언도킹이 끝나기를 기다리는 중
    SETTLE = 'SETTLE'                      # 언도킹 뒤 가만히 서기를 기다리는 중
    SET_START_POSE = 'SET_START_POSE'      # 시작 자리를 알리고 AMCL 확인을 기다리는 중
    VERIFY = 'VERIFY'                      # 언도킹 뒤 AMCL 위치를 시작 자리와 비교하는 중
    READY = 'READY'                        # 시작 준비 끝
    FAILED = 'FAILED'                      # 정해진 시간 안에 못 끝냄


class StartAct(str, Enum):
    """tick()이 호출자(return_home_node)에게 요청하는 행동의 종류."""
    NONE = 'NONE'
    PUBLISH_DOCK_POSE = 'PUBLISH_DOCK_POSE'
    PUBLISH_START_POSE = 'PUBLISH_START_POSE'
    SEND_UNDOCK = 'SEND_UNDOCK'


@dataclass
class StartConfig:
    """시작 절차의 입력 자세·동작 켜고 끄기·시간 제한·허용 오차 설정."""
    dock_pose: Optional[Pose] = None       # 도크 위 로봇 중심 자세. 없으면 언도킹을 먼저 한다
    start_pose: Optional[Pose] = None      # 언도킹을 끝낸 로봇이 서는 자세
    do_pose: bool = True                   # 초기 위치를 알린다
    do_undock: bool = True                 # 도크 위이면 언도킹한다
    require_status: bool = True            # dock_status가 없으면 FAILED(시뮬레이션처럼 Create 3가 없으면 False)
    status_timeout_s: float = 30.0
    pose_wait_s: float = 5.0               # 도크 밖일 때 기존 AMCL 위치를 기다리는 시간
    confirm_timeout_s: float = 30.0
    undock_timeout_s: float = 90.0
    retry_s: float = 1.0                   # AMCL이 확인할 때까지 위치를 다시 알리는 간격
    settle_s: float = 2.0                  # 언도킹 뒤 이 시간 동안 가만히 있어야 한다
    tol_m: float = 0.30                    # AMCL 위치가 기대와 이 거리 안이면 맞다고 본다
    tol_yaw_deg: float = 30.0


def wrap_angle(a: float) -> float:
    """각도를 [-pi, pi] 범위로 정규화해 돌려준다."""
    return math.atan2(math.sin(a), math.cos(a))


def pose_error(a: Pose, b: Pose) -> Tuple[float, float]:
    """(거리 오차 [m], 방향 오차 [도, 절댓값])."""
    return math.hypot(a[0] - b[0], a[1] - b[1]), abs(math.degrees(wrap_angle(a[2] - b[2])))


class StartSequence:
    """시작 절차의 단계와 시간 제한을 관리한다."""

    def __init__(self, cfg: StartConfig, born_s: float) -> None:
        """설정과 시작 시각을 받아 WAIT_STATUS 단계로 초기화한다."""
        self.cfg = cfg
        self.born = born_s
        self.phase = StartPhase.WAIT_STATUS
        self.reason = '도킹 상태를 기다린다'
        self._phase_since = born_s
        self._last_pub: Optional[float] = None
        self._undock_sent = False
        self._undock_ok: Optional[bool] = None
        self._via_dock_pose = False        # 도크 자리를 알린 경로인가(언도킹 뒤 검증이 필요하다)
        self._corrected = False            # 검증에서 어긋나 시작 자리를 다시 알렸는가
        self._expected: Optional[Pose] = None   # 지금 AMCL 확인 기대 위치

    # ---- 외부 알림 ----
    def on_undock_result(self, ok: bool) -> None:
        """언도킹 액션이 끝났을 때 알린다. ok는 결과의 is_docked가 거짓인 경우다."""
        self._undock_ok = ok

    def retry_undock(self, now_s: float) -> None:
        """언도킹 서버가 아직 안 보여 요청을 못 보냈을 때 호출한다. 다음 주기에 요청을 다시 낸다."""
        self._undock_sent = False
        self._go(StartPhase.UNDOCK, '언도킹 서버를 기다린다', now_s)

    def force_ready(self, why: str) -> None:
        """운영자가 직접 위치를 잡았을 때 등, 절차를 건너뛰고 준비 완료로 만든다."""
        self._go(StartPhase.READY, why, 0.0)

    @property
    def done(self) -> bool:
        """시작 절차가 끝났는지(READY 또는 FAILED) 돌려준다."""
        return self.phase in (StartPhase.READY, StartPhase.FAILED)

    # ---- 주기 호출 ----
    def tick(self, now_s: float, docked: Optional[bool], pose_after_pub: Optional[Pose], latest_pose: Optional[Pose],
             still_s: float, pose_seen_before: bool, busy: bool = False) -> StartAct:
        """now_s: 현재 시각[s]. docked: dock_status(없으면 None). pose_after_pub: 마지막으로 위치를 알린 뒤 받은 AMCL 위치.
        latest_pose: 가장 최근 AMCL 위치. still_s: 마지막 움직임 뒤 흐른 시간. pose_seen_before: 시작 직후 AMCL 위치가 이미 있었는가.
        busy: 게임 진행·복귀 중이면 참(이때는 시작 절차가 아무것도 하지 않고 끝낸다)."""
        c = self.cfg
        if self.done:
            return StartAct.NONE
        if self.phase == StartPhase.WAIT_STATUS:
            return self._wait_status(now_s, docked, pose_seen_before, busy)
        if self.phase == StartPhase.SET_DOCK_POSE:
            return self._set_pose(now_s, pose_after_pub, c.dock_pose, StartAct.PUBLISH_DOCK_POSE, after_dock=True)
        if self.phase == StartPhase.UNDOCK:
            self._undock_sent = True
            self._go(StartPhase.WAIT_UNDOCK, '언도킹 요청을 보냈다', now_s)
            return StartAct.SEND_UNDOCK
        if self.phase == StartPhase.WAIT_UNDOCK:
            if self._undock_ok is False:
                self._go(StartPhase.FAILED, '언도킹이 도크 밖 결과로 끝나지 않았다. 로봇을 확인할 것', now_s)
            elif self._undock_ok is True:
                self._go(StartPhase.SETTLE, '언도킹이 끝났다. 로봇이 멈추기를 기다린다', now_s)
            elif now_s - self._phase_since > c.undock_timeout_s:
                self._go(StartPhase.FAILED, f'언도킹이 {c.undock_timeout_s:.0f} s 안에 끝나지 않았다', now_s)
            return StartAct.NONE
        if self.phase == StartPhase.SETTLE:
            if still_s >= c.settle_s:
                if self._via_dock_pose:
                    self._go(StartPhase.VERIFY, '언도킹 뒤 AMCL 위치를 시작 자리와 비교한다', now_s)
                else:
                    self._go(StartPhase.SET_START_POSE, '언도킹 뒤 시작 자리를 알린다', now_s)
            return StartAct.NONE
        if self.phase == StartPhase.VERIFY:
            return self._verify(now_s, latest_pose)
        if self.phase == StartPhase.SET_START_POSE:
            return self._set_pose(now_s, pose_after_pub, c.start_pose, StartAct.PUBLISH_START_POSE, after_dock=False)
        return StartAct.NONE

    # ---- 단계별 처리 ----
    def _wait_status(self, now_s: float, docked: Optional[bool], pose_seen_before: bool, busy: bool) -> StartAct:
        """dock_status를 기다리는 단계를 처리한다. 도크 위·밖과 설정에 따라 다음 단계를 고르고, dock_status를 status_timeout_s 안에 못 받으면 require_status에 따라 FAILED로 끝내거나 도크 밖으로 본다."""
        c = self.cfg
        if busy:
            self._go(StartPhase.READY, '게임 진행 또는 복귀 중이라 시작 절차를 건너뛴다', now_s)
            return StartAct.NONE
        if not c.do_pose and not c.do_undock:
            self._go(StartPhase.READY, '시작 절차가 꺼져 있다', now_s)
            return StartAct.NONE
        if docked is None:
            if now_s - self.born > c.status_timeout_s:
                if c.require_status:
                    self._go(StartPhase.FAILED, f'dock_status를 {c.status_timeout_s:.0f} s 안에 못 받았다. 도크 위인지 모르는 채 '
                             '위치를 알리지 않는다(네트워크·Create 3를 확인하거나 RViz 2D Pose Estimate로 직접 찍을 것)', now_s)
                    return StartAct.NONE
                docked = False          # Create 3가 없는 환경(시뮬레이션): 도크 밖으로 본다
            else:
                return StartAct.NONE
        if docked:
            if c.do_pose and c.dock_pose is not None:
                self._via_dock_pose = True
                self._go(StartPhase.SET_DOCK_POSE, '도크 위: 도크 자리를 초기 위치로 알린다', now_s)
                return self._set_pose(now_s, None, c.dock_pose, StartAct.PUBLISH_DOCK_POSE, after_dock=True)
            if c.do_undock:
                self._go(StartPhase.UNDOCK, '도크 위: 먼저 언도킹한다', now_s)
                return StartAct.NONE
            self._go(StartPhase.READY, '도킹 상태이고 도크 자리를 몰라 위치를 알리지 않는다', now_s)
            return StartAct.NONE
        # 도크 밖: 기존 AMCL 위치를 잠깐 기다린 뒤 판단한다
        if now_s - self.born < c.pose_wait_s:
            return StartAct.NONE
        if pose_seen_before or not c.do_pose or c.start_pose is None:
            self._go(StartPhase.READY, '도크 밖: 이미 있는 위치추정 값을 그대로 쓴다' if pose_seen_before
                     else '도크 밖: 위치를 알리지 않는다', now_s)
            return StartAct.NONE
        self._go(StartPhase.SET_START_POSE, '도크 밖: 시작 자리를 초기 위치로 알린다(로봇이 그 자리에 있어야 한다)', now_s)
        return self._set_pose(now_s, None, c.start_pose, StartAct.PUBLISH_START_POSE, after_dock=False)

    def _set_pose(self, now_s: float, pose_after_pub: Optional[Pose], target: Optional[Pose], act: StartAct,
                  after_dock: bool) -> StartAct:
        """초기 위치를 알리고 AMCL이 target 자세로 확인하기를 기다리는 단계를 처리한다.

        확인되면 다음 단계(언도킹 또는 READY)로 가고, retry_s마다 act를 다시 요청하며, confirm_timeout_s를 넘기면 FAILED로 끝낸다.
        """
        c = self.cfg
        if target is None:
            self._go(StartPhase.FAILED, '알릴 위치 설정이 없다', now_s)
            return StartAct.NONE
        self._expected = target
        if pose_after_pub is not None:
            d, yaw = pose_error(pose_after_pub, target)
            if d <= c.tol_m and yaw <= c.tol_yaw_deg:
                if after_dock and c.do_undock:
                    self._go(StartPhase.UNDOCK, '도크 자리를 AMCL이 확인했다. 언도킹한다', now_s)
                else:
                    self._go(StartPhase.READY, '위치를 AMCL이 확인했다', now_s)
                return StartAct.NONE
        if self._last_pub is not None and now_s - self._phase_since > c.confirm_timeout_s:
            self._go(StartPhase.FAILED, f'AMCL이 알린 위치를 {c.confirm_timeout_s:.0f} s 안에 확인하지 않았다. '
                     'AMCL이 켜져 있는지 확인할 것', now_s)
            return StartAct.NONE
        if self._last_pub is None or now_s - self._last_pub >= c.retry_s:
            self._last_pub = now_s
            return act
        return StartAct.NONE

    def _verify(self, now_s: float, latest_pose: Optional[Pose]) -> StartAct:
        """언도킹 뒤 최신 AMCL 위치를 start_pose와 비교한다. 맞으면 READY, 처음 어긋나면 start_pose를 다시 알리는 단계로 가고, 다시 알린 뒤에도 어긋나면 FAILED로 끝낸다."""
        c = self.cfg
        if c.start_pose is None or latest_pose is None:
            self._go(StartPhase.READY, '검증할 위치가 없어 그대로 준비 완료로 본다', now_s)
            return StartAct.NONE
        d, yaw = pose_error(latest_pose, c.start_pose)
        if d <= c.tol_m and yaw <= c.tol_yaw_deg:
            self._go(StartPhase.READY, f'언도킹 뒤 AMCL이 시작 자리와 {d:.2f} m, {yaw:.0f}° 차이로 맞는다', now_s)
            return StartAct.NONE
        if not self._corrected:
            self._corrected = True
            self._last_pub = None
            self._go(StartPhase.SET_START_POSE,
                     f'언도킹 뒤 AMCL이 시작 자리와 {d:.2f} m, {yaw:.0f}° 어긋나 시작 자리를 다시 알린다', now_s)
            return StartAct.NONE
        self._go(StartPhase.FAILED, f'시작 자리를 다시 알린 뒤에도 AMCL이 {d:.2f} m, {yaw:.0f}° 어긋난다. '
                 'RViz 2D Pose Estimate로 직접 찍을 것', now_s)
        return StartAct.NONE

    def _go(self, phase: StartPhase, reason: str, now_s: float) -> None:
        """단계와 사유를 바꾸고 단계 시작 시각을 기록한다. 위치를 알리는 단계로 들어갈 때는 마지막 발행 시각을 지워 바로 발행하게 한다."""
        self.phase = phase
        self.reason = reason
        self._phase_since = now_s
        if phase in (StartPhase.SET_DOCK_POSE, StartPhase.SET_START_POSE):
            self._last_pub = None


class PairState(str, Enum):
    """DockPairGate의 판정 상태."""
    WAIT = 'WAIT'          # 두 로봇의 도킹을 확인하는 중
    OK = 'OK'              # 두 로봇이 hold_s 동안 계속 도킹 상태
    FAILED = 'FAILED'      # timeout_s 안에 확인하지 못함


class DockPairGate:
    """다음 레벨 시작 준비를 해도 되는지 "두 로봇이 잘 도킹됐는가"로 가르는 관문(ROS 의존 없음).

    [역할]
    회차(레벨)가 끝나 두 로봇이 도크로 돌아간 뒤, 다음 레벨의 시작 절차(언도킹 → 위치 검증)를 열기 전에
    이 로봇과 상대 로봇이 모두 도킹 상태(dock_status.is_docked)로 hold_s 동안 유지되는지 본다.
    [입력] tick(now_s, own_docked, peer_docked): 값이 None이면 아직 못 받은 것이다(도킹 아님으로 센다).
    [출력] PairState와 reason. 한 번 OK나 FAILED가 되면 바뀌지 않는다(새 회차마다 새로 만든다).
    [실패 처리] timeout_s 안에 OK가 안 되면 FAILED와 어느 로봇이 도킹 확인이 안 됐는지 reason에 적는다.
    need_peer가 거짓이면 상대 로봇은 보지 않는다(상대 dock_status 토픽을 설정하지 않은 경우).
    """

    def __init__(self, now_s: float, hold_s: float = 3.0, timeout_s: float = 90.0, need_peer: bool = True,
                 peer_min_s: float = 0.5) -> None:
        """확인 시작 시각과 유지 시간·제한 시간·상대 로봇 확인 여부를 받아 WAIT 상태로 초기화한다.

        상대 로봇은 peer_min_s 동안 도킹 상태로 본 적이 한 번이라도 있으면 "도킹했었다"고 기억한다. 상대가 자기 확인을 먼저 끝내고
        곧바로 언도킹해도 이 로봇이 뒤늦게 막히지 않게 하기 위해서다(2026-10-14 실물 시험: 상대가 4.7 s 만에 언도킹해 43 s 기다렸다).
        """
        self.hold_s, self.timeout_s, self.need_peer = hold_s, timeout_s, need_peer
        self.peer_min_s = peer_min_s
        self._t0 = now_s
        self._ok_since: Optional[float] = None
        self._peer_since: Optional[float] = None
        self._peer_seen = False
        self.state = PairState.WAIT
        self.reason = '두 로봇의 도킹 상태를 확인하는 중'

    def tick(self, now_s: float, own_docked: Optional[bool], peer_docked: Optional[bool]) -> PairState:
        """현재 도킹 상태를 넣어 판정을 갱신하고 PairState를 돌려준다. 필요한 로봇이 모두 hold_s 동안 도킹이면 OK, 그러지 못한 채 timeout_s를 넘기면 FAILED가 된다."""
        if self.state != PairState.WAIT:
            return self.state
        if peer_docked is True:
            if self._peer_since is None:
                self._peer_since = now_s
            if now_s - self._peer_since >= self.peer_min_s:
                self._peer_seen = True
        else:
            self._peer_since = None
        missing = []
        if own_docked is not True:
            missing.append('이 로봇')
        if self.need_peer and not self._peer_seen and peer_docked is not True:
            missing.append('상대 로봇')
        if not missing:
            if self._ok_since is None:
                self._ok_since = now_s
            if now_s - self._ok_since >= self.hold_s:
                self.state = PairState.OK
                self.reason = '두 로봇 모두 도킹 상태가 ' + f'{self.hold_s:g} s 이어졌다' if self.need_peer \
                    else f'이 로봇의 도킹 상태가 {self.hold_s:g} s 이어졌다'
            return self.state
        self._ok_since = None
        self.reason = ', '.join(missing) + '의 도킹 확인이 안 됐다'
        if now_s - self._t0 > self.timeout_s:
            self.state = PairState.FAILED
            self.reason = f'{self.timeout_s:g} s 안에 도킹을 확인하지 못했다: ' + ', '.join(missing)
        return self.state
