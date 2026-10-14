"""Boo 행동 상태 전환(순찰·의심·추격·수색).

[역할]
유효한 관측과 이동 결과를 받아 Boo의 다음 행동을 결정하는 일반 Python 모듈이다.
ROS, Nav2에 의존하지 않아 로봇 없이 시험할 수 있다.
[입출력]
입력: 관측(보이면 지도 좌표, 아니면 None), 경과 시간, 이동 결과, 활성 여부.
출력: 현재 상태(Behavior), 의심 게이지(0~1), 지금 필요한 행동(Command).
[규칙(Lv1)]
- PATROL: 순찰 지점을 차례로 돈다. 관측되면 SUSPECT.
  관측이 되는 순간 곧바로 의심하며, 이 모듈에는 거리 기준이 없다. 지도 어디에서든 "보인다"는 관측이면 된다
  (개발팀장 구두 지시 2026-10-11: 거리와 상관없이 펌킨이 인지되면 의심 모드. 몇 m까지 인지되는지는 탐지 노드의 몫).
- SUSPECT: 멈추고 본다. 보이는 동안 게이지가 suspicion_fill_s(3초)에 걸쳐 0에서 1까지 차오르고,
  1이 되면 CHASE. 안 보이면 suspicion_decay_s에 걸쳐 줄어 0이 되면 PATROL.
  계속 보이면 SUSPECT에 머무는 시간은 정확히 suspicion_fill_s(3초)이다.
- CHASE: 마지막 관측 위치로 계속 이동한다. lost_timeout_s 동안 못 보면 SEARCH.
- SEARCH: 마지막 관측 위치로 가서 두리번거리고(look_around, 제자리 회전: 호출자가 CmdKind.LOOK을 받아 실행하고
  끝나면 on_look_done()으로 알린다) search_hold_s만큼 머문 뒤 PATROL. 도중에 보이면 곧바로 CHASE.
  (두리번거림은 Lv1부터 한다: 팀 합의 2026-10-12. look_around=False이면 도착 즉시 머무는 시간만 기다린다.)
[실패 처리]
오래된 관측은 호출자가 걸러서 None으로 넘긴다. 이동 실패는 도착으로 취급하지 않는다.
순찰 목표가 연달아 max_goal_failures번 실패하면 멈추고 사유를 남긴다.
"""

import random
from dataclasses import dataclass
from enum import IntEnum
from typing import List, Optional, Tuple

Point = Tuple[float, float]


class Behavior(IntEnum):
    """Boo의 행동 상태. 숫자는 tob_interfaces/BooState.msg의 behavior 값과 같아야 한다."""

    IDLE = 0
    PATROL = 1
    SUSPECT = 2
    CHASE = 3
    SEARCH = 4


class CmdKind(IntEnum):
    """step()이 호출자(컨트롤러 노드)에게 요청하는 행동의 종류."""

    NONE = 0   # 하던 대로 둔다
    GOTO = 1   # target으로 이동 (이미 같은 목표면 호출자가 다시 보내지 않는다)
    STOP = 2   # 진행 중인 이동을 취소하고 서 있는다
    LOOK = 3   # 그 자리에서 두리번거린다(제자리 회전). 끝나면 호출자가 on_look_done()으로 알린다
    SPIN = 4   # 순찰 지점에서 한 바퀴 돈다(레벨 3~5의 도면 표시). 끝나면 호출자가 on_patrol_spin_done()으로 알린다


@dataclass
class Command:
    """step()의 결과. 무엇을(kind) 어디로(target) 왜(reason) 하라는 요청이다."""

    kind: CmdKind = CmdKind.NONE
    target: Optional[Point] = None
    reason: str = ''


@dataclass
class FsmConfig:
    """상태 전환에 쓰는 시간·횟수 설정. 값은 control.yaml에서 오며, 항목별 설명은 그 파일을 본다."""

    # 계속 보일 때 의심 게이지가 0 → 1이 되는 시간 [s]. 이 시간이 곧 SUSPECT에 머무는 시간(Lv1은 3초).
    suspicion_fill_s: float = 3.0
    # 안 보일 때 게이지가 1 → 0이 되는 시간 [s]. 0이 되면 의심을 거두고 PATROL로 돌아간다.
    suspicion_decay_s: float = 3.0
    # 추격 중 이 시간[s] 동안 관측이 없으면 놓친 것으로 보고 SEARCH로 간다.
    lost_timeout_s: float = 1.0
    # SEARCH 지점에 도착해 두리번거리기를 마친 뒤 더 머무는 시간 [s]. 0이면 두리번거리기가 끝나는 즉시 순찰로 돌아간다.
    search_hold_s: float = 0.0
    # True이면 수색 지점에 도착했을 때 두리번거린다(Lv1부터). False이면 하지 않는다.
    look_around: bool = True
    # 두리번거리기를 시작한 뒤 이 시간[s]이 지나도 끝났다는 알림이 없으면 끝난 것으로 본다(동작이 멈춰도 수색이 끝나게).
    look_timeout_s: float = 10.0
    # SEARCH 지점까지 가는 데 쓸 최대 시간 [s]. 넘으면 못 간 채로 수색을 끝낸다.
    search_timeout_s: float = 15.0
    # 순찰 목표가 연속으로 이만큼 실패하면 멈추고 사유를 남긴다 [회].
    max_goal_failures: int = 3
    # 연속 실패로 멈춘 뒤 이 시간[s]이 지나면 실패 횟수를 지우고 순찰을 다시 시도한다.
    failure_hold_s: float = 5.0
    # True이면 의심 중 이동을 멈추고 서서 관찰한다. False이면 하던 순찰을 계속한다.
    suspect_hold: bool = True
    # 순찰 지점에서 한 바퀴 돌기를 시작한 뒤 이 시간[s]이 지나도 끝났다는 알림이 없으면 끝난 것으로 보고 다음 지점으로 간다.
    patrol_spin_timeout_s: float = 20.0
    # 돌진(Lv5)으로 펌킨의 그때 위치까지 가는 데 쓸 최대 시간 [s]. 일반 수색의 search_timeout_s(15 s)로는 먼 곳까지 못 가므로 따로 둔다.
    dash_timeout_s: float = 45.0


class DashTimer:
    """돌진 주기 타이머(순수 Python). 활성 시간(게임 진행 중이고 모래시계로 멈추지 않은 시간)이 interval_s 쌓일 때마다 due()가 참이 된다."""

    def __init__(self, interval_s: float = 0.0) -> None:
        """interval_s가 0 이하이면 돌진을 쓰지 않는다."""
        self.interval_s = max(0.0, float(interval_s))
        self.elapsed_s = 0.0

    def set_interval(self, interval_s: float) -> None:
        """주기를 바꾸고(레벨이 바뀔 때) 처음부터 센다."""
        self.interval_s = max(0.0, float(interval_s))
        self.elapsed_s = 0.0

    def reset(self) -> None:
        """새 라운드나 돌진을 한 뒤 처음부터 센다."""
        self.elapsed_s = 0.0

    def retry_in(self, seconds: float) -> None:
        """돌진 시각이 됐지만 못 했을 때(펌킨 위치가 낡음 등) seconds 뒤에 다시 due()가 되게 한다."""
        self.elapsed_s = max(0.0, self.interval_s - seconds)

    def tick(self, dt: float, active: bool) -> None:
        """활성일 때만 시간을 쌓는다."""
        if active and self.interval_s > 0.0:
            self.elapsed_s += dt

    def due(self) -> bool:
        """돌진할 시각인가."""
        return self.interval_s > 0.0 and self.elapsed_s >= self.interval_s


class BooFsm:
    """Boo 행동 상태기계. step()을 주기적으로 부르고, 이동이 끝나면 on_nav_result()를 부른다."""

    def __init__(self, config: FsmConfig, patrol_points: List[Point]):
        """설정과 순찰 지점 목록을 받아 IDLE 상태로 초기화한다."""
        self.cfg = config
        self.patrol_points = list(patrol_points)
        self.behavior = Behavior.IDLE
        self.suspicion = 0.0                          # 의심 게이지 0~1 (1이 되면 추격)
        self.last_seen: Optional[Point] = None        # 마지막으로 본 펌킨의 지도 좌표 (SEARCH 목표)
        self.reason = '대기'
        self._enabled = False        # 게임 진행 + 이동 허용일 때만 True
        self._patrol_index = 0       # 다음에 갈 순찰 지점 번호
        self._unseen_s = 0.0         # 연속으로 못 본 시간
        self._state_s = 0.0          # 현재 상태에 머문 시간
        self._arrived = False        # SEARCH의 목표에 도착했는지
        self._since_arrival = 0.0    # 도착한 뒤 흐른 시간
        self._look_sent = False      # 두리번거리기 명령을 이미 냈는지
        self._look_done = False      # 두리번거리기가 끝났다고 알림을 받았는지
        self._failures = 0           # 순찰 목표 연속 실패 횟수
        self._fail_stop_s = 0.0      # 연속 실패로 멈춘 뒤 흐른 시간
        self._spin_flags: List[bool] = [False] * len(self.patrol_points)   # 지점별로 도착하면 한 바퀴 도는가
        self._random_order = False   # True이면 다음 순찰 지점을 무작위로 고른다(직전 지점은 제외)
        self._rng = random.Random()
        self._spin_pending = False   # 순찰 지점에 도착해 한 바퀴 돌기를 해야 하거나 하는 중
        self._spin_sent = False      # 한 바퀴 돌기 명령을 이미 냈는지
        self._spin_done = False      # 한 바퀴 돌기가 끝났다고 알림을 받았는지
        self._spin_since = 0.0       # 한 바퀴 돌기 명령을 낸 뒤 흐른 시간
        self._dash = False           # 지금 SEARCH가 돌진(펌킨의 그때 위치로 이동)으로 시작된 것인가

    # ---- 외부 입력 ----
    def set_enabled(self, enabled: bool) -> None:
        """게임이 진행 중이고 이동이 허용되면 True. False이면 IDLE로 돌아가고 기억을 지운다."""
        if enabled == self._enabled:
            return
        self._enabled = enabled
        if not enabled:
            self._go(Behavior.IDLE, '이동 금지 또는 게임 중단')
            self.suspicion = 0.0
            self.last_seen = None
            self._failures = 0

    def set_patrol_points(self, points: List[Point], spin_indices=(), random_order: bool = False) -> None:
        """순찰 지점 목록을 바꾸고 처음 지점부터 다시 간다(레벨이 바뀔 때). 목록이 비어 있으면 바꾸지 않는다.

        spin_indices: 도착하면 한 바퀴 도는 지점의 번호(0부터). random_order: True이면 다음 지점을 무작위로 고른다.
        """
        if points:
            self.patrol_points = list(points)
            self._patrol_index = 0
            self._spin_flags = [i in set(spin_indices) for i in range(len(self.patrol_points))]
            self._random_order = bool(random_order)
            self._clear_spin()

    def _clear_spin(self) -> None:
        """한 바퀴 돌기 진행 기록을 지운다."""
        self._spin_pending = self._spin_sent = self._spin_done = False
        self._spin_since = 0.0

    def _advance_patrol(self) -> None:
        """다음 순찰 지점으로 넘어간다. 무작위 순서이면 직전 지점이 아닌 지점 중 하나를 고른다."""
        n = max(len(self.patrol_points), 1)
        if self._random_order and n > 1:
            choices = [i for i in range(n) if i != self._patrol_index]
            self._patrol_index = self._rng.choice(choices)
        else:
            self._patrol_index = (self._patrol_index + 1) % n

    @property
    def dash_active(self) -> bool:
        """돌진으로 시작한 이동·두리번거림이 진행 중이면 True(끝나거나 펌킨을 발견해 추격으로 넘어가면 False)."""
        return self._dash and self.behavior == Behavior.SEARCH

    def can_dash(self) -> bool:
        """돌진을 시작할 수 있는 상태인가. 순찰·수색 중일 때만이다. 의심·추격 중이면 이미 펌킨을 쫓고 있으므로 하지 않는다."""
        return self._enabled and self.behavior in (Behavior.PATROL, Behavior.SEARCH)

    def start_dash(self, target: Point) -> Command:
        """돌진(Lv5, 개발팀장 확정 2026-10-14): 펌킨이 보이지 않아도 지금 펌킨의 위치(target)로 간다.

        수색(SEARCH)과 같은 동작이다: target으로 이동 → 도착하면 좌우로 두리번거림 → 순찰로 복귀. 이동 중에 펌킨을 보면 SEARCH의 규칙대로
        곧바로 추격으로 넘어간다. 속도는 그 레벨의 Boo 속도를 그대로 쓴다. can_dash()가 거짓이면 아무것도 하지 않는다.
        """
        if not self.can_dash():
            return Command(CmdKind.NONE)
        self.last_seen = target
        self._go(Behavior.SEARCH, '돌진: 펌킨의 지금 위치로 이동')
        self._dash = True
        return Command(CmdKind.GOTO, target, self.reason)

    def on_patrol_spin_done(self) -> None:
        """순찰 지점의 한 바퀴 돌기가 끝났거나 할 수 없게 됐을 때(서버 없음·중단 포함) 알린다. 돌기를 기다리는 중이 아니면 무시한다."""
        if self.behavior == Behavior.PATROL and self._spin_pending:
            self._spin_done = True

    def reset(self) -> None:
        """새 라운드를 위해 모든 기억과 타이머를 지우고 IDLE로 돌아간다(순찰 지점 목록과 설정은 그대로).

        지우는 것: 의심 게이지, 마지막으로 본 위치, 못 본 시간, 상태 머문 시간, 도착 기록, 순찰 지점 번호(처음부터),
        순찰 실패 횟수. 활성 여부도 꺼서, 호출자가 새 입력을 확인한 뒤 set_enabled(True)로 다시 켜야 움직인다.
        """
        self._enabled = False
        self.suspicion = 0.0
        self.last_seen = None
        self._patrol_index = 0
        self._unseen_s = 0.0
        self._failures = 0
        self._fail_stop_s = 0.0
        self._clear_spin()
        self._go(Behavior.IDLE, '라운드 초기화')

    def on_look_done(self) -> None:
        """두리번거리기가 끝났거나 할 수 없게 됐을 때(서버 없음·중단 포함) 알린다. SEARCH가 아니면 무시한다."""
        if self.behavior == Behavior.SEARCH and not self._look_done:
            self._look_done = True
            self._since_arrival = 0.0     # search_hold_s는 두리번거리기가 끝난 시점부터 센다

    def lose_detection(self) -> None:
        """망토가 켜질 때 직접 감지의 의심을 지우되 순찰·수색 기억은 보존한다.

        CHASE는 기존 lost_timeout_s 뒤 발동 전 last_seen을 수색한다. 호출자는
        현재 추격 목표를 취소하고, 이 뒤의 차단된 관측을 step()에 넣지 않아야 한다.
        """
        self.suspicion = 0.0
        self._unseen_s = 0.0
        if self.behavior == Behavior.SUSPECT:
            self._go(Behavior.PATROL, '망토로 직접 감지 해제')

    def on_nav_result(self, success: bool, canceled: bool = False) -> None:
        """진행 중이던 목표가 끝났을 때 알린다. canceled는 우리가 취소한 경우다.

        PATROL: 성공하면 실패 횟수를 지우고, 성공·실패와 상관없이 다음 순찰 지점으로 넘어간다.
        CHASE/SEARCH: 성공은 "도착"이다. 실패는 도착으로 치지 않지만, SEARCH에서는 못 가는 곳이므로 수색을 마무리한다.
        """
        if canceled:
            return   # 우리가 일부러 취소한 것(상태 전환·정지 거리)은 성공도 실패도 아니다
        if self.behavior == Behavior.PATROL:
            if success:
                self._failures = 0
                if self._spin_flags[self._patrol_index:self._patrol_index + 1] == [True]:
                    # 한 바퀴 도는 지점이다. 돌기가 끝날 때까지 다음 지점으로 넘어가지 않는다(_patrol이 SPIN을 요청한다).
                    self._spin_pending, self._spin_sent, self._spin_done, self._spin_since = True, False, False, 0.0
                    return
            else:
                self._failures += 1
            self._advance_patrol()
        elif self.behavior in (Behavior.CHASE, Behavior.SEARCH):
            if success:
                self._arrived = True
            elif self.behavior == Behavior.SEARCH:
                self._arrived = True   # 못 가는 곳이면 더 시도하지 않고 마무리
                self.reason = '수색 지점 도달 실패'

    # ---- 주기 호출 ----
    def step(self, dt: float, seen: Optional[Point]) -> Command:
        """dt초가 지났고 지금 seen(지도 좌표)이 보이면 그 좌표, 아니면 None.

        한 번 부를 때마다 시간을 갱신하고 현재 상태의 처리를 한 번 수행해, 호출자가 할 일(Command)을 돌려준다.
        """
        if not self._enabled:
            return Command(CmdKind.NONE)
        self._state_s += dt
        if self._arrived:
            self._since_arrival += dt
        if self._spin_pending and self._spin_sent:
            self._spin_since += dt
        if self._failures >= self.cfg.max_goal_failures:
            self._fail_stop_s += dt
        if seen is not None:
            self.last_seen = seen
            self._unseen_s = 0.0
        else:
            self._unseen_s += dt

        if self.behavior == Behavior.IDLE:
            self._go(Behavior.PATROL, '게임 진행')
        if self.behavior == Behavior.PATROL:
            return self._patrol(seen)
        if self.behavior == Behavior.SUSPECT:
            return self._suspect(dt, seen)
        if self.behavior == Behavior.CHASE:
            return self._chase(seen)
        return self._search(seen)

    # ---- 상태별 처리 ----
    def _patrol(self, seen: Optional[Point]) -> Command:
        """PATROL 처리. 펌킨이 보이면 SUSPECT로 가고(설정에 따라 STOP), 순찰 목표가 연속 실패했으면 정지했다가 재시도하며, 아니면 다음 순찰 지점으로 GOTO를 요청한다."""
        if seen is not None:
            # 거리와 상관없이 보이면 곧바로 의심한다. 멈춰서 관찰하는 설정이면 진행 중인 순찰 이동을 취소한다.
            self._go(Behavior.SUSPECT, '펌킨 발견')
            return Command(CmdKind.STOP if self.cfg.suspect_hold else CmdKind.NONE,
                           reason=self.reason)
        if not self.patrol_points:
            return Command(CmdKind.STOP, reason='순찰 지점 없음')
        if self._failures >= self.cfg.max_goal_failures:
            # 목표가 계속 실패하면 새 목표를 보내지 않고 정지한다. failure_hold_s가 지나면 횟수를 지우고 재시도한다.
            self.reason = '순찰 목표 연속 실패'
            if self._fail_stop_s >= self.cfg.failure_hold_s:
                self._failures = 0    # 잠시 쉬었다가 처음부터 다시 시도한다(무한 재시도는 아님)
                self._fail_stop_s = 0.0
            return Command(CmdKind.STOP, reason=self.reason)
        if self._spin_pending:
            if not self._spin_sent:
                self._spin_sent, self._spin_since = True, 0.0
                return Command(CmdKind.SPIN, reason=f'순찰 지점 {self._patrol_index + 1}에서 한 바퀴 돈다')
            if not (self._spin_done or self._spin_since >= self.cfg.patrol_spin_timeout_s):
                return Command(CmdKind.NONE)
            self._clear_spin()
            self._advance_patrol()
        return Command(CmdKind.GOTO, self.patrol_points[self._patrol_index], '순찰')

    def _suspect(self, dt: float, seen: Optional[Point]) -> Command:
        """SUSPECT 처리. 보이면 의심 게이지를 올려 가득 차면 CHASE로, 안 보이면 줄여 0이 되면 PATROL로 간다."""
        if seen is not None:
            # 보이는 동안 dt/suspicion_fill_s씩 올라 3초(기본)면 1이 된다. 1이 되는 순간 추격을 시작한다.
            self.suspicion = min(1.0, self.suspicion + dt / self.cfg.suspicion_fill_s)
            if self.suspicion >= 1.0:
                self._go(Behavior.CHASE, '의심 게이지 가득')
                return Command(CmdKind.GOTO, seen, self.reason)
        else:
            # 안 보이면 같은 방식으로 줄고, 0이 되면 의심을 거둔다.
            self.suspicion = max(0.0, self.suspicion - dt / self.cfg.suspicion_decay_s)
            if self.suspicion <= 0.0:
                self._go(Behavior.PATROL, '의심 해소')
                return Command(CmdKind.NONE, reason=self.reason)
        return Command(CmdKind.NONE)

    def _chase(self, seen: Optional[Point]) -> Command:
        """CHASE 처리. 보이면 그 좌표로 GOTO를 갱신하고, lost_timeout_s 이상 못 보면 마지막으로 본 곳을 수색하는 SEARCH로 간다."""
        if seen is not None:
            self._arrived = False   # 목표를 계속 새 위치로 갱신한다(너무 자주 보내지 않는 것은 컨트롤러가 거른다)
            return Command(CmdKind.GOTO, seen, '추격')
        # 잠깐 안 보이는 것은 참고 계속 가고, lost_timeout_s 이상 못 보면 마지막으로 본 곳을 수색한다.
        if self._unseen_s >= self.cfg.lost_timeout_s and self.last_seen is not None:
            self._go(Behavior.SEARCH, '펌킨을 놓침')
            return Command(CmdKind.GOTO, self.last_seen, self.reason)
        return Command(CmdKind.NONE)

    def _search(self, seen: Optional[Point]) -> Command:
        """SEARCH 처리. 보이면 CHASE로 돌아가고, 도착하면 두리번거리기(LOOK)를 요청하며, 수색이 끝났거나 시간이 넘으면 PATROL로 돌아간다."""
        if seen is not None:
            self._go(Behavior.CHASE, '수색 중 재발견')
            return Command(CmdKind.GOTO, seen, self.reason)
        # 도착해서 두리번거리기가 끝나고 search_hold_s가 지났거나, 도착 전에 가는 데 search_timeout_s를 넘기면 수색을 끝낸다.
        # (도착한 뒤의 두리번거리기는 search_timeout_s에 넣지 않고 look_timeout_s로 따로 제한한다.)
        if self._arrived and self.cfg.look_around and not self._look_sent:
            self._look_sent = True
            self._since_arrival = 0.0     # 머무는 시간은 두리번거리기가 끝난 뒤부터 센다
            return Command(CmdKind.LOOK, reason='수색 지점에서 두리번거림')
        looked = (not self.cfg.look_around) or self._look_done or self._since_arrival >= self.cfg.look_timeout_s
        done_waiting = self._arrived and looked and self._since_arrival >= self.cfg.search_hold_s
        limit = self.cfg.dash_timeout_s if self._dash else self.cfg.search_timeout_s
        if done_waiting or (not self._arrived and self._state_s >= limit):
            self.suspicion = 0.0
            self._go(Behavior.PATROL, '수색 종료')
            return Command(CmdKind.NONE, reason=self.reason)
        return Command(CmdKind.NONE)

    # ---- 내부 ----
    def _go(self, behavior: Behavior, reason: str) -> None:
        """상태를 바꾸고 상태별 타이머를 0으로 되돌린다. reason은 BooState.reason으로 나간다."""
        self.behavior = behavior
        self.reason = reason
        self._state_s = 0.0
        self._since_arrival = 0.0
        self._look_sent = False
        self._look_done = False
        self._arrived = False
        self._dash = False
        self._clear_spin()
