"""Boo 이동 전체 관리 노드: 관측·게임·안전 상태 → FSM → Nav2 목표.

[입출력]
입력: /tob/target/observation(TargetObservation), /tob/game/state(GameState),
      /tob/target/webcam_observation(TargetObservation, 웹캠 제보),
      /tob/boo/safety(SafetyState), /tob/game/event(GameEvent, HIT 확인용), <ns>/amcl_pose(AMCL 위치 확인용).
출력: /tob/boo/state(BooState), Nav2 NavigateToPose 목표(노드 네임스페이스 기준),
      없음(초기 위치는 return_home_node가 알린다).
[규칙]
- detected와 map_valid가 모두 참이고, 허용한 출처이며, 만료되지 않은 관측만 추격에 쓴다.
- 펌킨까지의 거리는 의심 시작 조건이 아니다(개발팀장 구두 지시 2026-10-11). 지도 어디에서든 유효한 관측이면
  의심을 시작하고, 계속 보이면 suspicion_fill_s(3초) 뒤 추격한다. 몇 m까지 보이는지는 탐지 노드가 정한다.
- confidence가 min_confidence보다 낮은 관측은 쓰지 않는다(2026-10-13 실측: 펌킨이 Boo 뒤쪽이라 보일 수 없을 때의 거짓 감지는
  0.50~0.84(중앙값 0.66), 정면의 진짜 감지는 0.88~0.98(중앙값 0.95)이었다. 0.80이면 진짜 98%를 두고 거짓 98%를 거른다).
  0이면 거르지 않는다. confidence가 0(채워지지 않음)인 관측은 모르는 값으로 보고 거르지 않는다.
- 웹캠 관측(/tob/target/webcam_observation)은 Boo 카메라 관측(/tob/target/observation)과 다른 토픽이다. 웹캠 출처는
  control.yaml의 levelN.webcam_sources에 적힌 것만 받고(Lv2는 webcam2, Lv3~5는 webcam1·webcam2, 그 밖에는 없음),
  출처별로 최근 1건씩 따로 보관한다(_webcam_obs). Boo 카메라 관측 칸(_obs)과 섞지 않는다.
  웹캠 관측을 추격·수색 판단(FSM)에 어떻게 쓸지는 아직 연결하지 않았다.
- 펌킨의 실제 위치(/tob/pumpkin/pose)는 구독하지 않는다. 추격 정보는 관측뿐이다.
- 게임이 RUNNING이 아니거나 이동이 허용되지 않으면 진행 중인 목표를 취소하고 IDLE로 둔다.
- 모래시계의 GameState.boo_frozen이 참이면 주행·회전 액션을 취소하고 FSM 시간을 동결한다.
  효과 시간은 게임 관리자가 센다. 해제되어도 RUNNING·안전 허가가 확인된 경우에만 다시 움직인다.
- 망토는 원시 인식·보정을 바꾸지 않고 게임에서 쓸 관측만 차단한다. 기존 추격을 취소하고
  발동 전 마지막 위치만 기존 타깃 상실 정책으로 수색한다. 망토 종료 후에는 새 타임스탬프와
  새 수신 시각을 모두 갖춘 관측만 받는다. 순찰·수색 시간은 망토만으로 멈추지 않는다.
- 같은 목표를 매 주기 다시 보내지 않는다(목표가 goal_update_dist_m 이상 움직였을 때만 교체).
- 이동 실패·취소는 도착으로 취급하지 않는다(FSM에 실패/취소로 전달).
- GameState.round_id가 바뀌면(개발팀장 지시 2026-10-11) 새 라운드를 처음부터 시작한다:
  ① 이전 Nav2 목표 취소 ② 이전 목표의 늦은 결과 무시(목표 번호 무효화)
  ③ FSM(의심 게이지·마지막 관측·순찰 지점 번호)과 관측·목표 갱신 기록 초기화
  ④ 초기화 뒤에 새로 받은 안전 상태(필요하면)와 새 라운드의 게임 상태가 확인된 뒤에야 움직이고,
     초기화 전의 관측은 쓰지 않는다.
- 시작 준비(2026-10-13 재설계): 이 노드는 초기 위치를 알리지 않는다. return_home_node가 TurtleBot4 표준 순서(도크 위에서 도크 자리를 알림 →
  언도킹 → AMCL 위치 검증)로 위치를 잡고 <ns>/start_ready(Bool)를 참으로 내면 그때부터 움직인다(wait_start_ready가 참일 때).
  이유: 이전에는 이 노드가 도크 위에서 "언도킹 뒤 자리"를 알려, 언도킹의 제자리 180° 회전 뒤 AMCL 방향이 180° 틀렸다(트러블슈팅 사례).
- 잡힘(피격): Boo는 하트를 깎는 메시지를 보내지 않는다. 판정은 게임 관리 노드가 관측만 보고 한다
  (거리 capture.distance_m 이하 + 감지 유지 capture.hold_s → HIT, 이후 쿨다운). Boo는 그 조건을 채우는 자리에 서서
  펌킨이 계속 보이게 하고, 같은 규칙을 Boo 쪽에서도 세어(capture_monitor.py) 조건이 충족됐는데 HIT가 안 오면 로그로 알린다.
  정지한 자리가 잡힘 거리 밖이면 정지 거리를 조금씩 줄여(최소 chase_min_standoff_m) 한 번 더 접근한다.
- 충돌 예방(2026-10-13 실측: 멈추라는 판단 뒤에도 0.1~0.2 m 더 가서 펌킨과 닿았다):
  ① 정지 판단은 Nav2의 경로상 남은 거리와 Boo 현재 위치~목표 직선거리 중 작은 값으로 한다.
  ② 주행 중에는 멈추라는 명령이 전달·감속되는 동안 가는 거리만큼(chase_brake_margin_m, 속도가 붙는 chase_brake_ramp_s에 걸쳐 커짐) 일찍 멈춘다.
  ③ 이미 정지 거리 안인 목표는 Nav2에 보내지 않는다(다시 발견될 때마다 새 목표를 보내 0.2 m씩 밀고 들어가던 문제).
  ④ 수색(SEARCH)의 목표는 마지막으로 본 펌킨의 '중심'이므로, 그 중심에서 search_standoff_m 안으로는 들어가지 않고 도착으로 본다.
- 제자리 동작(팀 합의 2026-10-12, Nav2 spin 액션): ① 수색 지점에 도착하면 좌우로 두리번거린다(Lv1부터, look_angles_deg).
  ② 피격(HIT 이벤트)이 오면 좌우로 살짝 몸을 흔든다(shake_angles_deg, 개발팀장 지시: 실물 피드백).
  흔드는 동안에도 잡힘 쿨다운은 게임 관리 노드가 그대로 센다(Boo는 쿨다운에 손대지 않는다). 동작 중에는 주행 목표를 보내지 않고,
  게임 중단·이동 금지가 되면 동작을 멈춘다. 두리번거림은 수색 상태를 벗어나면 멈춘다.
  ③ 레벨 3~5는 순찰 지점(control.yaml의 levelN.patrol_spin_indices)에 도착하면 한 바퀴 돈다(spin_angles_deg, 2026-10-14 도면 art-reference).
- 웹캠 관측(2026-10-14 팀 확정): /tob/target/webcam_observation(source webcam1·webcam2)을 구독한다. Boo 카메라 관측이 유효하면 그것을 쓰고,
  없을 때만 웹캠의 지도 좌표로 의심·추격·수색을 한다(웹캠 단독도 허용). Boo 카메라가 펌킨을 보는 동안 도착한 웹캠 메시지는 저장하지
  않고 버려 처리 부담을 줄인다. 웹캠 관측은 거리를 주지 않으므로(distance_m=0) 잡힘 감시(capture_monitor)에는 쓰지 않고, 잡힘(HIT)은
  게임 관리 노드가 Boo 카메라 관측만 보고 판정한다.
  받을 웹캠은 레벨마다 control.yaml의 levelN.webcam_sources로 정한다(Lv2는 webcam2, Lv3~5는 webcam1·webcam2, 항목이 없는 Lv1과 레벨을 모를 때는
  없음). 전역 webcam_sources가 상한이고, 레벨 목록에 없는 웹캠 메시지는 저장하지 않고 버린다.
- 돌진(Lv5, 개발팀장 확정 2026-10-14): levelN.dash_interval_s(Lv5는 30초)마다 펌킨이 보이지 않아도 그 순간 /tob/pumpkin/pose의 위치로 Nav2 이동한다.
  도착하면 돌진이 끝나고 좌우로 두리번거린 뒤 순찰로 돌아간다(수색과 같은 동작). 이동 중 펌킨을 감지하면 기존 FSM(추격)으로 넘어간다.
  속도는 그 레벨의 Boo 속도(Lv5 0.22 m/s)를 그대로 쓴다. 투명 망토 중인 펌킨에게도 정상 발동한다(실제 위치를 쓴다). 모래시계로 멈추면 돌진도 멈추고
  풀리면 이어서 간다. 이미 의심·추격 중이면 돌진하지 않는다. 돌진 예고음은 robot_sound_node의 몫이다.
- 레벨별 설정(SRD 부록 A, 설계 참고값): levelN.suspicion_fill_s(의심 게이지 시간), levelN.max_speed_mps(Boo 최고 속도)를 레벨이 바뀔 때 적용한다.
  속도는 Nav2의 controller_server(FollowPath.max_vel_x·max_speed_xy)와 velocity_smoother(max_velocity·min_velocity)에 파라미터로 낸다.
[범위]
게임 승패 판정, 경로 계획, 최종 안전 속도 처리는 하지 않는다.
"""

import math
import os
from typing import Dict, List, Optional, Tuple

import rclpy
from geometry_msgs.msg import PointStamped, PoseStamped, PoseWithCovarianceStamped
from rclpy.node import Node
from rclpy.qos import QoSDurabilityPolicy, QoSProfile, QoSReliabilityPolicy
from std_msgs.msg import Bool
from tob_interfaces.msg import BooState, GameEvent, GameState, SafetyState, TargetObservation

from tob_control.boo_fsm import Behavior, BooFsm, CmdKind, DashTimer, FsmConfig, Point
from tob_control.capture_monitor import CaptureMonitor, load_capture_rule
from tob_control.nav2_client import GestureClient, Nav2Client, Nav2State

STATE_QOS = QoSProfile(depth=1, reliability=QoSReliabilityPolicy.RELIABLE)
# AMCL의 initialpose·amcl_pose와 맞추는 QoS: 늦게 켜진 쪽도 마지막 메시지를 받도록 transient_local을 쓴다.
POSE_QOS = QoSProfile(depth=1, reliability=QoSReliabilityPolicy.RELIABLE,
                      durability=QoSDurabilityPolicy.TRANSIENT_LOCAL)


def _dist(a: Point, b: Point) -> float:
    """두 지점 (x, y) 사이의 평면 직선거리[m]를 구한다."""
    return math.hypot(a[0] - b[0], a[1] - b[1])



LEVELS_WITH_OWN_PATROL = (2, 3, 4, 5)   # control.yaml에 levelN.patrol_points_xy를 둘 수 있는 레벨(Lv1은 기본 patrol_points_xy)
LEVELS_WITH_WEBCAMS = (2, 3, 4, 5)      # control.yaml에 levelN.webcam_sources를 둘 수 있는 레벨(Lv1은 웹캠을 쓰지 않는다)
WEBCAM_OBSERVATION_TOPIC = '/tob/target/webcam_observation'   # webcam_localizer_node가 발행하는 웹캠 지도 좌표 제보


def parse_sources(names) -> List[str]:
    """출처 이름 목록에서 앞뒤 공백을 떼고 빈 이름과 중복을 버린다. 선언 기본값 ['']("웹캠 없음")도 빈 목록이 된다."""
    out: List[str] = []
    for name in names:
        name = str(name).strip()
        if name and name not in out:
            out.append(name)
    return out


def parse_points(xy) -> List[Point]:
    """[x1, y1, x2, y2, ...]를 (x, y) 쌍 목록으로 묶는다. 짝이 안 맞는 끝 값은 버린다."""
    xy = list(xy)
    return [(float(xy[i]), float(xy[i + 1])) for i in range(0, len(xy) - 1, 2)]


def parse_sources(names) -> List[str]:
    """출처 이름 목록에서 앞뒤 공백을 떼고 빈 이름과 중복을 버린다. 선언 기본값 ['']('웹캠 없음')도 빈 목록이 된다."""
    out: List[str] = []
    for name in names:
        name = str(name).strip()
        if name and name not in out:
            out.append(name)
    return out


def pick_patrol(level: int, by_level: Dict[int, List[Point]], default: List[Point]) -> List[Point]:
    """레벨에 맞는 순찰 지점. 그 레벨 전용 목록이 점 2개 이상이면 그것을, 아니면 기본(Lv1) 목록을 쓴다."""
    own = by_level.get(level, [])
    return own if len(own) >= 2 else default


class BooControllerNode(Node):
    """Boo의 FSM 결정을 Nav2 목표로 실행하고 BooState를 발행한다.

    구조: 구독 콜백은 최신 메시지와 받은 시각만 저장하고, 0.1초 타이머(_tick)가 한꺼번에 판단한다.
    _tick의 순서: 이동 허용 판단 → 유효한 관측 추출 → FSM 한 걸음 → 명령 실행(목표 전송·취소)
    → 정지 거리 확인 → 상태 변화 로그 → BooState 발행.
    """

    def __init__(self) -> None:
        """파라미터를 읽어 FSM·Nav2 클라이언트·잡힘 감시기를 만들고, 구독·발행·0.1초 타이머(_tick)를 설정한다."""
        super().__init__('boo_controller')
        self._declare_params()
        p = self.get_parameter
        # --- 파라미터 읽기 (항목별 뜻은 config/control.yaml) ---
        self._period = p('control_period_s').value
        self._obs_timeout = p('obs_timeout_s').value
        self._game_timeout = p('game_timeout_s').value
        self._sources = list(p('accepted_sources').value)
        self._update_dist = p('goal_update_dist_m').value
        self._min_interval = p('goal_min_interval_s').value
        self._standoff = p('chase_standoff_m').value
        self._need_game = p('require_game_state').value
        self._need_safety = p('require_safety').value
        self._frame = p('frame_id').value
        self._min_standoff = min(p('chase_min_standoff_m').value, self._standoff)   # 정지 거리를 줄여도 이보다 가까이는 가지 않는다
        self._brake_margin = max(0.0, p('chase_brake_margin_m').value)             # 주행 중 멈추라는 판단을 이만큼 일찍 한다
        self._brake_ramp = max(0.1, p('chase_brake_ramp_s').value)                 # 목표를 보낸 뒤 이 시간에 걸쳐 위 값이 다 적용된다(속도가 붙는 시간)
        self._search_standoff = p('search_standoff_m').value                       # 수색 지점(마지막으로 본 펌킨의 중심)에서 이 거리 안으로는 들어가지 않는다
        self._min_conf = p('min_confidence').value
        self._creep_after = p('capture_creep_after_s').value
        self._creep_step = p('capture_creep_step_m').value
        self._report_s = p('capture_report_s').value
        self._hit_grace = p('capture_hit_grace_s').value
        self._round_confirm = max(1, int(p('round_confirm_msgs').value))   # 새 round_id를 이 횟수만큼 연속으로 받아야 라운드 변경으로 인정
        self._round_cand, self._round_cand_n = None, 0                     # 아직 확정하지 못한 새 round_id와 연속 수신 횟수
        self._round_flap_warned = False                                    # 번갈아 들어오는 round_id 경고를 이미 했는가

        # 순찰 지점은 [x1, y1, x2, y2, ...] 한 줄로 받으므로 (x, y) 쌍으로 묶는다.
        points = parse_points(p('patrol_points_xy').value)
        self._patrol_default: List[Point] = points
        self._patrol_by_level: Dict[int, List[Point]] = {
            n: parse_points(p(f'level{n}.patrol_points_xy').value) for n in LEVELS_WITH_OWN_PATROL}
        self._spin_by_level: Dict[int, List[int]] = {
            n: [int(i) for i in p(f'level{n}.patrol_spin_indices').value if int(i) >= 0] for n in LEVELS_WITH_OWN_PATROL}
        self._random_by_level: Dict[int, bool] = {n: bool(p(f'level{n}.patrol_random').value) for n in LEVELS_WITH_OWN_PATROL}
        self._fill_by_level: Dict[int, float] = {n: float(p(f'level{n}.suspicion_fill_s').value) for n in LEVELS_WITH_OWN_PATROL}
        self._speed_by_level: Dict[int, float] = {n: float(p(f'level{n}.max_speed_mps').value) for n in LEVELS_WITH_OWN_PATROL}
        self._dash_by_level: Dict[int, float] = {n: float(p(f'level{n}.dash_interval_s').value) for n in LEVELS_WITH_OWN_PATROL}
        # 레벨별로 받을 웹캠 출처(전역 webcam_sources 안에서). 항목이 없는 레벨(Lv1)은 비어 있어 웹캠을 받지 않는다
        self._webcam_by_level: Dict[int, List[str]] = {
            n: parse_sources(p(f'level{n}.webcam_sources').value) for n in LEVELS_WITH_OWN_PATROL}
        self._dash_timer = DashTimer(0.0)
        self._dash_goal: Optional[Point] = None        # 돌진 목표(펌킨의 그때 위치). Nav2에 보낼 때까지 매 주기 시도한다
        self._dash_pose_age = float(p('dash_pose_max_age_s').value)
        self._dash_retry = float(p('dash_retry_s').value)
        self._pumpkin_xy: Optional[Point] = None       # /tob/pumpkin/pose의 펌킨 실제 위치(돌진에만 쓴다. 감지와는 무관)
        self._pumpkin_xy_rx = None
        self._base_speed = float(p('base_speed_mps').value)
        self._speed_enabled = bool(p('level_speed_enabled').value)
        self._speed_want: Optional[float] = None       # 지금 레벨에서 원하는 속도(m/s). 아직 모르면 None
        self._speed_applied: Optional[float] = None    # Nav2에 내서 응답을 받은 속도
        self._speed_try_at = None
        self._speed_futures: list = []
        self._level = 0                      # 지금 적용한 레벨(GameState.level). 0이면 아직 모른다
        # 레벨별로 받을 웹캠 출처. 웹캠 목록은 레벨이 정해져야 채워지므로 레벨을 모르는 동안(0)과 Lv1은 비어 있다(웹캠을 받지 않는다)
        self._webcam_by_level: Dict[int, List[str]] = {
            n: parse_sources(p(f'level{n}.webcam_sources').value) for n in LEVELS_WITH_WEBCAMS}
        self._webcam_sources: List[str] = []
        self._webcam_obs: Dict[str, Tuple[TargetObservation, rclpy.time.Time]] = {}   # 웹캠 출처별 최근 관측 1건과 받은 시각
        self._webcam_ignored: set = set()    # 허용 목록에 없어 무시했다고 이미 알린 웹캠 출처(레벨이 바뀌면 다시 알린다)
        cfg = FsmConfig(
            suspicion_fill_s=p('suspicion_fill_s').value,
            suspicion_decay_s=p('suspicion_decay_s').value,
            lost_timeout_s=p('lost_timeout_s').value,
            search_hold_s=p('search_hold_s').value,
            search_timeout_s=p('search_timeout_s').value,
            look_around=p('look_around').value and len(p('look_angles_deg').value) > 0,
            look_timeout_s=p('look_timeout_s').value,
            max_goal_failures=p('max_goal_failures').value,
            failure_hold_s=p('failure_hold_s').value,
            suspect_hold=p('suspect_hold').value,
            patrol_spin_timeout_s=p('patrol_spin_timeout_s').value,
            dash_timeout_s=p('dash_timeout_s').value)
        self._fsm = BooFsm(cfg, points)
        self._fill_default = cfg.suspicion_fill_s      # 레벨 전용 값이 없을 때 쓰는 의심 게이지 시간
        self._nav = Nav2Client(self, p('nav2_action').value, self._frame, self._on_nav_result)
        # 제자리 동작: 각도 목록은 도(°) 단위로 받아 라디안으로 바꿔 둔다
        self._look_rad = [math.radians(a) for a in p('look_angles_deg').value]
        self._spin_rad = [math.radians(a) for a in p('spin_angles_deg').value]
        self._spin_pending = False      # 순찰 지점 한 바퀴 돌기를 하려는데 주행 목표가 아직 끝나지 않아 기다리는 중
        self._shake_rad = [math.radians(a) for a in p('shake_angles_deg').value] if p('shake_on_hit').value else []
        self._gesture = GestureClient(self, p('gesture_action').value, self._on_gesture_done,
                                      p('gesture_step_timeout_s').value)
        self._nav_idle_ticks = 0        # 주행 목표가 없는 상태가 이어진 제어 주기 수
        self._look_pending = False      # 두리번거림을 하려는데 주행 목표가 아직 끝나지 않아 기다리는 중
        self._moving_enabled = False    # 직전 주기에서 이동이 허용됐는지
        self._shake_pending = False     # 피격 흔들기를 하려는데 주행 목표가 아직 끝나지 않아 기다리는 중
        self._hourglass_active = False
        self._frozen_target = None
        self._frozen_hold = None
        self._frozen_behavior = None
        self._frozen_look = False
        self._resume_after_freeze = False
        self._cloak_active = False
        self._cloak_blocks_webcams = False
        self._observations_after_cloak = None

        # --- 최근에 받은 메시지와 받은 시각(만료 판단용). 아직 못 받았으면 None ---
        self._obs: Optional[TargetObservation] = None
        self._obs_rx = None
        self._game: Optional[GameState] = None
        self._game_rx = None
        self._safety: Optional[SafetyState] = None
        self._safety_rx = None
        self._round_id: Optional[str] = None         # 지금 진행 중인 라운드. 첫 GameState를 받기 전에는 None
        self._round_start = self.get_clock().now()   # 이번 라운드가 시작된(초기화한) 시각. 이보다 오래된 관측은 쓰지 않는다

        # --- 목표 전송 상태 ---
        self._last_target: Optional[Point] = None   # 마지막으로 Nav2에 보낸 목표
        self._last_send = None
        self._last_fail = False                      # 마지막 목표가 실패·거절·서버없음으로 끝남
        self._hold: Optional[Point] = None           # 추격 정지 거리 안이라 멈춘 목표
        self._prev_behavior = Behavior.IDLE
        self._last_tick = self.get_clock().now()
        self._standoff_now = self._standoff          # 지금 적용하는 정지 거리(접근 보정으로 줄어들 수 있다)

        # --- 잡힘 감시: 게임 관리 노드와 같은 규칙으로 센다(rules.capture는 공통 레벨 YAML에서 읽는다) ---
        self._cap_enabled = p('capture_monitor').value
        level_path = p('level_path').value or os.environ.get('TOB_LEVEL_PATH', '')
        rule, problem = load_capture_rule(level_path)
        self._cap = CaptureMonitor(rule)
        self._cap_hold_wait = None                   # 조건 충족 후 HIT를 기다리기 시작한 시각
        self._cap_last_report = None
        self._cap_out_s = 0.0                        # 정지했는데 잡힘 거리 밖인 상태가 이어진 시간
        self._amcl_xy: Optional[Point] = None        # AMCL이 알려 준 Boo 위치(정지 중 펌킨과의 거리 계산용)
        self._boo_xy: Optional[Point] = None         # /tob/boo/pose의 Boo 위치(TF 기준이라 계속 갱신된다. 게임 규칙의 거리 계산과 같은 출처)
        self._boo_xy_rx = None

        # --- 시작 준비(return_home_node의 start_ready 신호) ---
        self._wait_start = bool(p('wait_start_ready').value)
        self._start_ready = False                    # return_home_node가 시작 준비 완료를 알렸는가
        self._start_warn_at = None

        self.create_subscription(TargetObservation, '/tob/target/observation',
                                 self._on_obs, STATE_QOS)
        # 웹캠 제보는 별도 토픽이다(발행 QoS: RELIABLE / VOLATILE / KEEP_LAST / depth 1). Boo 카메라 관측과 같은 콜백에 섞지 않는다.
        self.create_subscription(TargetObservation, WEBCAM_OBSERVATION_TOPIC,
                                 self._on_webcam_obs, STATE_QOS)
        self._webcam_on = bool(p('webcam_enabled').value)
        self._webcam_sources = list(p('webcam_sources').value)
        self._webcam: Dict[str, tuple] = {}        # source -> (최신 TargetObservation, 받은 시각)
        self._webcam_level_sources: List[str] = []   # 지금 레벨에서 받는 웹캠 출처. 레벨을 모르는 동안(0)은 비어 있다(웹캠을 받지 않는다)
        self._webcam_ignored: set = set()          # 레벨 목록에 없어 무시했다고 이미 알린 웹캠 출처(레벨이 바뀌면 다시 알린다)
        self._webcam_dropped = 0                   # Boo 카메라가 보는 동안 버린 웹캠 메시지 수(5초마다 알리고 0으로)
        self._webcam_report_at = None
        self._direct_seen_at = None                # Boo 카메라 관측이 마지막으로 유효했던 시각
        self._seen_is_direct = False               # 이번 주기의 seen이 Boo 카메라 관측인가(웹캠이면 False)
        if self._webcam_on:
            self.create_subscription(TargetObservation, p('webcam_topic').value, self._on_webcam, STATE_QOS)
        self.create_subscription(GameState, '/tob/game/state', self._on_game, STATE_QOS)
        self.create_subscription(SafetyState, '/tob/boo/safety', self._on_safety, STATE_QOS)
        self.create_subscription(GameEvent, '/tob/game/event', self._on_event, STATE_QOS)
        self.create_subscription(PoseWithCovarianceStamped, 'amcl_pose', self._on_amcl, POSE_QOS)
        self.create_subscription(PoseStamped, '/tob/boo/pose', self._on_boo_pose, 10)
        self.create_subscription(PoseStamped, '/tob/pumpkin/pose', self._on_pumpkin_pose, 10)
        self.create_subscription(Bool, 'start_ready', self._on_start_ready, POSE_QOS)
        self._obs_stat = {'n': 0, 'det': 0, 'ok': 0, 'why': {}}   # 최근 5초 관측 통계(감지·무시 이유)
        self._obs_report_at = None
        self._state_pub = self.create_publisher(BooState, '/tob/boo/state', STATE_QOS)
        self.create_timer(self._period, self._tick)
        self.get_logger().info(
            f'boo_controller 시작: 순찰 지점 {len(points)}개, 게임 상태 필요={self._need_game}, '
            f'안전 상태 필요={self._need_safety}')
        if self._wait_start:
            self.get_logger().info('시작 준비 신호(<ns>/start_ready)를 기다린다: return_home_node가 도크 확인·초기 위치·언도킹을 끝내면 움직인다')
        if self._cap_enabled:
            self.get_logger().info(
                f'잡힘 감시: 거리 {rule.distance_m:.2f} m 이하 {rule.hold_s:.1f} s 유지 → 게임 관리 노드가 HIT, 쿨다운 {rule.cooldown_s:.1f} s'
                + (f' [주의: {problem}]' if problem else ''))

    # ---- 파라미터 ----
    def _declare_params(self) -> None:
        """파라미터 이름과 기본값을 선언한다. 실제 값은 config/control.yaml이 덮어쓴다(항목 설명도 그 파일에 있다)."""
        defaults = {
            'control_period_s': 0.1,
            'obs_timeout_s': 0.5,
            'game_timeout_s': 2.0,
            'accepted_sources': ['boo_camera'],
            'goal_update_dist_m': 0.2,
            'goal_min_interval_s': 0.5,
            'chase_standoff_m': 0.67,
            'require_game_state': True,
            'require_safety': True,
            'frame_id': 'map',
            'nav2_action': 'navigate_to_pose',
            'patrol_points_xy': [0.0, 0.0],
            **{f'level{n}.patrol_points_xy': [0.0] for n in LEVELS_WITH_OWN_PATROL},   # 길이 4 미만이면 "그 레벨 전용 경로 없음"
            **{f'level{n}.patrol_spin_indices': [-1] for n in LEVELS_WITH_OWN_PATROL},  # 도착하면 한 바퀴 도는 지점 번호(0부터). -1은 없음
            **{f'level{n}.patrol_random': False for n in LEVELS_WITH_OWN_PATROL},       # True이면 순찰 지점을 무작위 순서로 간다
            **{f'level{n}.suspicion_fill_s': 0.0 for n in LEVELS_WITH_OWN_PATROL},      # 0이면 기본 suspicion_fill_s
            **{f'level{n}.max_speed_mps': 0.0 for n in LEVELS_WITH_OWN_PATROL},         # 0이면 base_speed_mps
            **{f'level{n}.dash_interval_s': 0.0 for n in LEVELS_WITH_OWN_PATROL},       # 0이면 돌진 없음
            **{f'level{n}.webcam_sources': [''] for n in LEVELS_WITH_OWN_PATROL},       # 그 레벨에서 받을 웹캠. ['']는 없음(빈 목록은 타입을 못 정한다)
            'dash_timeout_s': 45.0,
            'dash_pose_max_age_s': 1.0,
            'dash_retry_s': 5.0,
            'base_speed_mps': 0.12,                  # Lv1 속도. nav2.yaml의 max_vel_x와 같아야 한다
            'level_speed_enabled': True,             # False이면 레벨별 속도를 Nav2에 내지 않는다
            'spin_angles_deg': [180.0, 180.0],       # 순찰 지점의 한 바퀴 돌기(합 360°)
            'patrol_spin_timeout_s': 20.0,
            'webcam_enabled': True,
            'webcam_topic': '/tob/target/webcam_observation',
            'webcam_sources': ['webcam1', 'webcam2'],
            **{f'level{n}.webcam_sources': [''] for n in LEVELS_WITH_WEBCAMS},   # 빈 목록은 타입을 못 정하므로 ['']로 두고, 빈 이름은 "웹캠 없음"
            'suspicion_fill_s': 3.0,
            'suspicion_decay_s': 3.0,
            'lost_timeout_s': 1.0,
            'search_hold_s': 0.0,
            'search_timeout_s': 15.0,
            'max_goal_failures': 3,
            'failure_hold_s': 5.0,
            'suspect_hold': True,
            'wait_start_ready': True,
            'capture_monitor': True,
            'level_path': '',
            'chase_min_standoff_m': 0.64,
            'chase_brake_margin_m': 0.10,
            'chase_brake_ramp_s': 2.0,
            'search_standoff_m': 0.90,
            'min_confidence': 0.0,
            'capture_creep_after_s': 1.0,
            'capture_creep_step_m': 0.01,
            'capture_report_s': 1.0,
            'capture_hit_grace_s': 1.5,
            'round_confirm_msgs': 3,
            'look_around': True,
            'look_timeout_s': 10.0,
            'look_angles_deg': [60.0, -120.0, 60.0],
            'shake_on_hit': True,
            'shake_angles_deg': [15.0, -30.0, 15.0],
            'gesture_action': 'spin',
            'gesture_step_timeout_s': 10.0,
        }
        for name, value in defaults.items():
            self.declare_parameter(name, value)

    # ---- 구독 콜백 ----
    # 아래 세 콜백은 최신 메시지와 받은 시각만 저장한다. 판단은 _tick에서 한다.
    def _on_obs(self, msg: TargetObservation) -> None:
        """TargetObservation을 받으면 최신 메시지와 받은 시각을 저장하고, 관측 통계(전체·감지·사용 가능·거부 이유별 횟수)를 센다."""
        self._obs, self._obs_rx = msg, self.get_clock().now()
        st = self._obs_stat
        st['n'] += 1
        if msg.detected:
            st['det'] += 1
            reason = self._obs_reject_reason(msg)
            if reason:
                st['why'][reason] = st['why'].get(reason, 0) + 1
            else:
                st['ok'] += 1

    def _on_webcam(self, msg: TargetObservation) -> None:
        """웹캠 관측을 받는다. 이 레벨에서 받지 않는 출처는 버리고, Boo 카메라가 펌킨을 보고 있으면 저장하지 않고 버린다(Boo 카메라 우선, 처리 부담 절감)."""
        if msg.source not in self._webcam_sources:
            return
        level_ok = getattr(self, '_webcam_level_sources', None)   # None: 레벨별 제한을 쓰지 않는 최소 객체(시험)
        if level_ok is not None and msg.source not in level_ok:
            if msg.source not in self._webcam_ignored:
                self._webcam_ignored.add(msg.source)
                hint = '아직 레벨을 모른다: GameState.level이 오면 정해진다' if self._level == 0 else 'control.yaml levelN.webcam_sources'
                self.get_logger().info(f'웹캠 출처 {msg.source!r}는 레벨 {self._level}의 허용 목록 {level_ok}에 없어 무시한다({hint})')
            return
        now = self.get_clock().now()
        if self._direct_seen_at is not None and (now - self._direct_seen_at).nanoseconds / 1e9 < self._obs_timeout:
            self._webcam_dropped += 1
            return
        self._webcam[msg.source] = (msg, now)

    def _on_webcam_obs(self, msg: TargetObservation) -> None:
        """웹캠 관측을 받으면, 이 레벨에서 허용한 출처만 출처별 최근 1건으로 보관한다. 추격·수색 판단에는 쓰지 않는다.

        허용 목록(levelN.webcam_sources)에 없는 출처는 버리고, 버린 출처를 한 번만 알린다(레벨이 바뀌면 다시 알린다).
        미탐지(detected=false)도 그 출처의 최신 상태로 보관한다. Boo 카메라 관측 칸(_obs)과 출처별로 따로 둬서
        한 웹캠의 미탐지가 다른 웹캠이나 Boo 카메라의 감지를 지우지 못하게 한다.
        """
        if msg.source not in self._webcam_sources:
            if msg.source not in self._webcam_ignored:
                self._webcam_ignored.add(msg.source)
                self.get_logger().info(
                    f'웹캠 출처 {msg.source!r}는 레벨 {self._level}의 허용 목록 {self._webcam_sources}에 없어 무시한다'
                    '(control.yaml levelN.webcam_sources, 레벨 0은 아직 레벨을 모르는 상태)')
            return
        self._webcam_obs[msg.source] = (msg, self.get_clock().now())

    def _low_confidence(self, obs: TargetObservation) -> bool:
        """신뢰도가 기준보다 낮은가. 신뢰도가 채워지지 않은(0 이하) 관측은 모르는 값이라 거르지 않는다."""
        return self._min_conf > 0.0 and 0.0 < obs.confidence < self._min_conf

    def _obs_reject_reason(self, obs: TargetObservation) -> str:
        """감지된(detected) 관측을 추격에 못 쓰는 이유(받는 순간 확인할 수 있는 것). 쓸 수 있으면 빈 문자열."""
        if not obs.map_valid:
            return ('map_valid=false: 지도 좌표를 못 만들었다(두 로봇 위치 /tob/boo/pose·/tob/pumpkin/pose가 없거나 '
                    '시각이 1초·0.3초 안에 맞지 않음, 컴퓨터 시계 차이 의심)')
        if obs.source not in self._sources:
            return f'출처 {obs.source!r}는 허용 목록 {list(self._sources)}에 없다'
        frame = obs.target_position.header.frame_id
        if frame and frame != self._frame:
            return f'좌표 프레임 {frame!r} ≠ {self._frame!r}'
        if not (math.isfinite(obs.target_position.point.x) and math.isfinite(obs.target_position.point.y)):
            return '좌표가 유한한 수가 아니다'
        if self._low_confidence(obs):
            return f'신뢰도 {obs.confidence:.2f} < min_confidence {self._min_conf:.2f} (거짓 감지로 본다)'
        return ''

    def _obs_report(self, now) -> None:
        """게임 중 5초마다 관측이 왜 추격에 안 쓰이는지 요약해 알린다(정상이면 아무 말도 하지 않는다)."""
        if self._obs_report_at is not None and (now - self._obs_report_at).nanoseconds / 1e9 < 5.0:
            return
        self._obs_report_at = now
        st, self._obs_stat = self._obs_stat, {'n': 0, 'det': 0, 'ok': 0, 'why': {}}
        if st['n'] == 0:
            self.get_logger().warn('[관측] 5 s 동안 /tob/target/observation이 한 개도 안 왔다: 감지 노드(boo_detector_node)·좌표 변환 노드'
                                   '(target_localizer_node)가 켜져 있는지, Boo 카메라 영상이 들어오는지 확인할 것')
        elif st['det'] == 0:
            self._obs_quiet = getattr(self, '_obs_quiet', 0) + 1
            if self._obs_quiet % 6 == 1:      # 30초에 한 번만: 펌킨이 안 보일 때가 정상이라 조용히
                self.get_logger().info(f'[관측] 관측 {st["n"]}개, 모두 detected=false (펌킨이 화면에 없거나 감지를 못 한다)')
        elif st['ok'] == 0:
            why = '; '.join(f'{k} ×{v}' for k, v in st['why'].items())
            self.get_logger().warn(f'[관측] 펌킨은 {st["det"]}번 감지됐지만 추격에 못 쓴다: {why}')


    def _on_game(self, msg: GameState) -> None:
        """GameState를 받아 저장한다. 새 round_id가 연속으로 확인되면 새 라운드로 초기화하고, 투명망토·모래시계 상태와 레벨별 순찰 경로도 갱신한다."""
        if self._round_id is not None and msg.round_id != self._round_id:
            # 같은 새 round_id가 연속으로 와야 라운드 변경으로 본다. 게임 관리 노드와 손으로 낸 topic pub처럼
            # 발행자가 둘이라 서로 다른 round_id가 번갈아 들어오면 연속이 끊겨 초기화하지 않는다
            # (2026-10-11 실물 시험: 0.1초마다 528번 초기화되어 Boo가 삐걱거렸다).
            if msg.round_id == self._round_cand:
                self._round_cand_n += 1
            else:
                self._round_cand, self._round_cand_n = msg.round_id, 1
            if self._round_cand_n < self._round_confirm:
                self._game, self._game_rx = msg, self.get_clock().now()
                self._set_hourglass(bool(getattr(msg, 'boo_frozen', False)))
                return
            self._round_cand, self._round_cand_n = None, 0
            self._reset_for_new_round(msg.round_id)
        else:
            if self._round_cand is not None and not self._round_flap_warned:
                # 새 값이 확정되기 전에 현재 round_id가 다시 왔다 = 두 값이 번갈아 들어온다
                self._round_flap_warned = True
                self.get_logger().warn(
                    '/tob/game/state에 서로 다른 round_id가 번갈아 들어온다: 발행자가 둘 이상이다'
                    '(게임 관리 노드가 켜져 있는데 손으로 topic pub을 한 것은 아닌지 확인할 것). 확정되기 전에는 초기화하지 않는다')
            self._round_cand, self._round_cand_n = None, 0
        self._round_id = msg.round_id
        self._game, self._game_rx = msg, self.get_clock().now()
        self._set_cloak(bool(getattr(msg, 'pumpkin_cloaked', False)),
                        bool(getattr(msg, 'cloak_blocks_webcams', False)))
        self._set_hourglass(bool(getattr(msg, 'boo_frozen', False)))
        self._apply_level(int(getattr(msg, 'level', 0) or 0))

    def _apply_level(self, level: int) -> None:
        """GameState.level이 바뀌면 그 레벨의 순찰 경로·받을 웹캠으로 바꾼다. 레벨은 새 회차 시작(START) 때만 바뀌므로 이동 중에는 호출되지 않는다.

        level이 0(회차가 없는 READY)이면 이전 값을 유지한다. 그 레벨 전용 경로(control.yaml의 levelN.patrol_points_xy)가 없으면 기본 경로를 쓴다.
        받을 웹캠 출처도 같은 때 바꾼다(control.yaml의 levelN.webcam_sources, 없으면 웹캠 없음). 이전 레벨에서 보관한 웹캠 관측은 버린다.
        """
        if level <= 0 or level == self._level:
            return
        points = pick_patrol(level, self._patrol_by_level, self._patrol_default)
        own = points is not self._patrol_default
        self._level = level
        spin = self._spin_by_level.get(level, []) if own else []
        rand = self._random_by_level.get(level, False) if own else False
        self._fsm.set_patrol_points(points, spin_indices=spin, random_order=rand)
        self._fsm.set_patrol_points(points)
        # 속성이 없는 최소 객체(시험)에서도 안전하게 읽는다
        self._webcam_sources = list(getattr(self, '_webcam_by_level', {}).get(level, []))
        self._webcam_obs, self._webcam_ignored = {}, set()
        self.get_logger().info(
            f'레벨 {level}: 순찰 경로 {len(points)}개 지점 적용({"레벨 전용" if own else "기본 경로"}): '
            + ' → '.join(f'({x:.2f}, {y:.2f})' for x, y in points)
            + f' / 허용 웹캠: {", ".join(self._webcam_sources) or "없음"}')
            f'레벨 {level}: 순찰 경로 {len(points)}개 지점 적용({"레벨 전용" if own else "기본 경로"}'
            f'{", 무작위 순서" if rand else ""}): '
            + ' → '.join(f'({x:.2f}, {y:.2f})' + ('⟳' if i in spin else '') for i, (x, y) in enumerate(points)))
        fill = self._fill_by_level.get(level, 0.0)
        self._fsm.cfg.suspicion_fill_s = fill if fill > 0.0 else self._fill_default
        self._dash_timer.set_interval(self._dash_by_level.get(level, 0.0))
        speed = self._speed_by_level.get(level, 0.0)
        self._speed_want = speed if speed > 0.0 else self._base_speed
        # 이 레벨에서 받을 웹캠 = 레벨 목록 ∩ 전역 webcam_sources. 이전 레벨에서 받아 둔 웹캠 관측과 무시 알림은 버린다
        # (속성이 없는 최소 객체(시험)에서도 안전하게 읽는다)
        allowed = getattr(self, '_webcam_by_level', {}).get(level, [])
        self._webcam_level_sources = [s for s in allowed if s in getattr(self, '_webcam_sources', allowed)]
        self._webcam, self._webcam_ignored = {}, set()
        self.get_logger().info(
            f'레벨 {level}: 의심 게이지 {self._fsm.cfg.suspicion_fill_s:.1f} s, Boo 속도 {self._speed_want:.2f} m/s'
            + ('' if self._speed_enabled else '(속도는 Nav2에 내지 않는다: level_speed_enabled=false)')
            + (f', {self._dash_timer.interval_s:.0f} s마다 돌진' if self._dash_timer.interval_s > 0 else '')
            + f' / 허용 웹캠: {", ".join(self._webcam_level_sources) or "없음"}')

    def _set_cloak(self, active: bool, blocks_webcams: bool) -> None:
        """게임 권위 상태를 감지·목표 선택 경계에 적용한다. 안전 허가나 원시 인식은 건드리지 않는다."""
        self._cloak_blocks_webcams = blocks_webcams
        if active == getattr(self, '_cloak_active', False):
            return
        self._cloak_active = active
        self._obs, self._obs_rx = None, None
        if not active:
            # Buffer clear alone cannot reject a delayed old frame arriving later.
            # Both its original stamp and receipt must be after this release.
            self._observations_after_cloak = self.get_clock().now()
            return
        old_behavior = self._fsm.behavior
        self._fsm.lose_detection()
        self._cap.update(0.0, False, None)   # clear hold, preserve a confirmed HIT's cooldown
        self._cap_hold_wait, self._cap_out_s = None, 0.0
        self._standoff_now = self._standoff
        if old_behavior in (Behavior.CHASE, Behavior.SUSPECT):
            self._nav.abandon()             # reject late acceptance / success callbacks too
            self._gesture.cancel()
            self._look_pending = self._shake_pending = False
            self._last_target = self._last_send = self._hold = None
            self._last_fail = False
        # A freeze begun before this cloak must never replay the old direct chase.
        if self._frozen_behavior in (Behavior.CHASE, Behavior.SUSPECT):
            self._frozen_target = self._frozen_hold = self._frozen_behavior = None
            self._frozen_look = False
        self.get_logger().info('투명망토: 직접 감지·추격 목표 해제, 기존 타깃 상실 정책 유지')

    def _cloak_blocks_source(self, source: str) -> bool:
        """출처 허용 목록과 별개의 효과 정책. 웹캠은 직접 관측 출처(accepted_sources)가 아니라 별도 토픽의 제보다."""
        return (getattr(self, '_cloak_active', False)
                and (source == 'boo_camera' or self._cloak_blocks_webcams))

    def _set_hourglass(self, frozen: bool) -> None:
        """서버 효과의 전환만 적용한다. 취소된 액션의 늦은 성공도 순찰을 진행시키지 않는다."""
        if frozen == self._hourglass_active:
            return
        self._hourglass_active = frozen
        if not frozen:
            self._last_tick = self.get_clock().now()
            self._resume_after_freeze = True
            return
        self._resume_after_freeze = False
        self._frozen_target = self._last_target
        self._frozen_hold = self._hold
        self._frozen_behavior = self._fsm.behavior
        self._frozen_look = self._look_pending or (
            self._gesture.active and self._gesture.name == 'look')
        # abandon invalidates pending goal callbacks as well as cancelling an
        # accepted goal; a late SUCCEEDED cannot advance the patrol while frozen.
        self._nav.abandon()
        self._gesture.cancel()
        self._moving_enabled = False
        self._look_pending = self._shake_pending = False
        self._last_target = self._last_send = None
        self._hold = None
        self.get_logger().info('모래시계: Boo 주행·회전 취소, 행동 시간 동결')

    def _reset_for_new_round(self, new_round_id: str) -> None:
        """round_id가 바뀌었을 때 이전 라운드의 목표·기억을 모두 지우고 처음부터 시작할 준비를 한다.

        콜백과 제어 타이머는 같은 스레드에서 번갈아 돌므로 _tick이 중간 상태를 보지 않는다.
        초기화 뒤 안전 상태 메시지를 새로 받을 때까지(require_safety가 참이면) 이동하지 않는다.
        """
        self.get_logger().info(
            f'라운드 변경 {self._round_id!r} → {new_round_id!r}: 이전 Nav2 목표와 FSM·관측·목표 기록을 초기화한다')
        self._nav.abandon()           # ① 이전 목표 취소 + ② 그 목표의 늦은 결과 무시
        self._gesture.cancel()        # 두리번거림·흔들기도 중단
        self._look_pending = self._shake_pending = False
        self._hourglass_active = self._resume_after_freeze = False
        self._cloak_active = self._cloak_blocks_webcams = False
        self._observations_after_cloak = None
        self._frozen_target = self._frozen_hold = self._frozen_behavior = None
        self._frozen_look = False
        self._fsm.reset()             # ③ 의심 게이지·마지막 관측·순찰 지점 번호 등
        self._obs, self._obs_rx = None, None            # 이전 라운드의 마지막 관측
        self._webcam_obs = {}                           # 이전 라운드에 보관한 웹캠 관측도 버린다(허용 출처 목록은 레벨 기준이라 그대로 둔다)
        self._safety, self._safety_rx = None, None      # ④ 새 안전 상태를 받아야 이동한다
        self._last_target, self._last_send = None, None  # 목표 갱신 기록
        self._last_fail = False
        self._hold = None
        self._standoff_now = self._standoff
        self._cap.reset()                              # 잡힘 누적·쿨다운도 새 라운드에서는 처음부터
        self._cap_hold_wait, self._cap_out_s = None, 0.0
        self._prev_behavior = Behavior.IDLE
        self._round_start = self.get_clock().now()
        self._dash_timer.reset()
        self._dash_goal = None

    def _on_safety(self, msg: SafetyState) -> None:
        """SafetyState를 받아 최신 메시지와 받은 시각을 저장한다."""
        self._safety, self._safety_rx = msg, self.get_clock().now()

    # ---- 초기 위치 ----
    def _pose_ready(self) -> bool:
        """시작 준비 신호를 기다리지 않는 설정이거나, return_home_node가 시작 준비 완료를 알렸으면 참."""
        return self._start_ready or not self._wait_start

    def _on_start_ready(self, msg: Bool) -> None:
        """시작 준비 신호(Bool)가 바뀌면 값을 저장하고 바뀐 사실을 log로 남긴다."""
        if bool(msg.data) != self._start_ready:
            self._start_ready = bool(msg.data)
            self.get_logger().info('시작 준비 완료: 이동을 시작할 수 있다' if self._start_ready
                                   else '시작 준비 신호가 꺼졌다: 이동하지 않고 기다린다')

    def _on_boo_pose(self, msg: PoseStamped) -> None:
        """Boo의 위치(PoseStamped)에서 x, y를 저장하고 받은 시각을 기록한다."""
        self._boo_xy = (msg.pose.position.x, msg.pose.position.y)
        self._boo_xy_rx = self.get_clock().now()

    def _on_pumpkin_pose(self, msg: PoseStamped) -> None:
        """펌킨의 실제 위치(PoseStamped)에서 x, y를 저장하고 받은 시각을 기록한다. 돌진 목표에만 쓴다(펌킨을 '발견'한 것으로 치지 않는다)."""
        self._pumpkin_xy = (msg.pose.position.x, msg.pose.position.y)
        self._pumpkin_xy_rx = self.get_clock().now()

    def _on_amcl(self, msg: PoseWithCovarianceStamped) -> None:
        """AMCL 위치를 저장한다(정지 중 펌킨과의 거리 계산용)."""
        p = msg.pose.pose.position
        self._amcl_xy = (p.x, p.y)

    # ---- 잡힘(피격) ----
    def _on_event(self, msg: GameEvent) -> None:
        """게임 관리 노드가 낸 HIT 이벤트를 확인한다(Boo가 보낸 것이 아니라 게임 관리 노드의 판정이다)."""
        if msg.event_type != GameEvent.HIT or msg.round_id != self._round_id:
            return
        expected = self._cap_hold_wait is not None
        self._cap.confirm_hit()
        self._cap_hold_wait = None
        self.get_logger().info(
            f'[피격 HIT 확인] 하트 {msg.hp}개 남음 ({msg.reason}). '
            + ('Boo 쪽 추정과 일치.' if expected else
               'Boo 쪽 추정은 아직 조건 전이었다(거리·감지 계산이 게임 관리 노드와 다르다. 관측의 distance_m과 두 로봇의 위치를 확인할 것).'))
        if self._shake_rad and self._moving_enabled and not self._cloak_active:
            self._shake_pending = True    # 주행 중이면 정지 거리에서 멈춘 것으로 보고 목표를 취소한 뒤 _gesture_tick이 시작한다
            if self._nav.busy:
                if self._fsm.behavior == Behavior.CHASE and self._last_target is not None:
                    self._hold = self._last_target
                self._nav.cancel()

    # ---- 유효성 ----
    def _age_s(self, rx_time, header_stamp=None) -> float:
        """메시지가 얼마나 오래됐는지[s]. 받은 뒤 경과 시간과, 메시지에 적힌 발행 시각 기준 경과 시간 중 큰 값.

        발행 시각이 비어 있으면(0) 받은 시각만 쓴다. 지연된 메시지를 최신으로 착각하지 않기 위함이다.
        """
        now = self.get_clock().now()
        age = (now - rx_time).nanoseconds / 1e9
        if header_stamp is not None and (header_stamp.sec or header_stamp.nanosec):
            stamp_age = (now - rclpy.time.Time.from_msg(header_stamp)).nanoseconds / 1e9
            age = max(age, stamp_age)
        return age

    def _seen_point(self) -> Optional[Point]:
        """FSM에 넣을 펌킨 위치. Boo 카메라 관측이 유효하면 그것을, 없으면 유효한 웹캠 관측을, 둘 다 없으면 None."""
        direct = self._direct_point()
        self._seen_is_direct = direct is not None
        if direct is not None:
            self._direct_seen_at = self.get_clock().now()
            return direct
        return self._webcam_point()

    def _webcam_point(self) -> Optional[Point]:
        """유효한 웹캠 관측 중 가장 최근 것의 지도 좌표 (x, y), 없으면 None.

        유효 조건은 Boo 카메라와 같다(detected·map_valid, map 프레임, 유한한 좌표, obs_timeout_s 안에 받음, 라운드 시작 이후,
        망토 정책). 웹캠 출처는 webcam_sources로 허용하고, 망토가 cloak_blocks_webcams이면 막는다.
        """
        if not getattr(self, '_webcam_on', False) or not getattr(self, '_webcam', None):
            return None      # 웹캠을 끄거나 아직 받은 것이 없다(__init__을 거치지 않은 최소 객체도 안전)
        best = None
        for source, (obs, rx) in self._webcam.items():
            if not (obs.detected and obs.map_valid) or self._low_confidence(obs) or self._cloak_blocks_source(source):
                continue
            frame = obs.target_position.header.frame_id
            if frame and frame != self._frame:
                continue
            x, y = obs.target_position.point.x, obs.target_position.point.y
            if not (math.isfinite(x) and math.isfinite(y)):
                continue
            if self._age_s(rx, obs.header.stamp) > self._obs_timeout:
                continue
            if obs.header.stamp.sec or obs.header.stamp.nanosec:
                stamp = rclpy.time.Time.from_msg(obs.header.stamp)
                if stamp < self._round_start:
                    continue
                after = getattr(self, '_observations_after_cloak', None)
                if after is not None and (rx <= after or stamp <= after or stamp > self.get_clock().now()):
                    continue
            elif getattr(self, '_observations_after_cloak', None) is not None:
                continue
            if best is None or rx > best[0]:
                best = (rx, (x, y))
        return best[1] if best else None

    def _direct_point(self) -> Optional[Point]:
        """유효한 직접(Boo 카메라) 관측이면 펌킨의 지도 좌표 (x, y), 아니면 None.

        유효 조건: ① detected와 map_valid가 참 ② 허용한 출처(boo_camera) ③ map 프레임
        ④ 좌표가 유한한 수 ⑤ obs_timeout_s 안에 받음. 거리는 조건이 아니다.
        """
        obs = self._obs
        if obs is None or not (obs.detected and obs.map_valid):
            return None
        if obs.source not in self._sources or self._low_confidence(obs):
            return None
        if self._cloak_blocks_source(obs.source):
            return None
        frame = obs.target_position.header.frame_id
        if frame and frame != self._frame:
            return None
        x, y = obs.target_position.point.x, obs.target_position.point.y
        if not (math.isfinite(x) and math.isfinite(y)):
            return None
        if self._age_s(self._obs_rx, obs.header.stamp) > self._obs_timeout:
            return None
        after = getattr(self, '_observations_after_cloak', None)
        if after is not None:
            # Unstamped, queued, or future-dated frames cannot re-arm detection.
            stamp = rclpy.time.Time.from_msg(obs.header.stamp)
            target_stamp = rclpy.time.Time.from_msg(obs.target_position.header.stamp)
            now = self.get_clock().now()
            if (self._obs_rx <= after or stamp <= after
                    or target_stamp <= after or stamp > now or target_stamp > now):
                return None
        if obs.header.stamp.sec or obs.header.stamp.nanosec:
            # 라운드가 시작되기 전에 만들어진 관측(지연돼 늦게 도착한 것)은 새 라운드에 쓰지 않는다
            if rclpy.time.Time.from_msg(obs.header.stamp) < self._round_start:
                return None
        return (x, y)

    def _game_running(self) -> bool:
        """게임이 진행 중(RUNNING)이고 상태 메시지가 만료되지 않았으면 True. 설정으로 확인을 끌 수 있다."""
        if not self._need_game:
            return True
        if self._game is None or self._age_s(self._game_rx) > self._game_timeout:
            return False
        return self._game.phase == GameState.RUNNING

    def _motion_allowed(self) -> bool:
        """안전 감독이 이동을 허용했고 그 허가가 유효 시간(valid_for_s) 안이면 True. 설정으로 확인을 끌 수 있다."""
        if not self._need_safety:
            return True
        msg = self._safety
        if msg is None or not msg.motion_allowed:
            return False
        return self._age_s(self._safety_rx, msg.header.stamp) <= msg.valid_for_s

    # ---- 주기 처리 ----
    def _tick(self) -> None:
        """제어 주기마다 한 번 불리는 중심 함수. 클래스 설명의 순서대로 처리한다."""
        now = self.get_clock().now()
        dt = (now - self._last_tick).nanoseconds / 1e9
        self._last_tick = now
        if self._hourglass_active:
            # Keep receiving observations, but do not advance patrol/search,
            # suspicion, capture-monitor or gesture timers during the effect.
            # The authoritative effect also stays frozen during user PAUSED.
            self._moving_enabled = False
            self._publish_state(False)
            return
        # 게임이 진행 중이고 이동이 허용될 때만 움직인다. 아니면 진행 중인 이동을 취소하고 FSM을 IDLE로 둔다.
        enabled = self._game_running() and self._motion_allowed() and self._pose_ready()
        if self._game_running() and self._motion_allowed() and not self._pose_ready():
            warned = getattr(self, '_start_warn_at', None)     # 속성이 없는 최소 객체(시험)에서도 안전하게 읽는다
            if warned is None or (now - warned).nanoseconds / 1e9 >= 15.0:
                self._start_warn_at = now
                self.get_logger().warn('게임이 진행 중이지만 시작 준비 신호(start_ready)를 못 받아 이동하지 않는다. return_home_node 로그의 '
                                       '"시작 절차" 줄을 확인할 것(FAILED이면 RViz 2D Pose Estimate로 위치를 잡고 start_override 서비스 호출)')
        self._moving_enabled = enabled
        self._fsm.set_enabled(enabled)
        if not enabled:
            self._cancel_goal(reason='이동 금지')
            self._shake_pending = False
            if self._gesture.active:
                self._gesture.cancel()
                self.get_logger().info('제자리 동작 중단: 이동 금지 또는 게임 중단')
        seen = self._seen_point() if enabled else None
        if enabled:
            self._obs_report(now)

        cmd = self._fsm.step(dt, seen)
        if (self._resume_after_freeze and enabled
                and self._fsm.behavior == self._frozen_behavior):
            # A chase already held at standoff must keep that hold. A genuinely
            # moved target is still released by the existing _maybe_send rule.
            self._hold = self._frozen_hold
        if cmd.kind == CmdKind.STOP:
            self._cancel_goal(reason=cmd.reason)
        elif cmd.kind == CmdKind.GOTO and cmd.target is not None:
            self._maybe_send(cmd.target)
        elif cmd.kind == CmdKind.LOOK:
            self._start_look()
        elif cmd.kind == CmdKind.SPIN:
            self._start_patrol_spin()
        if self._resume_after_freeze:
            # SEARCH and a briefly unseen CHASE can return NONE while retaining
            # a target. Restore only that interrupted action, never a stopped
            # phase or a different behavior selected by a fresh observation.
            if enabled and cmd.kind == CmdKind.NONE and self._fsm.behavior == self._frozen_behavior:
                if self._frozen_look and self._fsm.behavior == Behavior.SEARCH:
                    self._start_look()
                elif self._frozen_target is not None:
                    self._maybe_send(self._frozen_target)
            self._resume_after_freeze = False
            self._frozen_target = self._frozen_hold = self._frozen_behavior = None
            self._frozen_look = False
        self._dash_tick(dt, enabled)
        self._gesture_tick()
        if self._fsm.behavior != Behavior.CHASE:
            self._standoff_now = self._standoff      # 추격이 아니면 정지 거리를 원래대로
            self._cap_out_s = 0.0
        self._check_standoff()
        self._capture_tick(dt, seen if getattr(self, '_seen_is_direct', False) else None)   # 웹캠 관측은 거리가 없어 잡힘 감시에 쓰지 않는다
        self._speed_tick(now)

        if self._fsm.behavior != self._prev_behavior:
            self.get_logger().info(
                f'상태 {self._prev_behavior.name} → {self._fsm.behavior.name}: {self._fsm.reason}')
            self._prev_behavior = self._fsm.behavior
        self._publish_state(seen is not None)

    def _start_look(self) -> None:
        """수색 지점에서 두리번거리기를 시작한다. 할 수 없으면(서버 없음 등) 바로 끝난 것으로 FSM에 알려 수색이 멈추지 않게 한다."""
        if self._nav.busy:
            self._look_pending = True    # 정지 거리에서 멈추려고 취소한 주행 목표가 아직 끝나지 않았다: 끝나면 시작한다
            return
        self._look_pending = False
        if self._gesture.active or not self._gesture.start('look', self._look_rad):
            self.get_logger().warn('두리번거림을 시작하지 못했다(다른 동작 중이거나 spin 서버가 없음) → 건너뛴다')
            self._fsm.on_look_done()
            return
        self.get_logger().info('수색 지점에서 두리번거림 시작')

    def _dash_tick(self, dt: float, enabled: bool) -> None:
        """돌진 주기를 세고, 때가 되면 펌킨의 그때 위치로 돌진을 시작하며, 돌진 목표를 Nav2에 보낼 때까지 매 주기 시도한다."""
        timer = getattr(self, '_dash_timer', None)
        if timer is None:
            return       # __init__을 거치지 않은 최소 객체(시험)
        if self._dash_goal is not None and not self._fsm.dash_active:
            self._dash_goal = None           # 돌진이 끝났다(도착·순찰 복귀·펌킨 발견으로 추격)
        timer.tick(dt, enabled)
        if enabled and timer.due():
            self._try_dash()
        if self._dash_goal is not None and self._last_target != self._dash_goal:
            self._maybe_send(self._dash_goal)

    def _try_dash(self) -> None:
        """돌진을 시도한다. 이미 의심·추격 중이면 하지 않고(주기를 처음부터 센다), 펌킨 위치가 낡았으면 잠시 뒤 다시 시도한다."""
        if not self._fsm.can_dash():
            self._dash_timer.reset()
            return
        now = self.get_clock().now()
        if (self._pumpkin_xy is None or self._pumpkin_xy_rx is None
                or (now - self._pumpkin_xy_rx).nanoseconds / 1e9 > self._dash_pose_age):
            self.get_logger().warn(f'돌진 시각이지만 /tob/pumpkin/pose가 {self._dash_pose_age:.1f} s 안에 오지 않았다: {self._dash_retry:.0f} s 뒤 다시 시도한다')
            self._dash_timer.retry_in(self._dash_retry)
            return
        if self._shake_pending:
            self._dash_timer.retry_in(1.0)   # 피격 흔들기가 끝난 뒤에 한다
            return
        target = self._pumpkin_xy
        if self._gesture.active:
            self._gesture.cancel()           # 순찰 지점 한 바퀴 돌기·두리번거림 중이면 멈추고 돌진한다
        self._look_pending = self._spin_pending = False
        self._fsm.start_dash(target)
        self._dash_goal = target
        self._last_target, self._last_send, self._hold = None, None, None
        self._dash_timer.reset()
        self.get_logger().info(f'돌진: 펌킨의 지금 위치 ({target[0]:.2f}, {target[1]:.2f})로 Nav2 이동(속도는 레벨 속도 그대로)')

    def _speed_tick(self, now) -> None:
        """레벨이 정한 속도를 Nav2에 낸다(controller_server·velocity_smoother 파라미터). 응답을 받을 때까지 2초마다 다시 시도하고,
        실패해도 노드는 멈추지 않는다. 웹캠 메시지를 버린 횟수도 5초마다 알린다."""
        if not hasattr(self, '_speed_enabled'):
            return       # __init__을 거치지 않은 최소 객체(시험)에서는 하지 않는다
        dropped = getattr(self, '_webcam_dropped', 0)
        if dropped and (self._webcam_report_at is None or (now - self._webcam_report_at).nanoseconds / 1e9 >= 5.0):
            self._webcam_report_at = now
            self.get_logger().info(f'[웹캠] Boo 카메라가 펌킨을 보는 동안 웹캠 메시지 {dropped}개를 버렸다(Boo 카메라 우선)')
            self._webcam_dropped = 0
        want = self._speed_want
        if not self._speed_enabled or want is None or want == self._speed_applied:
            return
        if self._speed_applied is None and abs(want - self._base_speed) < 1e-6:
            self._speed_applied = want     # nav2.yaml의 기본 속도와 같으면 따로 내지 않는다
            return
        if self._speed_try_at is not None and (now - self._speed_try_at).nanoseconds / 1e9 < 2.0:
            return
        self._speed_try_at = now
        self._send_speed(want)

    def _send_speed(self, mps: float) -> None:
        """controller_server와 velocity_smoother에 속도 파라미터를 낸다. 둘 다 성공 응답을 받으면 적용된 것으로 기록한다."""
        try:
            from rclpy.parameter import Parameter
            from rclpy.parameter_client import AsyncParameterClient
            ns = self.get_namespace().rstrip('/')
            if not hasattr(self, '_param_clients'):
                self._param_clients = {
                    'controller_server': AsyncParameterClient(self, f'{ns}/controller_server'),
                    'velocity_smoother': AsyncParameterClient(self, f'{ns}/velocity_smoother')}
            jobs = {
                'controller_server': [Parameter('FollowPath.max_vel_x', Parameter.Type.DOUBLE, mps).to_parameter_msg(),
                                      Parameter('FollowPath.max_speed_xy', Parameter.Type.DOUBLE, mps).to_parameter_msg()],
                'velocity_smoother': [Parameter('max_velocity', Parameter.Type.DOUBLE_ARRAY, [mps, 0.0, 1.0]).to_parameter_msg(),
                                      Parameter('min_velocity', Parameter.Type.DOUBLE_ARRAY, [-mps, 0.0, -1.0]).to_parameter_msg()]}
            results = {}
            for name, client in self._param_clients.items():
                if not client.services_are_ready():
                    self.get_logger().warn(f'속도 설정: {name}의 파라미터 서비스가 아직 준비되지 않았다. 2초 뒤 다시 시도한다')
                    return
            for name, client in self._param_clients.items():
                fut = client.set_parameters(jobs[name])
                fut.add_done_callback(lambda f, n=name: self._on_speed_result(n, mps, f, results))
        except Exception as exc:    # 속도 설정 실패가 Boo의 순찰·추격을 멈추면 안 된다
            self.get_logger().warn(f'속도 설정 실패({exc}). 2초 뒤 다시 시도한다')

    def _on_speed_result(self, name: str, mps: float, fut, results: dict) -> None:
        """속도 파라미터 설정 응답. 두 노드가 모두 성공하면 적용된 속도로 기록한다."""
        try:
            ok = all(r.successful for r in fut.result().results)
            reasons = [r.reason for r in fut.result().results if not r.successful]
        except Exception as exc:
            ok, reasons = False, [str(exc)]
        results[name] = ok
        if not ok:
            self.get_logger().warn(f'속도 설정 거부: {name}: {reasons}')
        if len(results) == 2 and all(results.values()):
            self._speed_applied = mps
            self.get_logger().info(f'Boo 속도 {mps:.2f} m/s를 Nav2(controller_server·velocity_smoother)에 적용했다')

    def _start_patrol_spin(self) -> None:
        """순찰 지점에서 한 바퀴 돌기를 시작한다. 할 수 없으면(서버 없음 등) 바로 끝난 것으로 FSM에 알려 순찰이 멈추지 않게 한다."""
        if self._nav.busy:
            self._spin_pending = True    # 도착 직후 주행 목표가 아직 끝나지 않았다: 끝나면 시작한다
            return
        self._spin_pending = False
        if self._gesture.active or not self._gesture.start('patrol_spin', self._spin_rad):
            self.get_logger().warn('순찰 지점 한 바퀴 돌기를 시작하지 못했다(다른 동작 중이거나 spin 서버가 없음) → 건너뛴다')
            self._fsm.on_patrol_spin_done()
            return
        self.get_logger().info('순찰 지점에서 한 바퀴 돈다')

    def _gesture_tick(self) -> None:
        """제자리 동작의 시작 시점과 중단 조건을 주기마다 확인한다."""
        if self._fsm.behavior != Behavior.SEARCH:
            self._look_pending = False
        if self._gesture.active and self._gesture.name == 'look' and self._fsm.behavior != Behavior.SEARCH:
            self._look_pending = False
            self._gesture.cancel()    # 수색을 벗어났다(펌킨을 다시 봤다 등): 두리번거림을 멈추고 주행을 이어간다
            self.get_logger().info('두리번거림 중단: 수색 상태가 끝났다')
        # 취소한 주행 목표가 끝난 바로 그 주기에는 회전을 시작하지 않고 한 주기 쉰다(BooState.goal_active가 거짓으로 나간 뒤 시작)
        if self._fsm.behavior != Behavior.PATROL:
            self._spin_pending = False
            if self._gesture.active and self._gesture.name == 'patrol_spin':
                self._gesture.cancel()    # 순찰을 벗어났다(펌킨을 봤다 등): 한 바퀴 돌기를 멈춘다
                self.get_logger().info('순찰 지점 한 바퀴 돌기 중단: 순찰 상태가 끝났다')
        self._nav_idle_ticks = 0 if self._nav.busy else self._nav_idle_ticks + 1
        if self._look_pending and self._nav_idle_ticks >= 2:
            self._start_look()
        if getattr(self, '_spin_pending', False) and self._nav_idle_ticks >= 2:
            self._start_patrol_spin()
        if not self._shake_pending or self._nav.busy:
            return
        self._shake_pending = False
        if self._gesture.active and self._gesture.name == 'look':
            self._gesture.cancel()
            self._fsm.on_look_done()
        if self._gesture.active or not self._gesture.start('shake', self._shake_rad):
            self.get_logger().warn('피격 흔들기를 시작하지 못했다(다른 동작 중이거나 spin 서버가 없음) → 건너뛴다')
            return
        self.get_logger().info('피격: 몸을 좌우로 흔든다(쿨다운은 게임 관리 노드 규칙대로 흐른다)')

    def _on_gesture_done(self, name: str, ok: bool) -> None:
        """제자리 동작이 끝났을 때 불린다. 두리번거림이면 FSM에 알려 수색을 마무리하게 한다."""
        self.get_logger().info(f'제자리 동작 끝: {name} ({"성공" if ok else "중단됨(충돌 위험 등)"})')
        if name == 'look':
            self._fsm.on_look_done()
        elif name == 'patrol_spin':
            self._fsm.on_patrol_spin_done()

    def _maybe_send(self, target: Point) -> None:
        """목표를 Nav2에 보낼지 판단하고 보낸다. 같은 목표를 매 주기 보내지 않도록 거른다.

        보내지 않는 경우: ① 서버가 아직 준비 안 됨 ② 정지 거리 안에서 멈춘 목표와 거의 같음
        ③ 마지막 전송 후 goal_min_interval_s가 안 지남 ④ 목표가 goal_update_dist_m 이상 안 움직였고 재시도도 아님.
        """
        if self._gesture.active or self._shake_pending:
            return   # 제자리 동작과 주행은 같은 속도 명령을 쓰므로 동시에 하지 않는다
        if not self._nav.server_ready():
            return   # 서버가 준비되지 않은 상태를 이동 가능으로 취급하지 않는다(실패로도 세지 않는다)
        now = self.get_clock().now()
        # 이미 정지 거리 안이면 새 목표를 보내지 않는다(보내면 Nav2 첫 피드백까지 최대 0.2 m를 더 밀고 들어간다)
        if self._inside_standoff(target):
            self._hold = target
            if self._fsm.behavior == Behavior.SEARCH:
                self._hold = None
                self._fsm.on_nav_result(success=True)   # 수색 지점 앞에 이미 와 있으므로 도착으로 본다
            return
        # 목표가 충분히 움직였는지(처음 보내는 것도 포함)
        moved = self._last_target is None or _dist(target, self._last_target) >= self._update_dist
        if self._hold is not None:
            # 정지 거리 안이라 멈춘 상태. 펌킨이 다시 멀어져 목표가 움직여야 이동을 재개한다.
            if _dist(target, self._hold) < self._update_dist:
                if self._fsm.behavior == Behavior.SEARCH:
                    # 정지 거리 안에서 멈춘 자리가 곧 수색 지점이므로 도착으로 본다
                    self._hold = None
                    self._fsm.on_nav_result(success=True)
                return
            self._hold = None
        interval_ok = (self._last_send is None or
                       (now - self._last_send).nanoseconds / 1e9 >= self._min_interval)
        retry = self._last_fail and not self._nav.busy   # 직전 목표가 실패로 끝났으면 같은 목표여도 다시 보낸다
        if not interval_ok or not (moved or retry):
            return
        self._last_fail = False
        self._last_target = target
        self._last_send = now
        self._nav.send_goal(target[0], target[1], self._goal_yaw(target))

    def _goal_yaw(self, target: Point) -> float:
        """현재 위치(Nav2 feedback)에서 목표를 바라보는 방향. 위치를 모르면 0."""
        pose = self._nav.current_pose
        if pose is None:
            return 0.0
        return math.atan2(target[1] - pose.pose.position.y, target[0] - pose.pose.position.x)

    def _own_xy(self) -> Optional[Point]:
        """Boo의 현재 지도 위치. 우선순위: ① /tob/boo/pose(1초 안에 받은 것, 게임 규칙의 거리와 같은 출처)
        ② 주행 중이면 Nav2 피드백 ③ 마지막 AMCL 위치(AMCL은 0.25 m쯤 움직여야 갱신되므로 가장 낡을 수 있다)."""
        if self._boo_xy is not None and self._boo_xy_rx is not None \
                and (self.get_clock().now() - self._boo_xy_rx).nanoseconds / 1e9 <= 1.0:
            return self._boo_xy
        pose = self._nav.current_pose if self._nav.busy else None
        if pose is not None:
            return (pose.pose.position.x, pose.pose.position.y)
        return self._amcl_xy

    def _stop_dist(self) -> float:
        """지금 상태(추격/수색)에서 목표 중심까지 이 거리 안으로는 들어가지 않는다."""
        return self._search_standoff if self._fsm.behavior == Behavior.SEARCH else self._standoff_now

    def _inside_standoff(self, target: Point) -> bool:
        """Boo가 이미 목표(펌킨 중심) 정지 거리 안에 있는가. 위치를 모르면 아니라고 본다."""
        if self._fsm.behavior not in (Behavior.CHASE, Behavior.SEARCH):
            return False   # 순찰 등의 목표는 펌킨과 무관하다
        own = self._own_xy()
        return own is not None and _dist(own, target) <= self._stop_dist()

    def _check_standoff(self) -> None:
        """추격·수색 중 정지 거리 안이면 목표를 취소하고 그 자리에서 기다린다.

        거리는 Nav2의 경로상 남은 거리와 직선거리 중 작은 값이다(경로는 돌아가면 직선보다 길어 늦게 멈춘다).
        주행 중에는 멈추라는 판단이 전달·감속되는 동안 가는 거리를 chase_brake_margin_m로 미리 뺀다
        (목표를 보낸 직후에는 속도가 안 붙었으므로 chase_brake_ramp_s에 걸쳐 서서히 적용한다).
        """
        if (self._fsm.behavior not in (Behavior.CHASE, Behavior.SEARCH) or not self._nav.busy
                or self._last_target is None):
            return
        dists = [d for d in (self._nav.remaining_m,
                             _dist(self._own_xy(), self._last_target) if self._own_xy() is not None else None)
                 if d is not None]
        if not dists:
            return
        age = (self.get_clock().now() - self._last_send).nanoseconds / 1e9 if self._last_send is not None else 0.0
        margin = self._brake_margin * min(1.0, max(0.0, age) / self._brake_ramp)
        if min(dists) <= self._stop_dist() + margin:
            self._nav.cancel()
            if self._fsm.behavior == Behavior.SEARCH:
                # 수색은 FSM이 목표를 한 번만 내므로, 수색 지점 앞에 섰으면 도착으로 알려 두리번거림으로 넘어가게 한다
                self._last_target = None
                self._fsm.on_nav_result(success=True)
            else:
                self._hold = self._last_target

    def _target_distance(self, seen: Point) -> Optional[float]:
        """게임 관리 노드가 쓰는 값과 같은 관측의 distance_m을 우선 쓴다. 비어 있으면(0 이하) AMCL 위치로 직접 잰다."""
        obs = self._obs
        if obs is not None and math.isfinite(obs.distance_m) and obs.distance_m > 0.0:
            return float(obs.distance_m)
        if self._amcl_xy is None:
            return None
        return _dist(seen, self._amcl_xy)

    def _capture_tick(self, dt: float, seen: Optional[Point]) -> None:
        """잡힘 규칙을 Boo 쪽에서 세고(로그), 정지했는데 잡힘 거리 밖이면 정지 거리를 줄여 한 번 더 접근한다."""
        if not self._cap_enabled:
            return
        now = self.get_clock().now()
        dist = self._target_distance(seen) if seen is not None else None
        st = self._cap.update(dt, seen is not None, dist)
        chase = self._fsm.behavior == Behavior.CHASE
        rule = self._cap.rule
        if st.satisfied:
            self._cap_hold_wait = now
            self.get_logger().info(
                f'[잡힘 조건 충족] {st.reason}. 게임 관리 노드의 HIT 이벤트를 기다린다(쿨다운 {rule.cooldown_s:.1f} s)')
        elif self._cap_hold_wait is not None and (now - self._cap_hold_wait).nanoseconds / 1e9 > self._hit_grace:
            self._cap_hold_wait = None
            self.get_logger().warn(
                f'[HIT 없음] Boo 쪽 계산으로는 잡힘 조건을 채웠는데 {self._hit_grace:.1f} s 안에 게임 관리 노드의 HIT가 오지 않았다. '
                '확인할 것: ① 게임이 RUNNING인지 ② 관측의 map_valid·distance_m·header.frame_id·출처가 매니저 허용 설정과 맞는지 '
                '③ 두 로봇 위치(/tob/boo/pose, /tob/pumpkin/pose)가 같은 좌표계(같은 지도)인지 ④ 게임 관리 노드 로그')
        if chase and (self._cap_last_report is None
                      or (now - self._cap_last_report).nanoseconds / 1e9 >= self._report_s):
            self._cap_last_report = now
            where = '정지 중' if self._hold is not None else '이동 중'
            self.get_logger().info(f'[잡힘 감시] {where}: {st.reason}')
        # 접근 보정: 멈춰 있는데 잡힘 거리 밖이면, 그 상태가 길어질 때 정지 거리를 줄여 한 번 더 다가간다.
        # 최소 거리 보호: Boo 자신의 위치(AMCL)로 이미 chase_min_standoff_m 근처면 게임 쪽 거리가 멀다고 해도 더 가지 않는다
        # (그보다 가까우면 호박 바구니가 안 보이고, 목표를 다시 보낼 때마다 정지 반응 지연만큼 더 밀려 한계를 넘는다)
        own = _dist(seen, self._amcl_xy) if (seen is not None and self._amcl_xy is not None) else None
        can_creep = own is not None and own > self._min_standoff + 0.005
        stopped_out = (chase and self._hold is not None and seen is not None and can_creep
                       and dist is not None and dist > rule.distance_m)
        self._cap_out_s = self._cap_out_s + dt if stopped_out else 0.0
        if stopped_out and self._cap_out_s >= self._creep_after and self._standoff_now > self._min_standoff:
            old = self._standoff_now
            self._standoff_now = max(self._min_standoff, self._standoff_now - self._creep_step)
            self._cap_out_s = 0.0
            self._hold, self._last_target = None, None   # 같은 목표를 새 정지 거리로 다시 보내게 한다
            self.get_logger().info(
                f'[접근 보정] 정지했지만 거리 {dist:.2f} m가 잡힘 기준 {rule.distance_m:.2f} m 밖이다. '
                f'정지 거리 {old:.2f} → {self._standoff_now:.2f} m (최소 {self._min_standoff:.2f} m)로 한 번 더 접근한다')

    def _cancel_goal(self, reason: str) -> None:
        """진행 중인 Nav2 목표를 취소하고, 목표 기억(마지막 목표·정지 목표)을 지운다."""
        if self._nav.busy:
            self.get_logger().info(f'Nav2 목표 취소: {reason}')
            self._nav.cancel()
        self._last_target = None
        self._hold = None

    def _on_nav_result(self, token: int, state: Nav2State) -> None:
        """Nav2 목표가 끝났을 때 불린다. 성공·취소·실패를 구분해 FSM에 알린다(실패는 도착이 아니다)."""
        self.get_logger().info(f'Nav2 목표 {token} 결과: {state.value}')
        if state == Nav2State.SUCCEEDED:
            self._last_fail = False
            self._fsm.on_nav_result(success=True)
        elif state == Nav2State.CANCELED:
            self._fsm.on_nav_result(success=False, canceled=True)
        else:
            self._last_fail = True
            self._fsm.on_nav_result(success=False)

    # ---- 발행 ----
    def _publish_state(self, visible: bool) -> None:
        """현재 행동·의심 게이지·마지막으로 본 위치·사유를 /tob/boo/state로 발행한다. visible은 이번 주기에 보였는지."""
        msg = BooState()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.header.frame_id = self._frame
        if self._game is not None:
            msg.round_id = self._game.round_id
        msg.behavior = int(self._fsm.behavior)
        msg.target_visible = visible
        msg.suspicion = float(self._fsm.suspicion)
        msg.goal_active = self._nav.busy
        seen: Optional[Tuple[float, float]] = self._fsm.last_seen
        msg.last_seen_valid = seen is not None
        if seen is not None:
            point = PointStamped()
            point.header.frame_id = self._frame
            if self._obs is not None:
                point.header.stamp = self._obs.header.stamp
            point.point.x, point.point.y = seen
            msg.last_seen_target = point
        msg.reason = '모래시계 효과로 정지' if self._hourglass_active else self._fsm.reason
        self._state_pub.publish(msg)


def main(args=None) -> None:
    """node를 만들어 spin하고, 종료할 때 node를 정리한 뒤 rclpy를 shutdown한다."""
    rclpy.init(args=args)
    node = BooControllerNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
