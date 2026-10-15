# 리플레이 기록 관찰자: 0.1초마다 Game의 공개 상태를 읽기만 하고(Game은 수정하지 않는다), 클리어한 판을 파일로 남긴다.
# 기록은 덤이라 어떤 오류도 게임 판정·점수 저장을 막지 못한다. main.py의 lifespan이 start()로 태스크를 띄운다.

import asyncio
import functools
import json
import logging
import os
import re
import subprocess
import time
from pathlib import Path

from . import settings
from .replay_recorder import ReplayOverflow, ReplayRecorder, Snapshot, level_fp

log = logging.getLogger("replay")

PERIOD = 0.1  # 10 Hz. 게임 판정 주기(game.CHECK_PERIOD)와 같다
SAVED_LIMIT = 64  # 저장한 판의 연결 정보를 기억하는 개수 (닉네임을 저장할 때까지만 필요하다)
# 파일 이름이 되는 판 번호는 uuid 형식만 받는다 (경로 조작 방지). fullmatch로 쓴다: $는 끝의 줄바꿈을 통과시킨다.
ROUND_ID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


@functools.lru_cache(maxsize=1)
def game_version() -> str:
    """코드 버전(git short hash). git이 없거나 저장소가 아니면 'unknown'."""
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=settings.BACKEND_DIR, capture_output=True,
                             text=True, timeout=2, check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    return out or "unknown"


def save(directory, round_id: str, doc: dict) -> Path:
    """문서를 {round_id}.json으로 남긴다. 임시 파일에 쓴 뒤 이름을 바꿔 확정하며, 이미 있으면 FileExistsError(덮어쓰지 않는다)."""
    if not isinstance(round_id, str) or not ROUND_ID_RE.fullmatch(round_id):
        raise ValueError(f"판 번호가 uuid 형식이 아닙니다: {round_id!r}")
    final = Path(directory) / f"{round_id}.json"
    final.parent.mkdir(parents=True, exist_ok=True)
    if final.exists():
        raise FileExistsError(str(final))
    tmp = final.with_name(f".{final.name}.tmp")
    try:
        tmp.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":"), allow_nan=False), encoding="utf-8")
        os.replace(tmp, final)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return final


class ReplayLog:
    """Game 하나를 지켜보는 기록 담당. poll()을 주기적으로 부른다 (start()가 태스크로 돌린다)."""

    def __init__(self, game, enabled: bool | None = None, directory=None):
        """지켜볼 Game으로 만든다. 켜짐 여부와 폴더를 안 주면 settings의 REPLAY_LOG·REPLAY_DIR를 쓴다."""
        self.game = game
        self.enabled = settings.REPLAY_LOG if enabled is None else enabled
        self.directory = Path(settings.REPLAY_DIR if directory is None else directory)
        self.recorder = ReplayRecorder()
        self.task: asyncio.Task | None = None
        self._round_id: str | None = None       # 지금 기록 중인 판 번호
        self.saved: dict[str, dict] = {}        # 리플레이를 저장한 판 번호 → {fmt, level_fp, mock}. 기록(records)을 저장할 때 잇는 값(T1)

    @classmethod
    def start(cls, game) -> "ReplayLog":
        """서버 시작 때 부른다. 기록이 꺼져 있으면 태스크 없이 돌려준다."""
        this = cls(game)
        if this.enabled:
            this.task = asyncio.create_task(this.run())
        return this

    def stop(self) -> None:
        """서버 종료 때 관찰 태스크를 멈춘다."""
        if self.task is not None:
            self.task.cancel()

    async def run(self) -> None:
        """PERIOD마다 poll()을 부르는 태스크 본체."""
        while True:
            await asyncio.sleep(PERIOD)
            self.poll()

    def poll(self) -> None:
        """Game 상태를 한 번 읽는다 (Game에는 아무것도 쓰지 않는다). 클리어한 판이면 파일을 쓴다. 어떤 오류도 밖으로 내보내지 않는다."""
        if not self.enabled:
            return
        g = self.game
        try:
            if g.state in ("run", "paused"):
                if self.recorder.active and self._round_id != g.round_id:
                    self.discard()                              # 이전 판이 끝나지 않은 채 다른 판이 시작됐다
                if not self.recorder.active and g.state == "run":   # 첫 'run'부터 기록한다
                    self._begin()
                if self.recorder.active:
                    self.recorder.observe(self._snapshot())
            elif g.state == "clear":
                if self.recorder.active:
                    self._finish()
            else:                                               # ready(리셋)·over(실패): 남기지 않는다
                self.discard()
        except Exception:
            self.discard()
            log.exception("리플레이 기록 실패: 기록 없이 게임은 계속합니다")

    def _snapshot(self, state: str | None = None) -> Snapshot:
        """Game에서 읽는 곳은 여기뿐이다."""
        g = self.game
        inter = g.interactions
        return Snapshot(
            now=time.monotonic(), state=state or g.state, pumpkin=g.bridge.pumpkin_pose_checked(), boo=g.bridge.boo_pose_checked(),
            hp=g.hud["hp"], bs=g.hud["bs"], sg=g.hud["sg"], collected=tuple(g.collected), treated=tuple(g.treated),
            items_collected=tuple(inter.get("collected_items", ())),
            freeze_remaining_s=inter.get("freeze_remaining_s", 0.0), cloak_remaining_s=inter.get("cloak_remaining_s", 0.0))

    def _begin(self) -> None:
        """이 판의 기록을 시작한다."""
        g = self.game
        layout = g.level["_common_level"]["layout"]
        self.recorder.start(g.round_id, g.lv, level_fp(g.level), not g.bridge.remote_game, game_version(),
                            {item["id"]: item["kind"] for item in layout.get("items", [])})
        self._round_id = g.round_id

    def _finish(self) -> None:
        """클리어를 봤다. 같은 주기에 생긴 마지막 사건(사탕 등)을 한 번 더 반영하고 파일로 남긴다."""
        self.recorder.observe(self._snapshot("run"))
        round_id, self._round_id = self._round_id, None
        try:
            doc = self.recorder.finish(round(self.game._timer_elapsed() * 1000))
        except ReplayOverflow as exc:                    # 상한 초과: 점수 기록은 정상이고 이 판의 리플레이만 없다
            log.warning("리플레이를 저장하지 않습니다 (%s): %s", round_id, exc)
            return
        try:
            save(self.directory, round_id, doc)
            meta = doc["meta"]
            self.saved[round_id] = {"fmt": meta["fmt"], "level_fp": meta["level_fp"], "mock": meta["mock"]}
            while len(self.saved) > SAVED_LIMIT:
                self.saved.pop(next(iter(self.saved)))
            log.info("리플레이 저장: %s (길 %d·%d점, 사건 %d개)", round_id, len(doc["tracks"]["pumpkin"]),
                     len(doc["tracks"]["boo"]), len(doc["events"]))
        except FileExistsError:
            log.info("리플레이가 이미 있습니다: %s", round_id)

    def discard(self) -> None:
        """끝나지 않은 판의 기록을 버린다 (실패·리셋·새 회차·오류)."""
        if self.recorder.active:
            self.recorder.discard()
        self._round_id = None
