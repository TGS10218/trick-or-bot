"""corridor_exit.py 시험: 라이다 한 장 계산과, 통로 안에서 로봇이 벽에 닿지 않고 나오는지 보는 간단한 운동 모의(ROS 없음)."""
import math

from tob_control.corridor_exit import (CorridorExit, Params, front_distance, open_direction, scan_to_points,
                                       side_distances, wall_heading_correction, wrap)

HALF = 0.275          # 통로 반폭(폭 0.55 m)
ROBOT_R = 0.189       # footprint 반지름


def cast(px, py, th, walls_x, y_closed, rmax=12.0, half=HALF):
    """세계 좌표의 통로(x=±HALF 벽, 아래 y_closed에 막힌 끝, 위쪽은 열림)에서 (px,py)의 th 방향 광선이 만나는 거리."""
    best = rmax
    c, s = math.cos(th), math.sin(th)
    for wx in walls_x:                 # 양쪽 벽
        if abs(c) > 1e-9:
            t = (wx - px) / c
            if t > 0 and best > t:
                best = t
    if abs(s) > 1e-9:                  # 막힌 끝
        t = (y_closed - py) / s
        if t > 0:
            x_at = px + t * c
            if -half <= x_at <= half and best > t:
                best = t
    return best


def lidar_scan(x, y, yaw, lidar_xy=(0.0, 0.0), lidar_yaw=0.0, y_closed=0.0, half=HALF):
    """로봇 자세 (x, y, yaw)에서 720발 라이다를 쏜 결과 (ranges, angle_min, angle_inc)."""
    lx = x + math.cos(yaw) * lidar_xy[0] - math.sin(yaw) * lidar_xy[1]
    ly = y + math.sin(yaw) * lidar_xy[0] + math.cos(yaw) * lidar_xy[1]
    n, amin = 720, -math.pi
    inc = 2 * math.pi / n
    rs = [cast(lx, ly, yaw + lidar_yaw + amin + i * inc, (-half, half), y_closed, half=half) for i in range(n)]
    return rs, amin, inc


def points_at(x, y, yaw, **kw):
    lidar_xy = kw.get('lidar_xy', (0.0, 0.0))
    lidar_yaw = kw.get('lidar_yaw', 0.0)
    rs, amin, inc = lidar_scan(x, y, yaw, lidar_xy, lidar_yaw, kw.get('y_closed', 0.0))
    return scan_to_points(rs, amin, inc, 0.15, 11.0, lidar_xy, lidar_yaw)


def test_centered_side_distances():
    """가운데에 서 있으면 좌우 0.275 m, 오른쪽으로 0.05 m 치우치면 오른쪽 0.225 m."""
    p = Params()
    dl, dr = side_distances(points_at(0.0, 1.0, math.pi / 2), p)
    assert abs(dl - HALF) < 0.01 and abs(dr - HALF) < 0.01
    dl, dr = side_distances(points_at(0.05, 1.0, math.pi / 2), p)    # 북향이므로 +x가 오른쪽
    assert abs(dr - (HALF - 0.05)) < 0.01 and abs(dl - (HALF + 0.05)) < 0.01


def test_lidar_offset_and_yaw_are_corrected():
    """라이다가 중심에서 4 cm 뒤에 있고 90° 돌아 달려 있어도 좌우 거리가 같다."""
    p = Params()
    pts = points_at(0.0, 1.0, math.pi / 2, lidar_xy=(-0.04, 0.0), lidar_yaw=math.pi / 2)
    dl, dr = side_distances(pts, p)
    assert abs(dl - HALF) < 0.01 and abs(dr - HALF) < 0.01


def test_wall_heading_correction_sign():
    """오른쪽으로 10° 틀어져 있으면 왼쪽으로 돌라는 값(+), 왼쪽으로 틀어지면 −."""
    p = Params()
    c_right = wall_heading_correction(points_at(0.0, 1.0, math.pi / 2 - math.radians(10)), p)
    c_left = wall_heading_correction(points_at(0.0, 1.0, math.pi / 2 + math.radians(10)), p)
    assert math.degrees(c_right) > 7 and math.degrees(c_left) < -7


def test_open_direction_in_dead_end():
    """막힌 끝(남쪽)을 보고 서 있으면 열린 방향은 거의 정반대(±180° 근처)이다."""
    p = Params()
    ang, rng = open_direction(points_at(0.0, 0.4, -math.pi / 2), p)
    assert ang is not None and abs(abs(math.degrees(ang)) - 180) < 8 and rng > 5
    ang, rng = open_direction(points_at(0.0, 0.4, -math.pi / 2, y_closed=-0.3), p)  # 끝에서 0.7 m 앞이 열려 있지 않은 짧은 통로
    assert ang is not None


def test_front_distance_and_blocked():
    p = Params()
    assert abs(front_distance(points_at(0.0, 0.4, -math.pi / 2), p) - 0.4) < 0.02


def simulate(x0, y0, yaw0, lidar_xy=(0.0, 0.0), lidar_yaw=0.0, seconds=60.0, noise=0.0, params=None, half=HALF):
    """단순 단륜 운동 모의. 벽에 닿은 최소 여유(m)와 마지막 상태를 돌려준다."""
    import random
    random.seed(1)
    ctrl = CorridorExit(params or Params())
    x, y, yaw = x0, y0, yaw0
    dt = 0.1
    odom0 = None
    min_clear = 9.0
    out = None
    for i in range(int(seconds / dt)):
        rs, amin, inc = lidar_scan(x, y, yaw, lidar_xy, lidar_yaw, half=half)
        if noise:
            rs = [r + random.gauss(0, noise) for r in rs]
        pts = scan_to_points(rs, amin, inc, 0.15, 11.0, lidar_xy, lidar_yaw)
        moved = None if odom0 is None else math.hypot(x - odom0[0], y - odom0[1])
        cmd = ctrl.update(pts, dt, moved)
        if cmd.phase == 'FOLLOW' and odom0 is None:
            odom0 = (x, y)
        yaw = wrap(yaw + cmd.w * dt)
        x += cmd.v * math.cos(yaw) * dt
        y += cmd.v * math.sin(yaw) * dt
        if y > 0.0:
            min_clear = min(min_clear, half - abs(x) - ROBOT_R)
        if cmd.phase in ('DONE', 'FAIL'):
            out = cmd
            break
    return min_clear, (x, y, yaw), out, ctrl


def test_exits_from_dead_end_without_touching_walls():
    """막힌 끝을 보고 서 있는 상태(좌우로 ±6 cm 치우침, 방향 ±8° 오차)에서 1.0 m를 가운데로 나온다."""
    for dx in (-0.06, 0.0, 0.06):
        for dyaw in (-8.0, 0.0, 8.0):
            clear, end, out, _ = simulate(dx, 0.45, -math.pi / 2 + math.radians(dyaw))
            assert out is not None and out.phase == 'DONE', (dx, dyaw, out)
            assert clear > 0.0, f'벽에 닿았다: dx={dx} dyaw={dyaw} 여유 {clear:.3f}'
            assert abs(end[0]) < 0.06, f'끝에서 가운데에서 {end[0]:.3f} m 벗어남'


def test_exit_with_offset_lidar_and_noise():
    clear, end, out, _ = simulate(0.05, 0.45, -math.pi / 2, lidar_xy=(-0.04, 0.0), lidar_yaw=0.0, noise=0.01)
    assert out.phase == 'DONE' and clear > 0.0


def test_fail_when_touching_wall():
    """이미 벽에 몸이 닿은 위치(오른쪽 벽에서 0.17 m)에서는 돌지 않고 FAIL."""
    _, _, out, _ = simulate(0.105, 0.45, -math.pi / 2)
    assert out.phase == 'FAIL'


def test_fail_when_no_open_direction():
    """사방이 막힌 상자 안이면 FAIL."""
    c = CorridorExit(Params())
    box = [(0.4 * math.cos(a), 0.4 * math.sin(a)) for a in [i * math.pi / 90 for i in range(180)]]
    cmd = c.update(box, 0.1)
    assert cmd.phase == 'FAIL'


def test_real_start_of_2026_10_15_1445():
    """14:45 복귀 시작 상태를 재현한다: 통로 폭 0.64 m(라이다 실측), 로봇이 한쪽 벽에 몸 반지름 + 1 cm로 붙고(벽까지 0.20 m),
    남쪽(막힌 끝)을 5° 틀어 보고 있으며, 라이다는 몸 중심 4 cm 뒤에서 yaw 90°로 달려 있다. 벽에 닿지 않고 1.0 m 나와 가운데 근처에서 끝나야 한다."""
    half = 0.32
    for side in (-1.0, 1.0):                                  # 어느 쪽 벽에 붙었든
        x0 = side * (half - 0.20)
        clear, end, out, _ = simulate(x0, 0.5, -math.pi / 2 + math.radians(5.0), lidar_xy=(-0.04, 0.0), lidar_yaw=math.pi / 2,
                                      noise=0.01, half=half)
        assert out is not None and out.phase == 'DONE', (side, out)
        assert clear > 0.0, f'벽에 닿았다 (side={side}, 여유 {clear:.3f})'
        assert abs(end[0]) < 0.07, f'끝에서 가운데에서 {end[0]:.3f} m 벗어남'
