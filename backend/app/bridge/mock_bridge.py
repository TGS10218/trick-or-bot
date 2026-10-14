# ROS·로봇 없이 개발하는 MOCK=1일 때 사용하는 가짜 브리지. 펌킨 이동, 1인칭 카메라 영상(Pillow), 부우 순찰·의심 게이지,
# 도킹·배터리·충돌 감시를 흉내 낸다. 실제 로봇 값은 같은 폴더의 ros_bridge.py 가 가져온다.

import asyncio
import io
import math
import threading
import time
from datetime import datetime

from ..protocol import Pose7
from ..settings import ROBOT
from .base import Bridge, VideoSink

CAMERA_FPS = 30          # OAK-D처럼 서버 목표 fps보다 빠르게 내보낸다
JPEG_QUALITY = 70
CAM_OFFSET = (0.08, 0.0, 0.25)  # base_link 기준 카메라 위치 (m), mock 전용 대략값
# base_link → 광학 프레임 회전 (광학: x 오른쪽, y 아래, z 앞)
Q_BASE_OPTICAL = (-0.5, 0.5, -0.5, 0.5)
GRID_STEP = 0.5          # 바닥 격자 간격 (m)
MARK_R = 0.10            # 사탕 자리 바닥 표시 반지름 (m). 실제 아레나의 바닥 테이프 역할
NEAR = 0.05              # 이보다 가까운 점은 잘라 낸다 (m)
WALL_H = 0.6             # 판자벽 높이 (m), SR-015
PUMPKIN_R = 0.17         # 부우 카메라에 그리는 펌킨(TurtleBot 4) 반지름 (m), mock 전용 대략값
PUMPKIN_H = 0.35         # 높이 (m)
DETECTION_TIMEOUT_S = 0.5  # 부우 카메라 화면을 그린 지 이만큼 지나면 감지 상자를 버린다
MOCK_BATTERY = {"pumpkin": 0.82, "boo": 0.67}  # 가짜 배터리 (0~1)
MOCK_DOCK_S = 2.0        # 가짜 도킹·언도킹에 걸리는 시간 (s)
# 가짜 Collision Monitor: ros2_ws tob_safety/config/collision_monitor.yaml의 전방 사각형(forward)과 맞춘다
CM_FRONT = 0.275         # 로봇 중심에서 앞으로 이 거리까지 본다 (m)
CM_HALF_W = 0.15         # 좌우 반폭 (m)
# 가짜 부우 의심 게이지: ros2_ws tob_control/config/control.yaml(boo_fsm.py)의 Lv1 값과 맞춘다
SUSPICION_FILL_S = 3.0   # 계속 보이면 게이지 0 → 1, 1이 되면 추격
SUSPICION_DECAY_S = 3.0  # 안 보이면 1 → 0, 0이 되면 순찰
LOST_TIMEOUT_S = 1.0     # 추격 중 이만큼 못 보면 수색
SEARCH_S = 3.0           # 수색하다 못 찾으면 순찰 (mock 부우는 실제로 찾아가지 않아 짧게 둔다)


def _wall_segments(m: dict) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    """점유 격자에서 벽 면(점유/비점유 셀 경계)을 뽑아 일직선으로 이어 붙인다."""
    w, h, res, ox, oy, occ = m["w"], m["h"], m["res"], m["ox"], m["oy"], m["occ"]

    def o(r, c):
        """(r, c) 셀이 격자 안에 있고 벽이면 True."""
        return 0 <= r < h and 0 <= c < w and occ[r * w + c] == 1

    segs = []
    for r in range(h + 1):          # 가로 경계: r행 위쪽 변, y는 고정
        y = oy + (h - r) * res
        c = 0
        while c < w:
            if o(r, c) != o(r - 1, c):
                c0 = c
                while c < w and o(r, c) != o(r - 1, c):
                    c += 1
                segs.append(((ox + c0 * res, y), (ox + c * res, y)))
            c += 1
    for c in range(w + 1):          # 세로 경계: c열 왼쪽 변, x는 고정
        x = ox + c * res
        r = 0
        while r < h:
            if o(r, c) != o(r, c - 1):
                r0 = r
                while r < h and o(r, c) != o(r, c - 1):
                    r += 1
                segs.append(((x, oy + (h - r) * res), (x, oy + (h - r0) * res)))
            r += 1
    return segs


def _seg_hits_box(a, b, x1: float, y0: float, y1: float) -> bool:
    """로봇 기준 좌표의 선분 ab가 사각형 [0, x1] × [y0, y1]을 지나는지 (Liang–Barsky)."""
    (ax, ay), (bx, by) = a, b
    dx, dy = bx - ax, by - ay
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, ax), (dx, x1 - ax), (-dy, ay - y0), (dy, y1 - ay)):
        if p == 0:
            if q < 0:
                return False
            continue
        t = q / p
        if p < 0:
            t0 = max(t0, t)
        else:
            t1 = min(t1, t)
        if t0 > t1:
            return False
    return True


def _segs_cross(a, b, c, d) -> bool:
    """선분 ab와 cd가 만나는지 (끝점이 닿는 것도 포함)."""
    def side(p, q, r):
        """점 r이 직선 pq의 어느 쪽에 있는지 (외적의 부호)."""
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    d1, d2, d3, d4 = side(c, d, a), side(c, d, b), side(a, b, c), side(a, b, d)
    return (d1 * d2 <= 0) and (d3 * d4 <= 0) and not (d1 == d2 == 0)


def _draw_pumpkin_body(draw, bounds):
    """부우 카메라에 펌킨 몸통을 그린다. 아주 작으면 둥근 사각형 대신 사각형으로 그린다 (Pillow가 뒤집혀 그리는 문제 회피)."""
    x0, y0, x1, y1 = (round(value) for value in bounds)
    width, height = x1 - x0, y1 - y0
    colors = {'fill': (255, 136, 46), 'outline': (150, 70, 10), 'width': 2}
    if min(width, height) < 4:
        draw.rectangle((x0, y0, x1, y1), **colors)
    else:
        # 좌표를 정수로 맞추고 반지름을 가로·세로 중 짧은 쪽에 맞춰야, 화면 끝에서 잘려도 2px 테두리가 들어간다
        draw.rounded_rectangle((x0, y0, x1, y1), radius=min(width, height) // 3, **colors)


class _MockBooBrain:
    """boo_fsm.py의 상태 전환을 줄여 흉내 낸다 (게이지와 상태만. mock 부우는 순찰선을 계속 돈다).

    patrol → (보이면) suspect: 보이는 동안 차고 안 보이면 줄어든다 → 1이면 chase, 0이면 patrol
    chase → LOST_TIMEOUT_S 못 보면 search → 다시 보이면 chase, SEARCH_S 지나면 patrol
    """

    def __init__(self):
        """순찰 상태, 게이지 0으로 시작한다."""
        self.reset()

    def reset(self) -> None:
        """순찰 상태, 게이지 0으로 되돌린다."""
        self.bs, self.sg = "patrol", 0.0
        self._t = None       # 마지막 갱신 시각 (monotonic)
        self._timer = 0.0    # chase: 못 본 시간, search: 수색한 시간

    def step(self, seen: bool) -> None:
        """이번 주기에 펌킨이 보였는지(seen)에 따라 게이지와 상태를 한 단계 진행한다."""
        now = time.monotonic()
        dt = 0.0 if self._t is None else min(now - self._t, 0.5)  # 오래 멈췄다 와도 한 번에 크게 넘지 않게
        self._t = now
        if self.bs == "patrol":
            if seen:
                self.bs = "suspect"
        elif self.bs == "suspect":
            if seen:
                self.sg = min(1.0, self.sg + dt / SUSPICION_FILL_S)
                if self.sg >= 1.0:
                    self.bs, self._timer = "chase", 0.0
            else:
                self.sg = max(0.0, self.sg - dt / SUSPICION_DECAY_S)
                if self.sg <= 0.0:
                    self.bs = "patrol"
        elif self.bs == "chase":
            self._timer = 0.0 if seen else self._timer + dt
            if self._timer >= LOST_TIMEOUT_S:
                self.bs, self._timer = "search", 0.0
        elif self.bs == "search":
            self._timer += dt
            if seen:
                self.bs, self._timer = "chase", 0.0
            elif self._timer >= SEARCH_S:
                self.bs, self.sg = "patrol", 0.0


def _quat_mul(a, b):
    """쿼터니언 곱 a × b. 순서는 (x, y, z, w)."""
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (aw * bx + ax * bw + ay * bz - az * by,
            aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw,
            aw * bw - ax * bx - ay * by - az * bz)


class _Body:
    """차동 구동 로봇 하나: 마지막 속도 명령을 시간에 대해 적분한다. 호출한 쪽이 잠금을 책임진다."""

    def __init__(self, x: float, y: float, yaw: float):
        """주어진 자세에서 정지 상태로 만든다."""
        self.x, self.y, self.yaw = x, y, yaw
        self.lin = self.ang = 0.0
        self.t = time.monotonic()

    def integrate(self) -> None:
        """마지막 갱신 뒤 흐른 시간만큼 현재 속도로 위치를 옮긴다."""
        now = time.monotonic()
        dt, self.t = now - self.t, now
        lin, ang = self.lin, self.ang
        if ang:
            # 원호 적분 (차동 구동)
            yaw2 = self.yaw + ang * dt
            r = lin / ang
            self.x += r * (math.sin(yaw2) - math.sin(self.yaw))
            self.y -= r * (math.cos(yaw2) - math.cos(self.yaw))
            self.yaw = math.atan2(math.sin(yaw2), math.cos(yaw2))
        else:
            self.x += lin * math.cos(self.yaw) * dt
            self.y += lin * math.sin(self.yaw) * dt

    def set_cmd(self, lin: float, ang: float) -> None:
        """지금까지의 이동을 반영한 뒤 새 속도 명령으로 바꾼다."""
        self.integrate()
        self.lin, self.ang = lin, ang

    def pose(self) -> tuple[float, float, float]:
        """현재 시각 기준 (x, y, yaw)."""
        self.integrate()
        return self.x, self.y, self.yaw


class MockBridge(Bridge):
    """가짜 펌킨: 마지막 cmd_vel을 시간에 대해 적분해 움직이고, 가짜 카메라 JPEG를 만든다.

    벽은 Collision Monitor를 흉내 낸다: 전진 명령일 때 로봇 앞 사각형 안에 벽이 있으면 정지한다
    (전진+회전도 정지, 제자리 회전은 통과).
    mock에서는 후진하지 않는다: 음수 선속도는 0으로 바꾸고 회전만 남긴다.

    가짜 부우는 순찰선을 왕복하고, 관리자 회수(override) 중에는 펌킨처럼 속도 명령을 적분한다.
    도킹은 요청 MOCK_DOCK_S초 뒤 상태만 뒤집고, 배터리는 고정 값이다.

    가짜 카메라는 바닥 격자와 사탕 자리 표시(원)를 브라우저와 별개의 코드로 투영해 그린다.
    브라우저 AR 아이콘이 이 원 위에 붙어 있으면 투영이 맞는 것이다.
    """

    def __init__(self, level: dict):
        """레벨의 시작 위치·사탕·순찰선·지도로 가짜 로봇을 만든다. 카메라 스레드는 start()에서 시작한다."""
        self._start = level["pumpkin_start"]
        self._lock = threading.Lock()
        self.reset_pumpkin()
        self._candies = [(c["x"], c["y"]) for c in level["candies"]]
        # 웹 표시 설정의 mock 전용 순찰선이다. 실물 Boo 제어 설정과 별개이다.
        self._patrol = [(p["x"], p["y"]) for p in level["boo_patrol"]]
        self._boo_speed = float(ROBOT["boo"]["mock_speed"])
        self._t_start = time.monotonic()
        self._boo_frozen_at = None
        self._pumpkin_cloaked = False
        self._detection_after = 0.0
        m = level["map"]
        self._walls = _wall_segments(m)
        self._blocked = False
        self._bounds = (m["ox"], m["oy"], m["ox"] + m["w"] * m["res"], m["oy"] + m["h"] * m["res"])
        self._boo_body: _Body | None = None  # 관리자 회수 중에만 있다
        self._boo_brain = _MockBooBrain()
        boo = ROBOT["boo"]
        self._light_half = math.radians(float(boo["mock_light_half_angle_deg"]))
        self._light_range = float(boo["mock_light_range_m"])
        self._docked = {"pumpkin": True, "boo": True}
        self._dock_busy: dict[str, str | None] = {"pumpkin": None, "boo": None}
        self._sink: VideoSink | None = None
        self._boo_sink: VideoSink | None = None
        self._boo_view: tuple[list[float] | None, float] = (None, 0.0)  # 부우 카메라에 보인 펌킨 상자 (0~1), 그린 시각
        self._running = False
        self._cam_thread = threading.Thread(target=self._camera_loop, daemon=True)

    def start(self) -> None:
        """가짜 카메라 스레드를 시작한다."""
        self._running = True
        self._cam_thread.start()

    def stop(self) -> None:
        """가짜 카메라 스레드를 멈춘다."""
        self._running = False

    def set_video_sink(self, sink: VideoSink) -> None:
        """펌킨 영상을 받을 곳을 정한다."""
        self._sink = sink

    def set_boo_video_sink(self, sink: VideoSink) -> None:
        """부우 영상을 받을 곳을 정한다."""
        self._boo_sink = sink

    def camera_info(self) -> dict:
        """robot.yaml의 자리표시 카메라 파라미터."""
        return dict(ROBOT["camera_placeholder"])

    def reset_pumpkin(self) -> None:
        """시작 위치·정지 상태로. 위치는 서버 메모리에만 있어 웹을 다시 열어도 남기 때문에 회차마다 되돌린다."""
        with self._lock:
            self._pumpkin = _Body(self._start["x"], self._start["y"], self._start["yaw"])
            self._blocked = False

    def configure_level(self, level: dict) -> None:
        """START가 수락된 뒤 mock의 지도·사탕·순찰선을 새 레벨로 바꾼다. 카메라 스레드는 그대로 둔다."""
        m = level['map']
        walls = _wall_segments(m)
        with self._lock:
            self._start = dict(level['pumpkin_start'])
            self._candies = [(c['x'], c['y']) for c in level['candies']]
            self._patrol = [(p['x'], p['y']) for p in level['boo_patrol']]
            self._walls = walls
            self._bounds = (m['ox'], m['oy'], m['ox'] + m['w'] * m['res'], m['oy'] + m['h'] * m['res'])
            self._t_start = time.monotonic()
            self._boo_frozen_at = None
            self._boo_brain.reset()

    def send_cmd(self, lin: float, ang: float) -> None:
        """펌킨 속도 명령. 후진은 막고, 앞에 벽이 있으면 멈춘다."""
        lin = max(lin, 0.0)  # mock은 후진 없음 (S·S+A/D는 정지·제자리 회전)
        with self._lock:
            self._blocked = lin > 0 and self._wall_ahead()
            if self._blocked:
                lin = ang = 0.0
            self._pumpkin.set_cmd(lin, ang)

    def _wall_ahead(self) -> bool:
        """펌킨 앞 Collision Monitor 사각형 안에 벽이 있으면 True."""
        x, y, yaw = self._pumpkin.pose()
        c, s = math.cos(yaw), math.sin(yaw)

        def local(p):
            """map 좌표 → 로봇 기준 좌표 (x 앞, y 왼쪽)."""
            dx, dy = p[0] - x, p[1] - y
            return dx * c + dy * s, -dx * s + dy * c

        return any(_seg_hits_box(local(a), local(b), CM_FRONT, -CM_HALF_W, CM_HALF_W) for a, b in self._walls)

    def pumpkin_blocked(self) -> bool:
        """마지막 전진 명령이 벽 때문에 막혔으면 True."""
        return self._blocked

    def pumpkin_pose(self):
        """현재 펌킨 위치 (x, y, yaw)."""
        with self._lock:
            return self._pumpkin.pose()

    # ---- 관리자 제어 ----
    def send_pumpkin_admin_cmd(self, lin: float, ang: float) -> None:
        """관리자 회수 중 펌킨 속도 명령."""
        self.send_cmd(lin, ang)  # mock에는 게임 상태 검사 노드가 없어 경로가 같다

    def send_boo_cmd(self, lin: float, ang: float) -> None:
        """관리자 회수 중 부우 속도 명령. 회수 중이 아니거나 모래시계로 멈춘 동안은 무시한다."""
        with self._lock:
            if self._boo_frozen_at is not None:
                return
            if self._boo_body is not None:  # 회수 중이 아니면 자율(순찰) 중이므로 무시한다
                self._boo_body.set_cmd(lin, ang)

    def set_boo_override(self, on: bool) -> None:
        """회수가 시작되면 지금 순찰 위치에서 직접 조작으로, 끝나면 순찰로 돌린다."""
        with self._lock:
            if on and self._boo_body is None:
                pose = self._patrol_pose()
                if pose is not None:
                    self._boo_body = _Body(*pose)  # 지금 순찰 위치에서 이어서 움직인다
            elif not on:
                self._boo_body = None  # 순찰로 돌아간다 (시각 기준이라 위치가 순찰선으로 건너뛴다)

    def robot_status(self, robot: str) -> dict:
        """가짜 배터리·도킹 상태. 시작 준비는 항상 완료로 본다."""
        return {"docked": self._docked[robot], "battery": MOCK_BATTERY[robot],
                "dock_busy": self._dock_busy[robot], "start_ready": True}  # mock 로봇은 항상 시작 준비 완료

    async def dock(self, robot: str, undock: bool = False) -> str | None:
        """MOCK_DOCK_S초 뒤 도킹 상태만 바꾼다. 요청이 받아들여지면 None, 아니면 거절 사유."""
        if robot not in self._docked:
            return f"알 수 없는 로봇: {robot}"
        if self._dock_busy[robot]:
            return f"이미 {self._dock_busy[robot]} 동작 중입니다"
        if self._docked[robot] != undock:
            return "이미 언도킹 상태입니다" if undock else "이미 도킹 상태입니다"
        self._dock_busy[robot] = "undock" if undock else "dock"

        def finish():
            """도킹·언도킹을 끝낸다."""
            self._docked[robot] = not undock
            self._dock_busy[robot] = None

        asyncio.get_running_loop().call_later(MOCK_DOCK_S, finish)
        return None

    # ---- 가짜 부우 의심 게이지 ----
    def set_boo_frozen(self, frozen: bool) -> None:
        """모래시계 효과: 부우 순찰·게이지를 멈춘다. 풀리면 멈췄던 시간만큼 순찰 시계를 미룬다."""
        with self._lock:
            now = time.monotonic()
            if frozen and self._boo_frozen_at is None:
                self._boo_frozen_at = now
                self._boo_brain._t = now
                if self._boo_body is not None:
                    self._boo_body.set_cmd(0.0, 0.0)
            elif not frozen and self._boo_frozen_at is not None:
                self._t_start += now - self._boo_frozen_at
                self._boo_frozen_at = None
                self._boo_brain._t = now

    def set_pumpkin_cloaked(self, cloaked: bool) -> None:
        """망토 효과: 켜지는 순간 부우가 펌킨을 놓친 것으로 만든다."""
        if self._pumpkin_cloaked == cloaked:
            return
        self._pumpkin_cloaked = cloaked
        self._detection_after = time.monotonic()
        if cloaked:
            # 부우가 펌킨을 바로 놓친 것으로 만든다. 순찰과 카메라 그리기는 그대로 둔다
            self._boo_brain.bs = 'search' if self._boo_brain.bs == 'chase' else 'patrol'
            self._boo_brain.sg = 0.0
            self._boo_brain._timer = 0.0
            self._boo_brain._t = time.monotonic()

    def boo_state(self, active: bool) -> dict | None:
        """진행 중이면 손전등 판정으로 게이지를 한 단계 진행해 돌려준다. 진행 중이 아니면 순찰로 되돌린다."""
        if not active:
            self._boo_brain.reset()
        elif self._boo_frozen_at is None:
            self._boo_brain.step(not self._pumpkin_cloaked and self._in_boo_light())
        return {"bs": self._boo_brain.bs, "sg": round(self._boo_brain.sg, 3), "round": None}

    def boo_detection(self) -> list[float] | None:
        """손전등에 들어온 펌킨만 "감지"한다 (의심 게이지와 같은 판정). 상자는 부우 카메라를 그릴 때 계산한다."""
        box, at = self._boo_view
        if (self._pumpkin_cloaked or at <= self._detection_after or box is None
                or time.monotonic() - at > DETECTION_TIMEOUT_S or not self._in_boo_light()):
            return None
        return box

    def _in_boo_light(self) -> bool:
        """펌킨이 부우 손전등 부채꼴(반각·거리) 안에 있고, 둘 사이에 벽이 없으면 True."""
        boo = self.boo_pose()
        if boo is None:
            return False
        bx, by, byaw = boo
        px, py, _ = self.pumpkin_pose()
        dist = math.hypot(px - bx, py - by)
        if dist > self._light_range:
            return False
        off = math.atan2(py - by, px - bx) - byaw
        if abs(math.atan2(math.sin(off), math.cos(off))) > self._light_half:
            return False
        return not any(_segs_cross((bx, by), (px, py), a, b) for a, b in self._walls)

    def boo_pose(self):
        """회수 중이면 조작 위치, 아니면 순찰선 위 위치."""
        with self._lock:
            if self._boo_body is not None:
                return self._boo_body.pose()
        return self._patrol_pose()

    def _patrol_pose(self):
        """mock 부우 순찰. 점이 2개면 두 점을 왕복하고, 3개 이상이면 순서대로 돌다가 마지막 점에서 첫 점으로 돌아간다 (실물 Boo FSM 규칙과 같다)."""
        pts = self._patrol
        if len(pts) < 2:
            return None
        legs = [(pts[i], pts[(i + 1) % len(pts)]) for i in range(len(pts))]   # 2점이면 A→B, B→A 두 구간
        lengths = [math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in legs]
        total = sum(lengths)
        if total == 0:
            return None
        now = self._boo_frozen_at if self._boo_frozen_at is not None else time.monotonic()
        s = (now - self._t_start) * self._boo_speed % total
        for ((ax, ay), (bx, by)), length in zip(legs, lengths):
            if length == 0:
                continue
            if s <= length:
                f = s / length
                return ax + f * (bx - ax), ay + f * (by - ay), math.atan2(by - ay, bx - ax)
            s -= length
        return pts[0][0], pts[0][1], 0.0

    # ---- 가짜 카메라 ----
    def _camera_pose(self, x: float, y: float, yaw: float) -> Pose7:
        """로봇 자세 → map 기준 카메라 광학 프레임 자세 (x, y, z, qx, qy, qz, qw)."""
        c, s = math.cos(yaw), math.sin(yaw)
        ox, oy, oz = CAM_OFFSET
        q = _quat_mul((0.0, 0.0, math.sin(yaw / 2), math.cos(yaw / 2)), Q_BASE_OPTICAL)
        return (x + c * ox - s * oy, y + s * ox + c * oy, oz, *q)

    def _camera_loop(self) -> None:
        """카메라 스레드: CAMERA_FPS로 펌킨·부우 시점 영상을 그려, 보는 화면이 있는 쪽에만 보낸다."""
        from PIL import Image, ImageDraw, ImageFont  # mock에서만 필요

        cam = ROBOT["camera_placeholder"]
        w, h = int(cam["w"]), int(cam["h"])
        fx, fy, cx, cy = float(cam["fx"]), float(cam["fy"]), float(cam["cx"]), float(cam["cy"])
        try:
            big = ImageFont.truetype("DejaVuSansMono.ttf", 44)
            small = ImageFont.truetype("DejaVuSansMono.ttf", 20)
        except OSError:
            big = small = ImageFont.load_default()
        x0, y0, x1, y1 = self._bounds
        gx = [x0 + i * GRID_STEP for i in range(int((x1 - x0) / GRID_STEP) + 1)]
        gy = [y0 + i * GRID_STEP for i in range(int((y1 - y0) / GRID_STEP) + 1)]
        period = 1.0 / CAMERA_FPS
        seq = 0

        def draw_pumpkin(d, to_cam, proj, bx, by):
            """부우 카메라에 펌킨을 주황 몸통으로 그리고 화면 상자 (x0, y0, x1, y1) px를 돌려준다.
            벽에 가리거나 카메라 뒤·화면 밖이면 그리지 않고 None."""
            px, py, _ = self.pumpkin_pose()
            if any(_segs_cross((bx, by), (px, py), a, b) for a, b in self._walls):
                return None
            ring = [(px + PUMPKIN_R * math.cos(a), py + PUMPKIN_R * math.sin(a))
                    for a in (2 * math.pi * k / 12 for k in range(12))]
            pts = [to_cam(qx, qy, z) for qx, qy in ring for z in (0.0, PUMPKIN_H)]
            if any(p[2] < NEAR for p in pts):
                return None
            uv = [proj(p) for p in pts]
            x0, y0 = max(0.0, min(u for u, _ in uv)), max(0.0, min(v for _, v in uv))
            x1, y1 = min(float(w), max(u for u, _ in uv)), min(float(h), max(v for _, v in uv))
            if x1 - x0 < 2 or y1 - y0 < 2:
                return None
            _draw_pumpkin_body(d, (x0, y0, x1, y1))
            ew, ey = (x1 - x0) / 7, y0 + (y1 - y0) * 0.38  # 눈 두 개
            for ex in (x0 + (x1 - x0) * 0.32, x0 + (x1 - x0) * 0.68):
                d.polygon([(ex - ew, ey + ew), (ex + ew, ey + ew), (ex, ey - ew)], fill=(60, 25, 5))
            return x0, y0, x1, y1

        def render(x: float, y: float, yaw: float, stamp: float, label: str):
            """로봇 자세에서 본 가짜 카메라 JPEG와 카메라 자세."""
            pose = self._camera_pose(x, y, yaw)
            cam_x, cam_y, cam_z = pose[:3]
            c, s = math.cos(yaw), math.sin(yaw)

            def to_cam(px, py, pz=0.0):
                """map 좌표의 점을 카메라 광학 좌표로 바꾼다."""
                # 로봇 yaw로 직접 풀기: 앞 = (c, s), 왼쪽 = (-s, c), 위 = z
                dx, dy, dz = px - cam_x, py - cam_y, pz - cam_z
                fwd, left = c * dx + s * dy, -s * dx + c * dy
                return -left, -dz, fwd  # 광학 (x 오른쪽, y 아래, z 앞)

            def proj(p):
                """광학 좌표의 점을 화면 픽셀 (u, v)로 투영한다."""
                return fx * p[0] / p[2] + cx, fy * p[1] / p[2] + cy

            def seg(a, b):
                """카메라 앞쪽(z ≥ NEAR)으로 자른 선분을 투영한다."""
                pa, pb = to_cam(*a), to_cam(*b)
                if pa[2] < NEAR and pb[2] < NEAR:
                    return None
                if pa[2] < NEAR or pb[2] < NEAR:
                    t = (NEAR - pa[2]) / (pb[2] - pa[2])
                    cut = tuple(pa[i] + t * (pb[i] - pa[i]) for i in range(3))
                    pa, pb = (cut, pb) if pa[2] < NEAR else (pa, cut)
                return proj(pa) + proj(pb)

            def poly(pts3):
                """광학 프레임 다각형을 z ≥ NEAR로 잘라 투영한다."""
                out = []
                for i, p in enumerate(pts3):
                    q = pts3[(i + 1) % len(pts3)]
                    if p[2] >= NEAR:
                        out.append(p)
                    if (p[2] >= NEAR) != (q[2] >= NEAR):
                        t = (NEAR - p[2]) / (q[2] - p[2])
                        out.append(tuple(p[k] + t * (q[k] - p[k]) for k in range(3)))
                return [proj(p) for p in out] if len(out) >= 3 else None

            img = Image.new("RGB", (w, h), (18, 14, 28))
            d = ImageDraw.Draw(img)
            d.rectangle([0, cy, w, h], fill=(30, 25, 42))  # 카메라가 수평이라 지평선 = cy
            for gxv in gx:
                if (l := seg((gxv, y0), (gxv, y1))):
                    d.line(l, fill=(70, 62, 110), width=1)
            for gyv in gy:
                if (l := seg((x0, gyv), (x1, gyv))):
                    d.line(l, fill=(70, 62, 110), width=1)
            # 사탕 자리 바닥 표시: 실제 아레나에 붙인 테이프 원과 같은 역할
            for (px, py) in self._candies:
                ring = [(px + MARK_R * math.cos(a), py + MARK_R * math.sin(a))
                        for a in (2 * math.pi * k / 24 for k in range(25))]
                for a, b in zip(ring, ring[1:]):
                    if (l := seg(a, b)):
                        d.line(l, fill=(0, 230, 120), width=2)
                if (l := seg((px - MARK_R, py), (px + MARK_R, py))):
                    d.line(l, fill=(0, 230, 120), width=1)
                if (l := seg((px, py - MARK_R), (px, py + MARK_R))):
                    d.line(l, fill=(0, 230, 120), width=1)
            # 벽: 먼 면부터 그려 가까운 면이 앞을 가리게 한다 (사탕 자리 표시도 가려진다)
            faces = []
            for (a, b) in self._walls:
                ca, cb = to_cam(*a), to_cam(*b)
                if ca[2] < NEAR and cb[2] < NEAR:
                    continue
                mid = ((a[0] + b[0]) / 2 - cam_x, (a[1] + b[1]) / 2 - cam_y)
                faces.append((mid[0] ** 2 + mid[1] ** 2, a, b))
            for _, a, b in sorted(faces, key=lambda f: f[0], reverse=True):
                pts = poly([to_cam(a[0], a[1], 0), to_cam(b[0], b[1], 0),
                            to_cam(b[0], b[1], WALL_H), to_cam(a[0], a[1], WALL_H)])
                if pts:
                    shade = (92, 70, 58) if a[1] == b[1] else (120, 92, 72)  # 가로·세로 면 밝기 차이
                    d.polygon(pts, fill=shade, outline=(60, 44, 36))
            if label == "BOO":
                box = draw_pumpkin(d, to_cam, proj, x, y)
                self._boo_view = (box and [round(v, 3) for v in
                                           ((box[0] + box[2]) / 2 / w, (box[1] + box[3]) / 2 / h,
                                            (box[2] - box[0]) / w, (box[3] - box[1]) / h)], time.monotonic())
            clock = datetime.fromtimestamp(stamp).strftime("%H:%M:%S.%f")[:-3]
            d.text((20, 20), clock, font=big, fill=(255, 255, 255))
            d.text((20, 76), f"MOCK {label} cam #{seq}  {w}x{h}",
                   font=small, fill=(180, 180, 200))
            d.text((20, h - 40), f"x {x:+.2f}  y {y:+.2f}  yaw {math.degrees(yaw):+.0f}°",
                   font=small, fill=(180, 180, 200))
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=JPEG_QUALITY)
            return pose, buf.getvalue()

        while self._running:
            t0 = time.monotonic()
            seq += 1
            targets = ((self._sink, self.pumpkin_pose, "PUMPKIN", True),
                       (self._boo_sink, self.boo_pose, "BOO", False))
            for sink, pose_fn, label, with_pose in targets:
                if sink is None or not sink.want_frame():
                    continue
                if (xyz := pose_fn()) is None:
                    continue
                stamp = time.time()
                pose, jpeg = render(*xyz, stamp, label)
                sink.push(stamp, pose if with_pose else None, jpeg)
            time.sleep(max(0.0, period - (time.monotonic() - t0)))
