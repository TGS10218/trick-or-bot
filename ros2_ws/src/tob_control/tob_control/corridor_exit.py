"""좁은 통로 탈출: 라이다만으로 통로 가운데를 유지하며 빠져나오는 순수 계산(ROS를 모른다).

역할: 라이다 점(로봇 base_link 기준)을 받아 좌우 벽 거리, 벽 방향, 열린 방향을 구하고 /cmd_vel 속도(v, w)를 정한다.
입력: base_link 기준 점 목록 [(x, y)], 필요하면 열린 방향을 위한 (각도, 거리) 목록, 주행 거리(odom).
출력: 속도 명령(v, w), 단계(TURN / FOLLOW / DONE / FAIL), 한 줄 설명.
실패 처리: 열린 방향이 없거나, 옆 벽이 너무 가깝거나, 앞이 막히면 멈추고 FAIL로 끝낸다.
완료 기준: 지정한 거리를 갔거나, 양쪽 벽이 모두 사라지면(통로 끝) DONE.
좌표: x는 앞, y는 왼쪽이다. 지도 좌표나 위치추정(AMCL) 값은 쓰지 않는다(통로 여유 0.086 m보다 위치추정 오차가 클 수 있기 때문).
"""
import math
from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

Point = Tuple[float, float]
INF = float('inf')


@dataclass
class Params:
    """튜닝 값. 단위는 m, rad, s이다."""
    speed: float = 0.08            # 직진 속도
    max_w: float = 0.4             # 회전 속도 상한
    k_lat: float = 6.0             # 좌우 거리 차이(m) → 회전 속도 이득
    k_head: float = 1.5            # 벽 방향 오차(rad) → 회전 속도 이득
    band_x: float = 0.10           # 옆 벽 거리를 잴 때 로봇 중심 앞뒤 이 범위의 점만 쓴다(몸이 벽에 닿는 곳은 중심 바로 옆이다)
    max_side: float = 0.90         # 이보다 먼 옆 점은 "벽이 없다"로 본다
    side_warn: float = 0.23        # 이보다 가까우면 속도를 반으로 줄인다 (로봇 반지름 0.189 + 4 cm)
    side_stop: float = 0.17        # 이보다 가까운 상태가 side_stop_ticks번 이어지면 멈추고 FAIL. 몸 반지름 0.189 m보다 작으면 이미 닿은 것이다(2026-10-15 14:45 복귀 시작 때 벽까지 0.20 m, 라이다 잡음 ±0.02 m)
    side_stop_ticks: int = 3       # 옆 거리가 side_stop보다 가까운 상태가 이 횟수(0.1초 간격) 이어져야 FAIL
    front_stop: float = 0.30       # 앞 거리가 이보다 짧으면 멈춘다
    front_half_width: float = 0.10  # 앞 거리를 잴 때 쓰는 폭(±). 몸 반폭(0.19)을 쓰면 비스듬히 다가오는 옆 벽이 "앞"으로 잡힌다. 옆 벽은 side_stop이 맡는다
    distance: float = 1.0          # FOLLOW에서 갈 거리
    turn_w: float = 0.4            # 제자리 회전 속도
    turn_done_deg: float = 5.0     # 열린 방향과의 각도 차가 이 값보다 작으면 회전 끝
    min_open_range: float = 1.0    # 열린 방향으로 인정하는 최소 거리
    open_both: float = 1.2         # 양쪽 옆 거리가 모두 이보다 크면 통로 끝
    fit_x_min: float = 0.05        # 벽 방향 직선 맞춤에 쓰는 점의 앞쪽 범위
    fit_x_max: float = 0.80
    fit_min_points: int = 6
    fit_min_span: float = 0.25
    open_half_width: float = 0.15  # 열린 방향 점수를 낼 때 보는 통로 반폭(몸 반폭보다 조금 좁게 둬 위치 흔들림에 덜 민감하게 한다)
    ignore_sectors_deg: List[Tuple[float, float]] = field(default_factory=list)  # base_link 기준 무시할 각도 구간(로봇 몸에 맞는 점)


def wrap(a: float) -> float:
    """각도를 -pi..pi로 바꾼다."""
    return math.atan2(math.sin(a), math.cos(a))


def scan_to_points(ranges: Sequence[float], angle_min: float, angle_inc: float, range_min: float, range_max: float,
                   lidar_xy: Tuple[float, float] = (0.0, 0.0), lidar_yaw: float = 0.0,
                   ignore_deg: Sequence[Tuple[float, float]] = ()) -> List[Point]:
    """라이다 한 장을 base_link 기준 점 목록으로 바꾼다. 범위 밖(inf, nan)과 무시 구간의 점은 뺀다.

    lidar_xy, lidar_yaw: base_link에서 본 라이다의 위치와 방향(tf2 조회 값). ignore_deg: base_link 기준 [시작도, 끝도) 구간 목록."""
    pts: List[Point] = []
    c, s = math.cos(lidar_yaw), math.sin(lidar_yaw)
    for i, r in enumerate(ranges):
        if not (r == r) or r < range_min or r > range_max or r == INF:
            continue
        a = angle_min + i * angle_inc
        lx, ly = r * math.cos(a), r * math.sin(a)
        x, y = lidar_xy[0] + c * lx - s * ly, lidar_xy[1] + s * lx + c * ly
        deg = math.degrees(math.atan2(y, x))
        if any(lo <= deg < hi for lo, hi in ignore_deg):
            continue
        pts.append((x, y))
    return pts


def _near_mean(vals: List[float], k: int = 3) -> float:
    """가장 가까운 값 k개의 평균. 라이다 잡음(±1~2 cm)에 한 점이 튀어도 거리가 흔들리지 않게 한다. 값이 없으면 INF."""
    if not vals:
        return INF
    vals = sorted(vals)[:k]
    return sum(vals) / len(vals)


def side_distances(points: Sequence[Point], p: Params) -> Tuple[float, float]:
    """로봇 중심 앞뒤 band_x 안의 점으로 (왼쪽 벽 거리, 오른쪽 벽 거리)를 구한다. 벽이 없으면 INF."""
    left: List[float] = []
    right: List[float] = []
    for x, y in points:
        if abs(x) > p.band_x:
            continue
        if 0.0 < y <= p.max_side:
            left.append(y)
        elif -p.max_side <= y < 0.0:
            right.append(-y)
    return _near_mean(left), _near_mean(right)


def front_distance(points: Sequence[Point], p: Params) -> float:
    """폭 ±front_half_width 안에서 앞으로 가장 가까운 점까지의 거리(x). 없으면 INF."""
    best = INF
    for x, y in points:
        if x > 0.0 and abs(y) <= p.front_half_width:
            best = min(best, x)
    return best


def min_radius(points: Sequence[Point]) -> float:
    """로봇 중심에서 가장 가까운 점 3개의 평균 거리(잡음에 한 점이 튀어도 흔들리지 않게). 제자리 회전이 안전한지 보는 데 쓴다."""
    return _near_mean([math.hypot(x, y) for x, y in points])


def _slope(pts: Sequence[Point], p: Params) -> Optional[float]:
    """점들을 y = a + b x 직선으로 맞춰 기울기 b를 돌려준다. 점이 적거나 앞뒤로 좁게 퍼져 있으면 None."""
    if len(pts) < p.fit_min_points:
        return None
    xs = [q[0] for q in pts]
    if max(xs) - min(xs) < p.fit_min_span:
        return None
    n = len(pts)
    mx = sum(xs) / n
    my = sum(q[1] for q in pts) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx < 1e-9:
        return None
    return sum((q[0] - mx) * (q[1] - my) for q in pts) / sxx


def wall_heading_correction(points: Sequence[Point], p: Params) -> Optional[float]:
    """벽과 나란해지려면 얼마나 돌아야 하는지 [rad](왼쪽이 +). 앞쪽 벽 점의 직선 기울기를 좌우 평균한다. 벽이 안 보이면 None."""
    left = [q for q in points if p.fit_x_min <= q[0] <= p.fit_x_max and 0.0 < q[1] <= p.max_side]
    right = [q for q in points if p.fit_x_min <= q[0] <= p.fit_x_max and -p.max_side <= q[1] < 0.0]
    vals = [math.atan(b) for b in (_slope(left, p), _slope(right, p)) if b is not None]
    return sum(vals) / len(vals) if vals else None


def open_direction(points: Sequence[Point], p: Params) -> Tuple[Optional[float], float]:
    """가장 멀리까지 비어 있는 방향 [rad]과 그 거리. 각 방향의 점수는 그 방향으로 폭 ±open_half_width 통로를 막는 가장 가까운 점까지의 거리이다. 열린 방향이 min_open_range보다 짧으면 (None, 거리)."""
    scores = []
    for k in range(-90, 90):         # 2도 간격, -180~+178도
        a = math.radians(2.0 * k)
        score = INF
        c, s = math.cos(a), math.sin(a)
        for x, y in points:
            along = x * c + y * s
            across = -x * s + y * c
            if along > 0.0 and abs(across) <= p.open_half_width:
                score = min(score, along)
        scores.append((a, 99.0 if score == INF else score))
    best_s = max(s for _, s in scores)
    if best_s < p.min_open_range:
        return None, best_s
    # 최고 점수의 85 % 이상인 방향들 중 가장 큰 연속 구간의 가운데를 열린 방향으로 삼는다(점수가 같은 방향이 여럿일 때 한쪽 끝으로 쏠리지 않게)
    ok = [s >= 0.85 * best_s for _, s in scores]
    n = len(scores)
    best_run, run_start = (0, 0), None
    for i in range(2 * n):
        if ok[i % n] and i < 2 * n:
            if run_start is None:
                run_start = i
            if i - run_start + 1 <= n and i - run_start + 1 > best_run[0]:
                best_run = (i - run_start + 1, run_start)
        else:
            run_start = None
    length, start = best_run
    mid = start + (length - 1) / 2.0
    ang = wrap(math.radians(2.0 * (-90 + mid)))
    return ang, best_s


@dataclass
class Command:
    v: float
    w: float
    phase: str          # TURN / FOLLOW / DONE / FAIL
    note: str = ''


class CorridorExit:
    """단계 TURN(열린 방향 찾기) → FOLLOW(통로 가운데 주행) → DONE. 매 주기 update()를 부르고 돌려준 속도를 /cmd_vel로 낸다."""

    def __init__(self, params: Optional[Params] = None):
        self.p = params or Params()
        self.phase = 'TURN'
        self._moved = 0.0
        self._side_bad = 0
        self._ref_side: Optional[float] = None   # 양쪽 벽이 보일 때의 (왼쪽 + 오른쪽) / 2. 한쪽만 보일 때 이 거리를 유지한다
        self.last_info = {}

    def update(self, points: Sequence[Point], dt: float, moved_m: Optional[float] = None) -> Command:
        """한 주기 계산. moved_m: FOLLOW 시작 뒤 odom으로 잰 이동 거리(없으면 명령 속도를 적분)."""
        p = self.p
        if self.phase in ('DONE', 'FAIL'):
            return Command(0.0, 0.0, self.phase, '끝')
        dl, dr = side_distances(points, p)
        fr = front_distance(points, p)
        self.last_info = {'dL': dl, 'dR': dr, 'front': fr}
        if self.phase == 'TURN':
            return self._turn(points)
        return self._follow(points, dl, dr, fr, dt, moved_m)

    def _turn(self, points: Sequence[Point]) -> Command:
        p = self.p
        if min_radius(points) < 0.17:
            self.phase = 'FAIL'
            return Command(0.0, 0.0, 'FAIL', f'몸 반지름 안에 점이 있다({min_radius(points):.2f} m): 이미 벽에 닿아 있어 돌지 않는다')
        ang, rng = open_direction(points, p)
        self.last_info['open_deg'] = None if ang is None else math.degrees(ang)
        self.last_info['open_range'] = rng
        if ang is None:
            self.phase = 'FAIL'
            return Command(0.0, 0.0, 'FAIL', f'열린 방향이 없다(가장 먼 곳 {rng:.2f} m < {p.min_open_range:.2f} m)')
        if abs(math.degrees(ang)) < p.turn_done_deg:
            self.phase = 'FOLLOW'
            return Command(0.0, 0.0, 'FOLLOW', f'열린 방향을 향했다(거리 {rng:.1f} m). 통로 가운데 주행을 시작한다')
        w = max(min(1.5 * ang, p.turn_w), -p.turn_w)
        if abs(w) < 0.2:
            w = 0.2 if w > 0 else -0.2
        return Command(0.0, w, 'TURN', f'열린 방향 {math.degrees(ang):+.0f}° (거리 {rng:.1f} m)로 돈다')

    def _follow(self, points, dl, dr, fr, dt, moved_m) -> Command:
        p = self.p
        step = self._moved if moved_m is None else moved_m
        if moved_m is None:
            self._moved += p.speed * dt
            step = self._moved
        self.last_info['moved'] = step
        if step >= p.distance:
            self.phase = 'DONE'
            return Command(0.0, 0.0, 'DONE', f'{step:.2f} m 이동: 끝')
        if dl > p.open_both and dr > p.open_both:
            self.phase = 'DONE'
            return Command(0.0, 0.0, 'DONE', '양쪽 벽이 모두 사라졌다(통로 끝)')
        side_min = min(dl, dr)
        self._side_bad = self._side_bad + 1 if side_min < p.side_stop else 0
        if self._side_bad >= p.side_stop_ticks:
            self.phase = 'FAIL'
            return Command(0.0, 0.0, 'FAIL', f'옆 벽이 {side_min:.2f} m까지 가까워 멈춘다(기준 {p.side_stop:.2f} m)')
        if fr < p.front_stop:
            self.phase = 'FAIL'
            return Command(0.0, 0.0, 'FAIL', f'앞이 {fr:.2f} m로 막혀 멈춘다(기준 {p.front_stop:.2f} m)')
        has_l, has_r = dl < INF, dr < INF
        if has_l and has_r:
            e = (dl - dr) / 2.0
            self._ref_side = (dl + dr) / 2.0
            mode = '양쪽'
        elif has_l and self._ref_side is not None:
            e = dl - self._ref_side
            mode = '왼쪽만'
        elif has_r and self._ref_side is not None:
            e = -(dr - self._ref_side)
            mode = '오른쪽만'
        else:
            e, mode = 0.0, '벽 없음'
        corr = wall_heading_correction(points, p)
        w = p.k_lat * e + (p.k_head * corr if corr is not None else 0.0)
        w = max(min(w, p.max_w), -p.max_w)
        v = p.speed * (0.5 if side_min < p.side_warn else 1.0)
        self.last_info.update({'e': e, 'corr_deg': None if corr is None else math.degrees(corr), 'mode': mode})
        return Command(v, w, 'FOLLOW', f'{mode} dL={dl:.2f} dR={dr:.2f} 방향보정 {0.0 if corr is None else math.degrees(corr):+.1f}°')
