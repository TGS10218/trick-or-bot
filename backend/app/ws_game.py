# /ws/game WebSocket. 플레이·관전 화면과 게임 서버 사이의 메시지를 처리한다
# (키 입력, 시작·일시정지·재개, 아이템 사용 `use`, 하트비트)와 조작권 이전을 관리한다.

import asyncio
import json
import logging
import time

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

router = APIRouter()
log = logging.getLogger("game")

POSE_PERIOD = 0.2  # 5 Hz


def _short(pose):
    """위치를 소수 둘째 자리로 줄인다 (전송량 절약)."""
    return [round(pose[0], 2), round(pose[1], 2), round(pose[2], 2)]


def _role(ws: WebSocket) -> str:
    """플레이 중인 판에 조작권을 가진 화면이 따로 있으면 관전(watch), 아니면 플레이(play).

    조작권을 가진 화면이 끊기면(새로고침 등) 다시 play가 되어 먼저 키를 누른 화면이 이어서 조작한다.
    """
    owner = ws.app.state.teleop.owner
    return "watch" if owner is not None and ws is not owner and ws.app.state.game.in_progress else "play"


async def _send_pose(ws: WebSocket, bridge) -> None:
    """두 로봇 위치를 한 메시지로 5 Hz. a = 펌킨, b = 부우 (모르면 키 생략).

    벽 때문에 전진이 막히는지(Collision Monitor)는 바뀔 때만 {"t":"wall","on":bool}로,
    이 화면의 역할(플레이·관전)은 바뀔 때만 {"t":"role","r":"play"|"watch"}로,
    부우 카메라의 펌킨 감지 상자는 바뀔 때만 {"t":"det","b":[cx,cy,w,h]|null}로 보낸다.
    """
    blocked = False
    role = None
    det = None
    while True:
        if (d := bridge.boo_detection()) != det:
            det = d
            await ws.send_text(json.dumps({"t": "det", "b": det}, separators=(",", ":")))
        if (r := _role(ws)) != role:
            role = r
            await ws.send_text(json.dumps({"t": "role", "r": role}))
        if bridge.pumpkin_blocked() != blocked:
            blocked = not blocked
            await ws.send_text(json.dumps({"t": "wall", "on": blocked}))
        msg = {"t": "p"}
        if (a := bridge.pumpkin_pose()) is not None:
            msg["a"] = _short(a)
        if (b := bridge.boo_pose()) is not None:
            msg["b"] = _short(b)
        if len(msg) > 1:
            await ws.send_text(json.dumps(msg, separators=(",", ":")))
        await asyncio.sleep(POSE_PERIOD)


async def _notify(ws: WebSocket, text: str) -> None:
    """끊겼을 수도 있는 연결에 보낸다. 실패는 무시한다."""
    try:
        await ws.send_text(text)
    except Exception:
        pass  # 이미 끊긴 연결


@router.websocket("/ws/game")
async def ws_game(ws: WebSocket):
    """/ws/game: 접속하면 상태 스냅샷을 보내고 화면 메시지를 처리한다. 끊기면 조작권을 풀고 정지한다."""
    await ws.accept()
    teleop = ws.app.state.teleop
    game = ws.app.state.game
    await game.refresh_webcams()  # Expire cached detections before reconnect snapshots.
    game.clients.add(ws)
    await ws.send_text(game.state_msg())      # 늦게 들어온 화면도 진행 상태·시작 시각을 안다
    await ws.send_text(game.collected_msg())  # 이미 먹은 사탕은 안 그린다
    await ws.send_text(game.treated_msg())    # 이미 완료한 트릿존
    await ws.send_text(game.gate_msg())       # 탈출문이 이미 열렸는지
    await ws.send_text(game.hud_msg())        # 하트·부우 상태·의심 게이지·CCTV
    await ws.send_text(game.interactions_msg())  # 재연결도 진행·획득·카메라별 상태를 복원
    await ws.send_text(game.ready_msg())      # 두 로봇이 시작 준비(start_ready)를 마쳤는지 (아니면 시작 화면에 안내)
    pose_task = asyncio.create_task(_send_pose(ws, ws.app.state.bridge))
    try:
        while True:
            msg = json.loads(await ws.receive_text())
            t = msg.get("t")
            if t == "start" and _role(ws) == "watch":
                t = "start-ignored"  # 다른 화면이 플레이 중이면 관전 화면은 시작·조작권을 가져가지 못한다
                await ws.send_text('{"t":"role","r":"watch"}')
            if t == "k" and msg.get("b") and ws is not teleop.owner and _role(ws) == "play":
                # 조작권은 실제로 키를 누른 탭이 가져간다. 이전 탭은 정지시키고 보기 전용으로 알린다
                prev, teleop.owner = teleop.owner, ws
                if prev is not None:
                    teleop.halt("다른 탭이 조작권을 가져감")
                    await _notify(prev, '{"t":"busy"}')
                await ws.send_text('{"t":"own"}')
            if t == "k" and game.state != "run":
                t = "k-ignored"  # 시작 카운트다운·일시정지·회차 종료 때는 로봇을 움직이지 않는다
            if ws is teleop.owner:
                if t == "k":
                    teleop.on_keys(int(msg.get("b", 0)) & 0xF)
                elif t == "h":
                    teleop.on_heartbeat()
            if t == "start":
                if (err := await game.start(msg.get('lv'))) is not None:
                    await ws.send_text(json.dumps({"t": "err", "m": f"시작할 수 없음: {err}"}))
                elif ws is not teleop.owner:
                    # 수락된 시작만 조작권을 가져간다. 다른 레벨의 거절된
                    # START가 진행 중인 회차의 조작권/속도를 바꾸지 않는다.
                    prev, teleop.owner = teleop.owner, ws
                    if prev is not None:
                        teleop.halt("다른 탭이 조작권을 가져감")
                        await _notify(prev, '{"t":"busy"}')
                    await ws.send_text('{"t":"own"}')
            if t in ("pause", "resume"):
                # 플레이 중인 화면만 일시정지·재개할 수 있다. 관전 화면의 요청은 거절한다
                if _role(ws) == "watch":
                    err = "관전 중에는 일시정지·재개할 수 없습니다"
                elif t == "pause":
                    teleop.halt("일시정지")
                    err = await game.pause()
                else:
                    err = await game.resume()
                if err is not None:
                    label = "일시정지" if t == "pause" else "재개"
                    await ws.send_text(json.dumps({"t": "err", "m": f"{label}할 수 없음: {err}"}))
            if t == "use" and _role(ws) == "play":
                # 관전 화면의 사용 요청은 무시한다. 진행 중이 아니거나 가진 게 없어도 조용히 무시한다 (게임 서버가 판정)
                # item이 없으면 모래시계 (예전 화면과 호환). 알 수 없는 값은 무시한다
                kind = msg.get("item", "hourglass")
                if kind in ("hourglass", "cloak"):
                    await game.use_item(kind)
            if t == "cdlog":
                # 브라우저가 보고한 측정값 (서버 시계 기준으로 환산된 ms)
                log.info("측정 %s: 판정→수신 %.0f ms, 판정→화면에서 사라짐 %.0f ms",
                         msg.get("id"), float(msg.get("rx", -1)), float(msg.get("gone", -1)))
            if t in ("k", "k-ignored", "h", "ping"):
                # 왕복 지연 측정용: c는 클라이언트 시각을 그대로 돌려준다.
                # st(서버 시각, s)로 브라우저가 서버와의 시계 차이를 추정해 영상 지연을 계산한다
                await ws.send_text(json.dumps(
                    {"t": "a", "s": msg.get("s"), "c": msg.get("c"), "st": round(time.time(), 4)}))
    except (WebSocketDisconnect, json.JSONDecodeError, ValueError, AttributeError):
        pass
    finally:
        pose_task.cancel()
        game.clients.discard(ws)
        if ws is teleop.owner:
            teleop.owner = None
            teleop.halt("WebSocket 끊김")
        if not game.clients and game.state not in ("run", "paused"):
            # 화면이 모두 닫혔으면 mock 펌킨을 시작 위치로 (다시 열었을 때 이전 위치가 보이지 않게)
            ws.app.state.bridge.reset_pumpkin()
