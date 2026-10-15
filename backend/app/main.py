# 게임 서버 진입점(FastAPI). 시작할 때 레벨 설정·브리지·게임을 만들고, REST API(/api/levels, /api/session,
# /api/game/*, /api/records, /api/leaderboard)와 WebSocket 라우터를 연결한다.
# 빌드된 프런트엔드(frontend/dist)는 /, 백엔드 단독 시험 화면은 /proto 로 제공한다.

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .accounts import Admins
from .admin import AdminControl
from .admin import router as admin_router
from .bridge import create_bridge
from .game import Game
from .levels import load_levels, public_session
from .records import Records
from .replay_api import router as replay_router
from .replay_api import with_replay_status
from .replay_session import ReplayLog
from .settings import BACKEND_DIR, MOCK, ROBOT, STATIC_DIR
from .teleop import Teleop
from .video import VideoHub
from .video import router as video_router
from .ws_game import router as ws_game_router

logging.basicConfig(level=logging.INFO, format="%(levelname)s:     %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """서버 시작 때 객체를 만들고 백그라운드 루프를 띄운다. 종료 때는 로봇을 멈추고 정리한다."""
    app.state.level_configs = load_levels()
    level = app.state.level_configs[1]
    bridge = create_bridge(MOCK, level)
    loop = asyncio.get_running_loop()
    video = VideoHub(loop, level["video_fps"])
    video_boo = VideoHub(loop, ROBOT["admin_video_fps"])  # 관리자 화면 전용
    bridge.set_video_sink(video)
    bridge.set_boo_video_sink(video_boo)
    bridge.start()
    teleop = Teleop(bridge.send_cmd, ROBOT["pumpkin"], "플레이어")
    teleop_task = asyncio.create_task(teleop.run())
    game = Game(level, bridge, app.state.level_configs)
    admin = AdminControl(bridge, teleop, game)
    admin_task = asyncio.create_task(admin.run())
    game.on_end = lambda: teleop.halt("회차 종료")
    game_task = asyncio.create_task(game.run())
    app.state.replay_log = ReplayLog.start(game)  # 리플레이 기록: Game을 읽기만 한다. 꺼져 있으면 태스크 없음
    app.state.bridge, app.state.teleop, app.state.video, app.state.game = bridge, teleop, video, game
    app.state.video_boo, app.state.admin = video_boo, admin
    app.state.records = Records()
    app.state.admins = Admins()
    yield
    app.state.admins.close()
    app.state.records.close()
    app.state.replay_log.stop()
    game_task.cancel()
    admin.shutdown()
    admin_task.cancel()
    teleop_task.cancel()
    teleop.halt("서버 종료")
    bridge.stop()


app = FastAPI(title="Trick-or-Bot game server", lifespan=lifespan)
app.include_router(ws_game_router)
app.include_router(admin_router)
app.include_router(video_router)
app.include_router(replay_router)


@app.get("/api/levels")
def get_levels():
    """설정이 준비된 레벨 목록. 레벨 선택 화면이 시작 가능 여부를 표시하는 데 쓴다."""
    return [{"id": cfg["lv"], "name": cfg["name"], "time": cfg["time_limit_s"]}
            for cfg in app.state.level_configs.values()]


@app.get("/api/session")
def get_session(lv: int = 1):
    """게임 시작 시 한 번만 받는 정적 데이터: 레벨 설정 + 맵 메타 + 카메라 내부 파라미터."""
    if lv not in app.state.level_configs:
        raise HTTPException(404, f"레벨 {lv} 설정이 없습니다")
    # 파일을 다시 읽지 않는다. 진행 중 게임과 웹이 같은 시작 스냅샷을 사용한다.
    cfg = app.state.game.level if lv == app.state.game.lv else app.state.level_configs[lv]
    return public_session(cfg, cam=app.state.bridge.camera_info(), mock=MOCK)


@app.get("/api/game")
def game_status():
    """첫 화면이 바로 관전으로 들어갈지 정한다. watch = 다른 화면이 플레이 중인 판이 있음."""
    game = app.state.game
    return {"state": game.state, "lv": game.lv,
            "watch": app.state.teleop.owner is not None and game.in_progress}


@app.post("/api/game/start")
async def start_game(lv: int | None = None):
    """회차 시작 (운영자용). 플레이어 화면에서는 Enter로 시작한다."""
    if (err := await app.state.game.start(lv)) is not None:
        raise HTTPException(409, err)
    return {"state": app.state.game.state}


@app.post("/api/game/reset")
async def reset_game():
    """시작 전 상태로 되돌린다. 로봇 복귀는 이후 단계."""
    if (err := await app.state.game.reset()) is not None:
        raise HTTPException(409, err)
    return {"state": app.state.game.state}


class RecordIn(BaseModel):
    """기록 저장 요청 본문 (닉네임 1~12자)."""
    nickname: str = Field(min_length=1, max_length=12)


@app.post("/api/records")
def save_record(body: RecordIn):
    """방금 클리어한 회차를 닉네임과 함께 저장한다. 기록 시간은 서버가 판정한 값만 쓴다."""
    clear = app.state.game.last_clear
    if clear is None or app.state.game.state != "clear":
        raise HTTPException(409, "저장할 클리어 기록이 없습니다")
    if clear["saved"]:
        raise HTTPException(409, "이미 저장한 기록입니다")
    nickname = body.nickname.strip()
    if not nickname:
        raise HTTPException(422, "닉네임을 입력하세요")
    # 리플레이가 저장된 판이면 기록에 판 번호와 리플레이 정보를 같이 남긴다 (T1). 리더보드가 이 값으로 재생 상태를 판정한다
    round_id = app.state.game.round_id or None
    replay = getattr(getattr(app.state, "replay_log", None), "saved", {}).get(round_id)
    rid = app.state.records.add(clear["lv"], nickname, clear["time"], round_id if replay else None, replay)
    if rid is None:
        raise HTTPException(409, "이미 저장한 기록입니다")
    clear["saved"] = True
    return {"id": rid, "lv": clear["lv"], "time": clear["time"]}


class HudPreview(BaseModel):
    """mock HUD 미리보기 값."""
    sg: float | None = None     # 의심 게이지 0~1
    bs: str | None = None       # 부우 상태
    cc: int | None = None       # CCTV 감지 0/1
    hit: bool = False           # 피격 1회


@app.post("/api/debug/hud")
async def debug_hud(body: HudPreview):
    """mock 전용: 부우 판단 로직이 붙기 전에 HUD(하트·추적·의심·CCTV) 화면을 미리 보기 위한 값 주입."""
    if not MOCK:
        raise HTTPException(403, "mock 모드에서만 쓸 수 있습니다")
    game = app.state.game
    if body.bs is not None or body.sg is not None:
        game.hold_boo_hud(5.0)  # 자동 게이지(손전등 감지)가 바로 덮어쓰지 않게 5초 동안 미리보기 값을 유지
    await game.set_hud(**{k: v for k, v in body.model_dump().items() if k != "hit" and v is not None})
    if body.hit:
        await game.hit()
    return game.hud


@app.get("/api/leaderboard")
def leaderboard(lv: int = 1, limit: int = 10, replay: bool = False):
    """레벨별 빠른 순 기록 (limit은 1~100). replay=true면 줄마다 리플레이 상태(replay·mock)를 덧붙인다.
    기본 응답은 예전 모양 그대로다 (rank, id, nickname, time)."""
    rows = app.state.records.top(lv, max(1, min(limit, 100)))
    return {"lv": lv, "records": with_replay_status(app, lv, rows) if replay else rows}


class WebcamPreview(BaseModel):
    """mock 웹캠 감지 입력."""
    round: str
    id: str
    detected: bool
    target: dict[str, float] | None = None


@app.post('/api/debug/webcam')
async def debug_webcam(body: WebcamPreview):
    """mock 전용: 웹캠 ID별 감지 결과를 넣는다. target은 카메라 위치가 아니라 감지한 펌킨의 지도 좌표다."""
    if not MOCK:
        raise HTTPException(403, 'mock 모드에서만 쓸 수 있습니다')
    game = app.state.game
    try:
        await game.mock_webcam(body.id, body.detected, body.target, round_id=body.round)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {'round': game.round_id, 'webcams': list(game.webcams.values()), 'tracking': 'unlinked'}


# API 라우트 뒤에 마운트해야 /api가 가려지지 않는다
# /proto = 백엔드 단독 시험용 화면, / = React 앱 빌드 결과 (frontend/dist, 없으면 시험용 화면)
FRONTEND_DIST = BACKEND_DIR.parent / "frontend" / "dist"
app.mount("/proto", StaticFiles(directory=STATIC_DIR, html=True), name="proto")
app.mount("/", StaticFiles(directory=FRONTEND_DIST if FRONTEND_DIST.is_dir() else STATIC_DIR, html=True), name="web")
