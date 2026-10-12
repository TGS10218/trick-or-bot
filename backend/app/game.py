import asyncio
from copy import deepcopy
import json
import logging
import math
import time

from .bridge import Bridge
from .levels import ensure_level_unchanged, LevelConfigError

log = logging.getLogger("game")

CHECK_PERIOD = 0.1  # 10 Hz. 획득 판정 → 화면 사라짐 0.5 s 예산에서 판정 지연이 최대 0.1 s
START_WAIT_S = 2.0  # START 수락 후 GameState가 run으로 바뀌기 전에 다른 화면이 시작해 버리지 않게 막는 시간
T0_TOLERANCE_S = 0.5  # GameState 경과시간으로 다시 계산한 시작 시각이 이만큼 어긋나면 화면에 다시 보낸다

# tob_interfaces/msg/GameState.msg phase → 화면 상태. 웹에는 일시정지 화면이 없어 PAUSED는 run으로 보인다
PHASE_TO_WEB = {0: "ready", 1: "run", 2: "run", 3: "clear", 4: "over"}
# game_manager(tob_game/rules.py) 실패 사유 → 화면이 구분하는 사유
REASON_TO_WEB = {"하트 소진": "caught", "제한시간 초과": "timeout"}


class Game:
    """ROS 판정 상태를 화면에 전달한다. mock 모드에서만 자체 판정한다.

    상태: ready(시작 전) → run(진행 중) → clear(탈출 성공) | over(시간 초과)
    사탕을 모두 모으면 탈출 가능하며 탈출존 안이면 같은 주기에 성공한다.

    bridge.remote_game(ROS)이면 판정은 game_manager가 하고, 여기서는 GameState를 같은 화면 메시지로 옮긴다.
    이때 탈출문은 사탕을 다 모으면 바로 열린다 (game_manager에는 문 앞 대기 규칙이 없다).
    """

    def __init__(self, level: dict, bridge: Bridge):
        self.bridge = bridge
        self.level = deepcopy(level)
        self.lv = int(level["lv"])
        self.duration = float(level["time_limit_s"])
        self.radius = float(level["pick_radius_m"])
        self.candies = {c["id"]: (float(c["x"]), float(c["y"])) for c in level["candies"]}
        g = level["gate"]
        self.gate = (float(g["x"]), float(g["y"]))
        self.enter_r = float(level["gate_enter_r"])
        self.max_hearts = int(level["hearts"])

        self.clients: set = set()              # /ws/game 연결들
        self.on_end = None                     # clear·over 때 호출 (로봇 정지)
        self._starting = False                 # game_manager START 응답을 기다리는 중
        self._start_wait = 0.0                 # START가 받아들여진 뒤 GameState가 run이 될 때까지 이 시각까지 기다린다
        self.round_id = ""                     # game_manager 회차 ID (remote_game일 때만)
        self._reset_round()
        self.state = "ready"
        self.reason: str | None = None
        self.last_clear: dict | None = None    # 마지막 클리어 {lv, time, saved}. 닉네임 저장에 쓴다
        self._boo_hud_hold = 0.0               # mock HUD 미리보기로 부우 값을 넣었으면 이 시각까지 자동 갱신을 멈춘다

    def _reset_round(self) -> None:
        self.collected: dict[str, float] = {}  # id → 판정 시각 (서버 time.time())
        self.t0: float | None = None           # 시작 시각
        self.t_end: float | None = None        # clear·over 시각
        self.opened_at: float | None = None    # 문이 열린 시각
        # HUD: 하트·부우 상태·의심 게이지·CCTV 감지. 부우 상태·게이지는 run()이 bridge.boo_state()로 채운다
        self.hud = {"hp": self.max_hearts, "bs": "patrol", "sg": 0.0, "cc": 0}

    @property
    def in_progress(self) -> bool:
        """누군가 플레이 중인 판: 시작 요청 중이거나 시작 전(ready)이 아닌 상태. 다른 화면은 관전으로 들어온다."""
        return self.state != "ready" or self._starting or time.monotonic() < self._start_wait

    # ---- 보내는 메시지 ----
    async def broadcast(self, msg: str) -> None:
        for ws in list(self.clients):
            try:
                await ws.send_text(msg)
            except Exception:
                self.clients.discard(ws)

    def collected_msg(self) -> str:
        return json.dumps({"t": "cds", "ids": list(self.collected)})

    def state_msg(self) -> str:
        # 남은 시간은 보내지 않는다. 시작 시각과 길이만 주면 브라우저가 카운트다운한다
        msg = {"t": "st", "s": self.state, "dur": self.duration}
        if self.t0 is not None:
            msg["t0"] = round(self.t0, 3)
        if self.t_end is not None:
            msg["el"] = round(self.t_end - self.t0, 2)  # 걸린 시간 (클리어 기록)
        if self.reason:
            msg["r"] = self.reason
        return json.dumps(msg)

    def hud_msg(self) -> str:
        return json.dumps({"t": "hud", **self.hud, "max": self.max_hearts}, separators=(",", ":"))

    async def set_hud(self, **changes) -> None:
        """바뀐 값이 있을 때만 보낸다. bs = patrol|suspect|chase|search|return, sg = 의심 0~1, cc = CCTV 감지 0/1"""
        if "sg" in changes:
            changes["sg"] = round(min(1.0, max(0.0, float(changes["sg"]))), 2)
        changed = {k: v for k, v in changes.items() if k in self.hud and self.hud[k] != v}
        if changed:
            self.hud.update(changed)
            await self.broadcast(self.hud_msg())

    def hold_boo_hud(self, seconds: float) -> None:
        """mock HUD 미리보기용: 잠시 동안 부우 상태·게이지를 자동으로 덮어쓰지 않는다."""
        self._boo_hud_hold = time.monotonic() + seconds

    async def _sync_boo(self) -> None:
        """부우 상태·의심 게이지를 HUD로 옮긴다. 진행 중이 아니거나, 값이 없거나, 다른 회차 값이면 순찰·0."""
        running = self.state == "run"
        st = self.bridge.boo_state(running)
        if time.monotonic() < self._boo_hud_hold:
            return
        if not running or st is None or (self.bridge.remote_game and st["round"] != self.round_id):
            await self.set_hud(bs="patrol", sg=0.0)
        else:
            await self.set_hud(bs=st["bs"], sg=st["sg"])

    async def hit(self) -> None:
        """부우에게 맞음: 하트 1개 감소. 0이 되면 게임오버 (체포 판정 기준은 아직 미정)"""
        if self.state != "run" or self.hud["hp"] <= 0:
            return
        self.hud["hp"] -= 1
        log.info("피격: 하트 %d/%d", self.hud["hp"], self.max_hearts)
        await self.broadcast(json.dumps({"t": "hit", "hp": self.hud["hp"]}))
        await self.broadcast(self.hud_msg())
        if self.hud["hp"] == 0:
            await self._set_state("over", "caught")

    def gate_msg(self) -> str:
        # 메시지 형식은 유지한다. 대기 필드는 호환용이며 판정에 쓰지 않는다.
        return json.dumps({"t": "gt", "op": round(self.opened_at, 3) if self.opened_at else None,
                           "dw": None, "need": 0.0})

    # ---- 상태 변경 ----
    async def _set_state(self, state: str, reason: str | None = None) -> None:
        self.state, self.reason = state, reason
        self._start_wait = 0.0
        if state in ("clear", "over"):
            self.t_end = time.time()
            if state == "clear":
                self.last_clear = {"lv": self.lv, "time": round(self.t_end - self.t0, 2), "saved": False}
            if self.on_end:
                self.on_end()
        log.info("상태 %s%s", state, f" ({reason})" if reason else "")
        await self.broadcast(self.state_msg())

    async def start(self) -> str | None:
        """회차 시작. game_manager가 START를 거절하면 시작하지 않고 사유를 돌려준다."""
        if self.state == "run" or self._starting:
            return None
        try:
            ensure_level_unchanged(self.level)
        except LevelConfigError as exc:
            log.warning("시작 거절: %s", exc)
            return str(exc)
        self._starting = True
        try:
            accepted, message = await self.bridge.request_start(self.lv)
        finally:
            self._starting = False
        if not accepted:
            log.warning("시작 거절: %s", message)
            return message or "게임 관리자가 시작을 거절했습니다"
        if self.bridge.remote_game:
            self._start_wait = time.monotonic() + START_WAIT_S
            return None  # 화면 상태는 다음 GameState로 바뀐다
        self.bridge.reset_pumpkin()
        self._reset_round()
        self.t0 = time.time()
        await self.broadcast(self.collected_msg())
        await self.broadcast(self.gate_msg())
        await self.broadcast(self.hud_msg())
        await self._set_state("run")

    async def reset(self) -> str | None:
        """시작 전 상태로. game_manager가 RESET을 거절하면 사유를 돌려준다."""
        if self.bridge.remote_game:
            accepted, message = await self.bridge.request_reset(self.round_id)
            if not accepted:
                log.warning("초기화 거절: %s", message)
                return message or "게임 관리자가 초기화를 거절했습니다"
            return None  # 화면 상태는 다음 GameState로 바뀐다
        self.bridge.reset_pumpkin()
        self._reset_round()
        await self.broadcast(self.collected_msg())
        await self.broadcast(self.gate_msg())
        await self.broadcast(self.hud_msg())
        await self._set_state("ready")
        return None

    # ---- 판정 루프 ----
    async def run(self) -> None:
        while True:
            await asyncio.sleep(CHECK_PERIOD)
            if self.bridge.remote_game:
                if (gs := self.bridge.game_state()) is not None:
                    await self._sync(gs)
                await self._sync_boo()
                continue
            await self._sync_boo()
            if self.state != "run":
                continue
            now = time.time()
            if now >= self.t0 + self.duration:
                await self._set_state("over", "timeout")
                continue
            pose = self.bridge.pumpkin_pose()
            if pose is None:
                continue
            x, y, _ = pose
            await self._check_candies(x, y, now)
            if len(self.collected) == len(self.candies):
                await self._check_gate(x, y, now)

    async def _sync(self, gs: dict) -> None:
        """game_manager의 GameState를 기존 화면 메시지(st·cds·cd·gt·hud·hit)로 옮긴다. 바뀐 것만 보낸다."""
        now = time.time()
        if gs["round_id"] != self.round_id:
            # 새 회차 또는 초기화: 이전 회차의 사탕·하트·문 표시를 지운다
            self.round_id = gs["round_id"]
            self._reset_round()
            await self.broadcast(self.collected_msg())
            await self.broadcast(self.gate_msg())
            await self.broadcast(self.hud_msg())
        for cid in gs["collected"]:
            if cid not in self.collected:
                self.collected[cid] = now
                log.info("획득 %s (game_manager, %d/%d)", cid, len(self.collected), gs["candy_total"])
                await self.broadcast(json.dumps(
                    {"t": "cd", "id": cid, "n": len(self.collected), "ts": round(now, 4)}))
        if gs["max_hp"] and (gs["max_hp"] != self.max_hearts or gs["hp"] != self.hud["hp"]):
            if gs["hp"] < self.hud["hp"]:
                log.info("피격 (game_manager): 하트 %d/%d", gs["hp"], gs["max_hp"])
                await self.broadcast(json.dumps({"t": "hit", "hp": gs["hp"]}))
            self.max_hearts, self.hud["hp"] = gs["max_hp"], gs["hp"]
            await self.broadcast(self.hud_msg())
        if gs["exit_enabled"] and self.opened_at is None:
            self.opened_at = now
            await self.broadcast(self.gate_msg())

        state = PHASE_TO_WEB.get(gs["phase"], "ready")
        if gs["elapsed_s"] + gs["remaining_s"] > 0:
            self.duration = round(gs["elapsed_s"] + gs["remaining_s"], 2)
        # 브라우저는 시작 시각 t0으로 카운트다운한다. 경과시간에서 거꾸로 계산하고 어긋날 때만 다시 보낸다
        t0 = now - gs["elapsed_s"] if state != "ready" else None
        t0_moved = t0 is not None and (self.t0 is None or abs(self.t0 - t0) > T0_TOLERANCE_S)
        if state != self.state:
            self.t0 = t0
            await self._set_state(state, REASON_TO_WEB.get(gs["reason"], gs["reason"]) or None)
        elif state == "run" and t0_moved:
            self.t0 = t0
            await self.broadcast(self.state_msg())

    async def _check_candies(self, x: float, y: float, now: float) -> None:
        for cid, (cx, cy) in self.candies.items():
            if cid in self.collected:
                continue
            d = math.hypot(x - cx, y - cy)
            if d <= self.radius:
                self.collected[cid] = now
                log.info("획득 %s (거리 %.2f m, %d/%d) 판정 시각 %.3f",
                         cid, d, len(self.collected), len(self.candies), now)
                await self.broadcast(json.dumps(
                    {"t": "cd", "id": cid, "n": len(self.collected), "ts": round(now, 4)}))

    async def _check_gate(self, x: float, y: float, now: float) -> None:
        if len(self.collected) != len(self.candies):
            return
        if self.opened_at is None:
            self.opened_at = now
            log.info("모든 사탕 획득: 탈출 가능")
            await self.broadcast(self.gate_msg())
        if math.hypot(x - self.gate[0], y - self.gate[1]) <= self.enter_r:
            await self._set_state("clear")
