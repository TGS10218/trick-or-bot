"""잡힘(피격) 조건을 Boo 쪽에서 똑같이 따라 세어 보는 계산기. ROS를 쓰지 않는 순수 계산이라 단독으로 시험할 수 있다.

[왜 필요한가]
Boo는 펌킨에게 "공격 메시지"를 보내지 않는다. 하트를 깎는 판정은 게임 관리 노드(tob_game/game_manager_node.py,
tob_game/rules.py의 apply_capture)가 /tob/target/observation만 보고 한다(docs/interfaces.md §8.4,
config/levels/level1.yaml의 rules.capture 주석):
  ① 유효한 관측(detected, map_valid)의 distance_m이 capture.distance_m(0.80 m) 이하이고
  ② 그 상태가 끊기지 않고 capture.hold_s(2.0 s) 동안 이어지면 HIT(하트 damage_hp만큼 감소)
  ③ 피격 직후 capture.cooldown_s(3.0 s) 동안은 추가 피격이 없고, 쿨다운이 끝난 뒤 조건이 계속 이어지면
     hold_s를 새로 세어 또 HIT. (그래서 "한 번 맞고, 여전히 가까우면 일정 시간 뒤 또 맞는" 동작이 된다.)
  ④ 중간에 감지가 끊기거나(detected 거짓·관측 만료) 거리가 0.5 m를 넘으면 누적(hold)이 0으로 돌아간다.
Boo가 할 일은 "그 조건을 만족하는 자리에 서서 펌킨이 계속 보이게 하는 것"까지다. 이 클래스는 같은 규칙으로
조건 충족 여부를 Boo 쪽에서 미리 세어, 하트가 안 깎일 때 원인이 Boo 쪽(거리·감지 끊김)인지
게임 관리 노드 쪽(조건을 채웠는데 HIT가 안 옴)인지 로그로 가려내는 데 쓴다. 판정 자체는 하지 않는다.

[입출력]
입력: update(dt, valid, distance) — 한 제어 주기의 경과 시간[s], 유효한 관측이 있는지, 두 로봇 사이 거리[m].
출력: CaptureStatus — 누적 시간, 사유 문자열, 이번 주기에 조건이 막 충족됐는지.
[실패 처리]
valid가 거짓이거나 거리를 모르면(None, 음수, 유한하지 않음) 누적을 0으로 돌린다(게임 규칙과 같다).
"""

import math
from dataclasses import dataclass
from typing import Optional, Tuple


@dataclass
class CaptureRule:
    """level1.yaml의 rules.capture와 같은 값. 기본값은 운영 규칙이다(2026-10-11 0.70 m, 2026-10-15 0.80 m: Boo가 호박 바구니를 인식할 수 있는 최소 간격 0.63 m보다 17 cm 크게)."""
    distance_m: float = 0.80    # 두 로봇 지도 위치 기준점 사이 평면 거리(표면 간 거리가 아니다) [m]
    hold_s: float = 2.0         # 위 조건이 끊기지 않고 이어져야 하는 시간 [s]
    cooldown_s: float = 3.0     # 피격 직후 추가 피격을 막는 시간 [s]


@dataclass
class CaptureStatus:
    """update()의 결과. reason은 사람이 읽는 한 줄 설명이다."""
    hold_s: float = 0.0          # 지금까지 이어진 시간 [s]
    cooldown_left_s: float = 0.0  # 쿨다운이 끝나기까지 남은 시간 [s]
    in_range: bool = False       # 유효한 관측이 있고 거리가 기준 이하인가
    satisfied: bool = False      # 이번 주기에 hold_s를 채워 HIT가 나와야 하는 순간인가
    reason: str = ''


def load_capture_rule(path: str) -> Tuple[CaptureRule, str]:
    """공통 레벨 YAML(level1.yaml)에서 rules.capture 값을 읽는다. 실패하면 (기본값, 실패 사유)를 돌려준다.

    게임 관리 노드와 같은 파일을 읽으므로 값이 어긋나지 않는다. path가 비어 있으면 기본값을 쓴다.
    """
    rule = CaptureRule()
    if not path:
        return rule, '레벨 파일 경로가 없어 기본값을 쓴다'
    try:
        import yaml
        with open(path, encoding='utf-8') as f:
            cap = yaml.safe_load(f)['rules']['capture']
        loaded = CaptureRule(float(cap['distance_m']), float(cap['hold_s']), float(cap['cooldown_s']))
        if not all(math.isfinite(v) and v >= 0 for v in (loaded.distance_m, loaded.hold_s, loaded.cooldown_s)):
            return rule, f'{path}: rules.capture 값이 올바르지 않아 기본값을 쓴다'
        return loaded, ''
    except Exception as exc:  # 파일이 없거나 형식이 달라도 Boo 이동은 계속해야 한다
        return rule, f'{path}: 읽지 못해 기본값을 쓴다 ({type(exc).__name__}: {exc})'


class CaptureMonitor:
    """게임 관리 노드의 apply_capture와 같은 규칙으로 누적 시간을 센다(판정은 하지 않는다)."""

    def __init__(self, rule: CaptureRule) -> None:
        """포획 규칙을 받아 누적 상태를 지우고 시작한다."""
        self.rule = rule
        self.reset()

    def reset(self) -> None:
        """누적과 쿨다운을 모두 지운다(라운드가 바뀔 때). 시간은 나노초 정수로 센다(0.1 s 표본 20개가 2 s보다 작아지는 오차 방지, 게임 규칙과 같다)."""
        self._hold_ns = 0
        self._cooldown_ns = 0
        self._started = False   # 끊긴 뒤 첫 유효 표본은 누적을 "시작"만 하고 시간을 더하지 않는다(게임 규칙과 같다)

    def confirm_hit(self) -> None:
        """게임 관리 노드가 실제로 HIT를 냈을 때 부른다. 쿨다운을 그 시점부터 다시 센다."""
        self._hold_ns = 0
        self._started = False
        self._cooldown_ns = round(self.rule.cooldown_s * 1e9)

    def update(self, dt: float, valid: bool, distance: Optional[float]) -> CaptureStatus:
        """한 주기를 처리한다. 쿨다운은 관측과 상관없이 시간이 흐르면 줄어든다(게임 규칙과 같다)."""
        dt_ns = max(0, round(dt * 1e9))
        self._cooldown_ns = max(0, self._cooldown_ns - dt_ns)
        st = CaptureStatus(cooldown_left_s=self._cooldown_ns / 1e9)
        if not valid:
            self._hold_ns = 0
            self._started = False
            st.reason = '감지가 끊김(유효한 관측 없음) → 누적 0'
            return st
        if distance is None or not math.isfinite(distance) or distance < 0:
            self._hold_ns = 0
            self._started = False
            st.reason = '거리를 알 수 없음 → 누적 0'
            return st
        if distance > self.rule.distance_m:
            self._hold_ns = 0
            self._started = False
            st.reason = f'거리 {distance:.2f} m가 기준 {self.rule.distance_m:.2f} m 초과 → 누적 0'
            return st
        st.in_range = True
        if self._cooldown_ns > 0:
            self._hold_ns = 0
            self._started = False
            st.reason = f'기준 안이지만 쿨다운 {self._cooldown_ns / 1e9:.1f} s 남음'
            return st
        if self._started:
            self._hold_ns += dt_ns
        self._started = True
        st.hold_s = self._hold_ns / 1e9
        if self._hold_ns >= round(self.rule.hold_s * 1e9):
            st.satisfied = True
            st.reason = f'조건 충족: 거리 {distance:.2f} m 이하로 {self.rule.hold_s:.1f} s 유지'
            # 게임 관리 노드는 이 순간 HIT를 내고 누적을 지운 뒤 쿨다운을 시작한다. 같은 흐름으로 센다.
            self._hold_ns = 0
            self._started = False
            self._cooldown_ns = round(self.rule.cooldown_s * 1e9)
            st.cooldown_left_s = self._cooldown_ns / 1e9
            return st
        st.reason = f'유지 중 {st.hold_s:.1f}/{self.rule.hold_s:.1f} s (거리 {distance:.2f} m)'
        return st
