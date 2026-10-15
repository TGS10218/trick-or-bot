# 리플레이 API: 리더보드 줄의 재생 상태와 재생 데이터 불러오기(GET /api/replays/{record_id}).
# 리더보드는 파일을 열지 않고 records의 연결 열(round_id·형식 버전·레벨 지문·시험 여부, 저장 시점에 남김)로 판정한다.
# records.round_id 열이 없는 옛 DB에서도 동작한다 (모든 줄이 none). 파일은 {round_id}.json 이름으로만 연다.

from collections import namedtuple
import hashlib
import json
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request, Response

from . import settings
from .replay_recorder import FMT, level_fp
from .replay_session import ROUND_ID_RE

router = APIRouter()

# 상태: ready(재생 가능) · none(리플레이 없음, 옛 기록 포함) · missing(파일 분실·손상) · legacy(옛 형식 또는 바뀐 레벨)
# mock: 시험 기록 여부(파일을 읽은 경우만)
Info = namedtuple("Info", "status mock")
NONE, MISSING = Info("none", None), Info("missing", None)

_fp_cache: dict = {}            # 레벨 번호 → (설정 객체 id, 지문)


def _directory(app) -> Path:
    """리플레이 폴더. 기록 관찰자가 쓰는 폴더가 있으면 그것을, 없으면 설정값을 쓴다."""
    watcher = getattr(app.state, "replay_log", None)
    return Path(getattr(watcher, "directory", None) or settings.REPLAY_DIR)


def _path(directory, round_id) -> Path | None:
    """판 번호의 파일 경로. uuid 형식이 아니면 None (경로 조작 방지)."""
    if not isinstance(round_id, str) or not ROUND_ID_RE.fullmatch(round_id):
        return None
    return Path(directory) / f"{round_id}.json"


def current_fp(app, lv: int) -> str | None:
    """그 레벨의 지금 지문. 없는 레벨이면 None (그 레벨의 리플레이는 옛 버전이다)."""
    cfg = getattr(app.state, "level_configs", {}).get(lv)
    if cfg is None:
        return None
    cached = _fp_cache.get(lv)
    if cached is None or cached[0] != id(cfg):
        _fp_cache[lv] = cached = (id(cfg), level_fp(cfg))
    return cached[1]


def inspect(directory, info: dict, fp: str | None) -> Info:
    """기록 한 줄의 리플레이 상태. 파일은 열지 않고 존재만 본다. info는 Records.replay_infos의 한 줄.

    저장 시점(T1)에 남긴 형식 버전·레벨 지문이 있으면 현재 값과 비교해 옛 버전을 가린다. 값이 없으면 비교할 수 없어 "있음"으로 보고,
    그런 파일은 열 때(get_replay) 한 번 더 확인한다.
    """
    path = _path(directory, info["round_id"])
    if path is None:
        return NONE
    if not path.is_file():
        return MISSING
    fmt, saved_fp = info["replay_fmt"], info["replay_level_fp"]
    current = (fmt is None or fmt == FMT) and (saved_fp is None or (fp is not None and saved_fp == fp))
    return Info("ready" if current else "legacy", info["replay_mock"])


def with_replay_status(app, lv: int, rows: list) -> list:
    """리더보드 줄에 replay·mock을 덧붙인다 (기존 필드는 그대로, 요청이 replay=true일 때만). 파일은 열지 않고 본문도 싣지 않는다."""
    infos = app.state.records.replay_infos([r["id"] for r in rows])
    directory, fp = _directory(app), current_fp(app, lv)
    return [{**row, **dict(zip(("replay", "mock"), inspect(directory, infos[row["id"]], fp)))} for row in rows]


def _refuse(code: int, detail: str) -> HTTPException:
    """오류 응답. 복구되면 열릴 수 있으므로 캐시하지 않는다."""
    return HTTPException(code, detail, headers={"Cache-Control": "no-store"})


@router.get("/api/replays/{record_id}")
def get_replay(record_id: int, request: Request):
    """기록 한 줄의 리플레이 전체(판 정보·길·게이지·사건)를 한 번에 돌려준다.

    404 리플레이 없음 · 409 옛 버전(변환하지 않는다) · 410 파일 분실. 경로는 기록 id이고 판 번호는 밖으로 나가지 않는다.
    파일은 바뀌지 않으므로 오래 캐시하고, ETag는 판 번호의 해시다.
    """
    app = request.app
    record = app.state.records.get(record_id)
    if record is None or not record["round_id"]:
        raise _refuse(404, "이 기록에는 리플레이가 없습니다")
    directory = _directory(app)
    status = inspect(directory, record, current_fp(app, record["lv"])).status
    if status == "none":
        raise _refuse(404, "이 기록에는 리플레이가 없습니다")
    if status == "missing":
        raise _refuse(410, "리플레이 파일을 찾을 수 없습니다")
    if status == "legacy":
        raise _refuse(409, "옛 버전의 리플레이라 열 수 없습니다")
    etag = '"' + hashlib.sha256(record["round_id"].encode()).hexdigest()[:16] + '"'
    headers = {"Cache-Control": "public, max-age=31536000, immutable", "ETag": etag}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    try:                                                    # 여는 김에 한 번 더 확인한다 (저장 시점의 값이 없던 기록, 깨진 파일)
        body = _path(directory, record["round_id"]).read_bytes()
        meta = json.loads(body)["meta"]
    except (OSError, ValueError, KeyError, TypeError):      # 깨졌거나 읽을 수 없는 파일은 분실로 본다
        raise _refuse(410, "리플레이 파일을 찾을 수 없습니다")
    if meta.get("fmt") != FMT or meta.get("level_fp") != current_fp(app, record["lv"]):
        raise _refuse(409, "옛 버전의 리플레이라 열 수 없습니다")
    return Response(body, media_type="application/json", headers=headers)
