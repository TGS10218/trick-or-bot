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
# 회차 종료 후 시작 위치 복귀 절차를 관리하는 ROS 노드.
# [입출력]
# 입력: 명시적인 복귀 요청, 로봇 시작 위치, 게임·안전 상태.
# 출력: Nav2 복귀 요청과 복귀 진행·완료·실패 상태.
# [구현]
# 기존 행동 목표를 정리한 뒤 이동 권한을 복귀 모드로 전환한다.
# 지원되는 로봇만 이동시키고 실제 도착 결과로 완료를 판단한다.
# 부우의 순찰 복귀와 회차 종료 후 시작 위치 복귀를 구분한다.
# [실패 처리]
# 위치 무효·이동 금지·Nav2 실패 시 완료로 처리하지 않고 사유를 알린다.
# [범위]
# 펌킨 복귀는 펌킨용 Nav2 구성을 선택했을 때만 활성화한다.
# 비상정지를 임의로 해제하거나 무한 재시도를 하지 않는다.
# [완료 기준]
# 복귀 성공과 실패가 구분되고 준비되지 않은 펌킨 자동 복귀를 실행하지 않는다.

"""회차 종료 후 시작 위치(도크 앞)로 복귀한 뒤 도킹하는 노드. Boo(/robot1)와 Pumpkin(/robot2)이 같은 노드를 네임스페이스만 바꿔 쓴다.

[왜 필요한가]
다음 레벨이나 새 게임을 시작하려면 로봇이 도크에 돌아와 있어야 한다(초기화 자동화). 위 지침의
"회차 종료 후 시작 위치 복귀"를 아래처럼 구현했다.
[시작 절차(TurtleBot4 표준 순서, start_sequence.py)]
시작하면 dock_status를 먼저 확인하고 다음 순서로 한 번씩만 한다(초기 위치는 이 노드만 알린다. boo_controller_node는 알리지 않고
이 노드가 내는 <ns>/start_ready(Bool)가 참이 될 때까지 기다린다).
- 도크 위: ① dock_pose_xy_yaw(도크 자리)를 <ns>/initialpose로 알린다. ② 언도킹한다. ③ 로봇이 멈추면 AMCL 위치가
  initial_pose_xy_yaw(언도킹 뒤 서는 자리)와 맞는지 검증하고, 어긋나면 그 자리를 한 번 다시 알려 바로잡는다. dock_pose_xy_yaw가 없으면
  언도킹을 먼저 하고 멈춘 뒤 initial_pose_xy_yaw를 알린다(Pumpkin).
- 도크 밖: AMCL에 위치가 이미 있으면 건드리지 않고, 없으면 initial_pose_xy_yaw를 알린다(로봇이 그 자리에 있어야 한다).
- dock_status를 못 받으면 추측하지 않고 FAILED로 멈춘다. 운영자가 RViz 2D Pose Estimate로 위치를 잡은 뒤 서비스 <ns>/start_override로 풀 수 있다.
왜: 2026-10-10~13에 "언도킹 뒤 자리"를 도크 위에서 알려, 언도킹의 제자리 180° 회전 뒤 AMCL이 방향 180° 틀려 Boo가 순찰을 시작하지 못했다.
끄려면 auto_initial_pose:=false, auto_undock:=false.

[입력]
- 복귀 요청: ① 게임이 끝남(/tob/game/state의 phase가 CLEARED·FAILED, auto_on_game_end가 참일 때)
  ② 명시적인 요청 서비스 <ns>/return_home(std_srvs/Trigger). 게임이 RUNNING·PAUSED이면 거절한다.
- 로봇 시작 위치: 공통 레벨 YAML(layout.start_poses[robot_key])에서 읽는다. 시작 위치 = 도크에서 나온 자리이므로
  그 자리에서 도크를 바라보는 방향(시작 방향 + 180°)이 "도크 앞"이다. stage_xy_yaw로 직접 줄 수도 있다.
- 게임 상태, 안전 상태(require_safety), 위치추정(<ns>/amcl_pose), <ns>/dock_status.
[출력]
Nav2 목표(<ns>/navigate_to_pose), Dock 액션(<ns>/dock), 진행 상태 <ns>/return_home/status(std_msgs/String, 늦게 구독해도 마지막 값을 받음).
[동작]
1. 요청이 오고 start_delay_s가 지나면 시작한다(Boo 컨트롤러가 먼저 자기 목표를 취소할 시간). 이미 도킹되어 있으면 이동하지 않는다.
   위치추정 값을 아직 못 받았으면(위치 무효) 시작하지 않고 사유를 알린다.
2. (manage_nav2가 참이면) 이 로봇의 Nav2를 지금 켠다. 도크 앞으로 이동하고, 이동이 끝나면(도킹 단계부터는 Nav2가 필요 없으므로) 끈다.
   Pumpkin은 평소 Nav2가 필요 없으므로 이 방식으로 복귀할 때만 Nav2를 쓴다.
3. 도크 앞 도착 → Dock 액션. 실제 결과(is_docked)가 참일 때만 완료로 본다. 도착만으로 완료 처리하지 않는다.
[중단]
새 게임이 시작되거나(RUNNING) 이동 허용이 꺼지면 진행 중이던 이동·도킹을 취소하고 처음으로 돌아간다.
RESET(READY, round_id 빈 값)이나 새 round_id만으로는 취소하지 않는다: 복귀를 시작한 뒤에는 도킹 성공·실패로 끝날 때까지
계속한다(팀 결정 2026-10-12: 종료 직후 운영자가 RESET을 눌러도 복귀를 끝까지 수행). 이동 허용이 꺼졌다 다시 켜져도 이어서 다시 한다.
비상정지를 임의로 풀지 않는다.
[실패 처리]
이동 nav_tries번, 도킹 dock_tries번까지만 다시 시도하고 FAILED로 멈춘다(한 번의 복귀 안에서는 무한 재시도 없음). 단 rearm_after_dock일 때는 FAILED 뒤 return_retry_wait_s마다 도크 앞 이동부터 복귀를 return_retry_max번까지 다시 시도해, 한 번 실패로 start_ready가 꺼진 채 멈추지 않게 한다. Nav2가 nav2_ready_timeout_s 안에 준비되지
않으면 이동 실패로 세어, 준비되지 않은 로봇은 움직이지 않는다.
복귀용 Nav2(켜 둔 것이든 manage_nav2로 켠 것이든)는 생명주기 관리자가 "모두 활성"이라고 답한 뒤에만 이동 목표를 보낸다(켜진 직후 보내면 거절되고 그 응답마저
유실돼 노드가 영원히 기다린 적이 있다). 이동 목표의 수락·거절 응답이 goal_accept_timeout_s(10 s) 안에 안 오거나 이동이 nav_timeout_s를
넘기면 목표를 버리고 실패로 세어 다시 시도한다.
[주의]
- Boo 컨트롤러를 require_game_state=false로 돌리는 시험 설정이면 게임이 끝나도 순찰을 계속하므로 이 노드와 충돌한다.
- Nav2의 속도 명령은 velocity_gate를 거치지 않고 로봇으로 바로 나간다(Pumpkin의 복귀 때도 같다).
- Lv1 범위 문서(docs/interfaces.md §2.2)는 "게임 종료 후 로봇 자동 복귀"를 제외 기능으로 적고 있으나, 운영 요청(2026-10-12)으로 구현했다.
"""

import math
import os
import signal
import subprocess
from enum import Enum
from typing import Optional, Tuple

import rclpy
import yaml
from ament_index_python.packages import get_package_share_directory
from geometry_msgs.msg import PoseWithCovarianceStamped, TwistStamped
from irobot_create_msgs.action import Dock, Undock
from nav_msgs.msg import Odometry
from sensor_msgs.msg import LaserScan
from irobot_create_msgs.msg import DockStatus
from rclpy.action import ActionClient
from rclpy.duration import Duration
from rclpy.node import Node
from rclpy.qos import (QoSDurabilityPolicy, QoSProfile, QoSReliabilityPolicy,
                       qos_profile_sensor_data)
from std_msgs.msg import Bool, String
from std_srvs.srv import Trigger
from tob_interfaces.msg import GameState, SafetyState

from tob_control.corridor_exit import CorridorExit, Params as CorridorParams, scan_to_points
from tob_control.nav2_client import Nav2Client, Nav2State
from tob_control.start_sequence import DockPairGate, PairState, StartAct, StartConfig, StartPhase, StartSequence

STATE_QOS = QoSProfile(depth=1, reliability=QoSReliabilityPolicy.RELIABLE)
LATCH_QOS = QoSProfile(depth=1, reliability=QoSReliabilityPolicy.RELIABLE,
                       durability=QoSDurabilityPolicy.TRANSIENT_LOCAL)


# ---- 절차 계산(ROS 없음, 단독 시험 가능) ----


class DockPhase(str, Enum):
    """도크 복귀 절차의 단계(IDLE → NAV → DOCK → DONE 또는 FAILED)를 나타낸다."""
    IDLE = 'IDLE'      # 할 일 없음(게임 진행 중이거나 시작 전)
    NAV = 'NAV'        # 도크 앞까지 Nav2로 이동 중
    DOCK = 'DOCK'      # 도킹 동작 중
    DONE = 'DONE'      # 도킹 완료
    FAILED = 'FAILED'  # 정해진 횟수 안에 못 끝냄


class DockAct(str, Enum):
    """DockSequence가 호출한 쪽에 지금 하라고 알려 주는 행동의 종류(없음, 이동 목표 전송, 도킹 전송)이다."""
    NONE = 'NONE'
    SEND_NAV = 'SEND_NAV'      # 도크 앞 목표를 Nav2에 보낸다
    SEND_DOCK = 'SEND_DOCK'    # 도킹 액션을 보낸다


class DockSequence:
    """도크 복귀 절차의 단계와 재시도 횟수를 관리한다."""

    def __init__(self, nav_tries: int = 3, dock_tries: int = 2) -> None:
        """이동 시도 횟수(nav_tries)와 도킹 시도 횟수(dock_tries)를 받아 저장하고(최소 1) 처음 상태로 만든다."""
        self.nav_tries = max(1, nav_tries)
        self.dock_tries = max(1, dock_tries)
        self.reset()

    def reset(self) -> None:
        """처음 상태(IDLE)로 돌린다. 새 라운드가 시작되거나 복귀를 중단할 때 부른다."""
        self.phase = DockPhase.IDLE
        self.reason = ''
        self._nav_fail = 0
        self._dock_fail = 0
        self._want: DockAct = DockAct.NONE

    def start(self, skip_nav: bool = False) -> None:
        """복귀를 시작한다. IDLE이 아닐 때는 아무것도 하지 않는다(이미 하는 중이거나 끝난 것을 다시 시작하지 않는다).

        skip_nav가 참이면 이미 도크 앞에 서 있다는 뜻이므로 이동 없이 바로 도킹한다.
        """
        if self.phase != DockPhase.IDLE:
            return
        if skip_nav:
            self.phase = DockPhase.DOCK
            self.reason = '이미 도크 앞이라 이동 없이 도킹'
            self._want = DockAct.SEND_DOCK
            return
        self.phase = DockPhase.NAV
        self.reason = '도크 앞으로 이동'
        self._want = DockAct.SEND_NAV

    def take_action(self) -> DockAct:
        """지금 해야 할 행동을 한 번만 돌려준다(돌려준 뒤에는 NONE)."""
        act, self._want = self._want, DockAct.NONE
        return act

    def on_nav_result(self, success: bool) -> None:
        """도크 앞 이동이 끝났을 때(성공 또는 실패) 알린다."""
        if self.phase != DockPhase.NAV:
            return
        if success:
            self.phase = DockPhase.DOCK
            self.reason = '도크 앞 도착, 도킹 시작'
            self._want = DockAct.SEND_DOCK
            return
        self._nav_fail += 1
        if self._nav_fail >= self.nav_tries:
            self.phase = DockPhase.FAILED
            self.reason = f'도크 앞 이동이 {self._nav_fail}번 실패해 멈춘다'
        else:
            self.reason = f'도크 앞 이동 실패 {self._nav_fail}/{self.nav_tries}, 다시 시도'
            self._want = DockAct.SEND_NAV

    def on_dock_result(self, docked: bool) -> None:
        """도킹 동작이 끝났을 때 알린다. docked는 결과의 is_docked 값이다."""
        if self.phase != DockPhase.DOCK:
            return
        if docked:
            self.phase = DockPhase.DONE
            self.reason = '도킹 완료'
            return
        self._dock_fail += 1
        if self._dock_fail >= self.dock_tries:
            self.phase = DockPhase.FAILED
            self.reason = f'도킹이 {self._dock_fail}번 실패해 멈춘다'
        else:
            self.reason = f'도킹 실패 {self._dock_fail}/{self.dock_tries}, 다시 시도'
            self._want = DockAct.SEND_DOCK

    def on_already_docked(self) -> None:
        """이미 도크 위에 있다는 것을 알았을 때 알린다. 이동과 도킹을 하지 않고 끝낸다."""
        if self.phase in (DockPhase.IDLE, DockPhase.NAV, DockPhase.DOCK):
            self.phase = DockPhase.DONE
            self.reason = '이미 도킹되어 있음'
            self._want = DockAct.NONE

    @property
    def active(self) -> bool:
        """이동이나 도킹이 진행 중인가."""
        return self.phase in (DockPhase.NAV, DockPhase.DOCK)

    @property
    def last_reason(self) -> Optional[str]:
        """마지막으로 바뀐 단계의 이유 문장을 돌려준다. 아직 없으면 None이다."""
        return self.reason or None



def _read_level(path: str, _seen: Tuple[str, ...] = ()) -> dict:
    """레벨 YAML을 읽는다. `extends:`(부모 파일, 이 파일 기준 경로)가 있으면 tob_game의 level_loader와 같게 딕셔너리를 깊게 합친다."""
    path = os.path.abspath(path)
    if path in _seen:
        raise ValueError(f'{path}: extends 순환')
    with open(path, encoding='utf-8') as f:
        data = yaml.safe_load(f)
    parent = data.pop('extends', None)
    if not parent:
        return data

    def merge(base, over):
        """두 딕셔너리를 깊게 합친다. 같은 키가 둘 다 딕셔너리면 재귀로 합치고, 아니면 over 값이 base 값을 덮는다."""
        out = dict(base)
        for k, v in over.items():
            out[k] = merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
        return out

    return merge(_read_level(os.path.join(os.path.dirname(path), parent), _seen + (path,)), data)


def load_start_pose(path: str, robot_key: str) -> Tuple[float, float, float]:
    """레벨 YAML의 시작 위치 (x, y, 방향[rad])를 읽는다. 언도킹한 로봇이 서는 자리이고 방향은 도크에서 멀어지는 쪽이다."""
    pose = _read_level(path)['layout']['start_poses'][robot_key]
    return float(pose['x']), float(pose['y']), float(pose['yaw_rad'])


def load_exit_zone(path: str) -> Tuple[float, float, float]:
    """레벨 YAML의 탈출존 (중심 x, 중심 y, 반경[m])을 읽는다. 읽지 못하면 예외를 낸다."""
    zone = _read_level(path)['layout']['exit_zone']
    return float(zone['position']['x']), float(zone['position']['y']), float(zone['radius_m'])


def wrap_angle(a: float) -> float:
    """각도를 -π ~ π로 만든다."""
    return math.atan2(math.sin(a), math.cos(a))


def load_stage_pose(path: str, robot_key: str, offset_m: float = 0.0) -> Tuple[float, float, float]:
    """레벨 YAML의 시작 위치에서 "도크 앞" 목표(x, y, 도크를 바라보는 방향[rad])를 계산한다.

    시작 위치는 도크에서 나온 자리이고 시작 방향은 도크에서 멀어지는 쪽이다. 도크를 바라보려면 180° 돌린다.
    offset_m > 0이면 시작 방향으로 그만큼 더 나와 선다(도크에서 더 멀리). 읽지 못하면 예외를 낸다.
    """
    pose = _read_level(path)['layout']['start_poses'][robot_key]
    x, y, yaw = float(pose['x']), float(pose['y']), float(pose['yaw_rad'])
    x += offset_m * math.cos(yaw)
    y += offset_m * math.sin(yaw)
    face = math.atan2(math.sin(yaw + math.pi), math.cos(yaw + math.pi))
    return x, y, face


class ReturnHomeNode(Node):
    """게임 종료(또는 명시적 요청) → 도크 앞 이동 → 도킹을 한 번 수행한다(절차 계산은 DockSequence)."""

    def __init__(self) -> None:
        """파라미터를 선언해 읽고, 도크 앞·시작·도크 자리 자세를 정하고, publisher·subscriber·service·action client·timer를 만든다. 도크 앞 위치를 모르면 FAILED를 알린다."""
        super().__init__('return_home')
        defaults = {
            'control_period_s': 0.2,
            'game_timeout_s': 2.0,
            'start_delay_s': 1.5,
            'auto_on_game_end': True,
            'robot_key': 'boo',
            'level_path': '',
            'stage_xy_yaw': [0.0],       # 비우지 않으면(3개 값) 레벨 YAML 대신 이 값을 쓴다. 빈 배열은 파라미터 형식상 못 쓰므로 길이 3이 아니면 무시한다
            'stage_offset_m': 0.0,
            'frame_id': 'map',
            'nav2_action': 'navigate_to_pose',
            'dock_action': 'dock',
            'nav_tries': 3,
            'dock_tries': 2,
            'retry_wait_s': 3.0,
            'nav_timeout_s': 180.0,
            'dock_timeout_s': 90.0,
            'require_safety': True,
            'safety_topic': '/tob/boo/safety',
            'manage_nav2': False,
            'stage_reach_m': 0.35,        # 도크 앞 목표에서 이 거리[m] 이내이고 방향도 맞으면 이동 없이 바로 도킹한다(0이면 항상 이동)
            'stage_reach_yaw_deg': 40.0,  # 위 판단에서 허용하는 방향 차이 [도]
            'nav2_params_file': '',
            'nav2_launch_cmd': [''],     # 길이 2 이상이면 Nav2를 켜는 명령을 이 값으로 대신한다(시험용)
            'nav2_ready_timeout_s': 90.0,
            'auto_initial_pose': True,       # 위치추정(AMCL)이 위치를 못 가진 채 로봇이 도킹 상태가 아니면 시작 위치를 처음 위치로 알린다
            'initial_pose_xy_yaw': [0.0],    # 길이 3이면 레벨 YAML 시작 위치 대신 이 값을 쓴다
            'initial_pose_wait_s': 5.0,      # 시작 직후 이 시간[s] 동안 AMCL의 기존 위치를 기다린 뒤에도 없을 때만 알린다
            'initial_pose_retry_s': 1.0,     # AMCL이 확인할 때까지 다시 알리는 간격 [s]
            'initial_pose_tol_m': 0.5,       # AMCL 위치가 알린 위치와 이 거리 안이면 확인된 것으로 본다 [m]
            'auto_undock': True,             # 시작 직후 로봇이 도킹 상태이고 게임이 진행 중이 아니면 Undock을 한 번 실행한다
            'dock_pose_xy_yaw': [0.0],       # 길이 3이면 도크 위 로봇 자세. 도크 위에서 이 값을 초기 위치로 알린다(TurtleBot4 표준). 비우면 언도킹을 먼저 한다
            'dock_pose_cov_xy': 0.04,        # 도크 자리를 알릴 때의 x·y 분산 [m²]. 도크 자리는 정확하므로 RViz 기본값(0.25)보다 작게 둔다
            'require_dock_status': True,     # dock_status가 없으면 FAILED(Create 3가 없는 시뮬레이션은 false)
            'dock_status_timeout_s': 30.0,   # dock_status를 이 시간[s] 안에 못 받으면 FAILED
            'start_confirm_timeout_s': 30.0,  # 알린 위치를 AMCL이 이 시간[s] 안에 확인하지 않으면 FAILED
            'start_settle_s': 2.0,           # 언도킹 뒤 로봇이 이 시간[s] 가만히 있어야 위치를 검증한다
            'start_tol_m': 0.30,             # 언도킹 뒤 AMCL 위치가 시작 자리와 이 거리[m] 안이면 맞다고 본다
            'start_tol_yaw_deg': 30.0,       # 위 검증에서 허용하는 방향 차이 [도]
            'undock_timeout_s': 90.0,        # 언도킹이 이 시간[s] 안에 끝나지 않으면 FAILED
            'exit_move_enabled': False,      # 복귀 이동 전에 탈출존에서 exit_heading_deg 쪽으로 /cmd_vel로 조금 빠져나온다(좁은 탈출존에서 코스트맵에 갇히는 것 대비)
            'exit_heading_deg': 90.0,        # 빠져나오는 방향(map 기준 도). 90 = +y
            'exit_distance_m': 0.5,          # 빠져나오는 거리 [m]
            'exit_speed_mps': 0.08,          # 직진 속도 [m/s]
            'exit_zone_margin_m': 0.5,       # 탈출존 반경 + 이 값 안에 있을 때만 빠져나온다 [m]
            'exit_lidar_enabled': False,     # True이면 빠져나오기를 라이다 통로 가운데 주행으로 한다(아래 exit_shift_x_m·exit_align_*·exit_heading_deg는 쓰지 않는다). 라이다가 안 오면 기존 방식으로 돌아간다
            'exit_lidar_xy_yaw': [-0.04, 0.0, 1.5708],   # base_link에서 본 라이다 위치 x, y [m]와 방향 [rad] (2026-10-15 실측 tf: x=-0.040, y=0, yaw=+90°)
            'exit_lidar_max_s': 60.0,        # 라이다 빠져나오기 최대 시간 [s]. 넘으면 멈추고 Nav2 복귀로 넘어간다
            'exit_align_enabled': False,     # True이면 빠져나오기 전에 먼저 map의 x = exit_align_x_m 쪽으로 /cmd_vel로 옮겨 좁은 통로의 가운데에 선다
            'exit_align_x_m': 0.0,           # 먼저 맞출 map x 좌표 [m]
            'exit_align_max_m': 0.4,         # x 맞추기에서 움직일 최대 거리 [m]. 위치추정이 크게 틀려도 이 이상은 가지 않는다
            'exit_shift_x_m': 0.0,           # 0이 아니면 위치추정 값과 상관없이 현재 자리에서 map +x(음수면 -x)로 이만큼 먼저 옮긴다 [m]. 이 값이 있으면 exit_align_*은 쓰지 않는다
            'rearm_after_dock': False,       # 도킹이 끝나면 다음 회차 시작 절차(언도킹·위치 검증)를 다시 준비한다. Boo만 켠다(Lv1 종료 → Lv2 시작)
            'peer_dock_status_topic': '',    # 상대 로봇의 dock_status 토픽(예: /robot2/dock_status). 비우면 상대는 확인하지 않는다
            'pair_dock_hold_s': 3.0,         # 두 로봇이 이 시간[s] 계속 도킹 상태여야 다음 시작 절차를 연다
            'pair_dock_timeout_s': 90.0,     # 이 시간[s] 안에 두 로봇의 도킹을 확인하지 못하면 다음 시작 절차를 열지 않는다(FAILED)
            'return_retry_wait_s': 5.0,      # 도킹이 최종 실패하면 이 시간[s] 뒤 도크 앞 이동부터 복귀를 다시 한다(rearm_after_dock일 때)
            'return_retry_max': 5,           # 복귀 재시도 최대 횟수(0이면 게임이 다시 시작되기 전까지 계속)
            'goal_accept_timeout_s': 10.0,   # 이동 목표를 보낸 뒤 수락·거절 응답이 이 시간[s] 안에 안 오면 목표를 버리고 다시 보낸다(응답 유실 대비)
        }
        for name, value in defaults.items():
            self.declare_parameter(name, value)
        p = self.get_parameter
        self._auto = p('auto_on_game_end').value
        self._game_timeout = p('game_timeout_s').value
        self._start_delay = p('start_delay_s').value
        self._retry_wait = p('retry_wait_s').value
        self._nav_timeout = p('nav_timeout_s').value
        self._dock_timeout = p('dock_timeout_s').value
        self._need_safety = p('require_safety').value
        self._manage_nav2 = p('manage_nav2').value
        self._nav2_ready_timeout = p('nav2_ready_timeout_s').value
        self._accept_timeout = p('goal_accept_timeout_s').value
        self._auto_pose = bool(p('auto_initial_pose').value)
        self._auto_undock = bool(p('auto_undock').value)
        self._exit_on = bool(p('exit_move_enabled').value)
        self._exit_heading = math.radians(p('exit_heading_deg').value)
        self._exit_dist = p('exit_distance_m').value
        self._exit_speed = p('exit_speed_mps').value
        self._exit_margin = p('exit_zone_margin_m').value
        self._exit_lidar_on = bool(p('exit_lidar_enabled').value)
        self._lidar_mount = tuple(float(v) for v in p('exit_lidar_xy_yaw').value)
        self._exit_lidar_max = float(p('exit_lidar_max_s').value)
        self._lidar_ctrl: Optional[CorridorExit] = None
        self._lidar_xy0 = None                   # 라이다 주행(FOLLOW)을 시작한 odom 위치(이동 거리 계산용)
        self._scan: Optional[LaserScan] = None
        self._scan_rx = None                     # 마지막 scan을 받은 시각
        self._exit_align_on = bool(p('exit_align_enabled').value)
        self._exit_align_x = p('exit_align_x_m').value
        self._exit_align_max = p('exit_align_max_m').value
        self._exit_shift_x = p('exit_shift_x_m').value
        self._exit_legs: list = []               # 남은 구간 [(방향[rad], 거리[m]), ...]
        self._exit_cur_heading = self._exit_heading
        self._exit_cur_dist = self._exit_dist
        self._ip_wait = p('initial_pose_wait_s').value
        self._ip_retry = p('initial_pose_retry_s').value
        self._ns = self.get_namespace().strip('/')

        override = list(p('stage_xy_yaw').value)
        self._stage: Optional[Tuple[float, float, float]] = None
        problem = ''
        if len(override) >= 3:
            self._stage = (override[0], override[1], override[2])
        else:
            level_path = p('level_path').value or os.environ.get('TOB_LEVEL_PATH', '')
            try:
                self._stage = load_stage_pose(level_path, p('robot_key').value, p('stage_offset_m').value)
            except Exception as exc:   # 도크 앞 위치를 모르면 움직이지 않는다
                problem = f'{level_path or "(경로 없음)"}: 시작 위치를 읽지 못했다 ({type(exc).__name__}: {exc})'

        self._start_pose: Optional[Tuple[float, float, float]] = None   # 언도킹을 끝낸 로봇이 서는 자세(초기 위치로 알릴 값)
        ov = list(p('initial_pose_xy_yaw').value)
        if len(ov) >= 3:
            self._start_pose = (ov[0], ov[1], ov[2])
        else:
            try:
                self._start_pose = load_start_pose(p('level_path').value or os.environ.get('TOB_LEVEL_PATH', ''), p('robot_key').value)
            except Exception:
                self._start_pose = None    # 레벨 YAML을 못 읽으면 자동 처음 위치는 하지 않는다(도크 앞 위치 오류는 아래에서 따로 알린다)
        dk = list(p('dock_pose_xy_yaw').value)
        self._dock_pose: Optional[Tuple[float, float, float]] = (dk[0], dk[1], dk[2]) if len(dk) >= 3 else None
        self._dock_cov = float(p('dock_pose_cov_xy').value)
        self._ip_born = self.get_clock().now()   # 노드를 켠 시각
        self._amcl_stamp = None                  # 마지막으로 받은 amcl_pose의 시각
        self._pose_after: Optional[Tuple[float, float, float]] = None   # 시작 절차가 위치를 알린 뒤 받은 AMCL 위치
        self._pub_since = None                   # 현재 단계에서 위치를 처음 알린 시각(AMCL 확인 판단 기준)
        self._last_motion_s: Optional[float] = None   # 마지막으로 움직임이 보인 시각(odom 기준)
        self._pose_pub = self.create_publisher(PoseWithCovarianceStamped, 'initialpose', LATCH_QOS)
        self._ready_pub = self.create_publisher(Bool, 'start_ready', LATCH_QOS)
        self._ready_pub.publish(Bool(data=False))
        self._start_cfg = StartConfig(
            dock_pose=self._dock_pose, start_pose=self._start_pose,
            do_pose=self._auto_pose, do_undock=self._auto_undock,
            require_status=bool(p('require_dock_status').value), status_timeout_s=p('dock_status_timeout_s').value,
            pose_wait_s=self._ip_wait, confirm_timeout_s=p('start_confirm_timeout_s').value,
            undock_timeout_s=p('undock_timeout_s').value, retry_s=self._ip_retry, settle_s=p('start_settle_s').value,
            tol_m=p('start_tol_m').value, tol_yaw_deg=p('start_tol_yaw_deg').value)
        self._startup = StartSequence(self._start_cfg, self.get_clock().now().nanoseconds / 1e9)
        self._startup_logged = None
        # ---- 다음 회차 준비: 도킹이 끝나면 두 로봇의 도킹을 확인한 뒤 시작 절차를 다시 연다 ----
        self._rearm = bool(p('rearm_after_dock').value)
        self._peer_topic = str(p('peer_dock_status_topic').value)
        self._pair_hold = float(p('pair_dock_hold_s').value)
        self._pair_timeout = float(p('pair_dock_timeout_s').value)
        self._retry_wait_s = float(p('return_retry_wait_s').value)
        self._retry_max = int(p('return_retry_max').value)
        self._retry_n = 0                        # 이번 종료에서 복귀를 다시 시도한 횟수
        self._force_nav = False                  # 재시도 때 도크 앞에 서 있어도 이동 목표를 다시 보낸다
        self._retry_at = None                    # 다음 복귀 재시도 시각(도킹이 최종 실패했을 때만 정한다)
        self._peer_docked: Optional[bool] = None
        self._peer_rx = None                     # 상대 dock_status를 마지막으로 받은 시각
        self._pair_gate: Optional[DockPairGate] = None
        self._pair_done_for_return = False       # 이번 복귀의 도킹 결과를 이미 처리했는가
        self._returned_round: Optional[str] = None   # 도크 복귀를 끝낸 회차의 round_id(rearm_after_dock일 때 같은 회차에서 다시 복귀하지 않는 데 쓴다)
        self._pair_retry = False                 # 도킹 확인이 실패한 뒤 운영자가 다시 확인하도록 요청했는가
        self._rearmed = False                    # 다시 연 시작 절차인가: 참이면 게임이 이미 시작돼도 건너뛰지 않고 끝까지 한다
        if self._peer_topic:
            self.create_subscription(DockStatus, self._peer_topic, self._on_peer_dock_status, qos_profile_sensor_data)
        self._exit_zone: Optional[Tuple[float, float, float]] = None
        if self._exit_on:
            try:
                self._exit_zone = load_exit_zone(p('level_path').value or os.environ.get('TOB_LEVEL_PATH', ''))
            except Exception as exc:
                self._exit_on = False
                self.get_logger().warn(f'탈출존을 읽지 못해 빠져나오기를 끈다 ({type(exc).__name__}: {exc})')
        self._exit_phase = ''                    # '' 대기 / TURN 방향 맞추기 / MOVE 직진(구간마다 반복) / DONE 끝
        self._exit_t0 = None
        self._exit_off = 0.0                     # map 방향 = odom 방향 + 이 값(시작할 때 AMCL과 odom의 차이)
        self._exit_xy0 = None
        self._odom: Optional[Tuple[float, float, float]] = None   # odom 위치·방향(빠르게 갱신되어 회전·직진 피드백에 쓴다)
        self._cmd_pub = self.create_publisher(TwistStamped, 'cmd_vel', 10)
        self.create_subscription(Odometry, 'odom', self._on_odom, qos_profile_sensor_data)
        if self._exit_lidar_on:
            self.create_subscription(LaserScan, 'scan', self._on_scan, qos_profile_sensor_data)
        self.create_timer(0.1, self._exit_tick)
        self._undock_client = ActionClient(self, Undock, 'undock')
        self._seq = DockSequence(int(p('nav_tries').value), int(p('dock_tries').value))
        self._nav = Nav2Client(self, p('nav2_action').value, p('frame_id').value, self._on_nav_result)
        self._dock_client = ActionClient(self, Dock, p('dock_action').value)

        self._game: Optional[GameState] = None
        self._game_rx = None
        self._safety: Optional[SafetyState] = None
        self._safety_rx = None
        self._docked: Optional[bool] = None
        self._pose: Optional[Tuple[float, float, float]] = None   # 위치추정의 최근 (x, y, 방향[rad])
        self._reach_m = p('stage_reach_m').value
        self._reach_yaw_deg = p('stage_reach_yaw_deg').value
        self._pose_seen = False                       # 위치추정 값을 한 번이라도 받았는가
        self._manual = False                          # 명시적 요청이 들어와 있는가
        self._quit_return = False                     # 진행·일시정지 중이던 게임이 웹의 '종료'(RESET → READY)로 끝났는가: 참이면 CLEARED·FAILED와 똑같이 자동 복귀한다
        self._latched = False                         # 복귀를 시작했는가: 참이면 RESET(READY)이 와도 끝날 때까지 계속한다
        self._want_since = None                       # 복귀 요청을 처음 본 시각
        self._round_id: Optional[str] = None
        self._todo = DockAct.NONE
        self._not_before = self.get_clock().now()
        self._nav_token = -1
        self._nav_sent = None
        self._nav_timed_out = False
        self._nav_wait_since = None                   # Nav2 서버가 준비되기를 기다리기 시작한 시각
        self._active_client = self.create_client(Trigger, 'lifecycle_manager_navigation/is_active')
        self._active_future = None                    # 켠 Nav2의 생명주기 관리자에게 보낸 "모두 활성인가" 질의
        self._nav2_ok = False                         # 관리자가 "모두 활성"이라고 답했는가
        self._dock_handle = None
        self._dock_token = 0
        self._dock_sent = None
        self._last_phase = DockPhase.IDLE
        self._last_pose_warn = None
        self._proc: Optional[subprocess.Popen] = None  # manage_nav2가 켠 Nav2 프로세스
        self._proc_stop_at = None
        self._status_pub = self.create_publisher(String, 'return_home/status', LATCH_QOS)

        self.create_subscription(GameState, '/tob/game/state', self._on_game, STATE_QOS)
        self.create_subscription(SafetyState, p('safety_topic').value, self._on_safety, STATE_QOS)
        self.create_subscription(DockStatus, 'dock_status', self._on_dock_status, qos_profile_sensor_data)
        self.create_subscription(PoseWithCovarianceStamped, 'amcl_pose', self._on_pose, LATCH_QOS)
        self.create_service(Trigger, 'return_home', self._on_request)
        self.create_service(Trigger, 'start_override', self._on_start_override)
        self.create_timer(p('control_period_s').value, self._tick)
        if self._stage is None:
            self.get_logger().error(f'return_home: 도크 앞 위치를 몰라 복귀하지 않는다. {problem}')
            self._publish_status('FAILED: 도크 앞 위치를 모른다')
        else:
            self.get_logger().info(
                f'return_home 시작({self._ns or "/"}): 도크 앞 ({self._stage[0]:.2f}, {self._stage[1]:.2f}), 방향 {math.degrees(self._stage[2]):.0f}°. '
                f'게임 종료 자동 복귀={self._auto}, 이동 허용 확인={self._need_safety}, 이 노드가 Nav2 관리={self._manage_nav2}')
            self._publish_status('IDLE: 복귀 요청 대기')

    # ---- 구독·서비스 ----
    def _on_game(self, msg: GameState) -> None:
        """/tob/game/state 콜백: 최근 게임 상태와 받은 시각을 저장한다."""
        prev = self._game
        self._game, self._game_rx = msg, self.get_clock().now()
        # 웹의 일시정지 메뉴 '종료'는 RESET이라 phase가 CLEARED·FAILED 없이 READY로 바로 바뀐다. 진행·일시정지 중이던 게임이면 중도 종료로 보고 복귀한다
        if msg.phase == GameState.READY and prev is not None and prev.phase in (GameState.RUNNING, GameState.PAUSED):
            self._quit_return = True
            self.get_logger().info(f'게임이 중도 종료됐다(이전 phase={prev.phase}, round_id={prev.round_id!r} → READY): 도크로 복귀한다')
        elif msg.phase == GameState.RUNNING:
            self._quit_return = False

    def _on_safety(self, msg: SafetyState) -> None:
        """safety topic 콜백: 최근 안전 상태(이동 허용 여부)와 받은 시각을 저장한다."""
        self._safety, self._safety_rx = msg, self.get_clock().now()

    def _on_dock_status(self, msg: DockStatus) -> None:
        """<ns>/dock_status 콜백: 이 로봇의 도킹 여부(is_docked)를 저장한다."""
        self._docked = bool(msg.is_docked)

    def _on_peer_dock_status(self, msg: DockStatus) -> None:
        """peer_dock_status_topic 콜백: 상대 로봇의 도킹 여부와 받은 시각을 저장한다."""
        self._peer_docked, self._peer_rx = bool(msg.is_docked), self.get_clock().now()

    def _on_pose(self, msg: PoseWithCovarianceStamped) -> None:
        """amcl_pose 콜백: 위치추정의 (x, y, 방향)과 시각을 저장하고, 시작 절차가 위치를 알린 뒤에 온 값이면 그 응답(_pose_after)으로도 기록한다."""
        self._pose_seen = True
        self._amcl_stamp = rclpy.time.Time.from_msg(msg.header.stamp)
        q = msg.pose.pose.orientation
        self._pose = (msg.pose.pose.position.x, msg.pose.pose.position.y, 2.0 * math.atan2(q.z, q.w))
        if self._pub_since is not None and self._amcl_stamp >= self._pub_since:
            self._pose_after = self._pose      # 시작 절차가 알린 위치에 대한 AMCL의 응답

    def _at_stage(self) -> bool:
        """위치추정상 이미 도크 앞(거리 stage_reach_m 이내, 방향 차 stage_reach_yaw_deg 이내)에 서 있는가. stage_reach_m이 0이면 항상 거짓."""
        if self._stage is None or self._pose is None or self._reach_m <= 0.0:
            return False
        dist = math.hypot(self._pose[0] - self._stage[0], self._pose[1] - self._stage[1])
        dyaw = abs(math.atan2(math.sin(self._pose[2] - self._stage[2]), math.cos(self._pose[2] - self._stage[2])))
        return dist <= self._reach_m and math.degrees(dyaw) <= self._reach_yaw_deg

    def _on_request(self, request, response):
        """명시적 복귀 요청. 게임이 진행 중이면 거절한다(진행 중인 게임을 방해하지 않는다)."""
        if self._stage is None:
            response.success, response.message = False, '도크 앞 위치를 몰라 복귀할 수 없다'
        elif self._game is not None and self._age_s(self._game_rx) <= self._game_timeout \
                and self._game.phase in (GameState.RUNNING, GameState.PAUSED):
            response.success, response.message = False, '게임이 진행 중이라 복귀하지 않는다'
        else:
            self._manual = True
            response.success, response.message = True, '복귀를 시작한다'
            self.get_logger().info('명시적 복귀 요청을 받았다')
        return response

    # ---- 판단 ----
    def _age_s(self, rx) -> float:
        """rx(마지막으로 받은 시각)가 지난 지 몇 초인지 돌려준다. 한 번도 못 받았으면 무한대(inf)이다."""
        return float('inf') if rx is None else (self.get_clock().now() - rx).nanoseconds / 1e9

    def _game_running(self) -> bool:
        """게임 상태를 최근(game_timeout_s 이내)에 받았고 phase가 RUNNING 또는 PAUSED이면 참이다."""
        return (self._game is not None and self._age_s(self._game_rx) <= self._game_timeout
                and self._game.phase in (GameState.RUNNING, GameState.PAUSED))

    def _want_return(self) -> bool:
        """복귀를 해야 하는 상태인가: 게임이 진행 중이 아니고, (종료 자동 복귀 중이거나 명시적 요청이 있음)."""
        if self._game_running():
            return False
        if self._latched:
            return True      # 시작한 복귀는 새 게임(RUNNING)이 시작되기 전까지 RESET·라운드 변경과 상관없이 계속한다
        ended = (self._auto and self._game is not None and self._age_s(self._game_rx) <= self._game_timeout
                 and (self._game.phase in (GameState.CLEARED, GameState.FAILED)
                      or (self._quit_return and self._game.phase == GameState.READY)))
        if ended and self._rearm and self._game.round_id and self._game.round_id == self._returned_round:
            ended = False    # 이 회차는 이미 도크로 돌아왔다. 다음 시작을 위해 다시 언도킹한 뒤 안전 허가가 깜빡여도 또 복귀하지 않는다
        return ended or self._manual

    def _motion_allowed(self) -> bool:
        """이동이 허용된 상태인가. require_safety가 꺼져 있으면 항상 참이고, 켜져 있으면 safety 메시지가 motion_allowed이며 유효 시간 안일 때만 참이다."""
        if not self._need_safety:
            return True
        msg = self._safety
        if msg is None or not msg.motion_allowed:
            return False
        return self._age_s(self._safety_rx) <= max(msg.valid_for_s, 0.5)

    # ---- 주기 처리 ----
    def _tick(self) -> None:
        """주기 타이머(control_period_s) 콜백: 복귀 요청 여부를 판단해 DockSequence를 시작·중단하고, Nav2 기동·타임아웃 검사·행동 전송을 하고, 단계가 바뀌면 로그와 status를 낸다."""
        now = self.get_clock().now()
        self._poll_nav2_process(now)
        self._startup_tick(now)
        self._pair_tick(now)
        round_id = self._game.round_id if self._game is not None else None
        new_round = self._round_id is not None and bool(round_id) and round_id != self._round_id
        if round_id:
            self._round_id = round_id     # RESET의 빈 값은 저장하지 않는다(복귀 중에도 마지막 회차 id를 유지)
        # RESET은 phase를 READY, round_id를 빈 값으로 바꾼다. 복귀를 시작한 뒤라면 그것만으로 끊지 않는다(새 게임 RUNNING만 끊는다)
        resume = self._latched and not self._game_running()
        if self._game_running() or (new_round and not resume):
            self._manual = False     # 새 게임이 시작되면 이전 명시적 요청은 끝난 것이다
        if self._stage is None:
            return
        if (new_round and not resume) or not self._want_return():
            self._want_since = None
            self._latched = False
            self._abort('새 라운드 또는 게임 진행 중' if self._seq.phase != DockPhase.IDLE else '')
            return
        if not self._motion_allowed():
            self._want_since = None
            self._abort('이동 허용이 꺼짐(허용이 다시 켜지면 처음부터 다시 한다)' if self._seq.phase != DockPhase.IDLE else '')
            return
        if self._want_since is None:
            self._want_since = now
            why = self._game.reason if (self._game is not None and not self._manual) else '명시적 요청'
            self.get_logger().info(f'복귀 요청 확인({why!r}): {self._start_delay:.1f} s 뒤 도크로 복귀한다')
            if self._rearm:
                self._begin_return_for_next_round()     # 복귀 한 번에 한 번만(_want_since가 지워질 때까지 다시 부르지 않는다)
        self._latched = True
        if (now - self._want_since).nanoseconds / 1e9 < self._start_delay:
            return

        if self._seq.phase == DockPhase.IDLE:
            if not self._pose_seen:
                if self._last_pose_warn is None or (now - self._last_pose_warn).nanoseconds / 1e9 > 10.0:
                    self._last_pose_warn = now
                    self.get_logger().warn('위치추정(amcl_pose) 값을 아직 못 받아 복귀를 시작하지 않는다. 위치추정이 켜져 있는지 확인할 것')
                    self._publish_status('WAIT_POSE: 위치추정 값을 기다리는 중')
                return
            if self._docked:
                self._seq.on_already_docked()
            elif self._exit_phase in ('TURN', 'MOVE', 'LIDAR'):
                return                        # 빠져나오는 중(_exit_tick이 /cmd_vel을 낸다)
            elif self._exit_phase == '' and not self._at_stage() and self._exit_needed():
                self._exit_start(now)         # 좁은 탈출존에서 Nav2 코스트맵에 갇히지 않게 먼저 빠져나온다
                return
            elif self._at_stage() and not self._force_nav:
                self.get_logger().info(
                    f'이미 도크 앞이다(위치추정 ({self._pose[0]:.2f}, {self._pose[1]:.2f}), 방향 {math.degrees(self._pose[2]):.0f}°): '
                    '이동하지 않고 바로 도킹한다')
                self._seq.start(skip_nav=True)
            else:
                self._force_nav = False
                self._nav2_ok, self._active_future = False, None   # 복귀마다 Nav2 활성 여부를 다시 확인한다(켜 둔 Nav2가 중간에 다시 켜졌을 수 있다)
                self._seq.start()
                self._start_nav2()
        if self._seq.phase != DockPhase.NAV and self._proc is not None and self._proc_stop_at is None:
            self._stop_nav2('도킹 단계부터는 Nav2가 필요 없다')
        if self._seq.phase in (DockPhase.DONE, DockPhase.FAILED):
            self._latched = False    # 끝났다: 이제부터는 게임 상태가 다시 종료(또는 새 게임)일 때만 움직인다
            self._exit_phase = ''    # 다음 복귀에서 다시 빠져나오기를 판단한다
            self._quit_return = False
        self._check_timeouts(now)
        if self._todo == DockAct.NONE and now >= self._not_before:
            self._todo = self._seq.take_action()
        self._do(now)
        if self._seq.phase != self._last_phase:
            self._last_phase = self._seq.phase
            self.get_logger().info(f'복귀 {self._seq.phase.value}: {self._seq.reason}')
            self._publish_status(f'{self._seq.phase.value}: {self._seq.reason}')

    def _do(self, now) -> None:
        """미뤄 둔 행동을 보낸다. 서버가 준비되지 않았으면 미룬다. Nav2가 너무 오래 안 켜지면 이동 실패로 센다."""
        if self._todo == DockAct.SEND_NAV:
            if not (self._nav2_active() and self._nav.server_ready()):
                if self._nav_wait_since is None:
                    self._nav_wait_since = now
                elif (now - self._nav_wait_since).nanoseconds / 1e9 > self._nav2_ready_timeout:
                    self.get_logger().warn(
                        f'Nav2가 {self._nav2_ready_timeout:.0f} s 안에 준비되지 않았다. 이 로봇은 움직이지 않는다'
                        + ('' if self._manage_nav2 else '(manage_nav2가 꺼져 있으니 Nav2를 먼저 켰는지 확인할 것)'))
                    self._nav_wait_since = None
                    self._todo = DockAct.NONE
                    self._seq.on_nav_result(False)
                    self._not_before = now + Duration(seconds=self._retry_wait)
                    if self._seq.phase == DockPhase.NAV:
                        self._seq.reason = 'Nav2가 준비되지 않아 다시 시도'
                return
            self._nav_wait_since = None
            self._nav_timed_out = False
            self._nav_sent = now
            self._nav_token = self._nav.send_goal(*self._stage)
            self.get_logger().info(
                f'도크 앞으로 이동 목표 {self._nav_token} 전송: ({self._stage[0]:.2f}, {self._stage[1]:.2f}), 방향 {math.degrees(self._stage[2]):.0f}°')
        elif self._todo == DockAct.SEND_DOCK:
            if not self._dock_client.server_is_ready():
                return
            self._dock_token += 1
            token = self._dock_token
            self._dock_sent = now
            self.get_logger().info(f'도킹 요청 {token} 전송')
            future = self._dock_client.send_goal_async(Dock.Goal())
            future.add_done_callback(lambda f, t=token: self._on_dock_response(t, f))
        self._todo = DockAct.NONE

    # ---- 다음 회차 준비(Lv1 종료 → 두 로봇 도킹 확인 → Lv2 시작 절차) ----
    def _begin_return_for_next_round(self) -> None:
        """복귀를 시작한다: 이 로봇의 이동 준비 신호를 끄고, 이전 회차의 관문·다시 연 절차를 지운다."""
        self._pair_gate, self._pair_done_for_return, self._rearmed = None, False, False
        self._retry_n, self._retry_at = 0, None
        self._ready_pub.publish(Bool(data=False))
        self.get_logger().info('복귀를 시작하므로 start_ready를 끈다. 도킹이 끝나면 두 로봇의 도킹을 확인한 뒤 다음 시작 절차를 연다')

    def _pair_tick(self, now) -> None:
        """도킹이 끝나면(DockPhase.DONE) 두 로봇의 도킹을 확인하고, 통과하면 시작 절차를 새로 열어 언도킹·위치 검증을 한다."""
        if not self._rearm:
            return
        if self._seq.phase == DockPhase.FAILED and not self._pair_done_for_return:
            self._pair_done_for_return = True
            self.get_logger().error('도킹에 실패해 다음 레벨 시작 절차를 열지 않는다. 로봇을 확인하고 start_override로 지정할 것')
            self._publish_status('PAIR_DOCK_FAILED: 도킹 실패로 다음 레벨 시작 절차를 열지 않았다')
            if self._retry_max == 0 or self._retry_n < self._retry_max:
                self._retry_at = now + Duration(seconds=self._retry_wait_s)
                self.get_logger().warn(f'{self._retry_wait_s:.0f} s 뒤 도크 앞 이동부터 복귀를 다시 시도한다'
                                       f'(재시도 {self._retry_n + 1}/{self._retry_max if self._retry_max else "무제한"})')
            return
        if self._seq.phase == DockPhase.FAILED and self._retry_at is not None and now >= self._retry_at:
            # 도킹이 끝내 실패해도 멈춘 채로 두지 않는다: 복귀를 처음(도크 앞 이동)부터 다시 한다. 도크 앞에 서 있어도 이동 목표를 다시 보내
            # 자세를 맞춘 뒤 도킹한다. 게임이 다시 시작되면 _abort가 이 흐름을 끝낸다
            self._retry_at = None
            self._retry_n += 1
            self._seq.reset()
            self._pair_done_for_return = False
            self._todo = DockAct.NONE
            self._force_nav = True
            self.get_logger().info(f'복귀 재시도 {self._retry_n}: 도크 앞 이동부터 다시 한다')
            self._publish_status(f'RETRY: 도킹 실패 뒤 복귀 재시도 {self._retry_n}')
            return
        if (self._seq.phase != DockPhase.DONE and not self._pair_retry) or self._pair_done_for_return:
            return
        t = now.nanoseconds / 1e9
        if self._pair_gate is None:
            self._pair_gate = DockPairGate(t, self._pair_hold, self._pair_timeout, need_peer=bool(self._peer_topic))
            self.get_logger().info(f'복귀 도킹 완료: 두 로봇의 도킹 상태를 확인한다(상대 확인={bool(self._peer_topic)})')
        peer = self._peer_docked if (self._peer_rx is not None and self._age_s(self._peer_rx) <= 5.0) else None
        before = self._pair_gate.reason
        state = self._pair_gate.tick(t, self._docked, peer)
        if state == PairState.WAIT:
            if self._pair_gate.reason != before:
                self.get_logger().info(f'도킹 확인 중: {self._pair_gate.reason}')
                self._publish_status(f'PAIR_DOCK_WAIT: {self._pair_gate.reason}')
            return
        self._pair_done_for_return, self._pair_retry = True, False
        self._returned_round = self._round_id     # 이제부터 이 회차에서는 자동 복귀를 다시 하지 않는다(관문이 끝나기 전에 기록하면 도킹 순서가 지워진다)
        if state == PairState.OK:
            self.get_logger().info(f'두 로봇 도킹 확인: {self._pair_gate.reason}. 다음 레벨 시작 절차(언도킹·위치 검증)를 연다')
            self._publish_status(f'PAIR_DOCKED: {self._pair_gate.reason}')
            self._startup = StartSequence(self._start_cfg, t)
            self._startup_logged = None
            self._pub_since, self._pose_after = None, None
            self._rearmed = True
        else:
            self.get_logger().error(f'두 로봇 도킹을 확인하지 못해 다음 레벨 시작 절차를 열지 않는다: {self._pair_gate.reason}. '
                                    '상대 로봇이 도크에 들어갔는지 확인하고, 문제없으면 start_override로 지정할 것')
            self._publish_status(f'PAIR_DOCK_FAILED: {self._pair_gate.reason}')

    # ---- 자동 undock ----
    # ---- 시작 절차(도크 확인 → 초기 위치 → 언도킹 → 검증) ----
    def _startup_tick(self, now) -> None:
        """StartSequence가 정한 순서대로 초기 위치 알림·언도킹을 실행하고, 끝나면 <ns>/start_ready를 발행한다."""
        seq = self._startup
        if seq.done:
            return
        t = now.nanoseconds / 1e9
        busy = (not self._rearmed) and (self._game_running() or self._latched or self._seq.active)
        still_s = 999.0 if self._last_motion_s is None else t - self._last_motion_s
        act = seq.tick(t, self._docked, self._pose_after, self._pose, still_s, self._pose_seen, busy)
        if act == StartAct.PUBLISH_DOCK_POSE and self._dock_pose is not None:
            self._publish_initial(self._dock_pose, now, self._dock_cov, '도크 자리')
        elif act == StartAct.PUBLISH_START_POSE and self._start_pose is not None:
            self._publish_initial(self._start_pose, now, 0.25, '언도킹 뒤 시작 자리')
        elif act == StartAct.SEND_UNDOCK:
            self._send_undock()
        if seq.phase not in (StartPhase.SET_DOCK_POSE, StartPhase.SET_START_POSE):
            self._pub_since, self._pose_after = None, None     # 다음 위치 알림 단계에서 새로 기록한다
        key = (seq.phase, seq.reason)
        if key != self._startup_logged:
            self._startup_logged = key
            # 같은 호출 위치에서 로그 수준을 바꾸면 rclpy가 예외를 내므로 호출을 나눈다
            if seq.phase == StartPhase.FAILED:
                self.get_logger().error(f'시작 절차 {seq.phase.value}: {seq.reason}')
            else:
                self.get_logger().info(f'시작 절차 {seq.phase.value}: {seq.reason}')
            self._publish_status(f'START_{seq.phase.value}: {seq.reason}')
            if seq.phase in (StartPhase.READY, StartPhase.FAILED):
                self._ready_pub.publish(Bool(data=seq.phase == StartPhase.READY))

    def _publish_initial(self, pose, now, cov_xy: float, what: str) -> None:
        """AMCL 초기 위치(initialpose)를 발행한다. RViz 2D Pose Estimate와 같은 형식이고 불확실도는 cov_xy로 정한다."""
        x, y, yaw = pose
        msg = PoseWithCovarianceStamped()
        msg.header.frame_id = self._frame_id()
        msg.header.stamp = now.to_msg()
        msg.pose.pose.position.x, msg.pose.pose.position.y = x, y
        msg.pose.pose.orientation.z = math.sin(yaw / 2.0)
        msg.pose.pose.orientation.w = math.cos(yaw / 2.0)
        msg.pose.covariance[0] = cov_xy
        msg.pose.covariance[7] = cov_xy
        msg.pose.covariance[35] = 0.0685
        if self._pub_since is None:
            self._pub_since = now
            self.get_logger().info(f'초기 위치로 {what}를 알린다: ({x:.2f}, {y:.2f}), 방향 {math.degrees(yaw):.0f}°')
        self._pose_pub.publish(msg)

    def _send_undock(self) -> None:
        """Undock 액션 목표를 보낸다. 서버가 아직 안 보이면 경고를 내고 다음 주기에 다시 요청하도록 StartSequence에 알린다."""
        if not self._undock_client.server_is_ready():
            self.get_logger().warn('Undock 서버(<ns>/undock)가 아직 안 보인다. 계속 기다린다', throttle_duration_sec=10.0)
            self._startup.retry_undock(self.get_clock().now().nanoseconds / 1e9)     # 서버가 보일 때까지 다음 주기에 다시 요청한다
            return
        self.get_logger().info('언도킹을 요청한다')
        future = self._undock_client.send_goal_async(Undock.Goal())
        future.add_done_callback(self._on_undock_response)

    def _on_undock_response(self, future) -> None:
        """Undock 목표의 수락 응답 콜백: 거절됐으면 StartSequence에 실패를 알리고, 수락됐으면 결과 콜백(_on_undock_done)을 건다."""
        handle = future.result()
        if handle is None or not handle.accepted:
            self.get_logger().warn('언도킹 요청이 거절됐다')
            self._startup.on_undock_result(False)
            return
        handle.get_result_async().add_done_callback(self._on_undock_done)

    def _on_undock_done(self, future) -> None:
        """Undock 결과 콜백: 결과의 is_docked가 False(도크 밖)이면 성공으로 보고 StartSequence에 알린다."""
        result = future.result()
        ok = bool(result is not None and result.result.is_docked is False)
        self.get_logger().info(f'언도킹 {"끝: 도크 밖" if ok else "결과가 도크 밖이 아니다. 로봇을 확인할 것"}')
        self._startup.on_undock_result(ok)

    def _on_start_override(self, request, response):
        """운영자가 RViz로 위치를 직접 잡은 뒤 시작 절차를 건너뛰고 준비 완료로 만든다.

        단, 두 로봇의 도킹 확인이 실패한 상태(PAIR_DOCK_FAILED)에서 부르면 준비 완료로 만들지 않는다. 로봇이 아직 도크에 있어
        그대로 출발하면 안 되므로, 상대 로봇을 도킹시킨 뒤 이 서비스로 도킹 확인을 다시 하게 한다(통과하면 언도킹·위치 검증이 이어진다).
        """
        if self._rearm and self._pair_gate is not None and self._pair_gate.state == PairState.FAILED and not self._rearmed:
            self._pair_gate, self._pair_done_for_return, self._pair_retry = None, False, True
            self.get_logger().info('도킹 확인을 다시 한다(start_override)')
            self._publish_status('PAIR_DOCK_WAIT: 운영자 요청으로 두 로봇의 도킹을 다시 확인한다')
            response.success, response.message = True, '두 로봇의 도킹 확인을 다시 시작했다(통과하면 언도킹·위치 검증이 이어진다)'
            return response
        self._startup.force_ready('운영자가 start_override로 준비 완료를 지정했다')
        self.get_logger().info(f'시작 절차 {self._startup.phase.value}: {self._startup.reason}')
        self._publish_status(f'START_{self._startup.phase.value}: {self._startup.reason}')
        self._ready_pub.publish(Bool(data=True))
        response.success, response.message = True, '시작 준비 완료로 지정했다'
        return response

    # ---- 탈출존에서 빠져나오기 ----
    def _on_odom(self, msg: Odometry) -> None:
        """odom 콜백: odom 위치·방향을 저장하고, 속도가 기준을 넘으면 마지막 움직임 시각(_last_motion_s)을 갱신한다."""
        q = msg.pose.pose.orientation
        self._odom = (msg.pose.pose.position.x, msg.pose.pose.position.y, 2.0 * math.atan2(q.z, q.w))
        v, w = msg.twist.twist.linear, msg.twist.twist.angular
        if math.hypot(v.x, v.y) > 0.01 or abs(w.z) > 0.03:
            self._last_motion_s = self.get_clock().now().nanoseconds / 1e9     # 시작 절차가 "가만히 섰는가"를 판단하는 기준

    def _exit_needed(self) -> bool:
        """복귀 이동 전에 빠져나와야 하는가: 켜져 있고 위치추정으로 탈출존(반경 + 여유) 안이다."""
        if not self._exit_on or self._exit_zone is None or self._pose is None:
            return False
        cx, cy, r = self._exit_zone
        return math.hypot(self._pose[0] - cx, self._pose[1] - cy) <= r + self._exit_margin

    def _exit_publish(self, lin: float, ang: float) -> None:
        """/cmd_vel(TwistStamped)로 직진 속도 lin[m/s]과 회전 속도 ang[rad/s]을 발행한다. 빠져나오기 동작에서만 쓴다."""
        msg = TwistStamped()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.header.frame_id = 'base_link'
        msg.twist.linear.x = lin
        msg.twist.angular.z = ang
        self._cmd_pub.publish(msg)

    def _exit_start(self, now) -> None:
        """빠져나오기를 시작한다: odom과 map의 방향 차이를 구해 TURN 단계로 들어간다. odom이나 위치추정이 없으면 경고를 내고 DONE으로 건너뛴다."""
        if self._odom is None or self._pose is None:
            self.get_logger().warn('odom·위치추정을 못 받아 빠져나오기를 건너뛴다')
            self._exit_phase = 'DONE'
            return
        self._exit_off = wrap_angle(self._pose[2] - self._odom[2])     # map 방향 = odom 방향 + off
        if self._exit_lidar_on and self._scan is not None and self._scan_rx is not None \
                and (now - self._scan_rx).nanoseconds / 1e9 < 1.0:
            self._lidar_ctrl = CorridorExit(CorridorParams(speed=self._exit_speed, distance=self._exit_dist))
            self._lidar_xy0 = None
            self._exit_phase, self._exit_t0 = 'LIDAR', now
            cx, cy, _ = self._exit_zone
            self.get_logger().info(
                f'탈출존({cx:.2f}, {cy:.2f}) 근처라서 복귀 이동 전에 라이다로 열린 방향을 찾아 통로 가운데로 {self._exit_dist:.2f} m 빠져나온다 (/cmd_vel 직접)')
            return
        if self._exit_lidar_on:
            self.get_logger().warn('exit_lidar_enabled인데 scan이 1초 안에 오지 않아 기존 방식(지도 방향 직진)으로 빠져나온다')
        self._exit_legs = []
        if abs(self._exit_shift_x) > 0.0:
            self._exit_legs.append((0.0 if self._exit_shift_x > 0 else math.pi, abs(self._exit_shift_x)))
            self.get_logger().info(
                f'벽에서 떨어지려고 먼저 {"+x" if self._exit_shift_x > 0 else "-x"} 쪽으로 {abs(self._exit_shift_x):.2f} m 옮긴다 '
                f'(현재 x={self._pose[0]:.2f}, /cmd_vel 직접)')
        elif self._exit_align_on:
            dx = self._exit_align_x - self._pose[0]
            if abs(dx) >= 0.05:      # 5 cm 안이면 이미 가운데다
                self._exit_legs.append((0.0 if dx > 0 else math.pi, min(abs(dx), self._exit_align_max)))
                self.get_logger().info(
                    f'통로 가운데(x={self._exit_align_x:.2f})에 서려고 먼저 현재 x={self._pose[0]:.2f}에서 '
                    f'{"+x" if dx > 0 else "-x"} 쪽으로 {self._exit_legs[0][1]:.2f} m 옮긴다 (/cmd_vel 직접)')
        self._exit_legs.append((self._exit_heading, self._exit_dist))
        self._exit_cur_heading, self._exit_cur_dist = self._exit_legs.pop(0)
        self._exit_phase, self._exit_t0 = 'TURN', now
        cx, cy, _ = self._exit_zone
        self.get_logger().info(
            f'탈출존({cx:.2f}, {cy:.2f}) 근처라서 복귀 이동 전에 {math.degrees(self._exit_heading):.0f}° 쪽으로 '
            f'{self._exit_dist:.2f} m 빠져나온다 (/cmd_vel 직접)')

    def _exit_tick(self) -> None:
        """빠져나오기 동작(10 Hz): [x 맞추기 구간 TURN → MOVE] → 빠져나오기 구간 TURN → MOVE → DONE. 허가가 꺼지거나 복귀가 중단되면 멈춘다."""
        if self._exit_phase not in ('TURN', 'MOVE', 'LIDAR'):
            return
        now = self.get_clock().now()
        if not self._latched or not self._motion_allowed() or self._odom is None:
            self._exit_publish(0.0, 0.0)
            self._exit_phase = ''
            return
        if self._exit_phase == 'LIDAR':
            self._exit_lidar_tick(now)
            return
        t = (now - self._exit_t0).nanoseconds / 1e9
        err = wrap_angle(self._exit_cur_heading - (self._odom[2] + self._exit_off))
        if self._exit_phase == 'TURN':
            if abs(err) < math.radians(8.0):
                self._exit_phase, self._exit_t0, self._exit_xy0 = 'MOVE', now, (self._odom[0], self._odom[1])
                self._exit_publish(0.0, 0.0)
                return
            if t > 15.0:
                self.get_logger().warn('빠져나오기: 15 s 안에 방향을 못 맞춰 건너뛴다')
                self._exit_publish(0.0, 0.0)
                self._exit_phase = 'DONE'
                return
            ang = max(0.25, min(0.6, abs(err))) * (1.0 if err > 0 else -1.0)
            self._exit_publish(0.0, ang)
            return
        moved = math.hypot(self._odom[0] - self._exit_xy0[0], self._odom[1] - self._exit_xy0[1])
        limit = self._exit_cur_dist / max(self._exit_speed, 0.01) * 2.0 + 3.0
        if moved >= self._exit_cur_dist or t > limit:
            self._exit_publish(0.0, 0.0)
            ok = '' if moved >= self._exit_cur_dist else '(시간 초과)'
            if self._exit_legs:      # 다음 구간(x 맞추기 → +y 빠져나오기)
                self._exit_cur_heading, self._exit_cur_dist = self._exit_legs.pop(0)
                self._exit_phase, self._exit_t0 = 'TURN', now
                self.get_logger().info(f'x 맞추기 끝: {moved:.2f} m 이동{ok}. 이어서 {math.degrees(self._exit_cur_heading):.0f}° 쪽으로 빠져나온다')
                return
            self._exit_phase = 'DONE'
            self.get_logger().info(f'빠져나오기 끝: {moved:.2f} m 이동{ok}')
            return
        self._exit_publish(self._exit_speed, max(-0.3, min(0.3, 0.8 * err)))

    def _on_scan(self, msg: LaserScan) -> None:
        """scan 콜백: 라이다 빠져나오기에 쓸 최신 한 장과 받은 시각을 저장한다."""
        self._scan = msg
        self._scan_rx = self.get_clock().now()

    def _exit_lidar_tick(self, now) -> None:
        """라이다 빠져나오기(10 Hz): 열린 방향을 향해 돈 뒤 좌우 벽 거리가 같도록 조향하며 exit_distance_m를 간다(corridor_exit.CorridorExit).
        scan이 0.5초 넘게 끊기면 멈추고, 최대 시간(exit_lidar_max_s)을 넘거나 계산이 FAIL이면 멈춘 뒤 Nav2 복귀로 넘어간다."""
        t = (now - self._exit_t0).nanoseconds / 1e9
        if t > self._exit_lidar_max:
            self.get_logger().warn(f'라이다 빠져나오기가 {self._exit_lidar_max:.0f} s 안에 안 끝나 멈추고 Nav2 복귀로 넘어간다')
            self._exit_publish(0.0, 0.0)
            self._exit_phase = 'DONE'
            return
        if self._scan is None or self._scan_rx is None or (now - self._scan_rx).nanoseconds / 1e9 > 0.5:
            self._exit_publish(0.0, 0.0)             # scan이 끊기면 제자리에 선다(최대 시간 안에 다시 오면 이어간다)
            return
        s = self._scan
        pts = scan_to_points(s.ranges, s.angle_min, s.angle_increment, s.range_min, s.range_max,
                             (self._lidar_mount[0], self._lidar_mount[1]), self._lidar_mount[2])
        moved = None
        if self._lidar_ctrl.phase == 'FOLLOW' and self._odom is not None:
            if self._lidar_xy0 is None:
                self._lidar_xy0 = (self._odom[0], self._odom[1])
            moved = math.hypot(self._odom[0] - self._lidar_xy0[0], self._odom[1] - self._lidar_xy0[1])
        before = self._lidar_ctrl.phase
        cmd = self._lidar_ctrl.update(pts, 0.1, moved)
        self._exit_publish(cmd.v, cmd.w)
        info = self._lidar_ctrl.last_info
        if cmd.phase != before or cmd.phase in ('DONE', 'FAIL') or int(t * 10) % 20 == 0:
            self.get_logger().info(
                f'[라이다 빠져나오기] {cmd.phase} v={cmd.v:.2f} w={cmd.w:+.2f} | {cmd.note} | 왼쪽 {info.get("dL", float("inf")):.2f} m '
                f'오른쪽 {info.get("dR", float("inf")):.2f} m')
        if cmd.phase == 'DONE':
            self._exit_phase = 'DONE'
            self.get_logger().info(f'라이다 빠져나오기 끝: {info.get("moved", 0.0):.2f} m 이동. 이어서 Nav2로 도크 앞까지 간다')
        elif cmd.phase == 'FAIL':
            self._exit_phase = 'DONE'
            self.get_logger().warn(f'라이다 빠져나오기 중단: {cmd.note}. 멈추고 Nav2 복귀로 넘어간다')

    def _frame_id(self) -> str:
        """frame_id 파라미터(초기 위치 메시지의 좌표계)를 돌려준다."""
        return self.get_parameter('frame_id').value

    def _nav2_active(self) -> bool:
        """복귀용으로 켠 Nav2(manage_nav2)의 생명주기 관리자가 "모두 활성"이라고 답했는가. 켜진 직후(서버는 보이지만 아직 비활성)에
        목표를 보내면 거절되고 그 응답마저 유실돼 노드가 영원히 기다린다(2026-10-12 실측). 관리하지 않는 Nav2는 항상 참."""
        if self._nav2_ok:
            return True
        if not self._manage_nav2 and self._active_future is None and not self._active_client.service_is_ready():
            return True     # 항상 켜 둔 Nav2에 생명주기 관리자 서비스가 안 보이면 확인하지 않고 서버 준비 여부만 본다
        if self._active_future is not None:
            if not self._active_future.done():
                return False
            try:
                self._nav2_ok = bool(self._active_future.result().success)
            except Exception:
                self._nav2_ok = False
            self._active_future = None
            if self._nav2_ok:
                self.get_logger().info('이 로봇의 Nav2가 모두 활성이다: 이동 목표를 보낸다')
            return self._nav2_ok
        if self._active_client.service_is_ready():
            self._active_future = self._active_client.call_async(Trigger.Request())
        return False

    def _check_timeouts(self, now) -> None:
        """이동이나 도킹이 너무 오래 걸리면 목표를 버리고 실패로 센다(재시도는 DockSequence가 횟수를 센다)."""
        if self._seq.phase == DockPhase.NAV and self._nav.busy and self._nav_sent is not None:
            waited = (now - self._nav_sent).nanoseconds / 1e9
            why = ''
            if self._nav.state == Nav2State.PENDING and waited > self._accept_timeout:
                why = (f'이동 목표의 수락·거절 응답이 {self._accept_timeout:.0f} s 안에 오지 않았다'
                       '(Nav2가 막 켜졌거나 응답이 유실됐다). 목표를 버리고 다시 보낸다')
            elif waited > self._nav_timeout:
                why = f'도크 앞 이동이 {self._nav_timeout:.0f} s 안에 안 끝나 취소한다'
            if why:
                self.get_logger().warn(why)
                self._nav.abandon()       # 취소 응답을 기다리지 않고 버린다(응답이 안 오면 같은 경고가 계속 반복되던 문제)
                self._nav_sent = None
                self._seq.on_nav_result(False)
                self._not_before = now + Duration(seconds=self._retry_wait)
        if self._seq.phase == DockPhase.DOCK and self._dock_sent is not None \
                and (now - self._dock_sent).nanoseconds / 1e9 > self._dock_timeout:
            self.get_logger().warn(f'도킹이 {self._dock_timeout:.0f} s 안에 안 끝나 취소한다')
            self._dock_sent = None
            self._cancel_dock()
            self._finish_dock(False)

    # ---- 결과 처리 ----
    def _on_nav_result(self, token: int, state: Nav2State) -> None:
        """Nav2Client 결과 콜백: 이전에 취소한 목표(token 불일치)나 NAV 단계가 아닐 때의 결과는 무시한다. 성공이면 DockSequence에 성공을, 우리가 중단한 취소가 아닌 실패이면 실패를 알리고 재시도 대기 시간을 둔다."""
        if token != self._nav_token or self._seq.phase != DockPhase.NAV:
            return   # 우리가 취소한 이전 목표의 결과는 무시한다
        self.get_logger().info(f'도크 앞 이동 목표 {token} 결과: {state.value}')
        if state == Nav2State.SUCCEEDED:
            self._seq.on_nav_result(True)
        elif state == Nav2State.CANCELED and not self._nav_timed_out:
            return   # 우리가 중단한 것(abort)이며 실패로 세지 않는다
        else:
            self._seq.on_nav_result(False)
            self._not_before = self.get_clock().now() + Duration(seconds=self._retry_wait)

    def _on_dock_response(self, token: int, future) -> None:
        """Dock 목표의 수락 응답 콜백: 오래된 token이면 무시한다. 거절되면 도킹 실패로 처리하고, 수락되면 결과 콜백(_on_dock_done)을 건다."""
        if token != self._dock_token or self._seq.phase != DockPhase.DOCK:
            return
        handle = future.result()
        if handle is None or not handle.accepted:
            self.get_logger().warn(f'도킹 요청 {token}이 거절됐다')
            self._finish_dock(False)
            return
        self._dock_handle = handle
        handle.get_result_async().add_done_callback(lambda f, t=token: self._on_dock_done(t, f))

    def _on_dock_done(self, token: int, future) -> None:
        """Dock 결과 콜백: 오래된 token이면 무시한다. 결과의 is_docked를 로그에 남기고 _finish_dock에 넘긴다."""
        if token != self._dock_token or self._seq.phase != DockPhase.DOCK:
            return
        result = future.result()
        docked = bool(result is not None and result.result.is_docked)
        self.get_logger().info(f'도킹 요청 {token} 결과: is_docked={docked}')
        self._finish_dock(docked)

    def _finish_dock(self, docked: bool) -> None:
        """도킹 한 번이 끝났을 때 처리한다: 목표 handle을 지우고 DockSequence에 결과를 알리며, 실패면 재시도 대기 시간을 둔다."""
        self._dock_handle = None
        self._dock_sent = None       # 지우지 않으면 다음 복귀의 DOCK 단계에서 낡은 시각 때문에 "90 s 안에 안 끝남"으로 잘못 실패한다
        self._seq.on_dock_result(docked)
        if not docked:
            self._not_before = self.get_clock().now() + Duration(seconds=self._retry_wait)

    # ---- 중단 ----
    def _cancel_dock(self) -> None:
        """진행 중인 도킹 목표가 있으면 취소를 요청하고 handle을 지운다."""
        if self._dock_handle is not None:
            self._dock_handle.cancel_goal_async()
            self._dock_handle = None

    def _abort(self, why: str) -> None:
        """진행 중인 이동·도킹을 취소하고 처음 상태로 돌린다. 끝난 결과(DONE·FAILED)도 이때 지워 다음 종료에서 다시 할 수 있게 한다."""
        if self._proc is not None and self._proc_stop_at is None:
            self._stop_nav2('복귀가 끝났거나 중단됐다')
        if self._exit_phase:
            if self._exit_phase in ('TURN', 'MOVE'):
                self._exit_publish(0.0, 0.0)     # 빠져나오는 중이었다면 멈춘다
            self._exit_phase = ''
        if self._seq.phase == DockPhase.IDLE and self._todo == DockAct.NONE:
            return
        if self._seq.active and why:
            self.get_logger().info(f'복귀 중단({self._seq.phase.value}): {why}')
        self._nav.abandon()
        self._dock_token += 1          # 늦게 오는 도킹 결과를 무시한다
        self._cancel_dock()
        self._dock_sent = None
        self._seq.reset()
        self._todo = DockAct.NONE
        self._nav_wait_since = None
        if self._last_phase != DockPhase.IDLE:
            self._publish_status('IDLE: 복귀 요청 대기')
        self._last_phase = DockPhase.IDLE

    def _publish_status(self, text: str) -> None:
        """return_home/status topic(latched)에 상태 문장을 발행한다."""
        self._status_pub.publish(String(data=text))

    # ---- 이 로봇의 Nav2를 필요할 때만 켜고 끈다(manage_nav2) ----
    def _start_nav2(self) -> None:
        """manage_nav2가 켜져 있고 아직 안 켠 경우에 이 로봇의 Nav2(ros2 launch)를 새 프로세스 그룹으로 켜고 로그를 /tmp에 남긴다. 켜지 못하면 오류를 로그로 남긴다."""
        if not self._manage_nav2 or self._proc is not None:
            return
        self._nav2_ok, self._active_future = False, None
        params = self.get_parameter('nav2_params_file').value or os.path.join(
            get_package_share_directory('tob_control'), 'config', 'nav2.yaml')
        cmd = ['ros2', 'launch', 'turtlebot4_navigation', 'nav2.launch.py',
               f'namespace:={self._ns or "robot1"}', f'params_file:={params}']
        custom = list(self.get_parameter('nav2_launch_cmd').value)
        if len(custom) >= 2:
            cmd = custom
        log_path = f'/tmp/return_home_nav2_{self._ns or "root"}.log'
        try:
            with open(log_path, 'w', encoding='utf-8') as log:
                # 새 프로세스 그룹으로 켠다: 끌 때 이 노드가 켠 Nav2 묶음만 정확히 끈다(이름으로 찾아 죽이지 않는다)
                self._proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
            self.get_logger().info(f'이 로봇의 Nav2를 켠다(pid {self._proc.pid}, 로그 {log_path})')
        except OSError as exc:
            self._proc = None
            self.get_logger().error(f'Nav2를 켜지 못했다: {exc}')

    def _stop_nav2(self, why: str) -> None:
        """이 노드가 켠 Nav2 프로세스 그룹에 종료 신호(SIGINT)를 보낸다. 안 꺼지면 _poll_nav2_process가 강제로 끈다."""
        if self._proc is None or self._proc_stop_at is not None:
            return
        self.get_logger().info(f'이 로봇의 Nav2를 끈다: {why}')
        self._proc_stop_at = self.get_clock().now()
        try:
            os.killpg(self._proc.pid, signal.SIGINT)
        except ProcessLookupError:
            pass

    def _poll_nav2_process(self, now) -> None:
        """켠 Nav2 프로세스를 점검한다: 끝났으면 핸들을 지우고(예기치 않은 종료면 경고), 종료 신호를 보낸 지 10 s가 지났는데도 살아 있으면 SIGKILL로 강제로 끈다."""
        if self._proc is None:
            return
        if self._proc.poll() is not None:
            if self._proc_stop_at is None:
                self.get_logger().warn('이 노드가 켠 Nav2가 예기치 않게 끝났다')
            self._proc, self._proc_stop_at = None, None
            return
        if self._proc_stop_at is not None and (now - self._proc_stop_at).nanoseconds / 1e9 > 10.0:
            self.get_logger().warn('Nav2가 10 s 안에 안 꺼져 강제로 끈다')
            try:
                os.killpg(self._proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass

    def shutdown(self) -> None:
        """노드를 끝낼 때: 켜 둔 Nav2가 있으면 끈다."""
        if self._proc is not None:
            self._stop_nav2('return_home 노드가 끝난다')
            try:
                self._proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                os.killpg(self._proc.pid, signal.SIGKILL)


def main(args=None) -> None:
    """rclpy를 초기화하고 ReturnHomeNode를 spin하며, 끝날 때 Nav2 정리·node 파괴·rclpy 종료를 한다."""
    rclpy.init(args=args)
    node = ReturnHomeNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.shutdown()
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
