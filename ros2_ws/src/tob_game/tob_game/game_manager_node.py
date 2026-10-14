"""공통 레벨 게임의 명령, 입력 검사, ROS 시간과 최종 결과를 관리한다."""

from dataclasses import dataclass
import math
import os
from pathlib import Path
import time
from uuid import uuid4

from ament_index_python.packages import get_package_prefix, get_package_share_directory
from geometry_msgs.msg import PoseStamped
from rcl_interfaces.msg import ParameterDescriptor
import rclpy
from rclpy.clock import Clock, ClockType
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, HistoryPolicy, QoSProfile, ReliabilityPolicy
from rclpy.utilities import get_rmw_implementation_identifier
from tob_game.capture_diagnostics import connection_report
from tob_game.interactions import can_use_item, holds_item, timer_elapsed, use_item
from tob_game.level_loader import config_path, LevelConfigError, load_requested_level
from tob_game.round_logger import RoundLogger
from tob_game.rules import break_capture, evaluate, exit_enabled, Observation, RoundState
from tob_interfaces.msg import GameEvent, GameState, SafetyState, TargetObservation
from tob_interfaces.srv import GameCommand


PHASE_NAMES = {GameState.READY: 'READY', GameState.RUNNING: 'RUNNING',
               GameState.PAUSED: 'PAUSED', GameState.CLEARED: 'CLEARED',
               GameState.FAILED: 'FAILED'}


def stamp_ns(stamp):
    """원본 ROS 시각을 정수 나노초로 읽는다."""
    return stamp.sec * 1_000_000_000 + stamp.nanosec


@dataclass
class Sample:
    """원본 메시지와 별도의 단조 수신 시각."""

    message: object
    received_s: float


def state_qos(depth=1):
    """인터페이스 문서의 상태·이벤트 QoS를 만든다."""
    return QoSProfile(depth=depth, reliability=ReliabilityPolicy.RELIABLE,
                      durability=DurabilityPolicy.VOLATILE,
                      history=HistoryPolicy.KEEP_LAST)


class GameManagerNode(Node):
    """이동 제어 없이 게임 상태와 사건만 발행하는 노드."""

    def __init__(self, **kwargs):
        """운영 설정과 ROS 연결을 준비한다. 레벨 검증은 START에서 수행한다."""
        super().__init__('game_manager', **kwargs)
        share = Path(get_package_share_directory('tob_game'))
        self._config_file = share / 'config' / 'game_manager.yaml'
        override = os.environ.get('TOB_LEVEL_PATH')
        defaults = {
            'level_path': override if override is not None else 'levels/level1.yaml',
            'result_log_path': '~/.local/state/tob_game/rounds.jsonl',
            'tick_period_s': 0.05,
            'state_period_s': 0.1,
            'pose_timeout_s': 0.5,
            'observation_timeout_s': 0.5,
            'receive_timeout_s': 0.5,
            'future_tolerance_s': 0.05,
            'observation_position_skew_s': 0.2,
            'safety_max_valid_for_s': 1.0,
            'max_clock_step_s': 1.0,
            'observation_sources': ['boo_camera'],
            'observation_frame_ids': ['oakd_rgb_camera_optical_frame'],
        }
        self.settings = {}
        for name, default in defaults.items():
            value = self.declare_parameter(
                name, default, ParameterDescriptor(read_only=True)).value
            if isinstance(default, float):
                if not math.isfinite(value) or value <= 0:
                    raise ValueError(f'ROS 파라미터 {name}: 유한한 양수가 필요합니다')
            elif isinstance(default, list):
                if not value or any(not isinstance(v, str) or not v.strip() for v in value):
                    raise ValueError(f'ROS 파라미터 {name}: 빈 항목 없는 문자열 목록이 필요합니다')
            elif not value.strip():
                raise ValueError(f'ROS 파라미터 {name}: 빈 경로는 사용할 수 없습니다')
            self.settings[name] = value
        if (self.settings['level_path'] == override
                and not Path(override).expanduser().is_absolute()):
            raise ValueError('TOB_LEVEL_PATH: 절대 공통 레벨 경로가 필요합니다')
        self.settings['level_path'] = str(config_path(
            self.settings['level_path'], self._config_file))
        self.get_logger().info(f"공통 레벨 경로: {self.settings['level_path']}")
        if self.settings['tick_period_s'] > self.settings['max_clock_step_s']:
            raise ValueError('tick_period_s는 max_clock_step_s 이하여야 합니다')
        self._round_logger = RoundLogger(
            self.settings['result_log_path'], (get_package_prefix('tob_game'), share))
        self.phase = GameState.READY
        self.round_id = ''
        self.level = None
        self.round = RoundState(hp=0)
        self._active_ns = 0
        self._last_game_ns = self._ros_ns()
        self._clock_seen_ns = self._last_game_ns
        self._samples = {}
        self._watermarks = {}
        self._init_capture_diagnostics()
        self._observation_after_ns = self._last_game_ns
        self._resume_received_s = self._steady_s()
        self._finished = False
        self._state_pub = self.create_publisher(GameState, '/tob/game/state', state_qos())
        self._event_pub = self.create_publisher(GameEvent, '/tob/game/event', state_qos(10))
        for robot in ('pumpkin', 'boo'):
            self.create_subscription(
                PoseStamped, f'/tob/{robot}/pose',
                lambda msg, key=f'{robot}_pose': self._receive(key, msg), state_qos())
            self.create_subscription(
                SafetyState, f'/tob/{robot}/safety',
                lambda msg, key=f'{robot}_safety': self._receive(key, msg), state_qos())
        self._observation_sub = self.create_subscription(
            TargetObservation, '/tob/target/observation',
            lambda msg: self._receive('observation', msg), state_qos())
        self.create_service(GameCommand, '/tob/game/command', self._command)
        # /clock이 멈춰도 상태 발행과 수신 중단 검사를 계속한다.
        self._steady_clock = Clock(clock_type=ClockType.STEADY_TIME)
        self.create_timer(self.settings['tick_period_s'], self._tick, clock=self._steady_clock)
        self.create_timer(self.settings['state_period_s'], self._publish_state,
                          clock=self._steady_clock)
        self._publish_state()
        self.get_logger().info('게임 관리자 준비: 운영 시간 설정은 실측 전 초기값입니다')
        self.get_logger().info(
            f'[게임 진단 설정] code={Path(__file__).resolve()} '
            f'package_share={share} default_config={self._config_file} '
            f'node={self.get_fully_qualified_name()} pid={os.getpid()} '
            f'use_sim_time={self.get_parameter("use_sim_time").value} '
            f'RMW={get_rmw_implementation_identifier()} '
            f'ROS_DOMAIN_ID={os.environ.get("ROS_DOMAIN_ID", "0")} '
            f'ROS_DISCOVERY_SERVER={os.environ.get("ROS_DISCOVERY_SERVER", "미지정")!r} '
            f'effective_parameters={self.settings}')

    def _ros_ns(self):
        return self.get_clock().now().nanoseconds

    def _steady_s(self):
        return time.monotonic()

    def _check_clock(self, now):
        delta = (now - self._clock_seen_ns) / 1e9
        if delta != 0:
            self._clock_progress_s = self._steady_s()
        self._clock_seen_ns = now
        if delta < 0 or delta > self.settings['max_clock_step_s']:
            # 비정상 구간은 누적하지 않고 새 시간축에서 새 입력을 기다린다.
            self._last_game_ns = now
            self._samples.clear()
            self._watermarks.clear()
            self._observation_after_ns = now
            self._break_capture(f'ROS 시계 불연속 delta={delta:.3f}s', self._steady_s())
            self.round.observation_floor = 0
            self.round.awaiting_observation = False
            self.get_logger().warning(
                f'[게임 시계] ROS 시계 불연속 delta={delta:.3f}s '
                f"(허용 0~{self.settings['max_clock_step_s']:.3f}s): "
                '해당 구간 제외, 입력과 잡힘 누적 초기화')

    def _fresh_stamp(self, stamp, now, timeout):
        original = stamp_ns(stamp)
        age = (now - original) / 1e9
        return (original > 0 and 0 <= stamp.nanosec < 1_000_000_000
                and -self.settings['future_tolerance_s'] <= age <= timeout)

    def _fresh_sample(self, sample, now, received, timeout):
        return (sample is not None
                and 0 <= received - sample.received_s <= self.settings['receive_timeout_s']
                and self._fresh_stamp(sample.message.header.stamp, now, timeout))

    def _pose(self, robot, level, now, received):
        sample = self._samples.get(f'{robot}_pose')
        if not self._fresh_sample(sample, now, received, self.settings['pose_timeout_s']):
            return None
        msg = sample.message
        p = msg.pose.position
        if (not msg.header.frame_id or msg.header.frame_id != level['frame_id']
                or not all(math.isfinite(v) for v in (p.x, p.y, p.z))):
            return None
        return p.x, p.y

    def _safety_error(self, robot, now, received):
        sample = self._samples.get(f'{robot}_safety')
        if sample is None:
            return f'{robot}: 안전 상태를 받지 못했습니다'
        msg = sample.message
        if msg.robot_id != robot:
            return (f'{robot}: SafetyState.robot_id={msg.robot_id!r} '
                    f'(필요={robot!r})가 일치하지 않습니다')
        if (not math.isfinite(msg.valid_for_s)
                or not 0 < msg.valid_for_s <= self.settings['safety_max_valid_for_s']):
            return (f'{robot}: valid_for_s={msg.valid_for_s!r}가 유한한 양수 또는 '
                    f"허용 상한={self.settings['safety_max_valid_for_s']:.3f}s 조건 위반")
        if not self._fresh_sample(sample, now, received, msg.valid_for_s):
            return (f'{robot}: 안전 상태의 원본 시각 또는 수신 시간이 만료되었습니다 '
                    f'(header_age={(now - stamp_ns(msg.header.stamp)) / 1e9:.3f}s, '
                    f'receive_age={received - sample.received_s:.3f}s, '
                    f'valid_for_s={msg.valid_for_s:.3f}s)')
        if received - sample.received_s > msg.valid_for_s:
            return (f'{robot}: 안전 허가 수신 유효기간이 만료되었습니다 '
                    f'(receive_age={received - sample.received_s:.3f}s, '
                    f'valid_for_s={msg.valid_for_s:.3f}s)')
        if not msg.motion_allowed:
            return f'{robot}: 이동이 허용되지 않았습니다 ({msg.reason})'
        return ''

    def _init_capture_diagnostics(self):
        """판정에 사용하지 않는 진단용 수신·시간 기록을 준비한다."""
        self._capture_log_times = {}
        self._observation_rx_count = self._observation_stored_count = 0
        self._raw_observation = None
        self._last_observation_error = '관측 없음'
        self._clock_progress_s = self._steady_s()
        self._last_tick_s = self._last_connections_s = None
        self._last_state_signature = None

    def _diagnostic_log(self, key, label, detail, received, *, warning=False, interval=2.0):
        """같은 진단을 제한된 주기로 기록한다. 판정과 발행 조건에는 관여하지 않는다."""
        previous = self._capture_log_times.get(key)
        if previous is not None and received - previous < interval:
            return
        self._capture_log_times[key] = received
        logger = self.get_logger()
        phase = PHASE_NAMES.get(self.phase, str(self.phase))
        message = f'[{label}] round={self.round_id!r} phase={phase} {detail}'
        # rclpy는 호출 위치별로 심각도를 고정하므로 서로 다른 줄에서 호출한다.
        if warning:
            logger.warning(message)
        else:
            logger.info(message)

    def _log_capture(self, key, detail, received, *, warning=True):
        """진행 중 잡힘 입력의 제외 사유 또는 정상 판정 상태를 기록한다."""
        if self.phase != GameState.RUNNING:
            return
        label = '잡힘 관측 제외' if warning else '잡힘 판정'
        self._diagnostic_log(key, label, detail, received, warning=warning)

    def _log_connections(self, received):
        """실제 연결 정보를 10초 주기로 조회하며 원격 수신 여부를 추정하지 않는다."""
        if (self._last_connections_s is not None
                and received - self._last_connections_s < 10.0):
            return
        self._last_connections_s = received
        detail, warning = connection_report(
            self, self._observation_sub, self._state_pub, self._event_pub)
        self._diagnostic_log('connections', 'ROS 연결 진단', detail,
                             received, warning=warning, interval=10.0)

    def _diagnostic_tick(self, now, received):
        """게임 비진행, 입력 부재, 타이머 지연과 ROS 시계 정지를 구분한다."""
        if self._last_tick_s is not None:
            gap = received - self._last_tick_s
            if gap > self.settings['receive_timeout_s']:
                self._diagnostic_log(
                    'tick_gap', '게임 시계', f'판정 타이머 지연: steady_gap={gap:.3f}s, '
                    f"receive_timeout={self.settings['receive_timeout_s']:.3f}s; "
                    '노드 실행 지연·입력 만료 가능', received, warning=True)
        self._last_tick_s = received
        if (self.phase == GameState.RUNNING
                and received - self._clock_progress_s > self.settings['receive_timeout_s']):
            self._diagnostic_log(
                'clock_stall', '게임 시계', f'ROS 시계 진행 없음: now_ns={now}, '
                f'steady 경과={received - self._clock_progress_s:.3f}s; '
                'ROS 시간이 멈추면 잡힘 유지시간도 증가하지 않음', received, warning=True)
        raw = self._raw_observation
        if raw is None:
            receipt = '마지막 원본 입력=없음 (이 노드 시작 후 observation 콜백 0회)'
        else:
            msg = raw.message
            point = msg.target_position
            receipt = (f'마지막 원본 입력: receive_age={received - raw.received_s:.3f}s '
                       f'source={msg.source!r} frame={msg.header.frame_id!r} '
                       f'detected={msg.detected} map_valid={msg.map_valid} '
                       f'distance={msg.distance_m:.3f}m '
                       f'header_ns={stamp_ns(msg.header.stamp)} '
                       f'header_age={(now - stamp_ns(msg.header.stamp)) / 1e9:.3f}s')
            if msg.detected and msg.map_valid:
                receipt += (
                    f' target_frame={point.header.frame_id!r} '
                    f'target_ns={stamp_ns(point.header.stamp)} '
                    f'target_age={(now - stamp_ns(point.header.stamp)) / 1e9:.3f}s '
                    f'target_xyz=({point.point.x:.3f},{point.point.y:.3f},{point.point.z:.3f})')
        action = ('HIT 판정 진행' if self.phase == GameState.RUNNING
                  else 'HIT 판정 안 함: RUNNING 상태 필요')
        self._diagnostic_log(
            'summary', '게임 진단', f'{action}; level='
            f'{self.level["level"] if self.level else 0} hp={self.round.hp} '
            f'elapsed={self.round.elapsed_s:.3f}s rx_total={self._observation_rx_count} '
            f'stored_total={self._observation_stored_count} (노드 시작 이후); {receipt}', received)
        self._log_connections(received)

    def _break_capture(self, reason, received):
        """기존 누적 초기화에 사유와 초기화 직전 시간을 덧붙인다."""
        if self.round.hold_s > 0:
            self._diagnostic_log(
                'hold_reset', '잡힘 누적 초기화',
                f'hold={self.round.hold_s:.3f}s → 0s; {reason}', received, warning=True)
        break_capture(self.round)

    def _stamp_problem(self, stamp, now, timeout, field):
        """원본 시각 형식과 나이의 실제 값 및 허용 범위를 설명한다."""
        original = stamp_ns(stamp)
        age = (now - original) / 1e9
        values = (f'{field}: stamp=({stamp.sec},{stamp.nanosec}), age={age:.3f}s, '
                  f"허용=-{self.settings['future_tolerance_s']:.3f}~{timeout:.3f}s")
        if original <= 0 or not 0 <= stamp.nanosec < 1_000_000_000:
            return f'원본 시각 형식 오류 {values}'
        if age < -self.settings['future_tolerance_s']:
            return f'미래 시각 {values}; 발행 PC와 manager PC의 시계 확인'
        if age > timeout:
            return f'원본 시각 만료 {values}; 전송·처리 지연 또는 PC 시계 차이 확인'
        return ''

    def _observation(self, now, received, *, diagnose=True):
        if not self.level:
            self._last_observation_error = '적용된 레벨 없음'
            return None
        sample = self._samples.get('observation')
        if sample is None:
            raw = self._raw_observation
            self._last_observation_error = (
                '관측 콜백 수신 0회' if raw is None else
                f'원본 수신 {self._observation_rx_count}회, 채택된 관측 없음; '
                f'마지막 source={raw.message.source!r}, '
                f'receive_age={received - raw.received_s:.3f}s; 출처·원본 시각 제외 로그 확인')
            if (diagnose and received - self._resume_received_s
                    > self.settings['receive_timeout_s']):
                self._log_capture('missing', self._last_observation_error, received)
            return None
        msg, point = sample.message, sample.message.target_position
        reasons = []
        if self.round.interactions['cloak_remaining_s'] > 0:
            reasons.append(('cloaked', '망토 효과 중 부우 직접 관측 사용 차단'))
        header_problem = self._stamp_problem(
            msg.header.stamp, now, self.settings['observation_timeout_s'], 'header.stamp')
        if header_problem:
            reasons.append(('header_stamp', header_problem))
        receipt_age = received - sample.received_s
        if not 0 <= receipt_age <= self.settings['receive_timeout_s']:
            reasons.append(('receipt', f'수신 이후 만료: receive_age={receipt_age:.3f}s, '
                            f"허용=0~{self.settings['receive_timeout_s']:.3f}s"))
        if msg.source not in self.settings['observation_sources']:
            reasons.append(('source', f'source={msg.source!r}, '
                            f"허용={self.settings['observation_sources']}"))
        if msg.header.frame_id not in self.settings['observation_frame_ids']:
            reasons.append(('frame', f'header.frame_id={msg.header.frame_id!r}, '
                            f"허용={self.settings['observation_frame_ids']}"))
        if not msg.detected:
            reasons.append(('not_detected', 'detected=false'))
        elif not msg.map_valid:
            reasons.append(('map_valid', 'detected=true이지만 map_valid=false'))
        else:
            # 미탐지/위치 무효 메시지의 빈 목표 필드는 별도 시계 오류로 오인하지 않는다.
            if (stamp_ns(msg.header.stamp) <= self._observation_after_ns
                    or stamp_ns(point.header.stamp) <= self._observation_after_ns):
                reasons.append(('before_round',
                                f'START/RESUME 이후 관측 필요: cutoff_ns={self._observation_after_ns}, '
                                f'header_ns={stamp_ns(msg.header.stamp)}, '
                                f'target_ns={stamp_ns(point.header.stamp)}'))
            if point.header.frame_id != self.level['frame_id']:
                reasons.append(('target_frame',
                                f'target_position.header.frame_id={point.header.frame_id!r}, '
                                f"필요={self.level['frame_id']!r}"))
            target_problem = self._stamp_problem(
                point.header.stamp, now, self.settings['pose_timeout_s'], 'target_position.stamp')
            if target_problem:
                reasons.append(('target_stamp', f'목표 위치 시각 오류: {target_problem}'))
            skew = abs(stamp_ns(msg.header.stamp) - stamp_ns(point.header.stamp)) / 1e9
            if skew > self.settings['observation_position_skew_s']:
                reasons.append(('skew', f'관측·목표 위치 시각 차이={skew:.3f}s, '
                                f"허용={self.settings['observation_position_skew_s']:.3f}s"))
            if not all(math.isfinite(v) for v in (point.point.x, point.point.y, point.point.z)):
                reasons.append(('position', 'target_position 좌표에 NaN/무한 값: '
                                f'xyz=({point.point.x},{point.point.y},{point.point.z})'))
            if not math.isfinite(msg.distance_m) or msg.distance_m < 0:
                reasons.append(('distance', f'distance_m={msg.distance_m!r}: 유한한 0 이상 값 필요'))
        self._last_observation_error = '; '.join(detail for _, detail in reasons)
        if reasons:
            if diagnose:
                for key, detail in reasons:
                    self._log_capture(key, detail, received, warning=key != 'not_detected')
            return None
        return Observation(stamp_ns(msg.header.stamp), msg.distance_m)

    def _receive(self, key, msg):
        if key == 'observation':
            self._observation_rx_count += 1
            self._raw_observation = Sample(msg, self._steady_s())
        if key == 'observation' and msg.source not in self.settings['observation_sources']:
            self._log_capture(
                'source', f'source={msg.source!r}, '
                f"허용={self.settings['observation_sources']}", self._steady_s())
            return  # 다른 출처가 Boo 표본·원본 시각 기록·잡힘 누적을 덮어쓰지 않게 한다.
        now, received = self._ros_ns(), self._steady_s()
        self._check_clock(now)
        self._expire_resume_wait(now, received)
        original = stamp_ns(msg.header.stamp)
        if original > 0 and original <= self._watermarks.get(key, 0):
            if key == 'observation':
                self._log_capture(
                    'order', f'중복·역순 관측: stamp_ns={original}, '
                    f'채택한 최신 stamp_ns={self._watermarks[key]}', received)
            return  # 역순·중복은 수신 시각과 최신성을 연장하지 않는다.
        if not self._fresh_stamp(msg.header.stamp, now, float('inf')):
            if key == 'observation':
                self._log_capture(
                    'stamp', f'관측 원본 시각 오류: stamp_ns={original}, '
                    f'nanosec={msg.header.stamp.nanosec}, age={(now - original) / 1e9:.3f}s, '
                    f"미래 허용={self.settings['future_tolerance_s']:.3f}s", received)
            self._samples.pop(key, None)
            if key == 'observation' and self.phase == GameState.RUNNING:
                self.round.awaiting_observation = False
                self._break_capture('관측 원본 시각 형식 오류 또는 미래 시각', received)
            return
        if key == 'observation' and self.phase == GameState.RUNNING:
            if (not self.round.awaiting_observation
                    and self._observation(now, received, diagnose=False) is None):
                self._break_capture(f'기존 관측 무효: {self._last_observation_error}', received)
        self._watermarks[key] = original
        self._samples[key] = Sample(msg, received)
        if key == 'observation':
            self._observation_stored_count += 1
        if key == 'observation' and self.phase == GameState.RUNNING:
            # 타이머 사이에 무효 → 유효 관측이 와도 연속성을 잃은 사실을 보존한다.
            if original > self._observation_after_ns:
                self.round.awaiting_observation = False
                observation = self._observation(now, received)
                if (observation is None or observation.distance_m
                        > self.level['rules']['capture']['distance_m']):
                    reason = (self._last_observation_error if observation is None else
                              f'거리 초과: {observation.distance_m:.3f}m > '
                              f"{self.level['rules']['capture']['distance_m']:.3f}m")
                    self._break_capture(reason, received)

    def _readiness_error(self, level, now, received):
        if now <= 0:
            return 'ROS 시계가 아직 유효하지 않습니다'
        errors = []
        for robot in ('pumpkin', 'boo'):
            if self._pose(robot, level, now, received) is None:
                sample = self._samples.get(f'{robot}_pose')
                if sample is None:
                    errors.append(f'{robot}: /tob/{robot}/pose 채택된 위치 없음')
                else:
                    msg, p = sample.message, sample.message.pose.position
                    errors.append(
                        f'{robot}: 위치 무효 frame={msg.header.frame_id!r} '
                        f"(필요={level['frame_id']!r}), xyz=({p.x},{p.y},{p.z}), "
                        f'header_age={(now - stamp_ns(msg.header.stamp)) / 1e9:.3f}s '
                        f"(허용 -{self.settings['future_tolerance_s']:.3f}"
                        f"~{self.settings['pose_timeout_s']:.3f}s), "
                        f'receive_age={received - sample.received_s:.3f}s '
                        f"(허용 0~{self.settings['receive_timeout_s']:.3f}s)")
            error = self._safety_error(robot, now, received)
            if error:
                errors.append(error)
        return '; '.join(errors)

    def _advance_time(self, now):
        self._active_ns += max(0, now - self._last_game_ns)
        self._last_game_ns = now
        self.round.elapsed_s = self._active_ns / 1e9

    def _new_observations_only(self, now, preserve_hold=False):
        self._samples.pop('observation', None)
        self._capture_log_times.clear()
        self._observation_after_ns = now
        self._resume_received_s = self._steady_s()
        break_capture(self.round, preserve_hold=preserve_hold)
        self.round.awaiting_observation = preserve_hold

    def _expire_resume_wait(self, now, received):
        if (self.phase == GameState.RUNNING and self.round.awaiting_observation
                and ((now - self._observation_after_ns) / 1e9
                     > self.settings['observation_timeout_s']
                     or received - self._resume_received_s > self.settings['receive_timeout_s'])):
            self.round.awaiting_observation = False
            self._break_capture('RESUME 이후 새 관측 대기시간 초과', received)

    def _command(self, request, response):
        command = request.command
        error = ''
        candidate = None
        candidate_path = None
        previous_phase = self.phase
        use_kind = {request.USE_ITEM: 'hourglass', request.USE_CLOAK: 'cloak'}.get(command)
        use_name = 'USE_ITEM' if command == request.USE_ITEM else 'USE_CLOAK'
        if command not in (request.START, request.PAUSE, request.RESUME, request.RESET,
                           request.USE_ITEM, request.USE_CLOAK):
            error = f'지원하지 않는 명령입니다: {command}'
        elif command == request.START:
            if self.phase not in (GameState.READY, GameState.CLEARED, GameState.FAILED):
                error = 'START는 READY·CLEARED·FAILED에서만 허용됩니다'
            elif request.round_id:
                error = 'START의 round_id는 새 회차 요청이므로 비워야 합니다'
            else:
                try:
                    # 설정 경로는 고정된 카탈로그 기준이다. 선택한 스냅샷은
                    # 아래 준비 검사를 모두 통과한 START에서만 적용한다.
                    candidate_path, candidate = load_requested_level(
                        self.settings['level_path'], request.level, self._config_file)
                except LevelConfigError as exc:
                    error = str(exc)
        elif request.round_id != self.round_id:
            error = '현재 round_id와 일치하지 않습니다'
        elif command == request.PAUSE and self.phase != GameState.RUNNING:
            error = 'PAUSE는 RUNNING에서만 허용됩니다'
        elif command == request.RESUME and self.phase != GameState.PAUSED:
            error = 'RESUME은 PAUSED에서만 허용됩니다'
        elif use_kind and self.phase != GameState.RUNNING:
            error = f'{use_name}은 RUNNING에서만 허용됩니다'
        elif use_kind and not holds_item(self.round.interactions, self.level['layout'], use_kind):
            error = '사용할 수 있는 아이템이 없습니다'
        elif use_kind and not can_use_item(
                self.round.interactions, self.level['layout'], use_kind):
            error = '이미 아이템 효과가 진행 중입니다'
        now, received = self._ros_ns(), self._steady_s()
        if not error and command in (request.START, request.RESUME):
            # 거절은 회차를 변경하지 않는다. 시계 불연속은 주기 콜백이 처리한다.
            delta = (now - self._clock_seen_ns) / 1e9
            if delta < 0 or delta > self.settings['max_clock_step_s']:
                error = 'ROS 시계 불연속 이후 새 입력을 기다려야 합니다'
            else:
                error = self._readiness_error(candidate or self.level, now, received)
        if not error:
            self._check_clock(now)
            if command == request.START:
                self.level = candidate
                self.round = RoundState(hp=candidate['rules']['initial_hp'])
                self.round_id = str(uuid4())
                self._active_ns = 0
                self._last_game_ns = now
                self._finished = False
                self._new_observations_only(now)
                self.phase = GameState.RUNNING
            elif command == request.PAUSE:
                self._advance_time(now)
                self.phase = GameState.PAUSED
                break_capture(self.round, preserve_hold=True)
            elif command == request.RESUME:
                self._last_game_ns = now
                self._new_observations_only(now, preserve_hold=True)
                self.phase = GameState.RUNNING
            elif use_kind:
                # 효과는 사용한 순간부터 시작한다. 직전 주기부터 소급하지 않는다.
                self._advance_time(now)
                was_cloaked = self.round.interactions['cloak_remaining_s'] > 0
                use_item(self.level['layout'], self.round.interactions, self.round.elapsed_s,
                         use_kind)
                if was_cloaked != (self.round.interactions['cloak_remaining_s'] > 0):
                    # A between-tick command can start the cloak or expire the
                    # independent cloak clock, so impose the same fresh-observation
                    # boundary as the periodic tick does on either edge.
                    self._new_observations_only(now)
            else:
                self.phase = GameState.READY
                self.round_id = ''
                self.level = None
                self.round = RoundState(hp=0)
                self._active_ns = 0
                self._last_game_ns = now
                self._finished = False
                self._new_observations_only(now)
        response.accepted = not bool(error)
        response.message = error or '명령을 수락했습니다. 실제 로봇 정지 완료를 뜻하지 않습니다'
        response.round_id = self.round_id
        response.phase = self.phase
        name = {request.START: 'START', request.PAUSE: 'PAUSE', request.RESUME: 'RESUME',
                request.RESET: 'RESET', request.USE_ITEM: 'USE_ITEM',
                request.USE_CLOAK: 'USE_CLOAK'}.get(command, str(command))
        message = (
            f'[게임 명령] {name} {"거절" if error else "수락"}: '
            f'request_round={request.round_id!r} current_round={self.round_id!r} '
            f'phase={PHASE_NAMES.get(previous_phase, previous_phase)}→'
            f'{PHASE_NAMES.get(self.phase, self.phase)} hp={self.round.hp} '
            f'hold={self.round.hold_s:.3f}s '
            f'cooldown={max(0.0, self.round.cooldown_until_s - self.round.elapsed_s):.3f}s; '
            f'{response.message}')
        # 수락(INFO)과 거절(WARN)이 같은 호출 위치를 공유하지 않게 한다.
        if error:
            self.get_logger().warning(message)
        else:
            self.get_logger().info(message)
        if command == request.START and not error:
            self.get_logger().info(
                f'[게임 규칙] round={self.round_id} level_path={candidate_path} '
                f'level={self.level["level"]} frame={self.level["frame_id"]!r} '
                f'capture={self.level["rules"]["capture"]}; '
                '위치·안전 상태는 START/RESUME 준비 조건, '
                'RUNNING 중 잡힘은 유효한 TargetObservation으로 판정')
        self._publish_state()
        return response

    def _tick(self):
        now, received = self._ros_ns(), self._steady_s()
        self._check_clock(now)
        self._diagnostic_tick(now, received)
        if self.phase != GameState.RUNNING:
            return
        self._expire_resume_wait(now, received)
        self._advance_time(now)
        treated_before = len(self.round.treated)
        observation = self._observation(now, received)
        was_cloaked = self.round.interactions['cloak_remaining_s'] > 0
        was_frozen = self.round.interactions['freeze_remaining_s'] > 0
        items_before = tuple(self.round.interactions['collected_items'])
        hp_before, hold_before = self.round.hp, self.round.hold_s
        floor_before = self.round.observation_floor
        waiting_before = self.round.awaiting_observation
        events = evaluate(self.level, self.round, self.round.elapsed_s,
                          self._pose('pumpkin', self.level, now, received),
                          observation, observation_now_ns=now)
        cloaked = self.round.interactions['cloak_remaining_s'] > 0
        if was_cloaked != cloaked:
            self._new_observations_only(now)
        if cloaked or was_cloaked:
            observation = None
            self._last_observation_error = '망토 직접 관측 차단 / 만료 후 새 관측 필요'
        if observation is None and hold_before > 0 and self.round.hold_s == 0:
            self._diagnostic_log(
                'hold_reset', '잡힘 누적 초기화',
                f'hold={hold_before:.3f}s → 0s; {self._last_observation_error}',
                received, warning=True)
        if observation is None and waiting_before:
            self._log_capture('resume_wait', '재개 후 새 관측 대기 중, 기존 누적시간 동결',
                              received, warning=False)
        if observation is not None:
            capture = self.level['rules']['capture']
            if any(event.kind == 'HIT' for event in events):
                status = 'HIT 조건 충족'
            elif observation.distance_m > capture['distance_m']:
                status = '거리 초과로 누적 안 함'
            elif self.round.elapsed_s < self.round.cooldown_until_s:
                status = '쿨다운 중: 종료 후 유지시간을 새로 누적'
            elif observation.stamp_ns <= floor_before:
                status = '새 관측 없음: 같은 stamp 재사용으로 누적 안 함'
            else:
                status = '유지시간 누적 중 (첫 관측은 누적 기준점)'
            self._log_capture(
                f'accepted:{status}', f'{status}: distance={observation.distance_m:.3f}m '
                f"(기준 <= {capture['distance_m']:.3f}m), "
                f"hold={self.round.hold_s:.2f}/{capture['hold_s']:.2f}s, "
                f'cooldown={max(0.0, self.round.cooldown_until_s - self.round.elapsed_s):.2f}s, '
                f'hp={self.round.hp}', received, warning=False)
        if self.round.outcome:
            self.phase = getattr(GameState, self.round.outcome)
        for event in events:
            msg = GameEvent()
            msg.stamp = self.get_clock().now().to_msg()
            msg.round_id, msg.level = self.round_id, self.level['level']
            msg.event_type = getattr(GameEvent, event.kind)
            msg.hp, msg.candy_id = event.hp, event.candy_id
            msg.elapsed_s, msg.reason = self.round.elapsed_s, event.reason
            try:
                self._event_pub.publish(msg)
            except Exception as exc:
                self.get_logger().error(
                    f'[게임 발행 실패] topic={self._event_pub.topic_name} '
                    f'event={event.kind} round={self.round_id} '
                    f'manager_hp={self.round.hp}: {type(exc).__name__}: {exc}')
                raise
            if event.kind == 'HIT':
                self.get_logger().info(
                    f'[HIT 발행] {self._event_pub.topic_name} round={self.round_id} '
                    f'level={self.level["level"]} hp_before={hp_before} hp={event.hp} '
                    f'elapsed={self.round.elapsed_s:.2f}s; publish() 호출 완료, '
                    '원격 수신 확인 아님 (UI는 GameState.hp 사용)')
        if (events or len(self.round.treated) != treated_before
                or items_before != tuple(self.round.interactions['collected_items'])
                or was_cloaked != cloaked
                or was_frozen != (self.round.interactions['freeze_remaining_s'] > 0)):
            # Effect pickup/expiry reaches control immediately, without waiting
            # for the regular state publisher or a separate GameEvent.
            self._publish_state()
        if self.round.outcome and not self._finished:
            self._finished = True
            try:
                self._round_logger.write({
                    'round_id': self.round_id, 'level': self.level['level'],
                    'ended_at_ros_ns': now, 'phase': self.round.outcome,
                    'reason': self.round.reason, 'elapsed_s': self.round.elapsed_s,
                    'hp': self.round.hp, 'collected_candy_ids': list(self.round.collected),
                    'completed_treat_ids': list(self.round.treated),
                })
            except OSError as exc:
                self.get_logger().error(str(exc))

    def _publish_state(self):
        msg = GameState()
        msg.stamp = self.get_clock().now().to_msg()
        msg.round_id, msg.phase = self.round_id, self.phase
        msg.level = self.level['level'] if self.level else 0
        msg.elapsed_s = timer_elapsed(self.round.interactions, self.round.elapsed_s)
        msg.hp = self.round.hp
        if self.level:
            msg.max_hp = self.level['rules']['initial_hp']
            msg.remaining_s = max(0.0, self.level['rules']['time_limit_s'] - msg.elapsed_s)
            msg.candy_total = len(self.level['layout']['candies'])
            msg.treat_total = len(self.level['layout'].get('treat_zones', []))
            msg.exit_enabled = exit_enabled(self.level, self.round)
        msg.collected_candy_ids = list(self.round.collected)
        msg.completed_treat_ids = list(self.round.treated)
        msg.reason = self.round.reason
        zones = self.level['layout'].get('treat_zones', []) if self.level else []
        msg.treat_zone_ids = [zone['id'] for zone in zones]
        msg.treat_elapsed_ms = [self.round.interactions['treat_ms'].get(zid, 0)
                                for zid in msg.treat_zone_ids]
        msg.collected_item_ids = list(self.round.interactions['collected_items'])
        msg.cloak_remaining_s = self.round.interactions['cloak_remaining_s']
        msg.pumpkin_cloaked = (self.phase in (GameState.RUNNING, GameState.PAUSED)
                               and msg.cloak_remaining_s > 0)
        msg.cloak_blocks_webcams = self.round.interactions['cloak_blocks_webcams']
        msg.held_item_ids = list(self.round.interactions['held_items'])
        msg.freeze_remaining_s = self.round.interactions['freeze_remaining_s']
        msg.boo_frozen = (self.phase in (GameState.RUNNING, GameState.PAUSED)
                          and msg.freeze_remaining_s > 0)
        try:
            self._state_pub.publish(msg)
        except Exception as exc:
            self.get_logger().error(
                f'[게임 발행 실패] topic={self._state_pub.topic_name} '
                f'round={msg.round_id!r} phase={PHASE_NAMES.get(msg.phase, msg.phase)} '
                f'manager_hp={msg.hp}/{msg.max_hp}: {type(exc).__name__}: {exc}')
            raise
        signature = (msg.round_id, msg.phase, msg.hp, msg.max_hp)
        if signature != self._last_state_signature:
            self._last_state_signature = signature
            self.get_logger().info(
                f'[HP 상태 발행] {self._state_pub.topic_name} round={msg.round_id!r} '
                f'phase={PHASE_NAMES.get(msg.phase, msg.phase)} hp={msg.hp}/{msg.max_hp}; '
                'publish() 호출 완료, 백엔드·UI 수신 확인 아님')


def main(args=None):
    """게임 관리자 하나만 실행한다."""
    rclpy.init(args=args)
    node = None
    try:
        node = GameManagerNode()
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        if node is not None:
            node.destroy_node()
        rclpy.try_shutdown()
