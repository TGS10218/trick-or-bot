#!/usr/bin/env python3
"""Audit level 3 against the actual PGM and rendered model geometry, offline.

    python3 backend/tools/verify_level3_zones.py

Writes an annotated top-down map and JSON under artifacts/art-preview/level3/geometry. This
does not start a bridge, initialize localization, or send robot commands.
The proposed second camera extends the PGM's coordinate grid; it is not a
measured physical camera installation or a camera calibration.
"""
import argparse
from collections import deque
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys

from PIL import Image, ImageDraw, ImageFont
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from backend.app.levels import _read_pgm, load_level
from backend.app.bridge.mock_bridge import CM_FRONT, CM_HALF_W, _seg_hits_box, _wall_segments


def rendered_geometry(layout):
    """Read bounds/FOV from real Three.js models, without duplicating art offsets."""
    code = r"""
import * as THREE from './frontend/node_modules/three/build/three.module.js';
import { createTreatHouseModel, createWatcherModel } from './frontend/src/game/interactionModels.js';
import { getLevelTheme } from './frontend/src/game/levelThemes.js';
import { toWorld, yawToRotY } from './frontend/src/game/quarterProjection.js';
const layout = JSON.parse(process.argv[1]);
const theme = getLevelTheme(3);
function bounds(object) {
  const box = new THREE.Box3().setFromObject(object);
  return { min_x: box.min.x, max_x: box.max.x, min_y: -box.max.z, max_y: -box.min.z,
    height_m: box.max.y - box.min.y };
}
const pad = layout.art_zones.treat[0];
const house = createTreatHouseModel({ themeLevel: 3, padRadius: pad.radius_m,
  appearance: theme.interactions.treat });
house.group.position.copy(toWorld(pad.position.x, pad.position.y));
house.group.updateMatrixWorld(true);
const cameras = layout.art_zones.webcam.map(zone => {
  const model = createWatcherModel({ themeLevel: 3, fanRadius: zone.range_m,
    fanAngleRad: zone.fov_rad, appearance: theme.interactions.watcher });
  model.group.position.copy(toWorld(zone.position.x, zone.position.y));
  model.group.rotation.y = Math.PI / 2 + yawToRotY(zone.yaw_rad);
  model.group.updateMatrixWorld(true);
  const fan = model.group.getObjectByName('visual-fan-only');
  const vertices = fan.geometry.getAttribute('position'), offsets = [], distances = [];
  for (let i = 0; i < vertices.count; i++) {
    const point = fan.localToWorld(new THREE.Vector3().fromBufferAttribute(vertices, i));
    const dx = point.x - zone.position.x, dy = -point.z - zone.position.y;
    if (Math.hypot(dx, dy) < 1e-6) continue;
    const angle = Math.atan2(dy, dx) - zone.yaw_rad;
    offsets.push(Math.atan2(Math.sin(angle), Math.cos(angle)));
    distances.push(Math.hypot(dx, dy));
  }
  return { id: zone.id, figure_bounds: bounds(model.group.getObjectByName('watcher-pedestal-and-figure')),
    rendered_boundary_offsets_rad: [Math.min(...offsets), Math.max(...offsets)],
    rendered_range_m: Math.max(...distances) };
});
console.log(JSON.stringify({ house: bounds(house.house), fence: bounds(house.fence), cameras }));
"""
    node = shutil.which('node') or str(Path.home() / '.local/bin/node')
    result = subprocess.run([node, '--input-type=module', '-e', code, json.dumps(layout)],
                            cwd=ROOT, text=True, capture_output=True, check=True)
    return json.loads(result.stdout)


def audit():
    cfg, level2 = load_level(3), load_level(2)
    grid, layout = cfg['map'], cfg['_common_level']['layout']
    old = level2['_common_level']['layout']
    meta = yaml.safe_load(Path(cfg['_map_path']).read_text())
    width, height, maximum, pixels = _read_pgm(Path(cfg['_map_path']).parent / meta['image'])
    res, ox, oy = grid['res'], grid['ox'], grid['oy']
    assert meta['origin'][2] == 0, 'Audit expects the current normalized map orientation'

    def cell(x, y):
        return height - 1 - math.floor((y - oy) / res), math.floor((x - ox) / res)

    def point(row, col):
        return ox + (col + .5) * res, oy + (height - row - .5) * res

    def free(row, col):
        if not (0 <= row < height and 0 <= col < width):
            return False
        value = pixels[row * width + col] / maximum
        probability = value if meta.get('negate', 0) else 1 - value
        return probability < meta['free_thresh']

    def nearest_nonfree(x, y):
        distances = []
        for row in range(height):
            for col in range(width):
                if free(row, col):
                    continue
                cx, cy = point(row, col)
                distances.append(math.hypot(max(abs(cx - x) - res / 2, 0),
                                            max(abs(cy - y) - res / 2, 0)))
        return min(distances)

    treats, cameras = layout['art_zones']['treat'], layout['art_zones']['webcam']
    hourglasses = [item for item in layout.get('items', []) if item['kind'] == 'hourglass']
    assert len(treats) == 1 and len(cameras) == 2 and len(hourglasses) == 1
    assert len({camera['id'] for camera in cameras}) == 2
    treat, hourglass = treats[0], hourglasses[0]
    for key in ('position', 'radius_m'):
        assert treat[key] == old['art_zones']['treat'][0][key], f'Level 2 treat {key} changed'
    assert layout['treat_zones'] == old['treat_zones'], 'Level 2 treat gameplay must be reused'
    for key in ('position', 'yaw_rad', 'range_m'):
        assert cameras[0][key] == old['art_zones']['webcam'][0][key], f'Left camera {key} changed'
    geometry = rendered_geometry(layout)
    camera_reports = []
    for camera, model in zip(cameras, geometry['cameras']):
        assert math.isclose(camera['fov_rad'], math.radians(25), abs_tol=1e-12)
        lo, hi = model['rendered_boundary_offsets_rad']
        assert math.isclose(lo, -math.radians(12.5), abs_tol=1e-6)
        assert math.isclose(hi, math.radians(12.5), abs_tol=1e-6)
        assert math.isclose(model['rendered_range_m'], camera['range_m'], abs_tol=1e-6)
        x, y = camera['position']['x'], camera['position']['y']
        yaw, distance = camera['yaw_rad'], camera['range_m']
        tip = x + math.cos(yaw) * distance, y + math.sin(yaw) * distance
        assert not free(*cell(x, y)), 'Camera anchor must stay outside known playable space'
        assert free(*cell(*tip)), 'Fan axis endpoint should reach a known-free corridor'
        camera_reports.append({**camera, **model, 'pgm_row_col': cell(x, y),
                               'axis_endpoint': dict(zip(('x', 'y'), tip)),
                               'measured_floor_fov_deg': math.degrees(hi - lo)})

    right = cameras[1]
    # This target is documented in the canonical YAML proposal. It is a PGM
    # cell, not a pixel of the reference drawing or a second runtime config.
    target = point(76, 74)
    assert free(76, 74)
    dx, dy = target[0] - right['position']['x'], target[1] - right['position']['y']
    assert dx < 0 < dy, 'Second camera should face map northwest'
    assert math.isclose(math.atan2(dy, dx), right['yaw_rad'], abs_tol=1e-12)
    assert math.hypot(dx, dy) <= right['range_m']
    house, figure = geometry['house'], geometry['cameras'][1]['figure_bounds']
    assert figure['min_x'] > house['max_x'], 'New watcher overlaps the house footprint'
    assert house['min_x'] > treat['position']['x'] + treat['radius_m'], 'House overlaps blue pad'
    assert geometry['fence']['max_y'] < treat['position']['y'] - treat['radius_m'], 'Fence crosses pad'

    pad_x, pad_y = treat['position']['x'], treat['position']['y']
    item_x, item_y = hourglass['position']['x'], hourglass['position']['y']
    assert free(*cell(pad_x, pad_y)) and free(*cell(item_x, item_y))
    assert nearest_nonfree(pad_x, pad_y) > treat['radius_m'], 'Pad disk crosses a non-free cell'
    if hourglass.get('enabled'):
        assert nearest_nonfree(item_x, item_y) > hourglass['pickup_radius_m'], 'Item pickup disk crosses a non-free cell'
    item_angle = math.atan2(item_y - cameras[0]['position']['y'], item_x - cameras[0]['position']['x'])
    item_offset = math.atan2(math.sin(item_angle - cameras[0]['yaw_rad']),
                             math.cos(item_angle - cameras[0]['yaw_rad']))
    assert abs(item_offset) < cameras[0]['fov_rad'] / 2
    assert math.hypot(item_x - cameras[0]['position']['x'], item_y - cameras[0]['position']['y']) < cameras[0]['range_m']

    walls, monitor_bound = _wall_segments(grid), math.hypot(CM_FRONT, CM_HALF_W)

    def monitor_clear(x, y, yaw):
        c, s = math.cos(yaw), math.sin(yaw)

        def local(p):
            dx, dy = p[0] - x, p[1] - y
            return dx * c + dy * s, -dx * s + dy * c

        for a, b in walls:
            if (min(a[0], b[0]) - monitor_bound <= x <= max(a[0], b[0]) + monitor_bound
                    and min(a[1], b[1]) - monitor_bound <= y <= max(a[1], b[1]) + monitor_bound
                    and _seg_hits_box(local(a), local(b), CM_FRONT, -CM_HALF_W, CM_HALF_W)):
                return False
        return True

    start = layout['start_poses']['pumpkin']
    start_cell = cell(start['x'], start['y'])
    goals = {'treat': cell(pad_x, pad_y), 'hourglass': cell(item_x, item_y), 'camera_approach': (76, 74)}
    previous, pending = {start_cell: None}, deque([start_cell])
    while pending and not all(goal in previous for goal in goals.values()):
        current = pending.popleft()
        for dr, dc in ((0, -1), (1, 0), (0, 1), (-1, 0)):
            nxt = current[0] + dr, current[1] + dc
            if nxt in previous or not free(*nxt):
                continue
            a, b = point(*current), point(*nxt)
            yaw = math.atan2(b[1] - a[1], b[0] - a[0])
            if all(monitor_clear(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, yaw)
                   for t in (0, .5, 1)):
                previous[nxt] = current
                pending.append(nxt)
    paths = {}
    for name, goal in goals.items():
        assert goal in previous, f'{name} unreachable under existing mock monitor policy'
        route, current = [], goal
        while current is not None:
            route.append(current)
            current = previous[current]
        route.reverse()
        paths[name] = {'reachable': True, 'length_m': (len(route) - 1) * res, 'cells': route}
    report = {
        'common_level': str(Path(cfg['_level_path']).relative_to(ROOT)),
        'display_config': str(Path(cfg['_display_path']).relative_to(ROOT)),
        'map_yaml': str(Path(cfg['_map_path']).relative_to(ROOT)),
        'map': {key: value for key, value in grid.items() if key != 'occ'},
        'proposal_basis': 'Actual PGM grid plus rendered house bounds; reference image supplies topology only',
        'treat': {**treat, 'pgm_row_col': cell(pad_x, pad_y), 'matches_level2': True,
                  'pad_nonfree_clearance_m': nearest_nonfree(pad_x, pad_y) - treat['radius_m']},
        'webcams': camera_reports,
        'right_camera_target': {'position': dict(zip(('x', 'y'), target)), 'pgm_row_col': [76, 74],
                                'house_figure_gap_m': figure['min_x'] - house['max_x']},
        'hourglass': {**hourglass, 'pgm_row_col': cell(item_x, item_y),
                      'nonfree_clearance_m': nearest_nonfree(item_x, item_y)},
        'geometry': geometry, 'paths': paths,
        'limitations': ['Grid-center path check uses the unchanged mock forward monitor, not physical motion or rotation sweeps.',
                       'Camera 2 and hourglass positions are proposed placements, not measured physical installations.',
                       'Floor FOV is verified from rendered vertices; no physical webcam lens calibration is implied.',
                       'Surveillance fans are visuals, not proof of image recognition or wall line-of-sight.'],
    }
    return report, pixels


def annotate(report, pixels, destination):
    grid = report['map']
    scale, left, top = 8, 65, 110
    width, height = grid['w'], grid['h']
    image = Image.new('RGB', (1380, height * scale + top + 85), '#f0f3f5')
    raw = Image.frombytes('L', (width, height), pixels).convert('RGB')
    image.paste(raw.resize((width * scale, height * scale), Image.Resampling.NEAREST), (left, top))
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', 16)
    bold = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf', 23)

    def xy(x, y):
        return left + (x - grid['ox']) / grid['res'] * scale, top + (height - (y - grid['oy']) / grid['res']) * scale

    def cell_xy(row, col):
        return left + (col + .5) * scale, top + (row + .5) * scale

    def mark(position, color, radius=6):
        x, y = xy(position['x'], position['y'])
        draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=color)
        draw.line((x - 11, y, x + 11, y), fill=color, width=2)
        draw.line((x, y - 11, x, y + 11), fill=color, width=2)
        return x, y

    draw.text((left, 20), 'LEVEL 3 - actual PGM / floor-plane FOV audit', fill='#172b3a', font=bold)
    draw.text((left, 56), 'White: known free   Black: occupied   Gray: unknown   Colored paths: offline mock monitor', fill='#39545d', font=font)
    for col in range(0, width, 10):
        draw.text((left + col * scale - 6, top - 25), str(col), fill='#5a737b', font=font)
    for row in range(0, height, 10):
        draw.text((left - 38, top + row * scale - 8), str(row), fill='#5a737b', font=font)
    for name, color in [('treat', '#3d947c'), ('hourglass', '#bca444')]:
        draw.line([cell_xy(*point) for point in report['paths'][name]['cells']], fill=color, width=3)
    for name, color in [('house', '#277777'), ('fence', '#78908b')]:
        box = report['geometry'][name]
        draw.rectangle((*xy(box['min_x'], box['max_y']), *xy(box['max_x'], box['min_y'])), outline=color, width=4)
    pad = report['treat']
    cx, cy = xy(**pad['position'])
    radius = pad['radius_m'] / grid['res'] * scale
    draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), fill='#afceff', outline='#145aff', width=3)
    mark(pad['position'], '#145aff')
    mark(report['hourglass']['position'], '#e7aa00', 9)
    for index, camera in enumerate(report['webcams']):
        center = mark(camera['position'], '#b74248')
        x, y = camera['position']['x'], camera['position']['y']
        cone = [center]
        for i in range(81):
            angle = camera['yaw_rad'] - camera['fov_rad'] / 2 + i * camera['fov_rad'] / 80
            cone.append(xy(x + math.cos(angle) * camera['range_m'], y + math.sin(angle) * camera['range_m']))
        cone.append(center)
        draw.line(cone, fill='#e77b70', width=3)
        draw.line([center, xy(**camera['axis_endpoint'])], fill='#b74248', width=2)
        offset = (-130, -74) if index == 0 else (-20, 24)
        draw.text((center[0] + offset[0], center[1] + offset[1]), camera['id'] + '\nFOV 25 degrees', fill='#8f272d', font=font)
        box = camera['figure_bounds']
        draw.rectangle((*xy(box['min_x'], box['max_y']), *xy(box['max_x'], box['min_y'])), outline='#b74248', width=2)
    mark(report['right_camera_target']['position'], '#33988a', 4)
    panel_x, panel_y = 985, 145
    lines = ['PLACEMENT SOURCES', 'Common YAML: level3.yaml', 'PGM: holloween_pumpkin', '',
             'Existing Lv2 values retained:', f"Pad: {pad['position']}", f"Pad radius: {pad['radius_m']:.2f} m", 'Left camera: unchanged', 'position / yaw / range', '']
    for camera in report['webcams']:
        lines.extend([camera['id'], f"x {camera['position']['x']:.3f}  y {camera['position']['y']:.3f}",
                      f"yaw {math.degrees(camera['yaw_rad']):.3f} degrees", f"range {camera['range_m']:.2f} m", 'full FOV 25; half 12.5', ''])
    item = report['hourglass']
    lines.extend(['Hourglass (proposed):', f"x {item['position']['x']:.3f}  y {item['position']['y']:.3f}",
                  f"PGM cell {item['pgm_row_col']}", f"Enabled: {item['enabled']}", '',
                  'Camera 2: proposed position', 'Grid extended beyond PGM', 'Faces known-free approach', 'No physical calibration', '',
                  'Teal box: real house bounds', 'Red boxes: real spider bounds', 'Blue: authoritative pad center', 'Yellow: hourglass anchor'])
    for line in lines:
        draw.text((panel_x, panel_y), line, fill='#294753', font=font)
        panel_y += 22
    draw.text((left, top + height * scale + 20), 'Geometry and paths passed offline. No robot commands, physical camera test, or image-coordinate scaling.', fill='#39545d', font=font)
    image.save(destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'artifacts/art-preview/level3/geometry')
    args = parser.parse_args()
    report, pixels = audit()
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / 'placement-report.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    annotate(report, pixels, args.output / 'placement-map.png')
    print(json.dumps({'passed': True, 'output': str(args.output),
                      'floor_fov_degrees': [camera['measured_floor_fov_deg'] for camera in report['webcams']],
                      'house_watcher_gap_m': report['right_camera_target']['house_figure_gap_m'],
                      'hourglass_enabled': report['hourglass']['enabled']}, indent=2))


if __name__ == '__main__':
    main()
