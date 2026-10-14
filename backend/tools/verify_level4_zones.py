#!/usr/bin/env python3
# 레벨 4 배치(트릿 집·웹캠·아이템)를 지도(PGM)와 3D 모델에 대조하는 오프라인 점검 도구.

"""Offline Lv4 placement audit using source YAML, the actual PGM and Three models.

Run from any directory: python3 backend/tools/verify_level4_zones.py
No localization, bridge or robot node is started. New pad/item positions are
proposed art/game placements, never physical webcam installation coordinates.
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
from backend.app.levels import _read_pgm, load_level, public_session
from backend.app.bridge.mock_bridge import CM_FRONT, CM_HALF_W, _seg_hits_box, _wall_segments


def rendered_geometry(session):
    code = r"""
import * as THREE from './frontend/node_modules/three/build/three.module.js';
import { createInteractionEnvironment } from './frontend/src/game/createInteractionEnvironment.js';
import { createMapEnvironment } from './frontend/src/game/createMapEnvironment.js';
import { getLevelTheme } from './frontend/src/game/levelThemes.js';
const session = JSON.parse(process.argv[1]), theme = getLevelTheme(4);
const environment = createInteractionEnvironment(session, theme, { labels: false });
environment.group.updateMatrixWorld(true);
const walls = createMapEnvironment(session.map, theme); walls.updateMatrixWorld(true);
const wallBoxes = [];
walls.traverse(object => {
  if (!object.isInstancedMesh) return;
  object.geometry.computeBoundingBox();
  for (let i = 0; i < object.count; i++) {
    const matrix = new THREE.Matrix4(); object.getMatrixAt(i, matrix); matrix.premultiply(object.matrixWorld);
    wallBoxes.push(object.geometry.boundingBox.clone().applyMatrix4(matrix));
  }
});
function pointMap(p) { return { x: p.x, y: -p.z }; }
function anchor(object) { return pointMap(object.getWorldPosition(new THREE.Vector3())); }
function bounds(object) {
  const box = new THREE.Box3().setFromObject(object);
  return box.isEmpty() ? null : { min_x: box.min.x, max_x: box.max.x,
    min_y: -box.max.z, max_y: -box.min.z, height_m: box.max.y - box.min.y };
}
function gap(a, b) {
  return Math.hypot(...['x', 'y', 'z'].map(axis => Math.max(a.min[axis] - b.max[axis], b.min[axis] - a.max[axis], 0)));
}
function wallClearance(root) {
  const all = new THREE.Box3().setFromObject(root), nearby = wallBoxes.filter(box => gap(box, all) < .5);
  let distance = Infinity;
  root.traverse(object => {
    if (!object.isMesh) return;
    object.geometry.computeBoundingBox();
    const box = object.geometry.boundingBox.clone().applyMatrix4(object.matrixWorld);
    for (const wall of nearby) distance = Math.min(distance, gap(box, wall));
  });
  return Number.isFinite(distance) ? distance : null;
}
const treats = session.artZones.treat.map(zone => {
  const model = environment.treats.get(zone.id);
  // Actual model-local front threshold, transformed by the same house as the door.
  const threshold = model.house.localToWorld(new THREE.Vector3(.1, .025, .45));
  const doorFront = new THREE.Vector3(0, 0, 1).transformDirection(model.house.matrixWorld);
  const toPad = new THREE.Vector3(zone.position.x - threshold.x, 0, -zone.position.y - threshold.z).normalize();
  return { id: zone.id, rule_id: zone.rule_id, pad_anchor: anchor(model.group),
    house_center: anchor(model.house), house: bounds(model.house), fence: bounds(model.fence),
    threshold: pointMap(threshold), threshold_distance_to_pad_m: Math.hypot(threshold.x - zone.position.x, -threshold.z - zone.position.y),
    door_faces_pad_dot: doorFront.dot(toPad), lamps: model.lamps.length,
    initial_lit_lamps: model.lamps.filter(lamp => lamp.material.emissiveIntensity > 0).length,
    initial_window_emissive: model.window.material.emissiveIntensity,
    wall_mesh_aabb_gap_m: wallClearance(model.house) };
});
const cameras = session.artZones.webcam.map(zone => {
  const model = environment.webcams.get(zone.id), vertices = model.fan.geometry.attributes.position;
  const offsets = [], distances = [];
  let fanAnchor;
  for (let i = 0; i < vertices.count; i++) {
    const p = model.fan.localToWorld(new THREE.Vector3().fromBufferAttribute(vertices, i));
    if (!i) fanAnchor = pointMap(p);
    const dx = p.x - zone.position.x, dy = -p.z - zone.position.y;
    if (Math.hypot(dx, dy) < 1e-6) continue;
    const angle = Math.atan2(dy, dx) - zone.yaw_rad;
    offsets.push(Math.atan2(Math.sin(angle), Math.cos(angle)));
    distances.push(Math.hypot(dx, dy));
  }
  const normalGap = wallClearance(model.body);
  model.setVisualState({ detected: true }); model.group.updateMatrixWorld(true);
  let alertGap = wallClearance(model.body);
  for (let i = 0; i < 10; i++) {
    model.update(.1); model.group.updateMatrixWorld(true);
    alertGap = Math.min(alertGap, wallClearance(model.body));
  }
  model.setVisualState({ detected: false }); model.group.updateMatrixWorld(true);
  return { id: zone.id, figure: model.figure.name, body: bounds(model.body),
    anchors: { model: anchor(model.group), pedestal: anchor(model.body), fan: fanAnchor,
      debug: anchor(environment.markers.getObjectByName(`coordinate-${zone.id}`)) },
    floor_boundary_offsets_rad: [Math.min(...offsets), Math.max(...offsets)],
    floor_range_m: Math.max(...distances), wall_mesh_aabb_gap_m: normalGap,
    alert_wall_mesh_aabb_gap_m: alertGap };
});
const items = session.items.map(item => {
  const model = environment.items.get(item.id);
  return { id: item.id, anchor: anchor(model.group), bounds: bounds(model.group),
    hollow_hood: !!model.group.getObjectByName('cloak-hollow-hood') };
});
console.log(JSON.stringify({ treats, cameras, items, counts: {
  treats: environment.treats.size, webcams: environment.webcams.size, items: environment.items.size } }));
"""
    node = shutil.which('node') or str(Path.home() / '.local/bin/node')
    result = subprocess.run([node, '--input-type=module', '-e', code, json.dumps(session)],
                            cwd=ROOT, text=True, capture_output=True, check=True)
    return json.loads(result.stdout)


def audit():
    cfg, previous = load_level(4), load_level(3)
    layout, old = cfg['_common_level']['layout'], previous['_common_level']['layout']
    grid = cfg['map']
    meta = yaml.safe_load(Path(cfg['_map_path']).read_text())
    width, height, maximum, pixels = _read_pgm(Path(cfg['_map_path']).parent / meta['image'])
    res, ox, oy = grid['res'], grid['ox'], grid['oy']
    assert meta['origin'][2] == 0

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
        return min(math.hypot(max(abs(point(row, col)[0] - x) - res / 2, 0),
                              max(abs(point(row, col)[1] - y) - res / 2, 0))
                   for row in range(height) for col in range(width) if not free(row, col))

    for key in ('candies', 'start_poses', 'exit_zone'):
        assert layout[key] == old[key], f'Existing {key} was changed'
    assert cfg['map'] == previous['map'], 'Map data was changed'
    assert layout['art_zones']['webcam'] == old['art_zones']['webcam'], 'Latest Lv3 cameras changed'
    assert layout['treat_zones'][0] == old['treat_zones'][0], 'Existing t1 changed'
    assert layout['art_zones']['treat'][0] == old['art_zones']['treat'][0]
    assert len(layout['treat_zones']) == len(layout['art_zones']['treat']) == 2
    assert len(layout['art_zones']['webcam']) == len(layout['items']) == 2
    geometry = rendered_geometry(public_session(cfg, mock=True))
    assert geometry['counts'] == {'treats': 2, 'webcams': 2, 'items': 2}
    assert {zone['id'] for zone in layout['treat_zones']} == {'t1', 't2'}
    assert {item['kind'] for item in layout['items']} == {'hourglass', 'cloak'}
    treats, cameras, items, goals = [], [], [], {}
    rules = {zone['id']: zone for zone in layout['treat_zones']}
    # 왼쪽 웹캠 id는 ROS 웹캠 출처와 같은 webcam2다(2026-10-14, 옛 webcam-2-1). 오른쪽은 webcam1(옛 webcam-3-2).
    left_camera = next(zone for zone in layout['art_zones']['webcam'] if zone['id'] == 'webcam2')
    left_figure = next(model for model in geometry['cameras'] if model['id'] == left_camera['id'])['body']
    for zone, model in zip(layout['art_zones']['treat'], geometry['treats']):
        rule = rules[zone['rule_id']]
        assert zone['position'] == rule['position'] and zone['radius_m'] == rule['radius_m']
        assert model['pad_anchor'] == zone['position']
        assert model['lamps'] == 3 and model['initial_lit_lamps'] == 0 and model['initial_window_emissive'] == 0
        assert model['door_faces_pad_dot'] > .98  # Existing off-center door is preserved.
        x, y = zone['position']['x'], zone['position']['y']
        clearance = nearest_nonfree(x, y)
        assert free(*cell(x, y)) and clearance > zone['radius_m'], f'{zone["id"]} disk is not wholly free'
        assert model['threshold_distance_to_pad_m'] > zone['radius_m']
        house = model['house']
        if zone['rule_id'] == 't1':
            assert house['min_x'] > x + zone['radius_m']
            assert model['fence']['max_y'] < y - zone['radius_m']
        else:
            # Only the center must fit this unchanged 25-degree fan. Do not
            # shrink the gameplay disk or expand the webcam to fit the disk.
            dx, dy = x - left_camera['position']['x'], y - left_camera['position']['y']
            distance = math.hypot(dx, dy)
            angle = math.atan2(dy, dx) - left_camera['yaw_rad']
            angle = math.atan2(math.sin(angle), math.cos(angle))
            assert 0 < distance < left_camera['range_m']
            assert abs(angle) < left_camera['fov_rad'] / 2, 'New pad center is outside left fan'
            direction = math.cos(left_camera['yaw_rad']), math.sin(left_camera['yaw_rad'])
            house_forward = sum((model['house_center'][axis] - left_camera['position'][axis]) * direction[i]
                                for i, axis in enumerate(('x', 'y')))
            assert house_forward < 0, 'Left house must be behind the fixed watcher'
            figure_gap = math.hypot(*(max(house[f'min_{axis}'] - left_figure[f'max_{axis}'],
                                         left_figure[f'min_{axis}'] - house[f'max_{axis}'], 0)
                                      for axis in ('x', 'y')))
            assert figure_gap > 0, 'Left house and watcher bounds intersect'
            pad_gap = math.hypot(*(max(house[f'min_{axis}'] - coordinate,
                                       coordinate - house[f'max_{axis}'], 0)
                                    for axis, coordinate in (('x', x), ('y', y))))
            assert pad_gap > zone['radius_m'], 'Left house obscures the gameplay pad'
            assert model['fence'] is None
            assert model['wall_mesh_aabb_gap_m'] > 0, 'New house intersects rendered map walls'
            model.update(left_camera_distance_m=distance, left_camera_angle_offset_deg=math.degrees(angle),
                         house_forward_of_watcher_m=house_forward,
                         house_watcher_planar_aabb_gap_m=figure_gap,
                         house_pad_disk_gap_m=pad_gap - zone['radius_m'])
        goals[zone['rule_id']] = cell(x, y)
        treats.append({**zone, 'hold_s': rule['hold_s'], **model, 'pgm_row_col': cell(x, y),
                       'disk_clearance_m': clearance - zone['radius_m'],
                       'basis': 'existing Lv3 confirmed pad' if zone['rule_id'] == 't1' else
                                'relocated PGM-verified center inside unchanged left webcam fan'})
    for zone, model in zip(layout['art_zones']['webcam'], geometry['cameras']):
        assert math.isclose(zone['fov_rad'], math.radians(25), abs_tol=1e-12)
        lo, hi = model['floor_boundary_offsets_rad']
        assert math.isclose(lo, -math.radians(12.5), abs_tol=1e-6)
        assert math.isclose(hi, math.radians(12.5), abs_tol=1e-6)
        assert math.isclose(model['floor_range_m'], zone['range_m'], abs_tol=1e-6)
        assert model['figure'] == 'binocular-fluffy-cat'
        for anchor in model['anchors'].values():
            assert all(math.isclose(anchor[key], zone['position'][key], abs_tol=1e-9) for key in ('x', 'y'))
        cameras.append({**zone, **model, 'pgm_row_col': cell(**zone['position']),
                        'measured_full_fov_deg': math.degrees(hi - lo), 'basis': 'latest confirmed Lv3 anchor/settings'})
    right_body, right_house = cameras[1]['body'], treats[0]['house']
    assert right_body['max_y'] < right_house['min_y']
    assert right_body['max_y'] < treats[0]['fence']['min_y']
    assert cameras[1]['wall_mesh_aabb_gap_m'] > 0 and cameras[1]['alert_wall_mesh_aabb_gap_m'] > 0
    for item, model in zip(layout['items'], geometry['items']):
        x, y = item['position']['x'], item['position']['y']
        clearance = nearest_nonfree(x, y)
        assert model['anchor'] == item['position']
        assert free(*cell(x, y)) and clearance > item['pickup_radius_m']
        assert item['enabled'] and item['pickup_radius_m'] == .30
        if item['kind'] == 'cloak':
            assert item['effect'] == {'kind': 'cloak', 'duration_s': 5.0, 'blocks_webcams': True}
            assert model['hollow_hood']
        else:
            assert item['effect'] == {'kind': 'freeze', 'duration_s': 10.0}
        goals[item['id']] = cell(x, y)
        items.append({**item, **model, 'pgm_row_col': cell(x, y), 'disk_clearance_m': clearance - item['pickup_radius_m'],
                      'basis': 'new proposed PGM placement matching reference topology'})

    walls, monitor_bound = _wall_segments(grid), math.hypot(CM_FRONT, CM_HALF_W)

    def monitor_clear(x, y, yaw):
        c, s = math.cos(yaw), math.sin(yaw)

        def local(p):
            dx, dy = p[0] - x, p[1] - y
            return dx * c + dy * s, -dx * s + dy * c

        return not any(min(a[0], b[0]) - monitor_bound <= x <= max(a[0], b[0]) + monitor_bound
                       and min(a[1], b[1]) - monitor_bound <= y <= max(a[1], b[1]) + monitor_bound
                       and _seg_hits_box(local(a), local(b), CM_FRONT, -CM_HALF_W, CM_HALF_W) for a, b in walls)

    start = layout['start_poses']['pumpkin']
    start_cell = cell(start['x'], start['y'])
    visited, pending = {start_cell: None}, deque([start_cell])
    while pending and not all(goal in visited for goal in goals.values()):
        current = pending.popleft()
        for dr, dc in ((0, -1), (1, 0), (0, 1), (-1, 0)):
            nxt = current[0] + dr, current[1] + dc
            if nxt in visited or not free(*nxt):
                continue
            a, b = point(*current), point(*nxt)
            yaw = math.atan2(b[1] - a[1], b[0] - a[0])
            if all(monitor_clear(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, yaw) for t in (0, .5, 1)):
                visited[nxt] = current
                pending.append(nxt)
    paths = {}
    for name, goal in goals.items():
        assert goal in visited, f'{name} unreachable under the existing mock monitor'
        path, current = [], goal
        while current is not None:
            path.append(current)
            current = visited[current]
        paths[name] = {'reachable': True, 'length_m': (len(path) - 1) * res, 'cells': path[::-1]}
    return {'source': str(Path(cfg['_level_path']).relative_to(ROOT)),
            'display_config': str(Path(cfg['_display_path']).relative_to(ROOT)),
            'map_yaml': str(Path(cfg['_map_path']).relative_to(ROOT)),
            'map': {key: value for key, value in grid.items() if key != 'occ'},
            'treats': treats, 'webcams': cameras, 'items': items, 'paths': paths,
            'unchanged': ['actual map', 'start poses', 'candies', 'exit zone', 't1', 'both webcam anchors/yaw/range/FOV'],
            'limitations': ['New t2 and item positions are explicitly proposed, not surveyed physical locations.',
                            'Mock monitor paths check translation on cell centers, not physical robot rotation/clearance.',
                            'Rendered fans are art; no inferred video detection, camera calibration or wall visibility.']}, pixels


def annotate(report, pixels, destination):
    grid = report['map']
    scale, left, top = 8, 60, 100
    width, height = grid['w'], grid['h']
    image = Image.new('RGB', (1420, height * scale + top + 60), '#f2f5ed')
    raw = Image.frombytes('L', (width, height), pixels).convert('RGB')
    image.paste(raw.resize((width * scale, height * scale), Image.Resampling.NEAREST), (left, top))
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', 16)
    bold = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf', 24)

    def xy(x, y):
        return left + (x - grid['ox']) / grid['res'] * scale, top + (height - (y - grid['oy']) / grid['res']) * scale

    def box(b, color):
        if b:
            draw.rectangle((*xy(b['min_x'], b['max_y']), *xy(b['max_x'], b['min_y'])), outline=color, width=3)

    def mark(position, color, radius=None):
        x, y = xy(**position)
        draw.line((x - 7, y, x + 7, y), fill=color, width=3)
        draw.line((x, y - 7, x, y + 7), fill=color, width=3)
        if radius:
            r = radius / grid['res'] * scale
            draw.ellipse((x - r, y - r, x + r, y + r), outline=color, width=3)
        return x, y

    draw.text((left, 20), 'LEVEL 4 - actual PGM / model bounds / full FOV 25 degrees', font=bold, fill='#293b27')
    draw.text((left, 57), 'White free | Black occupied | Gray unknown | All new coordinates explicitly proposed', font=font, fill='#4c654d')
    for col in range(0, width, 10):
        draw.text((left + col * scale - 6, top - 23), str(col), fill='#63745d', font=font)
    for row in range(0, height, 10):
        draw.text((left - 35, top + row * scale - 8), str(row), fill='#63745d', font=font)
    for path in report['paths'].values():
        draw.line([(left + (col + .5) * scale, top + (row + .5) * scale) for row, col in path['cells']], fill='#a5ba90', width=2)
    for treat in report['treats']:
        mark(treat['position'], '#2074ed', treat['radius_m'])
        box(treat['house'], '#ac4768'); box(treat['fence'], '#837253')
        mark(treat['threshold'], '#369748')
    for camera in report['webcams']:
        center = mark(camera['position'], '#c96562')
        points = [center]
        for i in range(81):
            angle = camera['yaw_rad'] - camera['fov_rad'] / 2 + i * camera['fov_rad'] / 80
            points.append(xy(camera['position']['x'] + math.cos(angle) * camera['range_m'],
                             camera['position']['y'] + math.sin(angle) * camera['range_m']))
        draw.line(points + [center], fill='#d88a74', width=3)
        box(camera['body'], '#c96562')
    for item in report['items']:
        mark(item['position'], '#b38e25' if item['kind'] == 'hourglass' else '#389fbf', item['pickup_radius_m'])
    y = 120
    for section in ('treats', 'webcams', 'items'):
        for entry in report[section]:
            xmap, ymap = entry['position']['x'], entry['position']['y']
            lines = [entry['id'], f'map ({xmap:.3f}, {ymap:.3f})', f'PGM cell {entry["pgm_row_col"]}']
            if section == 'treats':
                lines += [f'rule {entry["rule_id"]}; radius .30m; total 4s', f'disk clearance {entry["disk_clearance_m"]:.3f}m']
            elif section == 'webcams':
                lines += [f'yaw {math.degrees(entry["yaw_rad"]):.0f}; range {entry["range_m"]}m',
                          f'measured full FOV {entry["measured_full_fov_deg"]:.6f}']
            else:
                lines += [f'radius .30m; effect {entry["effect"]["duration_s"]}s', f'disk clearance {entry["disk_clearance_m"]:.3f}m']
            for line in lines:
                draw.text((850, y), line, font=font, fill='#314a32'); y += 22
            y += 18
    image.save(destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'artifacts/art-preview/level4/geometry')
    args = parser.parse_args()
    report, pixels = audit()
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / 'placement-report.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    annotate(report, pixels, args.output / 'placement-map.png')
    print(json.dumps({'passed': True, 'output': str(args.output),
                      'new_house_wall_mesh_gap_m': report['treats'][1]['wall_mesh_aabb_gap_m'],
                      'pad_clearances_m': [entry['disk_clearance_m'] for entry in report['treats']],
                      'full_fov_degrees': [entry['measured_full_fov_deg'] for entry in report['webcams']],
                      'reachable': list(report['paths'])}, indent=2))


if __name__ == '__main__':
    main()
