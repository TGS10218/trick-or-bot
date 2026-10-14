# WASD 키 비트마스크를 이동 명령(선속도·각속도)으로 바꿔 일정 주기로 발행하고, 입력이 끊기면 정지한다.
# 플레이어 조작과 관리자 강제 회수가 같이 쓴다.

import asyncio
import logging
import time
from collections.abc import Callable

log = logging.getLogger("teleop")

# 브라우저가 보내는 키 비트마스크
W, A, S, D = 1, 2, 4, 8


class Teleop:
    """WASD 비트마스크 → 이동 명령. 키를 누르는 동안 일정 주기로 발행하고, 입력이 끊기면 정지한다.

    send_fn(lin, ang)으로 발행하므로 플레이어(펌킨 이동 요청)와 관리자 회수(펌킨·부우)에 같이 쓴다.
    locked이면 키 입력을 무시하고 발행하지 않는다 (다른 쪽이 같은 로봇을 조작 중이거나 비상 정지 중).
    """

    def __init__(self, send_fn: Callable[[float, float], None], cfg: dict, name: str):
        """발행 함수와 로봇 설정(속도 상한·발행 주기·watchdog)으로 만든다."""
        self.send = send_fn
        self.name = name
        self.max_lin = float(cfg["max_lin"])
        self.max_ang = float(cfg["max_ang"])
        self.period = 1.0 / float(cfg["cmd_rate_hz"])
        self.watchdog = float(cfg["watchdog_s"])
        self.mask = 0
        self.last_rx = 0.0
        self.owner = None  # 조작권을 가진 연결 하나
        self.locked = False

    def _velocity(self, mask: int) -> tuple[float, float]:
        """비트마스크 → (선속도, 각속도). 반대 방향 키를 같이 누르면 0."""
        lin = self.max_lin * ((mask & W > 0) - (mask & S > 0))
        ang = self.max_ang * ((mask & A > 0) - (mask & D > 0))
        return lin, ang

    def set_locked(self, on: bool, reason: str) -> None:
        """잠그기 전에 한 번 정지시킨다. 잠긴 동안은 같은 로봇의 다른 발행자를 0으로 덮지 않는다."""
        if on and not self.locked:
            self.halt(reason)
        self.locked = on

    def on_keys(self, mask: int) -> None:
        """키 상태를 받는다. 바뀌었으면 다음 주기를 기다리지 않고 바로 발행한다."""
        if self.locked:
            return
        self.last_rx = time.monotonic()
        if mask != self.mask:
            self.mask = mask
            self.send(*self._velocity(mask))

    def on_heartbeat(self) -> None:
        """키를 계속 누르고 있다는 신호. watchdog 시각만 갱신한다."""
        self.last_rx = time.monotonic()

    def halt(self, reason: str) -> None:
        """정지 명령을 보낸다. 잠금 중이면 다른 조작자를 덮지 않게 보내지 않는다."""
        if self.mask:
            log.info("%s 정지: %s", self.name, reason)
        self.mask = 0
        if not self.locked:
            self.send(0.0, 0.0)

    async def run(self) -> None:
        """주기마다 누른 키의 속도를 다시 발행하고, 입력이 watchdog 시간 넘게 끊기면 정지한다."""
        while True:
            await asyncio.sleep(self.period)
            if self.locked:
                self.mask = 0
                continue
            if not self.mask:
                continue
            if time.monotonic() - self.last_rx > self.watchdog:
                self.halt(f"입력 {self.watchdog}s 끊김")
            else:
                self.send(*self._velocity(self.mask))
