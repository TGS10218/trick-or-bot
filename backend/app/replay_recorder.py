# 리플레이 기록기: 판 도중 10 Hz로 받은 스냅샷에서 두 로봇의 길·의심 게이지·사건을 만들어 쌓고, 클리어 때 문서(dict)로 돌려준다.
# Game·ROS·DB·파일과 무관한 순수 로직이다. 시각은 첫 run이 t=0인 진행 시간[ms](일시정지는 뺌)이고, 사건 위치는 펌킨 위치 한 쌍(없으면 None)이다.
#
# 문서 구조 (FMT 1):
#   meta   {fmt, game_version, level, level_fp, duration_ms, timer_ms, end_reason, mock, recorder}
#   tracks {pumpkin: [[t, x, y, yaw], ...], boo: [...]}   위치 [m] 소수 3자리(1 mm), yaw [rad] 소수 2자리
#   gaps   {pumpkin: [[from, to], ...], boo: [...]}       위치를 못 얻은 구간 [ms]
#   sg     [[t, 값 0~1], ...]                             부우 의심 게이지
#   events [{t, kind, actor, x, y, ...}, ...]             kind: CANDY HIT TREAT BOO_STATE ITEM_PICKUP ITEM_USE PAUSE RESUME
# 사건의 x, y는 사건 순간의 펌킨 위치 한 쌍이고, 유효한 위치가 없으면 둘 다 None이다. 부우 위치는 사건에 적지 않는다.

from dataclasses import dataclass
import hashlib
import json
import math

FMT = 1
RECORDER = "backend"
ROBOTS = ("pumpkin", "boo")
ITEM_KIND_UNKNOWN = "unknown"

# 기록 규칙의 상수. 모두 실측 전 가정값이므로 한 곳에 모은다.
MOVE_M = 0.10             # 직전 기록점에서 이만큼 움직이면 기록 (파일 크기를 줄이려고 성기게: 재생 때 점 사이는 직선으로 보간한다)
TURN_RAD = 0.35           # yaw가 이만큼 바뀌면 기록 (약 20°)
STILL_MS = 4000           # 정지 중에도 이 간격으로는 기록
XY_DIGITS = 3             # 저장하는 위치의 소수 자릿수 [m] (1 mm)
YAW_DIGITS = 2            # 저장하는 yaw의 소수 자릿수 [rad]
GAP_MS = 500              # 유효 위치가 이보다 오래 없으면 '위치 없음' 구간 후보
GAP_STILL_M = 0.05        # 후보 앞뒤 위치 차가 이 이하면 '정지 중 발행 중단'으로 보고 구간으로 치지 않는다
POSE_MAX_AGE_S = 0.5      # 위치의 나이 상한 (game_manager의 pose_timeout_s와 맞춘다)
POSE_FUTURE_S = 0.05      # 미래 시각 허용 (game_manager의 future_tolerance_s와 맞춘다)
EVENT_POS_MS = 500        # 사건 위치로 쓸 수 있는 마지막 유효 위치의 나이 상한
SG_DELTA = 0.05           # 의심 게이지를 기록하는 최소 변화
SG_MIN_MS = 200           # 게이지 기록 최소 간격
MAX_TRACK_POINTS = 20000  # 로봇당 길 점(과 게이지 점) 상한. 닿으면 그 판의 리플레이는 저장하지 않는다 (점수 기록은 정상 저장)
MAX_EVENTS = 2000         # 사건 상한. 닿으면 마찬가지로 그 판의 리플레이는 저장하지 않는다


class ReplayOverflow(RuntimeError):
    """길·게이지·사건이 상한에 닿아 이 판의 리플레이를 만들지 않을 때 finish()가 던진다."""


def _canonical(value):
    """지문용 정리: 실수는 1e-6까지 반올림(-0.0은 0.0), 사전은 키 순서 무관, 목록은 순서 유지."""
    if isinstance(value, float):
        return round(value, 6) or 0.0
    if isinstance(value, dict):
        return {str(k): _canonical(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_canonical(v) for v in value]
    return value


def level_fp(level: dict) -> str:
    """재생에 필요한 레벨 부분의 지문(sha256): 배치(layout), 좌표 틀(frame_id), 지도의 크기·원점·해상도.

    제한 시간·피해량 같은 규칙(rules)과 이름·표시 설정은 제외한다. level은 levels.load_levels()의 레벨 설정이다.
    """
    common, grid = level["_common_level"], level["map"]
    basis = {"frame_id": common["frame_id"], "layout": common["layout"], "map": {k: grid[k] for k in ("res", "w", "h", "ox", "oy")}}
    text = json.dumps(_canonical(basis), ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def pose_is_fresh(age_s, max_age_s: float = POSE_MAX_AGE_S, future_s: float = POSE_FUTURE_S) -> bool:
    """위치의 나이가 허용 범위 안인가. 나이 = 지금 − 위치 시각이라 음수는 미래 시각이다."""
    return isinstance(age_s, (int, float)) and math.isfinite(age_s) and -future_s <= age_s <= max_age_s


def _angle_diff(a: float, b: float) -> float:
    """두 각의 차 (−π~π)."""
    return (a - b + math.pi) % (2 * math.pi) - math.pi


@dataclass
class Snapshot:
    """한 시점의 게임 값. Game이 10 Hz로 읽어 넘긴다.

    pumpkin·boo: (x, y, yaw) 또는 (x, y, yaw, 나이_초). 모르거나 오래됐으면 None. 나이를 안 주면 0으로 본다(mock).
    """
    now: float                              # 단조 시계 [초]
    state: str                              # 'run' | 'paused' (그 밖의 상태는 무시)
    pumpkin: tuple | None = None
    boo: tuple | None = None
    hp: int = 0
    bs: str = "patrol"                      # 부우 상태 (patrol/suspect/chase/search/return)
    sg: float = 0.0                         # 의심 게이지 0~1
    collected: tuple = ()                   # 얻은 사탕 id (얻은 순서)
    treated: tuple = ()                     # 완료한 트릿존 id
    items_collected: tuple = ()             # 얻은 아이템 id
    freeze_remaining_s: float = 0.0         # 모래시계 효과 남은 시간
    cloak_remaining_s: float = 0.0          # 망토 효과 남은 시간


class _Track:
    """한 로봇의 길."""
    def __init__(self):
        """빈 길과 위치 없음 구간 목록."""
        self.points: list[list] = []        # 기록점 [t, x, y, yaw]
        self.gaps: list[list] = []          # 위치 없음 구간 [from, to]
        self.last: tuple | None = None      # 마지막 유효 입력 (t, x, y, yaw)


class ReplayRecorder:
    """판 하나의 기록기. start → observe(반복) → finish 또는 discard."""

    def __init__(self):
        """start()를 부르기 전에는 아무것도 기록하지 않는다."""
        self._active = False

    @property
    def active(self) -> bool:
        """지금 판을 기록 중인가."""
        return self._active

    # ---- 시작·끝 ----
    def start(self, round_id: str, level: int, level_fp: str, mock: bool, game_version: str = "unknown",
              item_kinds: dict | None = None) -> None:
        """새 판을 시작한다. 이전에 쌓던 것은 버린다. item_kinds는 {아이템 id: 'hourglass' | 'cloak'}."""
        self._active = True
        self.round_id, self._level, self._level_fp = round_id, int(level), level_fp
        self._mock, self._game_version = bool(mock), game_version
        self._item_kinds = dict(item_kinds or {})
        self._tracks = {robot: _Track() for robot in ROBOTS}
        self._events: list[dict] = []
        self._sg: list[list] = []
        self._sg_last: tuple | None = None   # (t, 값)
        self._t0: float | None = None
        self._paused_total = 0.0
        self._pause_began: float | None = None
        self._last_t = 0
        self._state: str | None = None
        self._prev: Snapshot | None = None
        self.overflowed = False              # 상한에 닿았는가 (닿으면 더 쌓지 않고 finish가 ReplayOverflow를 던진다)

    def discard(self) -> None:
        """쌓은 것을 모두 버린다 (실패·리셋)."""
        self._active = False
        self._tracks = self._events = self._sg = self._prev = None

    # ---- 매 주기 ----
    def observe(self, snap: Snapshot) -> None:
        """스냅샷 하나를 받아 길·게이지·사건을 갱신한다. 시작 전이거나 run·paused가 아니면 무시한다."""
        if not self._active or self.overflowed or snap.state not in ("run", "paused"):
            return
        t = self._clock(snap)
        if t is None:                        # 첫 'run' 전의 paused
            return
        was_paused = self._state == "paused"
        pausing = snap.state == "paused" and not was_paused
        resuming = snap.state == "run" and was_paused
        if pausing:
            self._pause_began = snap.now
        elif resuming and self._pause_began is not None:
            self._paused_total += snap.now - self._pause_began
            self._pause_began = None

        if snap.state == "run":              # 일시정지 중에는 움직임이 없고, 기록 간격·위치 없음 판정도 멈춘다
            self._feed("pumpkin", t, snap.pumpkin)
            self._feed("boo", t, snap.boo)

        if self._prev is None:               # 첫 스냅샷은 기준선만 잡는다 (사건 없음)
            self._sample_sg(t, snap.sg, force=True)
        else:
            if resuming:
                self._event(t, "RESUME", "pumpkin")
            self._diff_events(t, snap, self._prev)
            if pausing:
                self._event(t, "PAUSE", "pumpkin")
            self._sample_sg(t, snap.sg, force=snap.bs != self._prev.bs)
        self._prev, self._state, self._last_t = snap, snap.state, t

    def _clock(self, snap: Snapshot) -> int | None:
        """진행 시계 [ms]. 첫 'run'이 0이고 일시정지 구간은 뺀다. 거꾸로 가지 않는다."""
        if self._t0 is None:
            if snap.state != "run":
                return None
            self._t0 = snap.now
        paused_now = snap.now - self._pause_began if self._pause_began is not None else 0.0
        t = round((snap.now - self._t0 - self._paused_total - paused_now) * 1000)
        return max(t, self._last_t, 0)

    # ---- 길 ----
    @staticmethod
    def _valid_pose(pose):
        """(x, y, yaw)를 돌려준다. 없거나 오래됐거나 유한하지 않으면 None."""
        if pose is None or len(pose) < 3:
            return None
        x, y, yaw = pose[0], pose[1], pose[2]
        age = pose[3] if len(pose) > 3 else 0.0
        if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in (x, y, yaw)):
            return None
        return (x, y, yaw) if pose_is_fresh(age) else None

    def _feed(self, robot: str, t: int, pose) -> None:
        """위치 입력 하나를 길에 반영한다. 유효하지 않으면 아무것도 하지 않는다 (공백은 다음 유효 입력에서 판단)."""
        valid = self._valid_pose(pose)
        if valid is None:
            return
        tr = self._tracks[robot]
        if len(tr.points) >= MAX_TRACK_POINTS:           # 상한: 이 판의 리플레이는 저장하지 않는다
            self.overflowed = True
            return
        x, y, yaw = valid
        prev = tr.last
        if prev is not None and t - prev[0] > GAP_MS:
            if math.hypot(x - prev[1], y - prev[2]) > GAP_STILL_M:
                self._ensure_point(tr, prev)             # 구간 시작점이 길에 있어야 보간이 거기서 멈춘다
                tr.gaps.append([prev[0], t])
                self._add_point(tr, t, x, y, yaw)
                tr.last = (t, x, y, yaw)
                return
            # 앞뒤가 같은 자리면 '정지 중 발행 중단'이다: 구간으로 치지 않고 일반 규칙으로 이어 간다.
        if not tr.points:
            self._add_point(tr, t, x, y, yaw)
        else:
            lt, lx, ly, lyaw = tr.points[-1]
            if (math.hypot(x - lx, y - ly) >= MOVE_M or abs(_angle_diff(yaw, lyaw)) >= TURN_RAD
                    or t - lt >= STILL_MS):
                self._add_point(tr, t, x, y, yaw)
        tr.last = (t, x, y, yaw)

    @staticmethod
    def _add_point(tr: _Track, t: int, x: float, y: float, yaw: float) -> None:
        """길에 기록점을 더한다. 같은 시각이 이미 있으면 그 점을 새 값으로 바꾼다."""
        if tr.points and tr.points[-1][0] == t:
            tr.points[-1] = [t, x, y, yaw]               # 같은 시각이면 마지막 값으로 바꾼다 (시각은 한 번만)
        else:
            tr.points.append([t, x, y, yaw])

    def _ensure_point(self, tr: _Track, last: tuple) -> None:
        """마지막 유효 입력이 기록점이 아니면 기록점으로 만든다."""
        if not tr.points or tr.points[-1][0] != last[0]:
            tr.points.append(list(last))

    # ---- 사건 ----
    def _pumpkin_xy(self, t: int):
        """사건 위치: 마지막 유효 펌킨 위치. 너무 오래됐거나 없으면 (None, None)."""
        last = self._tracks["pumpkin"].last
        if last is None or t - last[0] > EVENT_POS_MS:
            return None, None
        return round(last[1], XY_DIGITS), round(last[2], XY_DIGITS)

    def _event(self, t: int, kind: str, actor: str, target: str | None = None, **extra) -> None:
        """사건 하나를 쌓는다. 위치는 마지막 유효 펌킨 위치이고, 상한에 닿으면 이 판은 저장하지 않는다."""
        if len(self._events) >= MAX_EVENTS:
            self.overflowed = True
            return
        event = {"t": t, "kind": kind, "actor": actor}
        if target is not None:
            event["target"] = target
        event.update(extra)
        event["x"], event["y"] = self._pumpkin_xy(t)
        self._events.append(event)

    def _diff_events(self, t: int, snap: Snapshot, prev: Snapshot) -> None:
        """직전 스냅샷과 비교해 새로 생긴 사건을 만든다. 같은 시각 사건의 순서는 고정이다."""
        for cid in snap.collected:
            if cid not in prev.collected:
                self._event(t, "CANDY", "pumpkin", candy_id=cid)
        for zid in snap.treated:
            if zid not in prev.treated:
                self._event(t, "TREAT", "pumpkin", id=zid)
        if snap.hp < prev.hp:
            self._event(t, "HIT", "boo", target="pumpkin", hp=int(snap.hp))
        for iid in snap.items_collected:
            if iid not in prev.items_collected:
                self._event(t, "ITEM_PICKUP", "pumpkin", item_id=iid,
                            item_kind=self._item_kinds.get(iid, ITEM_KIND_UNKNOWN))
        for kind, now_s, before_s in (("hourglass", snap.freeze_remaining_s, prev.freeze_remaining_s),
                                      ("cloak", snap.cloak_remaining_s, prev.cloak_remaining_s)):
            if now_s > 0 >= before_s:
                self._event(t, "ITEM_USE", "pumpkin", item_kind=kind, duration_s=round(float(now_s), 3))
        if snap.bs != prev.bs:
            sg = snap.sg if isinstance(snap.sg, (int, float)) and math.isfinite(snap.sg) else 0.0
            self._event(t, "BOO_STATE", "boo", **{"from": prev.bs, "to": snap.bs, "sg": round(min(1.0, max(0.0, sg)), 3)})

    # ---- 의심 게이지 ----
    def _sample_sg(self, t: int, sg, force: bool = False) -> None:
        """의심 게이지를 기록할 때인지 보고 기록한다. force면 변화량·간격과 상관없이 기록한다."""
        if not isinstance(sg, (int, float)) or isinstance(sg, bool) or not math.isfinite(sg):
            return
        sg = min(1.0, max(0.0, float(sg)))
        last = self._sg_last
        if len(self._sg) >= MAX_TRACK_POINTS:            # 상한: 이 판의 리플레이는 저장하지 않는다
            self.overflowed = True
            return
        if force or last is None or (abs(sg - last[1]) >= SG_DELTA and t - last[0] >= SG_MIN_MS):
            if self._sg and self._sg[-1][0] == t:
                self._sg[-1][1] = round(sg, 3)
            else:
                self._sg.append([t, round(sg, 3)])
            self._sg_last = (t, sg)

    # ---- 끝 ----
    def finish(self, timer_ms: int, end_reason: str = "cleared", duration_ms: int | None = None) -> dict:
        """판을 마무리해 문서(dict)를 돌려준다. 기록기는 비활성이 된다.

        마지막 유효 위치는 반드시 길에 넣고, 마지막 위치가 오래전이면 끝까지의 '위치 없음' 구간을 적는다.
        duration_ms를 주면 (관측한 마지막 시각보다 작지 않은 한) 재생 길이로 쓴다.
        상한에 닿았으면 기록기를 끝내고 ReplayOverflow를 던진다 (문서를 만들지 않는다).
        """
        if not self._active or self._t0 is None:
            raise RuntimeError("기록된 진행이 없어 문서를 만들 수 없습니다")
        if self.overflowed:
            self._active = False
            raise ReplayOverflow(f"길 {MAX_TRACK_POINTS}점 또는 사건 {MAX_EVENTS}개 상한에 닿았습니다")
        end_t = max(self._last_t, int(duration_ms or 0))
        tracks, gaps = {}, {}
        for robot in ROBOTS:
            tr = self._tracks[robot]
            if tr.last is not None:
                self._ensure_point(tr, tr.last)
            trailing_from = tr.last[0] if tr.last is not None else 0
            if end_t - trailing_from > GAP_MS:
                tr.gaps.append([trailing_from, end_t])
            tracks[robot] = [[p[0], round(p[1], XY_DIGITS), round(p[2], XY_DIGITS), round(p[3], YAW_DIGITS)] for p in tr.points]
            gaps[robot] = tr.gaps
        doc = {
            "meta": {"fmt": FMT, "game_version": self._game_version, "level": self._level,
                     "level_fp": self._level_fp, "duration_ms": end_t, "timer_ms": int(timer_ms),
                     "end_reason": end_reason, "mock": self._mock, "recorder": RECORDER},
            "tracks": tracks, "gaps": gaps, "sg": self._sg, "events": self._events,
        }
        self._active = False
        return doc
