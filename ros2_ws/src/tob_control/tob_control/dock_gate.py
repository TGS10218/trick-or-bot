"""도크에서 나온 뒤 로봇이 멈출 때까지 초기 위치 알림을 미루는 판단 모듈(ROS 의존 없음).

[역할]
boo_controller_node가 AMCL에 초기 위치(initialpose)를 알려도 되는 시점인지 판단한다.
[왜 필요한가]
로봇은 도크 위에서 레벨 YAML의 시작 방향과 180° 반대를 보고 있고, 언도킹하는 동안 후진하며 180° 돈다
(2026-10-13 실측 bag_real44_261013_173808: odom 방향 -1° → 178°, 위치 변화 0.12 m).
도크 위에서 시작 위치(방향 +90°)를 알리면 AMCL이 180° 틀린 자세를 믿고, 언도킹 뒤 위치가 0.7 m 어긋나
(-3.41, -1.70) → (-4.09, -1.67) Nav2 planner가 "Failed to create plan"으로 계속 실패한다. 그래서 다음을 모두 만족할 때만 알린다.
  ① dock_status의 is_docked가 거짓(도크 밖)이다.
  ② 마지막으로 움직인 뒤 settle_s 동안 가만히 있었다(언도킹의 후진·회전이 끝났다).
[입출력]
입력: update_docked(도킹 여부, 시각), update_motion(선속도, 각속도, 시각), ready(현재 시각).
출력: ready()가 (알려도 되는가, 이유 문장)을 돌려준다.
[실패 처리]
dock_status를 status_wait_s 안에 한 번도 못 받으면(시뮬레이션처럼 Create 3가 없는 환경) 확인을 생략하고 허용한다.
odom을 한 번도 못 받았으면 움직임 확인을 생략한다.
"""

from typing import Optional, Tuple


class UndockGate:
    """도킹 해제와 정지를 확인해 초기 위치를 알려도 되는 시점을 알려 준다."""

    def __init__(self, born_s: float, status_wait_s: float = 5.0, settle_s: float = 2.0,
                 speed_eps: float = 0.01, yaw_rate_eps: float = 0.03) -> None:
        self._born = born_s
        self._status_wait = status_wait_s
        self._settle = settle_s
        self._speed_eps = speed_eps
        self._yaw_eps = yaw_rate_eps
        self._docked: Optional[bool] = None
        self._last_motion: Optional[float] = None    # 마지막으로 움직임이 보인 시각
        self._odom_seen = False

    def update_docked(self, docked: bool) -> None:
        """dock_status를 받을 때마다 부른다."""
        self._docked = docked

    def update_motion(self, speed: float, yaw_rate: float, now_s: float) -> None:
        """odom을 받을 때마다 부른다. 선속도(m/s)나 각속도(rad/s)가 기준보다 크면 움직이는 것으로 기록한다."""
        self._odom_seen = True
        if abs(speed) > self._speed_eps or abs(yaw_rate) > self._yaw_eps:
            self._last_motion = now_s

    def ready(self, now_s: float) -> Tuple[bool, str]:
        """초기 위치를 알려도 되면 (True, ''), 아니면 (False, 기다리는 이유)."""
        if self._docked is None:
            if now_s - self._born >= self._status_wait:
                return True, ''     # dock_status가 없는 환경(시뮬레이션 등)이라 확인하지 않는다
            return False, 'dock_status를 아직 못 받았다'
        if self._docked:
            return False, '로봇이 도크 위에 있다(언도킹 전에 알리면 방향이 180° 틀린다)'
        if self._odom_seen and self._last_motion is not None and now_s - self._last_motion < self._settle:
            return False, f'언도킹 동작이 끝나기를 기다린다(마지막 움직임 {now_s - self._last_motion:.1f} s 전, {self._settle:.1f} s 정지 필요)'
        return True, ''
