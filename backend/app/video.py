# /ws/video: 로봇 카메라 JPEG를 목표 fps로 솎아, 클라이언트마다 최신 프레임 1장만 보내는 영상 허브(VideoHub).

import asyncio
import time

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from .protocol import Pose7, pack_video_frame

router = APIRouter()


class VideoHub:
    """카메라 스레드에서 받은 JPEG를 fps로 솎아 내고, 클라이언트마다 최신 프레임 1장만 들고 있다."""

    def __init__(self, loop: asyncio.AbstractEventLoop, fps: float):
        """이벤트 루프(카메라 스레드가 프레임을 넘길 곳)와 목표 fps로 만든다."""
        self.loop = loop
        self.min_gap = 0.9 / fps  # 카메라와 목표 fps가 같을 때 지터로 프레임이 빠지지 않게 여유를 둔다
        self.last = 0.0
        self.seq = 0
        self.clients: set["_Slot"] = set()

    def want_frame(self) -> bool:
        """카메라 콜백이 TF 조회 전에 먼저 묻는다. 버릴 프레임이면 조회 비용도 아낀다."""
        return bool(self.clients) and time.monotonic() - self.last >= self.min_gap

    def has_viewers(self) -> bool:
        """보는 화면이 하나라도 있는지. 영상 토픽을 필요할 때만 구독하는 데 쓴다."""
        return bool(self.clients)

    def push(self, stamp: float, pose: Pose7 | None, jpeg: bytes) -> None:
        """카메라 스레드에서 호출. JPEG는 디코딩하지 않고 헤더만 붙인다."""
        self.last = time.monotonic()
        self.seq += 1
        frame = pack_video_frame(self.seq, stamp, pose, jpeg)
        self.loop.call_soon_threadsafe(self._fan_out, frame)

    def _fan_out(self, frame: bytes) -> None:
        """이벤트 루프에서 모든 화면 자리에 새 프레임을 넣는다."""
        for slot in self.clients:
            slot.frame = frame  # 아직 못 보낸 프레임은 덮어쓴다 (큐 길이 1)
            slot.ready.set()


class _Slot:
    """화면 하나의 보낼 프레임 자리 (최신 1장만)."""
    def __init__(self):
        """빈 자리와 새 프레임 알림 이벤트."""
        self.frame: bytes | None = None
        self.ready = asyncio.Event()


@router.websocket("/ws/video")
async def ws_video(ws: WebSocket, robot: str = "pumpkin"):
    """robot=pumpkin(기본, 플레이어 1인칭·AR 포즈 포함) | boo(관리자 화면, 포즈 없음)."""
    hubs = {"pumpkin": ws.app.state.video, "boo": ws.app.state.video_boo}
    if robot not in hubs:
        await ws.close(code=1008)
        return
    await ws.accept()
    hub: VideoHub = hubs[robot]
    slot = _Slot()
    hub.clients.add(slot)

    async def sender():
        """새 프레임이 들어올 때마다 보낸다."""
        while True:
            await slot.ready.wait()
            slot.ready.clear()
            frame, slot.frame = slot.frame, None
            if frame:
                await ws.send_bytes(frame)

    task = asyncio.create_task(sender())
    try:
        # 클라이언트는 보내지 않는다. 끊김 감지용
        while (await ws.receive())["type"] != "websocket.disconnect":
            pass
    except WebSocketDisconnect:
        pass
    finally:
        hub.clients.discard(slot)
        task.cancel()
