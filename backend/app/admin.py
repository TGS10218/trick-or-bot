"""관리자 로그인과 로봇 제어 (/api/admin/*, /ws/admin).

- 강제 회수: 관리자가 한 번에 한 대(펌킨 또는 부우)를 키보드로 직접 조작한다.
  조작권은 회수한 연결 하나만 가진다.
- 비상 정지: 회수를 풀고 두 로봇에 0 속도를 보낸다. 해제하기 전까지 회수할 수 없다.
- 펌킨 회수·비상 정지 중에는 플레이어 조작을 잠근다. 부우 회수·비상 정지 중에는 부우 자율 이동 정지 신호를 켠다.
- 그 밖에 도킹·언도킹 요청을 받고, 열린 관리자 화면에 5 Hz로 로봇 상태를 보낸다.
"""
import asyncio
import json
import logging
import secrets

from fastapi import APIRouter, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

from .bridge import Bridge
from .settings import ROBOT
from .teleop import Teleop

router = APIRouter()
log = logging.getLogger("admin")

STATUS_PERIOD = 0.2  # 5 Hz
ROBOTS = ("pumpkin", "boo")
NAMES = {"pumpkin": "펌킨", "boo": "부우"}
OBJ = {"pumpkin": "펌킨을", "boo": "부우를"}  # 목적격 조사까지

_tokens: set[str] = set()  # 로그인한 관리자 토큰. 서버를 재시작하면 다시 로그인한다


class LoginIn(BaseModel):
    """관리자 로그인 요청 본문."""
    id: str
    password: str


@router.post("/api/admin/login")
def login(body: LoginIn, request: Request):
    """아이디·비밀번호를 확인하고 관리자 토큰을 발급한다."""
    if not request.app.state.admins.verify(body.id, body.password):
        raise HTTPException(401, "아이디 또는 비밀번호가 틀렸습니다")
    token = secrets.token_urlsafe(32)
    _tokens.add(token)
    return {"token": token}


@router.post("/api/admin/logout")
def logout(authorization: str = Header(default="")):
    """Authorization 헤더의 토큰을 폐기한다."""
    token = authorization.removeprefix("Bearer ").strip()
    if token not in _tokens:
        raise HTTPException(401, "로그인 상태가 아닙니다")
    _tokens.discard(token)
    return {"ok": True}


def _msg(text: str, ok: bool) -> str:
    """관리자 화면에 띄울 안내 메시지(JSON)를 만든다."""
    return json.dumps({"t": "msg", "text": text, "ok": ok}, ensure_ascii=False)


async def _notify(ws: WebSocket, text: str) -> None:
    """끊겼을 수도 있는 연결에 보낸다. 실패는 무시한다."""
    try:
        await ws.send_text(text)
    except Exception:
        pass  # 이미 끊긴 연결


class AdminControl:
    """모든 관리자 화면이 함께 쓰는 로봇 제어 상태 (회수·비상 정지·플레이어 잠금)."""
    def __init__(self, bridge: Bridge, player: Teleop, game=None):
        """로봇별 관리자 Teleop을 만들고, 회수·비상 정지가 없는 상태로 시작한다."""
        self.bridge = bridge
        self.game = game  # 회차 상태 표시용 (ready·run·paused·clear·over)
        self.player = player  # 플레이어의 펌킨 Teleop (잠금 대상)
        # 관리자 펌킨 조작은 cmd_vel에 직접 발행한다 (게임이 끝난 뒤에도 움직일 수 있어야 한다)
        self.teleops = {"pumpkin": Teleop(bridge.send_pumpkin_admin_cmd, ROBOT["pumpkin"], "관리자-펌킨"),
                        "boo": Teleop(bridge.send_boo_cmd, ROBOT["boo"], "관리자-부우")}
        self.manual: str | None = None  # 회수 중인 로봇
        self.owner: WebSocket | None = None  # 조작권을 가진 연결
        self.estop = False
        self.clients: set[WebSocket] = set()
        self._boo_override = False

    # ---- 상태 ----
    def status_msg(self) -> str:
        """두 로봇의 위치·배터리·도킹·시작 준비와 회수·비상 정지·게임 상태를 한 메시지로 만든다."""
        robots = {}
        for r in ROBOTS:
            pose = self.bridge.pumpkin_pose() if r == "pumpkin" else self.bridge.boo_pose()
            robots[r] = {"pose": [round(v, 3) for v in pose] if pose else None, **self.bridge.robot_status(r)}
        return json.dumps({"t": "st", "manual": self.manual, "estop": self.estop,
                           "game": self.game.state if self.game else None, "robots": robots},
                          separators=(",", ":"))

    def _apply_locks(self) -> None:
        """회수·비상 정지 상태에 맞춰 플레이어 잠금과 부우 자율 정지 신호를 맞춘다."""
        self.player.set_locked(self.estop or self.manual == "pumpkin", "관리자 제어")
        boo_override = self.estop or self.manual == "boo"
        if boo_override != self._boo_override:
            self._boo_override = boo_override
            self.bridge.set_boo_override(boo_override)

    # ---- 동작 ----
    def take(self, ws: WebSocket, robot: str) -> tuple[bool, str]:
        """로봇 한 대의 조작권을 이 연결에 준다. (성공 여부, 안내 문구)를 돌려준다."""
        if self.estop:
            return False, "비상 정지 중에는 회수할 수 없습니다"
        if self.manual == robot and self.owner is ws:
            return True, f"이미 {OBJ[robot]} 회수 중입니다"
        if self.manual is not None:
            if self.manual != robot:
                return False, f"{OBJ[self.manual]} 회수 중입니다. 해제한 뒤 다시 시도하세요"
            return False, f"다른 관리자 화면이 {OBJ[robot]} 조작 중입니다"
        self.manual, self.owner = robot, ws
        self._apply_locks()
        log.info("%s 회수", NAMES[robot])
        return True, f"{NAMES[robot]} 회수: 키보드로 조작합니다"

    def release(self, reason: str) -> WebSocket | None:
        """회수를 풀고 정지시킨다. 조작권을 가졌던 연결을 돌려준다 (알림용)."""
        if self.manual is None:
            return None
        robot, owner = self.manual, self.owner
        self.teleops[robot].halt(reason)
        self.manual = self.owner = None
        self._apply_locks()
        log.info("%s 회수 해제: %s", NAMES[robot], reason)
        return owner

    def set_estop(self, on: bool) -> WebSocket | None:
        """비상 정지를 켜거나 끈다. 켤 때는 회수를 풀고 두 로봇에 0 속도를 보낸다. 조작권을 잃은 연결을 돌려준다."""
        owner = None
        if on:
            owner = self.release("비상 정지")
            self.estop = True
            self._apply_locks()
            self.bridge.send_cmd(0.0, 0.0)
            self.bridge.send_pumpkin_admin_cmd(0.0, 0.0)
            self.bridge.send_boo_cmd(0.0, 0.0)
            log.warning("비상 정지")
        elif self.estop:
            self.estop = False
            self._apply_locks()
            log.info("비상 정지 해제")
        return owner

    async def handle(self, ws: WebSocket, msg: dict) -> None:
        """관리자 화면 메시지 하나를 처리한다 (k·h·take·release·dock·undock·estop)."""
        t = msg.get("t")
        robot = msg.get("robot")
        if t in ("take", "dock", "undock") and robot not in ROBOTS:
            await ws.send_text(_msg(f"알 수 없는 로봇: {robot}", False))
            return
        if t == "k":
            if ws is self.owner and self.manual:
                self.teleops[self.manual].on_keys(int(msg.get("b", 0)) & 0xF)
        elif t == "h":
            if ws is self.owner and self.manual:
                self.teleops[self.manual].on_heartbeat()
        elif t == "take":
            ok, text = self.take(ws, robot)
            if ok:
                await ws.send_text(json.dumps({"t": "own", "on": True, "robot": robot}))
            await ws.send_text(_msg(text, ok))
        elif t == "release":
            if ws is not self.owner:
                await ws.send_text(_msg("조작권이 없습니다", False))
                return
            robot = self.manual
            self.release("관리자가 해제")
            await ws.send_text(json.dumps({"t": "own", "on": False}))
            await ws.send_text(_msg(f"{NAMES[robot]} 회수 해제", True))
        elif t in ("dock", "undock"):
            if self.estop:
                await ws.send_text(_msg("비상 정지 중에는 도킹할 수 없습니다", False))
            elif self.manual == robot:
                await ws.send_text(_msg(f"{NAMES[robot]} 회수 중에는 도킹할 수 없습니다", False))
            else:
                err = await self.bridge.dock(robot, undock=t == "undock")
                label = "언도킹" if t == "undock" else "도킹"
                await ws.send_text(_msg(err or f"{NAMES[robot]} {label} 시작", err is None))
        elif t == "estop":
            on = bool(msg.get("on"))
            owner = self.set_estop(on)
            if owner is not None:
                await _notify(owner, json.dumps({"t": "own", "on": False}))
            await ws.send_text(_msg("비상 정지: 두 로봇 정지" if on else "비상 정지 해제", True))
        else:
            await ws.send_text(_msg(f"알 수 없는 메시지: {t}", False))

    async def run(self) -> None:
        """관리자 Teleop 루프를 돌리고, 열린 관리자 화면에 5 Hz로 상태를 보낸다."""
        tasks = [asyncio.create_task(tp.run()) for tp in self.teleops.values()]
        try:
            while True:
                await asyncio.sleep(STATUS_PERIOD)
                if self.clients:
                    text = self.status_msg()
                    for ws in list(self.clients):
                        await _notify(ws, text)
        finally:
            for task in tasks:
                task.cancel()

    def shutdown(self) -> None:
        """서버 종료 때 회수를 풀고 로봇을 정지시킨다."""
        self.release("서버 종료")


@router.websocket("/ws/admin")
async def ws_admin(ws: WebSocket, token: str = ""):
    """/ws/admin: 토큰을 확인하고 메시지를 처리한다. 끊기면 그 연결이 하던 회수를 푼다."""
    if token not in _tokens:
        await ws.close(code=1008)  # 핸드셰이크 거절
        return
    await ws.accept()
    admin: AdminControl = ws.app.state.admin
    admin.clients.add(ws)
    await ws.send_text(admin.status_msg())
    try:
        while True:
            msg = json.loads(await ws.receive_text())
            if isinstance(msg, dict):
                await admin.handle(ws, msg)
    except (WebSocketDisconnect, json.JSONDecodeError, ValueError, TypeError):
        pass
    finally:
        admin.clients.discard(ws)
        if ws is admin.owner:
            admin.release("관리자 연결 끊김")
