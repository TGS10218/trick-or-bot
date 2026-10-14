# 게임 회차(Game) 상태 관리. 시작·일시정지·재개·종료, mock 모드의 사탕·트릿존·아이템(모래시계·망토) 판정,
# HUD·상호작용 메시지 방송을 맡는다. ROS 모드에서는 game_manager의 GameState를 화면으로 옮기기만 한다.

import asyncio
from copy import deepcopy
import json
import logging
import math
import time
from uuid import uuid4

from .bridge import Bridge
from .levels import ensure_level_unchanged, LevelConfigError, interaction_rules

log = logging.getLogger("game")

CHECK_PERIOD = 0.1  # 10 Hz. 획득 판정 → 화면 사라짐 0.5 s 예산에서 판정 지연이 최대 0.1 s
START_WAIT_S = 2.0  # START 수락 후 GameState가 run으로 바뀌기 전에 다른 화면이 시작해 버리지 않게 막는 시간
T0_TOLERANCE_S = 0.5  # GameState 경과시간으로 다시 계산한 시작 시각이 이만큼 어긋나면 화면에 다시 보낸다

# tob_interfaces/msg/GameState.msg phase → 화면 상태. PAUSED 시간은 서버 경과시간으로 고정한다.
PHASE_TO_WEB = {0: "ready", 1: "run", 2: "paused", 3: "clear", 4: "over"}
# game_manager(tob_game/rules.py) 실패 사유 → 화면이 구분하는 사유
REASON_TO_WEB = {"하트 소진": "caught", "제한시간 초과": "timeout"}
# 두 로봇의 <ns>/start_ready(return_home_node가 초기 위치·언도킹을 끝내면 참)가 모두 참이어야 시작한다.
# 아직 못 받았으면(None) 준비되지 않은 것으로 본다. 키는 준비되지 않은 로봇들
NOT_READY_MSG = {
    ("pumpkin",): "아직 펌킨이 준비되지 않았습니다.",
    ("boo",): "아직 부우가 준비되지 않았습니다.",
    ("pumpkin", "boo"): "아직 펌킨과 부우가 준비되지 않았습니다.",
}


class Game:
    """ROS 판정 상태를 화면에 전달한다. mock 모드에서만 자체 판정한다.

    상태: ready(시작 전) → run(진행 중) ↔ paused(일시정지) → clear(탈출 성공) | over(실패)
    일시정지 중에는 판정·게임 시간·효과 시간이 멈추고, 종료하면 기록 없이 ready로 돌아간다.
    사탕을 모두 모으고 트릿존(있는 레벨만)을 모두 완료하면 탈출 가능하며 탈출존 안이면 같은 주기에 성공한다.
    트릿존은 펌킨이 반경 안에 머문 시간을 존마다 누적해 hold초에 닿으면 완료한다 (나갔다 와도 이어서 센다).

    bridge.remote_game(ROS)이면 판정은 game_manager가 하고, 여기서는 GameState를 같은 화면 메시지로 옮긴다.
    이때 탈출문은 game_manager의 exit_enabled(사탕 + 트릿존)를 따른다 (문 앞 대기 규칙은 없다).
    트릿존 완료도 GameState.completed_treat_ids를 받아 같은 tz 메시지로 옮긴다.
    """

    def __init__(self, level: dict, bridge: Bridge, level_configs=None):
        """레벨 스냅샷과 브리지로 ready 상태의 회차를 만든다."""
        self.bridge = bridge
        self.level_configs = deepcopy(level_configs or {int(level['lv']): level})
        self._configure(level)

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
        self._last_ready_msg = ""              # 바뀔 때만 화면에 다시 보낸다

    def _configure(self, level):
        """이번 회차에 쓸 레벨 설정을 적용한다. 로봇에 위치를 보내거나 초기화하지는 않는다."""
        self.level = deepcopy(level)
        self.lv = int(level["lv"])
        self.duration = float(level["time_limit_s"])
        self.radius = float(level["pick_radius_m"])
        self.candies = {c["id"]: (float(c["x"]), float(c["y"])) for c in level["candies"]}
        self.treat_zones = {z["id"]: (float(z["x"]), float(z["y"]), float(z["r"]), float(z["hold"]))
                            for z in level.get("treat_zones", [])}
        g = level["gate"]
        self.gate = (float(g["x"]), float(g["y"]))
        self.enter_r = float(level["gate_enter_r"])
        self.max_hearts = int(level["hearts"])

    def _reset_round(self) -> None:
        """회차별 값(사탕·트릿존·아이템·시간·HUD)을 처음 상태로 되돌린다."""
        self.duration = float(self.level['time_limit_s'])
        self.interactions = interaction_rules.new_state()
        self.interactions_linked = not self.bridge.remote_game
        self._remote_timer_elapsed = 0.0
        self._remote_frozen = False
        self._remote_cloaked = False
        self._raw_webcams = {}
        self._webcam_context = None
        self._webcam_invalid_level = False
        self._unknown_webcam_zones = set()
        self._reset_webcam_observations()
        # 웹캠 id(zone id) = 레벨 YAML layout.art_zones.webcam의 id. 2026-10-14부터 ROS 웹캠 관측의 출처
        # (TargetObservation.source = camera_mapping.yaml의 camera_id)와 같은 webcam1/webcam2를 쓴다.
        # 옛 id: webcam-2-1(왼쪽) → webcam2, webcam-3-2(오른쪽) → webcam1. Lv2는 webcam2 하나, Lv3~5는 둘.
        # 출처와 존의 연결은 config/robot.yaml의 webcam_ui.cameras[].zone_id가 정한다.
        self.webcams = {zone['id']: {'id': zone['id'], 'detected': False, 'target': None,
                        'source': 'unlinked' if self.bridge.remote_game else 'mock'}
                        for zone in self.level.get('art_zones', {}).get('webcam', [])}
        self.collected: dict[str, float] = {}  # id → 판정 시각 (서버 time.time())
        self.treated: dict[str, float] = {}    # 완료한 트릿존 id → 완료 시각
        self.t0: float | None = None           # 시작 시각
        self.t_end: float | None = None        # clear·over 시각
        self.paused_elapsed: float | None = None  # PAUSED 경과시간 (브라우저 시계로 계산하지 않음)
        self.paused_at: float | None = None    # mock 일시정지 시각. 재개하면 그만큼 t0을 미룬다
        self.opened_at: float | None = None    # 문이 열린 시각
        # HUD: 하트·부우 상태·의심 게이지·CCTV 감지. 부우 상태·게이지는 run()이 bridge.boo_state()로 채운다
        self.hud = {"hp": self.max_hearts, "bs": "patrol", "sg": 0.0, "cc": 0, "dash": False}

    @property
    def in_progress(self) -> bool:
        """누군가 플레이 중인 판: 시작 요청 중이거나 시작 전(ready)이 아닌 상태. 다른 화면은 관전으로 들어온다."""
        return self.state != "ready" or self._starting or time.monotonic() < self._start_wait

    # ---- 보내는 메시지 ----
    async def broadcast(self, msg: str) -> None:
        """모든 /ws/game 화면에 보낸다. 보내기에 실패한 연결은 목록에서 뺀다."""
        # 모든 회차 메시지에 레벨을 표시한다. 서로 다른 레벨 화면이 같은
        # 소켓 채널을 보더라도 다른 회차의 사탕·문·하트를 섞지 않는다.
        payload = json.loads(msg)
        payload['lv'] = self.lv
        msg = json.dumps(payload)
        for ws in list(self.clients):
            try:
                await ws.send_text(msg)
            except Exception:
                self.clients.discard(ws)

    def collected_msg(self) -> str:
        """이미 먹은 사탕 목록 (cds)."""
        return json.dumps({"t": "cds", "ids": list(self.collected), "lv": self.lv})

    def treated_msg(self) -> str:
        """완료한 트릿존 목록 (tzs)."""
        return json.dumps({"t": "tzs", "ids": list(self.treated), "lv": self.lv})

    def gate_msg(self) -> str:
        """탈출문이 열린 시각 (gt). 아직 안 열렸으면 op가 null."""
        # 메시지 형식은 유지한다. 대기 필드는 호환용이며 판정에 쓰지 않는다.
        return json.dumps({"t": "gt", "op": round(self.opened_at, 3) if self.opened_at else None,
                           "dw": None, "need": 0.0, "lv": self.lv})

    def state_msg(self) -> str:
        """상태·시작 시각·경과 시간 (st). 화면은 t0로 카운트다운한다."""
        # 진행 중에는 t0으로 보간한다. 일시정지·종료 시에는 el에서 시간을 멈춘다.
        msg = {"t": "st", "s": self.state, "dur": self.duration, "lv": self.lv, "round": self.round_id}
        if self.t0 is not None:
            msg["t0"] = round(self.t0 + (0 if self.bridge.remote_game else self.interactions['frozen_total_s']), 3)
        if self.state == "paused" and self.paused_elapsed is not None:
            msg["el"] = round(self.paused_elapsed, 2)
        elif self.t_end is not None:
            msg["el"] = round(self.t_end - self.t0 - (0 if self.bridge.remote_game else self.interactions['frozen_total_s']), 2)
        if self._freeze_active():
            msg['frozen'] = True
            msg['el'] = round(self._timer_elapsed(), 3)
        if self.reason:
            msg["r"] = self.reason
        return json.dumps(msg)

    def not_ready(self) -> str | None:
        """start_ready가 참이 아닌 로봇이 있으면 화면에 보일 안내 문구, 둘 다 준비되면 None."""
        robots = tuple(r for r in ("pumpkin", "boo") if self.bridge.robot_status(r)["start_ready"] is not True)
        return NOT_READY_MSG[robots] if robots else None

    def ready_msg(self) -> str:
        """시작 준비 안내 (sr). m이 null이면 두 로봇 모두 준비 완료."""
        return json.dumps({"t": "sr", "m": self.not_ready()}, ensure_ascii=False, separators=(",", ":"))

    def hud_msg(self) -> str:
        """하트·부우 상태·의심 게이지·CCTV (hud)."""
        return json.dumps({"t": "hud", **self.hud, "max": self.max_hearts, "lv": self.lv}, separators=(",", ":"))

    def interactions_msg(self) -> str:
        """트릿존·아이템·웹캠·효과(모래시계·망토) 상태 (interactions)."""
        return json.dumps({'t': 'interactions', 'lv': self.lv, 'round': self.round_id,
                           'status': 'authoritative' if self.interactions_linked else 'unlinked',
                           'tracking': 'unlinked',  # 외부 카메라 추적은 아직 연결되지 않았다
                           **interaction_rules.snapshot(self.level['_common_level']['layout'], self.interactions),
                           'webcams': list(self.webcams.values()),
                           'effects': {'freeze_remaining_s': self.interactions['freeze_remaining_s'],
                                       'boo_frozen': self._freeze_active(),
                                       'pumpkin_cloaked': self._cloak_active(),
                                       'cloak_remaining_s': self.interactions['cloak_remaining_s'],
                                       'cloak_blocks_webcams': self.interactions['cloak_blocks_webcams']}}, separators=(',', ':'))

    # ---- 시간·효과 상태 ----
    def _timer_elapsed(self):
        """게임 시계 경과 시간. ROS는 GameState 값, mock은 규칙 모듈이 계산한 값."""
        return self._remote_timer_elapsed if self.bridge.remote_game else interaction_rules.timer_elapsed(self.interactions)

    def _freeze_active(self):
        """모래시계 효과(부우 멈춤)가 진행 중인지."""
        return self.state in ('run', 'paused') and (self._remote_frozen if self.bridge.remote_game
                                                   else self.interactions['freeze_remaining_s'] > 0)

    def _cloak_active(self):
        """망토 효과가 진행 중인지."""
        return self.state in ('run', 'paused') and (self._remote_cloaked if self.bridge.remote_game
                                                   else self.interactions['cloak_remaining_s'] > 0)

    def _sync_mock_freeze(self):
        if not self.bridge.remote_game and hasattr(self.bridge, 'set_boo_frozen'):
            self.bridge.set_boo_frozen(self.state != 'run' or self._freeze_active())
        if not self.bridge.remote_game and hasattr(self.bridge, 'set_pumpkin_cloaked'):
            self.bridge.set_pumpkin_cloaked(self._cloak_active())

    def _reset_webcam_observations(self):
        # Older/mock bridges have no external camera cache. Never replay samples
        # from before a round, phase or effective cloak boundary.
        reset = getattr(self.bridge, 'reset_webcam_observations', None)
        if reset is not None:
            reset()

    async def _sync_webcams(self, *, publish=True):
        """Read camera snapshots on the asyncio loop; no pose/fan inference."""
        blocked = self._cloak_active() and self.interactions['cloak_blocks_webcams']
        context = (self.lv, self.round_id, self.state, blocked, self._webcam_invalid_level)
        before = deepcopy(self.webcams)
        if context != self._webcam_context:
            self._webcam_context = context
            self._reset_webcam_observations()
            # Mock raw reports remain diagnostic only; they are never replayed
            # into effective state, including on resume or cloak expiry.
            for webcam in self.webcams.values():
                webcam.update(detected=False, target=None)

        active = self.state == 'run' and not blocked and not self._webcam_invalid_level
        if self.bridge.remote_game:
            read = getattr(self.bridge, 'webcam_observations', None)
            observations = read() if read is not None else {}
            for zone_id in observations.keys() - self.webcams.keys():
                if zone_id not in self._unknown_webcam_zones:
                    log.warning('웹캠 UI 매핑 %s: 현재 레벨 %s에 없는 존이므로 표시하지 않습니다', zone_id, self.lv)
                    self._unknown_webcam_zones.add(zone_id)
            for zone_id in self.webcams:
                observed = observations.get(zone_id)
                detected = active and observed is not None and observed.get('detected') is True
                self.webcams[zone_id] = {
                    'id': zone_id, 'detected': bool(detected),
                    'target': deepcopy(observed.get('target')) if detected else None,
                    'source': observed['source'] if observed is not None else 'unlinked',
                }
        elif not active:
            for webcam in self.webcams.values():
                webcam.update(detected=False, target=None)
        await self.set_hud(cc=int(any(value['detected'] for value in self.webcams.values())))
        changed = before != self.webcams
        if changed and publish:
            await self.broadcast(self.interactions_msg())
        return changed

    async def refresh_webcams(self):
        """Refresh expiry and authoritative gates before a WS initial snapshot."""
        if self.bridge.remote_game and (gs := self.bridge.game_state()) is not None:
            await self._sync(gs)
        await self._sync_webcams()

    async def mock_webcam(self, camera_id, detected, target=None, *, round_id=None):
        """Explicit mock observations only; never infer detection from fan overlap."""
        if self.bridge.remote_game:
            raise ValueError('실물 웹캠 인식 경로에는 mock 입력을 사용할 수 없습니다')
        if self.state != 'run':
            raise ValueError('진행 중인 mock 회차가 필요합니다')
        if round_id is not None and round_id != self.round_id:
            raise ValueError('현재 회차와 다른 웹캠 이벤트입니다')
        if camera_id not in self.webcams:
            raise ValueError('현재 레벨에 없는 웹캠 ID입니다')
        if detected and (not isinstance(target, dict) or any(
                type(target.get(axis)) not in (int, float) or not math.isfinite(target[axis])
                for axis in ('x', 'y'))):
            raise ValueError('감지한 펌킨의 유효한 지도 좌표 x/y가 필요합니다')
        await self._sync_webcams(publish=False)
        before = deepcopy(self.webcams)
        self._raw_webcams[camera_id] = {'detected': bool(detected), 'target': deepcopy(target)}
        blocked = self._cloak_active() and self.interactions['cloak_blocks_webcams']
        detected = bool(detected) and not blocked
        self.webcams[camera_id] = {'id': camera_id, 'detected': bool(detected),
                                   'target': {axis: target[axis] for axis in ('x', 'y')} if detected else None,
                                   'source': 'mock'}
        await self.set_hud(cc=int(any(value['detected'] for value in self.webcams.values())))
        if before != self.webcams:
            await self.broadcast(self.interactions_msg())

    async def _check_interactions(self, position, elapsed_s):
        if self.state != 'run' or self.bridge.remote_game:
            return
        before = self.interactions_msg()
        was_frozen = self._freeze_active()
        was_cloaked = self._cloak_active()
        interaction_rules.advance(self.level['_common_level']['layout'], self.interactions,
                                  elapsed_s, position, time_limit_s=self.duration)
        now = time.time()
        for zid in interaction_rules.completed_treat_ids(self.level['_common_level']['layout'], self.interactions):
            if zid not in self.treated:
                self.treated[zid] = now
                await self.broadcast(json.dumps({'t': 'tz', 'id': zid, 'n': len(self.treated), 'ts': round(now, 4)}))
        self._sync_mock_freeze()
        await self._sync_cloak_change(was_cloaked)
        if was_frozen != self._freeze_active():
            await self.broadcast(self.state_msg())
        if self.interactions_msg() != before:
            await self.broadcast(self.interactions_msg())

    async def _sync_cloak_change(self, was_cloaked):
        if was_cloaked != self._cloak_active():
            await self._sync_webcams(publish=False)
            await self._sync_boo()

    async def use_item(self, kind: str = 'hourglass') -> bool:
        """먹어 둔 아이템(kind = hourglass | cloak)을 쓴다. 진행 중이 아니거나 가진 게 없거나 같은 효과가 이미 진행 중이면 조용히 무시한다.

        ROS 모드에서는 game_manager가 판정하고 결과는 다음 GameState로 돌아온다.
        """
        layout = self.level['_common_level']['layout']
        if self.state != 'run' or not interaction_rules.holds_item(self.interactions, layout, kind):
            return False
        if self.bridge.remote_game:
            if not self.interactions_linked or not interaction_rules.can_use_item(self.interactions, layout, kind):
                return False
            accepted, message = await self.bridge.request_use_item(self.round_id, kind)
            if not accepted:
                log.info('아이템 사용 거절: %s', message)
            return accepted
        return await self._mock_use_item(layout, kind)

    async def set_hud(self, **changes) -> None:
        """바뀐 값이 있을 때만 보낸다. bs = patrol|suspect|chase|search|return, sg = 의심 0~1, cc = CCTV 감지 0/1,
        dash = 부우가 돌진 중 (Lv5, 수색 상태로 온다)"""
        if "sg" in changes:
            changes["sg"] = round(min(1.0, max(0.0, float(changes["sg"]))), 2)
        changed = {k: v for k, v in changes.items() if k in self.hud and self.hud[k] != v}
        if changed:
            self.hud.update(changed)
            await self.broadcast(self.hud_msg())

    async def _sync_boo(self) -> None:
        """부우 상태·의심 게이지를 HUD로 옮긴다. 진행 중이 아니거나, 값이 없거나, 다른 회차 값이면 순찰·0."""
        running = self.state == "run"
        st = self.bridge.boo_state(running)
        if time.monotonic() < self._boo_hud_hold and not self._cloak_active():
            return
        if not running or st is None or (self.bridge.remote_game and st["round"] != self.round_id):
            await self.set_hud(bs="patrol", sg=0.0, dash=False)
        else:
            await self.set_hud(bs=st["bs"], sg=st["sg"], dash=st.get("dash", False))  # mock에는 돌진이 없다

    # ---- 상태 변경 ----
    async def _set_state(self, state: str, reason: str | None = None) -> None:
        """상태를 바꾸고 방송한다. 종료(clear·over)면 기록을 남기고 로봇을 멈춘다."""
        self.state, self.reason = state, reason
        await self._sync_webcams(publish=False)
        self._sync_mock_freeze()
        self._start_wait = 0.0
        if state in ("clear", "over"):
            self.interactions['held_items'].clear()  # 쓰지 않은 아이템은 회차와 함께 사라진다
            self.t_end = time.time()
            if state == "clear":
                self.last_clear = {"lv": self.lv, "time": round(self.t_end - self.t0 -
                                   (0 if self.bridge.remote_game else self.interactions['frozen_total_s']), 2), "saved": False}
            if self.on_end:
                self.on_end()
        log.info("상태 %s%s", state, f" ({reason})" if reason else "")
        await self.broadcast(self.state_msg())
        await self.broadcast(self.interactions_msg())

    async def start(self, lv=None) -> str | None:
        """회차 시작. game_manager가 START를 거절하면 시작하지 않고 사유를 돌려준다."""
        lv = self.lv if lv is None else lv
        if type(lv) is not int or lv not in self.level_configs:
            return f"레벨 {lv} 설정이 없습니다"
        if self.state in ("run", "paused"):
            return None if lv == self.lv else f"레벨 {self.lv} 회차가 진행 중입니다. 종료 후 레벨을 바꿔 주세요"
        if self._starting:
            return "회차 시작을 처리 중입니다"
        if (problem := self.not_ready()) is not None:
            log.warning("시작 거절: %s", problem)
            return problem
        candidate = self.level_configs[lv]
        try:
            ensure_level_unchanged(candidate)
        except LevelConfigError as exc:
            log.warning("시작 거절: %s", exc)
            return str(exc)
        self._starting = True
        try:
            accepted, message = await self.bridge.request_start(lv)
        finally:
            self._starting = False
        if not accepted:
            log.warning("시작 거절: %s", message)
            return message or "게임 관리자가 시작을 거절했습니다"
        if self.bridge.remote_game:
            self._start_wait = time.monotonic() + START_WAIT_S
            return None  # 화면 상태는 다음 GameState로 바뀐다
        return await self._mock_start(lv, candidate)

    async def pause(self) -> str | None:
        """진행 중인 회차를 일시정지한다. 판정과 게임 시간이 멈춘다. 거절되면 사유를 돌려준다."""
        if self.state != "run":
            return "진행 중인 회차만 일시정지할 수 있습니다"
        if self.bridge.remote_game:
            accepted, message = await self.bridge.request_pause(self.round_id)
            if not accepted:
                log.warning("일시정지 거절: %s", message)
                return message or "게임 관리자가 일시정지를 거절했습니다"
            return None  # 화면 상태는 다음 GameState로 바뀐다
        return await self._mock_pause()

    async def resume(self) -> str | None:
        """일시정지한 회차를 이어서 진행한다. 거절되면 사유를 돌려준다."""
        if self.state != "paused":
            return "일시정지한 회차만 재개할 수 있습니다"
        if self.bridge.remote_game:
            accepted, message = await self.bridge.request_resume(self.round_id)
            if not accepted:
                log.warning("재개 거절: %s", message)
                return message or "게임 관리자가 재개를 거절했습니다"
            return None
        return await self._mock_resume()

    async def reset(self) -> str | None:
        """시작 전 상태로. game_manager가 RESET을 거절하면 사유를 돌려준다."""
        if self.bridge.remote_game:
            accepted, message = await self.bridge.request_reset(self.round_id)
            if not accepted:
                log.warning("초기화 거절: %s", message)
                return message or "게임 관리자가 초기화를 거절했습니다"
            return None  # 화면 상태는 다음 GameState로 바뀐다
        return await self._mock_reset()

    # ---- 판정 루프 ----
    async def run(self) -> None:
        """판정 루프 (10 Hz). 시작 준비 안내를 갱신하고, ROS 상태를 옮기거나 mock 판정을 한다."""
        while True:
            await asyncio.sleep(CHECK_PERIOD)
            if (ready := self.ready_msg()) != self._last_ready_msg:
                self._last_ready_msg = ready
                await self.broadcast(ready)
            if self.bridge.remote_game:
                if (gs := self.bridge.game_state()) is not None:
                    await self._sync(gs)
                # Expiry must run even without another ROS message, before the
                # remote branch's continue. HUD cc uses these same effective bits.
                await self._sync_webcams()
                await self._sync_boo()
                continue
            await self._sync_webcams()
            await self._sync_boo()
            if self.state != "run":
                continue
            now = time.time()
            pose = self.bridge.pumpkin_pose()
            await self._check_interactions(pose, now - self.t0)
            if self._timer_elapsed() >= self.duration:
                await self._set_state("over", "timeout")
                continue
            if pose is None:
                continue
            x, y, _ = pose
            await self._check_candies(x, y, now)
            if self.exit_ready():
                await self._check_gate(x, y, now)
            else:
                await self._mock_tick()

    # ---- ROS 모드: GameState → 화면 메시지 ----
    async def _sync(self, gs: dict) -> None:
        """game_manager의 GameState를 기존 화면 메시지(st·cds·cd·gt·hud·hit)로 옮긴다. 바뀐 것만 보낸다."""
        now = time.time()
        reported_lv = gs.get('level', self.lv)
        level_changed = bool(reported_lv and reported_lv != self.lv)
        if level_changed:
            if reported_lv not in self.level_configs:
                log.error('알 수 없는 ROS 레벨 %s: 웹 설정을 변경하지 않습니다', reported_lv)
                self._webcam_invalid_level = True
                await self._sync_webcams()
                return
            # ROS의 수락 결과가 도착했을 때만 정적 스냅샷을 바꾼다.
            # request_start 대기 중의 이전 회차 메시지는 이전 레벨로 유지된다.
            self._configure(self.level_configs[reported_lv])
        self._webcam_invalid_level = False
        if gs["round_id"] != self.round_id or level_changed:
            # 새 회차 또는 초기화: 이전 회차의 사탕·하트·문 표시를 지운다
            self.round_id = gs["round_id"]
            self._reset_round()
            await self.broadcast(self.collected_msg())
            await self.broadcast(self.treated_msg())
            await self.broadcast(self.gate_msg())
            await self.broadcast(self.hud_msg())
            await self.broadcast(self.interactions_msg())
        previous_interactions = self.interactions_msg()
        was_frozen = self._freeze_active()
        self.interactions_linked = bool(gs.get('interactions_linked', False))
        if self.interactions_linked:
            self.interactions['treat_ms'] = dict(gs.get('treat_ms', {}))
            self.interactions['collected_items'] = list(gs.get('collected_items', []))
            self.interactions['held_items'] = list(gs.get('held_items', []))
            self.interactions['freeze_remaining_s'] = float(gs.get('freeze_remaining_s', 0))
            self.interactions['cloak_remaining_s'] = float(gs.get('cloak_remaining_s', 0))
        self.interactions['cloak_blocks_webcams'] = bool(gs.get('cloak_blocks_webcams', False))
        self._remote_timer_elapsed = gs['elapsed_s']
        self._remote_frozen = bool(gs.get('boo_frozen', False))
        self._remote_cloaked = bool(gs.get('pumpkin_cloaked', False))
        for cid in gs["collected"]:
            if cid not in self.collected:
                self.collected[cid] = now
                log.info("획득 %s (game_manager, %d/%d)", cid, len(self.collected), gs["candy_total"])
                await self.broadcast(json.dumps(
                    {"t": "cd", "id": cid, "n": len(self.collected), "ts": round(now, 4)}))
        for zid in gs.get("treats", []):
            if zid not in self.treated:
                self.treated[zid] = now
                log.info("트릿존 완료 %s (game_manager, %d/%d)", zid, len(self.treated), gs.get("treat_total", 0))
                await self.broadcast(json.dumps(
                    {"t": "tz", "id": zid, "n": len(self.treated), "ts": round(now, 4)}))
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
        paused_elapsed = gs["elapsed_s"] if state == "paused" else None
        pause_changed = paused_elapsed != self.paused_elapsed
        self.paused_elapsed = paused_elapsed
        previous_duration = self.duration
        if gs["elapsed_s"] + gs["remaining_s"] > 0:
            self.duration = round(gs["elapsed_s"] + gs["remaining_s"], 2)
        # 브라우저는 시작 시각 t0으로 카운트다운한다. 경과시간에서 거꾸로 계산하고 어긋날 때만 다시 보낸다
        t0 = now - gs["elapsed_s"] if state != "ready" else None
        t0_moved = t0 is not None and (self.t0 is None or abs(self.t0 - t0) > T0_TOLERANCE_S)
        if state != self.state:
            self.t0 = t0
            await self._set_state(state, REASON_TO_WEB.get(gs["reason"], gs["reason"]) or None)
            previous_interactions = self.interactions_msg()  # _set_state already sent this snapshot.
        elif state == "run" and (t0_moved or previous_duration != self.duration or was_frozen != self._freeze_active()):
            self.t0 = t0
            await self.broadcast(self.state_msg())
        elif state == "paused" and pause_changed:
            await self.broadcast(self.state_msg())
        await self._sync_webcams(publish=False)
        if self.interactions_msg() != previous_interactions:
            await self.broadcast(self.interactions_msg())

    # =========================================================================
    # MOCK 모드 전용 (MOCK=1)
    # 로봇 없이 개발할 때 서버가 직접 판정한다. ROS 모드에서는 game_manager가
    # 판정하므로 아래 함수는 쓰이지 않는다 (_sync_mock_freeze는 ROS에서 아무것도 안 함).
    # =========================================================================

    # ---- mock: 회차 제어 ----
    async def _mock_start(self, lv: int, candidate: dict) -> None:
        """mock 시작: 레벨을 바꾸고 펌킨·회차를 처음으로 되돌린 뒤 바로 run으로 바꾼다."""
        if lv != self.lv:
            self.bridge.configure_level(candidate)
        self._configure(candidate)
        self.bridge.reset_pumpkin()
        self._reset_round()
        self.round_id = str(uuid4())
        self.t0 = time.time()
        await self.broadcast(self.collected_msg())
        await self.broadcast(self.treated_msg())
        await self.broadcast(self.gate_msg())
        await self.broadcast(self.hud_msg())
        await self.broadcast(self.interactions_msg())
        await self._set_state("run")

    async def _mock_pause(self) -> None:
        """mock 일시정지: 멈춘 시각과 그때까지의 경과 시간을 기억한다."""
        self.paused_at = time.time()
        self.paused_elapsed = self._timer_elapsed()
        await self._set_state("paused")

    async def _mock_resume(self) -> None:
        """mock 재개: 멈춰 있던 시간만큼 시작 시각을 미뤄 게임 시간·효과 시간이 흐르지 않은 것으로 만든다."""
        self.t0 += time.time() - self.paused_at
        self.paused_at = self.paused_elapsed = None
        await self._set_state("run")

    async def _mock_reset(self) -> None:
        """mock 초기화: 펌킨을 시작 위치로 돌리고 회차를 지운 뒤 ready로 바꾼다."""
        self.bridge.reset_pumpkin()
        self._reset_round()
        self.round_id = ''
        await self.broadcast(self.collected_msg())
        await self.broadcast(self.treated_msg())
        await self.broadcast(self.gate_msg())
        await self.broadcast(self.hud_msg())
        await self.broadcast(self.interactions_msg())
        await self._set_state("ready")

    # ---- mock: 판정 ----
    async def _mock_tick(self) -> None:
        """mock 판정 한 주기: 부우 HUD → 트릿존·아이템 → 제한시간 → 사탕 → 탈출문 순서로 확인한다."""
        await self._sync_boo()
        if self.state != "run":
            return
        now = time.time()
        pose = self.bridge.pumpkin_pose()
        await self._check_interactions(pose, now - self.t0)
        if self._timer_elapsed() >= self.duration:
            await self._set_state("over", "timeout")
            return
        if pose is None:
            return
        x, y, _ = pose
        await self._check_candies(x, y, now)
        if self.exit_ready():
            await self._check_gate(x, y, now)

    async def _check_interactions(self, position, elapsed_s):
        """mock: 트릿존·아이템 규칙을 한 주기 진행하고 바뀐 것만 방송한다."""
        if self.state != 'run' or self.bridge.remote_game:
            return
        before = self.interactions_msg()
        was_frozen = self._freeze_active()
        was_cloaked = self._cloak_active()
        interaction_rules.advance(self.level['_common_level']['layout'], self.interactions,
                                  elapsed_s, position, time_limit_s=self.duration)
        now = time.time()
        for zid in interaction_rules.completed_treat_ids(self.level['_common_level']['layout'], self.interactions):
            if zid not in self.treated:
                self.treated[zid] = now
                await self.broadcast(json.dumps({'t': 'tz', 'id': zid, 'n': len(self.treated), 'ts': round(now, 4)}))
        self._sync_mock_freeze()
        await self._sync_cloak_change(was_cloaked)
        if was_frozen != self._freeze_active():
            await self.broadcast(self.state_msg())
        if self.interactions_msg() != before:
            await self.broadcast(self.interactions_msg())

    async def _check_candies(self, x: float, y: float, now: float) -> None:
        """mock: 반경 안에 들어온 사탕을 획득 처리한다."""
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

    def exit_ready(self) -> bool:
        """모든 사탕 획득 + 모든 트릿존 완료 (rules.exit_enabled와 같은 조건)"""
        return len(self.collected) == len(self.candies) and len(self.treated) == len(self.treat_zones)

    async def _check_gate(self, x: float, y: float, now: float) -> None:
        """mock: 탈출 조건을 채우면 문을 열고, 탈출존 안이면 클리어한다."""
        if not self.exit_ready():
            return
        if self.opened_at is None:
            self.opened_at = now
            log.info("모든 사탕·트릿존 완료: 탈출 가능")
            await self.broadcast(self.gate_msg())
        if math.hypot(x - self.gate[0], y - self.gate[1]) <= self.enter_r:
            await self._set_state("clear")

    # ---- mock: 아이템·효과 ----
    async def _mock_use_item(self, layout: dict, kind: str) -> bool:
        """mock 아이템 사용: 규칙 모듈로 효과를 시작하고, 바뀐 상태를 방송한다."""
        was_frozen = self._freeze_active()
        was_cloaked = self._cloak_active()
        if interaction_rules.use_item(layout, self.interactions, time.time() - self.t0, kind) is None:
            return False
        self._sync_mock_freeze()
        await self._sync_cloak_change(was_cloaked)
        if was_frozen != self._freeze_active():
            await self.broadcast(self.state_msg())
        await self.broadcast(self.interactions_msg())
        return True

    def _sync_mock_freeze(self):
        """mock 부우에 멈춤·망토 상태를 반영한다. ROS 모드에서는 아무것도 하지 않는다."""
        if not self.bridge.remote_game and hasattr(self.bridge, 'set_boo_frozen'):
            self.bridge.set_boo_frozen(self.state != 'run' or self._freeze_active())
        if not self.bridge.remote_game and hasattr(self.bridge, 'set_pumpkin_cloaked'):
            self.bridge.set_pumpkin_cloaked(self._cloak_active())

    async def _sync_cloak_change(self, was_cloaked):
        """망토가 켜지거나 꺼지면 웹캠 감지를 지우고 부우 HUD를 다시 맞춘다."""
        if was_cloaked != self._cloak_active():
            if self.interactions['cloak_blocks_webcams']:
                # 망토가 켜질 때와 꺼질 때 모두 웹캠 감지를 지운다.
                # 꺼진 뒤에 예전 값을 되살리지 않고, 카메라마다 새 입력을 기다린다
                for webcam in self.webcams.values():
                    webcam.update(detected=False, target=None)
                await self.set_hud(cc=0)
            await self._sync_boo()

    # ---- mock: 개발용 입력 (/api/debug/*) ----
    async def mock_webcam(self, camera_id, detected, target=None, *, round_id=None):
        """mock 웹캠 감지를 명시적으로 넣는다. 부채꼴이 겹친다고 감지로 추정하지 않는다."""
        if self.bridge.remote_game:
            raise ValueError('실물 웹캠 인식 경로에는 mock 입력을 사용할 수 없습니다')
        if self.state != 'run':
            raise ValueError('진행 중인 mock 회차가 필요합니다')
        if round_id is not None and round_id != self.round_id:
            raise ValueError('현재 회차와 다른 웹캠 이벤트입니다')
        if camera_id not in self.webcams:
            raise ValueError('현재 레벨에 없는 웹캠 ID입니다')
        if detected and (not isinstance(target, dict) or any(
                type(target.get(axis)) not in (int, float) or not math.isfinite(target[axis])
                for axis in ('x', 'y'))):
            raise ValueError('감지한 펌킨의 유효한 지도 좌표 x/y가 필요합니다')
        self._raw_webcams[camera_id] = {'detected': bool(detected), 'target': deepcopy(target)}
        blocked = self._cloak_active() and self.interactions['cloak_blocks_webcams']
        detected = bool(detected) and not blocked
        self.webcams[camera_id] = {'id': camera_id, 'detected': bool(detected),
                                   'target': {axis: target[axis] for axis in ('x', 'y')} if detected else None,
                                   'source': 'mock'}
        await self.set_hud(cc=int(any(value['detected'] for value in self.webcams.values())))
        await self.broadcast(self.interactions_msg())

    def hold_boo_hud(self, seconds: float) -> None:
        """mock HUD 미리보기용: 잠시 동안 부우 상태·게이지를 자동으로 덮어쓰지 않는다."""
        self._boo_hud_hold = time.monotonic() + seconds

    async def hit(self) -> None:
        """부우에게 맞음: 하트 1개 감소. 0이 되면 게임오버 (체포 판정 기준은 아직 미정)"""
        if self.state != "run" or self.hud["hp"] <= 0 or self._cloak_active():
            return
        self.hud["hp"] -= 1
        log.info("피격: 하트 %d/%d", self.hud["hp"], self.max_hearts)
        await self.broadcast(json.dumps({"t": "hit", "hp": self.hud["hp"]}))
        await self.broadcast(self.hud_msg())
        if self.hud["hp"] == 0:
            await self._set_state("over", "caught")
