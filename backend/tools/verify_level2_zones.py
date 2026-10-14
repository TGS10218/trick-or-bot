#!/usr/bin/env python3
# 레벨 2 장식 배치 좌표를 지도(PGM)와 대조하는 읽기 전용 점검 도구. 이미지와 JSON 보고서를 만든다.

"""Read-only level 2 decoration placement audit. Never starts a robot bridge.

  python3 backend/tools/verify_level2_zones.py

Reads the existing shared YAML/PGM and writes a coordinate image plus JSON to
artifacts/level2-zones/. The path check reuses the mock's forward monitor policy;
it does not validate physical motion, localization, or rotation sweeps.
"""
import argparse
from collections import deque
import json
import math
from pathlib import Path
import sys

from PIL import Image, ImageDraw, ImageFont
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from backend.app.levels import _read_pgm, load_level
from backend.app.bridge.mock_bridge import CM_FRONT, CM_HALF_W, _seg_hits_box, _wall_segments


def audit():
    cfg = load_level(2)
    grid = cfg['map']
    meta = yaml.safe_load(Path(cfg['_map_path']).read_text())
    image_path = Path(cfg['_map_path']).parent / meta['image']
    width, height, maximum, pixels = _read_pgm(image_path)
    res, ox, oy = grid['res'], grid['ox'], grid['oy']
    assert meta['origin'][2] == 0, 'Current renderer expects the normalized map yaw'

    def cell(x, y):
        return height - 1 - math.floor((y - oy) / res), math.floor((x - ox) / res)

    def point(row, col):
        return ox + (col + .5) * res, oy + (height - row - .5) * res

    def is_free(row, col):
        if not (0 <= row < height and 0 <= col < width):
            return False
        value = pixels[row * width + col] / maximum
        probability = value if meta.get('negate', 0) else 1 - value
        # Unknown cells, unlike the renderer's binary occupancy, are excluded.
        return probability < meta['free_thresh']

    def rectangle(row, col):
        x, y = point(row, col)
        return x - res / 2, y - res / 2, x + res / 2, y + res / 2

    def square_distance(x, y, row, col):
        x0, y0, x1, y1 = rectangle(row, col)
        return math.hypot(max(x0 - x, x - x1, 0), max(y0 - y, y - y1, 0))

    occupied_cells = [(row, col) for row in range(height) for col in range(width)
                      if grid['occ'][row * width + col]]

    def nearest_wall(x, y):
        distance, row, col = min((square_distance(x, y, row, col), row, col)
                                 for row, col in occupied_cells)
        return {'distance_m': round(distance, 6), 'cell': [row, col],
                'cell_bounds_xyxy': [round(v, 6) for v in rectangle(row, col)]}

    layout = cfg['_common_level']['layout']
    treats, webcams = layout['art_zones']['treat'], layout['art_zones']['webcam']
    assert len(treats) == len(webcams) == 1, 'Level 2 needs exactly one of each decoration'
    treat, webcam = treats[0], webcams[0]
    tx, ty = treat['position']['x'], treat['position']['y']
    wx, wy = webcam['position']['x'], webcam['position']['y']
    radius = treat['radius_m']
    pad_cell = cell(tx, ty)
    assert is_free(*pad_cell), 'Pad center must be known-free in the raw PGM'
    assert all(is_free(row, col) for row in range(height) for col in range(width)
               if square_distance(tx, ty, row, col) <= radius), 'Pad crosses a non-free cell'
    pad_wall = nearest_wall(tx, ty)
    assert pad_wall['distance_m'] > radius, 'Pad overlaps an existing wall'
    assert tx > ox + width * res / 2 and ty < oy + height * res / 2, 'Pad must be southeast'

    # Pure helpers only: no bridge constructor, network, command publisher, game
    # manager or ROS node is invoked. Check the unchanged mock monitor rectangle.
    walls = _wall_segments(grid)
    monitor_bound = math.hypot(CM_FRONT, CM_HALF_W)

    def monitor_clear(x, y, yaw):
        c, s = math.cos(yaw), math.sin(yaw)

        def local(p):
            dx, dy = p[0] - x, p[1] - y
            return dx * c + dy * s, -dx * s + dy * c

        for a, b in walls:
            if not (min(a[0], b[0]) - monitor_bound <= x <= max(a[0], b[0]) + monitor_bound
                    and min(a[1], b[1]) - monitor_bound <= y <= max(a[1], b[1]) + monitor_bound):
                continue
            if _seg_hits_box(local(a), local(b), CM_FRONT, -CM_HALF_W, CM_HALF_W):
                return False
        return True

    start = layout['start_poses']['pumpkin']
    start_cell = cell(start['x'], start['y'])
    previous, pending = {start_cell: None}, deque([start_cell])
    while pending:
        current = pending.popleft()
        if current == pad_cell:
            break
        for dr, dc in [(0, -1), (1, 0), (0, 1), (-1, 0)]:
            nxt = current[0] + dr, current[1] + dc
            if nxt in previous or not is_free(*nxt):
                continue
            a, b = point(*current), point(*nxt)
            yaw = math.atan2(b[1] - a[1], b[0] - a[0])
            if all(monitor_clear(a[0] + (b[0] - a[0]) * f,
                                 a[1] + (b[1] - a[1]) * f, yaw) for f in (0, .5, 1)):
                previous[nxt] = current
                pending.append(nxt)
    assert pad_cell in previous, 'Pad cannot be reached under the current mock monitor policy'
    path, current = [], pad_cell
    while current is not None:
        path.append(current)
        current = previous[current]
    path.reverse()

    yaw, distance = webcam['yaw_rad'], webcam['range_m']
    tip = wx + math.cos(yaw) * distance, wy + math.sin(yaw) * distance
    watcher_wall = nearest_wall(wx, wy)
    assert not is_free(*cell(wx, wy)), 'Watcher pedestal must stay outside the playable floor'
    assert watcher_wall['distance_m'] <= res * 3, 'Watcher anchor is no longer beside the wall ledge'
    assert math.cos(yaw) > 0 and math.sin(yaw) < 0, 'Display fan must face map southeast'
    assert is_free(*cell(*tip)), 'Display fan axis should end in the central free corridor'

    report = {
        'common_level': str(Path(cfg['_level_path']).relative_to(ROOT)),
        'display_config': str(Path(cfg['_display_path']).relative_to(ROOT)),
        'map_yaml': str(Path(cfg['_map_path']).relative_to(ROOT)),
        'map': {key: value for key, value in grid.items() if key != 'occ'},
        'placement_basis': 'Actual PGM cells and free-space connectivity; references supply topology only',
        'treat': {
            'key': 'layout.art_zones.treat[0]', **treat, 'pgm_row_col': list(pad_cell),
            'radius_meaning': 'Visual pad radius only; no gameplay judgment is added',
            'nearest_occupied_cell': pad_wall,
            'pad_edge_clearance_m': round(pad_wall['distance_m'] - radius, 6),
            'whole_disk_known_free': True,
        },
        'webcam': {
            'key': 'layout.art_zones.webcam[0]', **webcam, 'pgm_row_col': list(cell(wx, wy)),
            'nearest_occupied_cell': watcher_wall,
            'fan_axis_endpoint': {'x': tip[0], 'y': tip[1], 'pgm_row_col': list(cell(*tip))},
            'range_in_grid_cells': distance / res,
            'warning': 'Range/FOV are new display dimensions, not physical camera calibration or a detection trigger',
        },
        'path': {
            'reachable': True, 'length_m': round((len(path) - 1) * res, 6),
            'start_cell': list(start_cell),
            'method': '4-neighbor known-free cells; existing mock monitor checked at each edge start/mid/end',
            'mock_monitor': {'front_m': CM_FRONT, 'half_width_m': CM_HALF_W},
            'limitations': 'Grid-center mock check; does not validate physical motion, localization or rotation sweeps',
            'cells': [list(p) for p in path],
        },
    }
    return report, pixels


def annotate(report, pixels, output):
    grid = report['map']
    width, height = grid['w'], grid['h']
    scale, margin, heading = 8, 82, 170
    image = Image.new('RGB', (width * scale + margin * 2, height * scale + heading + 90), '#f5f6fa')
    raw = Image.frombytes('L', (width, height), pixels).convert('RGB')
    image.paste(raw.resize((width * scale, height * scale), Image.Resampling.NEAREST), (margin, heading))
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', 15)
        title = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf', 21)
    except OSError:
        font = title = ImageFont.load_default()

    def xy(x, y):
        return margin + (x - grid['ox']) / grid['res'] * scale, heading + (height - (y - grid['oy']) / grid['res']) * scale

    def cell_xy(row, col):
        return margin + (col + .5) * scale, heading + (row + .5) * scale

    draw.text((margin, 18), 'LEVEL 2 - actual PGM placement audit', fill='#181d31', font=title)
    draw.text((margin, 49), 'White = known free | Black = occupied | Gray = unknown', fill='#353b51', font=font)
    draw.text((margin, 72), 'Green = offline path using the existing mock collision monitor', fill='#227b52', font=font)
    draw.text((margin, 95), 'Blue pad / red sector = design only; no gameplay triggers', fill='#ae4542', font=font)
    for col in range(0, width, 10):
        draw.text((margin + col * scale - 8, heading - 25), str(col), fill='#53586a', font=font)
    for row in range(0, height, 10):
        draw.text((margin - 37, heading + row * scale - 8), str(row), fill='#53586a', font=font)
    draw.line([cell_xy(*p) for p in report['path']['cells']], fill='#269166', width=3)
    start_xy = cell_xy(*report['path']['start_cell'])
    draw.ellipse((start_xy[0] - 6, start_xy[1] - 6, start_xy[0] + 6, start_xy[1] + 6), fill='#269166')
    draw.text((start_xy[0] - 90, start_xy[1] + 10), 'START cell', fill='#227b52', font=font)
    treat, webcam = report['treat'], report['webcam']
    tx, ty = treat['position']['x'], treat['position']['y']
    center = xy(tx, ty)
    r = treat['radius_m'] / grid['res'] * scale
    draw.ellipse((center[0] - r, center[1] - r, center[0] + r, center[1] + r), fill='#98c9ff', outline='#256cd6', width=3)
    draw.line((center[0] - 8, center[1], center[0] + 8, center[1]), fill='#174eac', width=2)
    draw.line((center[0], center[1] - 8, center[0], center[1] + 8), fill='#174eac', width=2)
    draw.text((center[0] - 240, center[1] - 64), f'PAD ({tx:.3f}, {ty:.3f})', fill='#174eac', font=font)
    draw.text((center[0] - 240, center[1] - 42), f'cell {treat["pgm_row_col"]} | r={treat["radius_m"]:.2f}m', fill='#174eac', font=font)
    wx, wy = webcam['position']['x'], webcam['position']['y']
    origin = xy(wx, wy)
    fan = [origin]
    for i in range(81):
        a = webcam['yaw_rad'] - webcam['fov_rad'] / 2 + webcam['fov_rad'] * i / 80
        fan.append(xy(wx + math.cos(a) * webcam['range_m'], wy + math.sin(a) * webcam['range_m']))
    fan.append(origin)
    draw.line(fan, fill='#cb5756', width=3)
    tip = webcam['fan_axis_endpoint']
    draw.line([origin, xy(tip['x'], tip['y'])], fill='#e5958e', width=2)
    draw.ellipse((origin[0] - 7, origin[1] - 7, origin[0] + 7, origin[1] + 7), fill='#a32846')
    draw.text((margin + 8, origin[1] - 100), f'WATCHER ({wx:.3f}, {wy:.3f})', fill='#a32846', font=font)
    draw.text((margin + 8, origin[1] - 77), f'cell {webcam["pgm_row_col"]} | outside wall ledge', fill='#a32846', font=font)
    bottom = heading + height * scale + 14
    draw.text((margin, bottom), f'Pad minimum occupied-cell edge clearance: {treat["pad_edge_clearance_m"]:.3f} m', fill='#353b51', font=font)
    draw.text((margin, bottom + 23), f'Mock path: {report["path"]["length_m"]:.2f} m | no robot commands sent', fill='#353b51', font=font)
    image.save(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'artifacts/level2-zones')
    arguments = parser.parse_args()
    report, pixels = audit()
    arguments.output.mkdir(parents=True, exist_ok=True)
    destination = arguments.output / 'placement-report.json'
    destination.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    image = arguments.output / 'placement-map.png'
    annotate(report, pixels, image)
    print(json.dumps({'passed': True, 'report': str(destination), 'image': str(image),
                      'pad_clearance_m': report['treat']['pad_edge_clearance_m'],
                      'mock_path_length_m': report['path']['length_m']}, indent=2))


if __name__ == '__main__':
    main()
