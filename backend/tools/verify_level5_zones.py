#!/usr/bin/env python3
# 레벨 5 배치를 최신 레벨 4 원본·지도(PGM)·변환된 3D 모델에 대조하는 오프라인 점검 도구.

"""Audit Lv5 against the latest Lv4 source, actual PGM and transformed Three models.

No node, camera, localization, bridge instance, or robot movement is started.
Run: python3 backend/tools/verify_level5_zones.py
"""
import argparse
from collections import deque
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys

from PIL import Image, ImageDraw
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from backend.app.levels import load_level, public_session
from backend.app.bridge.mock_bridge import CM_FRONT, CM_HALF_W, _seg_hits_box, _wall_segments


def transformed_models(sessions):
    code = r"""
import * as THREE from './frontend/node_modules/three/build/three.module.js';
import { createInteractionEnvironment } from './frontend/src/game/createInteractionEnvironment.js';
import { getLevelTheme } from './frontend/src/game/levelThemes.js';
function mapPoint(v) { return { x: v.x, y: -v.z }; }
function anchor(o) { return mapPoint(o.getWorldPosition(new THREE.Vector3())); }
function bounds(o) {
  const b = new THREE.Box3().setFromObject(o);
  return b.isEmpty() ? null : { min_x: b.min.x, max_x: b.max.x,
    min_y: -b.max.z, max_y: -b.min.z, height_m: b.max.y - b.min.y };
}
const results = JSON.parse(process.argv[1]).map(session => {
  const theme = getLevelTheme(session.lv), env = createInteractionEnvironment(session, theme, { labels: false });
  env.group.updateMatrixWorld(true);
  const treats = session.artZones.treat.map(zone => {
    const m = env.treats.get(zone.id);
    const threshold = m.house.localToWorld(new THREE.Vector3(.1, .025, .45));
    const front = new THREE.Vector3(0, 0, 1).transformDirection(m.house.matrixWorld);
    return { id: zone.id, rule_id: zone.rule_id, pad_anchor: anchor(m.group),
      house_center: anchor(m.house), threshold: mapPoint(threshold),
      door_direction: mapPoint(front), house_scale: m.house.scale.toArray(),
      house_yaw_rad: m.house.rotation.y, house: bounds(m.house), fence: bounds(m.fence),
      lamps: m.lamps.length, initial_lit_lamps: m.lamps.filter(l => l.material.emissiveIntensity > 0).length,
      initial_window_emissive: m.window.material.emissiveIntensity };
  });
  const webcams = session.artZones.webcam.map(zone => {
    const m = env.webcams.get(zone.id), offsets = [], ranges = [];
    const p = m.fan.geometry.attributes.position;
    for (let i = 1; i < p.count; i++) {
      const v = m.fan.localToWorld(new THREE.Vector3().fromBufferAttribute(p, i));
      const dx = v.x - zone.position.x, dy = -v.z - zone.position.y, d = Math.hypot(dx, dy);
      if (d < 1e-6) continue;
      const a = Math.atan2(dy, dx) - zone.yaw_rad;
      offsets.push(Math.atan2(Math.sin(a), Math.cos(a))); ranges.push(d);
    }
    return { id: zone.id, figure: m.figure.name, body: bounds(m.body),
      anchors: { model: anchor(m.group), pedestal: anchor(m.body),
        fan: mapPoint(m.fan.localToWorld(new THREE.Vector3().fromBufferAttribute(p, 0))),
        debug: anchor(env.markers.getObjectByName(`coordinate-${zone.id}`)) },
      measured_full_fov_deg: (Math.max(...offsets) - Math.min(...offsets)) * 180 / Math.PI,
      measured_range_m: Math.max(...ranges) };
  });
  const items = session.items.map(item => ({ id: item.id, anchor: anchor(env.items.get(item.id).group) }));
  return { lv: session.lv, treats, webcams, items, theme: theme.name };
});
console.log(JSON.stringify(results));
"""
    result = subprocess.run([shutil.which('node') or str(Path.home() / '.local/bin/node'),
                             '--input-type=module', '-e', code, json.dumps(sessions)],
                            cwd=ROOT, text=True, capture_output=True, check=True)
    return json.loads(result.stdout)


def fan_position(position, camera):
    dx, dy = (position[axis] - camera['position'][axis] for axis in ('x', 'y'))
    angle = math.atan2(dy, dx) - camera['yaw_rad']
    offset = math.atan2(math.sin(angle), math.cos(angle))
    distance = math.hypot(dx, dy)
    return {'distance_m': distance, 'offset_deg': math.degrees(offset),
            'inside': distance <= camera['range_m'] and abs(offset) <= camera['fov_rad'] / 2}


class MapAudit:
    def __init__(self, cfg):
        self.grid = cfg['map']
        self.meta = yaml.safe_load(Path(cfg['_map_path']).read_text())
        self.image = Image.open(Path(cfg['_map_path']).parent / self.meta['image']).convert('L')
        self.pixels = self.image.load()
        self.w, self.h = self.image.size
        self.res, self.ox, self.oy = (self.grid[k] for k in ('res', 'ox', 'oy'))
        assert self.meta['origin'][2] == 0
        self.nonfree = [self.point(r, c) for r in range(self.h) for c in range(self.w) if not self.free(r, c)]

    def cell(self, x, y):
        return self.h - 1 - math.floor((y - self.oy) / self.res), math.floor((x - self.ox) / self.res)

    def point(self, row, col):
        return self.ox + (col + .5) * self.res, self.oy + (self.h - row - .5) * self.res

    def free(self, row, col):
        if not (0 <= row < self.h and 0 <= col < self.w):
            return False
        value = self.pixels[col, row] / 255
        return (value if self.meta.get('negate', 0) else 1 - value) < self.meta['free_thresh']

    def clearance(self, position):
        x, y = position['x'], position['y']
        return min(math.hypot(max(abs(px - x) - self.res / 2, 0), max(abs(py - y) - self.res / 2, 0))
                   for px, py in self.nonfree)

    def paths(self, start, goals, inherited_pickup_radius):
        walls = _wall_segments(self.grid)
        monitor_bound = math.hypot(CM_FRONT, CM_HALF_W)

        def clear(x, y, yaw):
            c, s = math.cos(yaw), math.sin(yaw)

            def local(p):
                dx, dy = p[0] - x, p[1] - y
                return dx * c + dy * s, -dx * s + dy * c

            return not any(min(a[0], b[0]) - monitor_bound <= x <= max(a[0], b[0]) + monitor_bound
                           and min(a[1], b[1]) - monitor_bound <= y <= max(a[1], b[1]) + monitor_bound
                           and _seg_hits_box(local(a), local(b), CM_FRONT, -CM_HALF_W, CM_HALF_W)
                           for a, b in walls)

        origin = self.cell(start['x'], start['y'])
        targets = {name: self.cell(**p) for name, p in goals.items()}
        visited, pending = {origin: None}, deque([origin])
        while pending and not all(goal in visited for goal in targets.values()):
            current = pending.popleft()
            for dr, dc in ((0, -1), (1, 0), (0, 1), (-1, 0)):
                nxt = current[0] + dr, current[1] + dc
                if nxt in visited or not self.free(*nxt):
                    continue
                a, b = self.point(*current), self.point(*nxt)
                yaw = math.atan2(b[1] - a[1], b[0] - a[0])
                if all(clear(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, yaw) for t in (0, .5, 1)):
                    visited[nxt] = current
                    pending.append(nxt)
        result = {}
        for name, target in targets.items():
            center_reachable = target in visited
            if not center_reachable and name in inherited_pickup_radius:
                # Keep the established candy center. Gameplay only requires a
                # valid reachable position within its existing pickup radius.
                goal = goals[name]
                target = min(visited, key=lambda cell: math.dist(self.point(*cell), (goal['x'], goal['y'])))
                distance = math.dist(self.point(*target), (goal['x'], goal['y']))
                assert distance <= inherited_pickup_radius[name], f'{name}: pickup radius inaccessible'
            else:
                assert center_reachable, f'{name}: center inaccessible under existing mock monitor'
            path, current = [], target
            while current is not None:
                path.append(current)
                current = visited[current]
            x, y = self.point(*target)
            result[name] = {'reachable': True, 'center_reachable': center_reachable,
                            'acquisition_pose': {'x': x, 'y': y},
                            'distance_to_center_m': math.dist((x, y), tuple(goals[name][a] for a in ('x', 'y'))),
                            'length_m': (len(path) - 1) * self.res, 'cells': path[::-1]}
        return result


def audit():
    lv4, lv5 = load_level(4), load_level(5)
    old, level = lv4['_common_level'], lv5['_common_level']
    layout = level['layout']
    assert lv4['map'] == lv5['map']
    assert level['rules'] == old['rules']
    for key in ('start_poses', 'exit_zone', 'treat_zones', 'art_zones'):
        assert layout[key] == old['layout'][key], f'Latest Lv4 {key} drifted'
    assert [item['id'] for item in layout['items']] == ['hourglass-5-1', 'cloak-5-1']
    assert [c['id'] for c in layout['candies']] == ['c1', 'c2', 'c3']
    assert layout['candies'][1:] == old['layout']['candies'][1:]
    geo4, geo5 = transformed_models([public_session(lv4, mock=True), public_session(lv5, mock=True)])
    assert len(geo5['treats']) == len(geo5['webcams']) == len(geo5['items']) == 2
    for a, b in zip(geo4['treats'], geo5['treats']):
        for key in ('id', 'rule_id', 'pad_anchor', 'house_center', 'threshold', 'door_direction',
                    'house_scale', 'house_yaw_rad', 'fence'):
            assert a[key] == b[key], f'{b["id"]}.{key} changed in skin conversion'
        assert b['lamps'] == 3 and b['initial_lit_lamps'] == b['initial_window_emissive'] == 0
        # Changed soft silhouette must retain the established floor footprint.
        for axis in ('x', 'y'):
            old_size = a['house'][f'max_{axis}'] - a['house'][f'min_{axis}']
            new_size = b['house'][f'max_{axis}'] - b['house'][f'min_{axis}']
            assert .95 <= new_size / old_size <= 1.05, f'{b["id"]}: house footprint changed'
    for old_camera, camera, source in zip(geo4['webcams'], geo5['webcams'], layout['art_zones']['webcam']):
        assert camera['anchors'] == old_camera['anchors']
        assert math.isclose(camera['measured_full_fov_deg'], 25, abs_tol=1e-5)
        assert math.isclose(camera['measured_range_m'], source['range_m'], abs_tol=1e-6)
    left_house, left_camera = geo5['treats'][1], layout['art_zones']['webcam'][0]
    forward = sum((left_house['house_center'][a] - left_camera['position'][a]) * v
                  for a, v in zip(('x', 'y'), (math.cos(left_camera['yaw_rad']), math.sin(left_camera['yaw_rad']))))
    assert forward < 0
    watcher = geo5['webcams'][0]['body']
    house = left_house['house']
    house_watcher_gap = math.hypot(*(max(house[f'min_{a}'] - watcher[f'max_{a}'],
                                        watcher[f'min_{a}'] - house[f'max_{a}'], 0) for a in ('x', 'y')))
    assert house_watcher_gap > 0

    pgm = MapAudit(lv5)
    goals, entries, warnings = {}, [], []
    grouped = [(zone, zone['radius_m'], 'treat') for zone in layout['treat_zones']]
    grouped += [(item, item['pickup_radius_m'], item['kind']) for item in layout['items']]
    grouped += [(candy, level['rules']['candy']['pickup_radius_m'], 'candy') for candy in layout['candies']]
    for entry, radius, kind in grouped:
        position = entry['position']
        cell, gap = pgm.cell(**position), pgm.clearance(position) - radius
        assert pgm.free(*cell), f'{entry["id"]}: center not free'
        if entry['id'] == 'c2':
            # Existing user coordinate: preserve it and disclose the disk fringe.
            if gap < 0:
                warnings.append(f'Unchanged c2 pickup disk overlaps nonfree fringe by {-gap:.3f}m; center is free; pickup approach is checked separately.')
        else:
            assert gap > 0, f'{entry["id"]}: pickup/treat disk not wholly free'
        if kind in ('hourglass', 'cloak'):
            previous_item = next(i for i in old['layout']['items'] if i['kind'] == kind)
            assert entry['effect'] == previous_item['effect'] and radius == previous_item['pickup_radius_m']
            assert entry['position'] != previous_item['position']
            model = next(m for m in geo5['items'] if m['id'] == entry['id'])
            assert model['anchor'] == position
        for zone in layout['treat_zones']:
            if kind != 'treat':
                distance = math.dist(tuple(position.values()), tuple(zone['position'].values()))
                assert distance > radius + zone['radius_m'], f'{entry["id"]}: overlaps {zone["id"]}'
        goals[entry['id']] = position
        entries.append({**entry, 'kind': kind, 'pgm_row_col': cell, 'disk_clearance_m': gap})
    c1 = next(c for c in layout['candies'] if c['id'] == 'c1')
    hourglass = next(i for i in layout['items'] if i['kind'] == 'hourglass')
    relationships = {'left_pad': fan_position(layout['treat_zones'][1]['position'], left_camera),
                     'c1': fan_position(c1['position'], left_camera),
                     'hourglass': fan_position(hourglass['position'], layout['art_zones']['webcam'][1])}
    assert all(relation['inside'] for relation in relationships.values())
    return {'passed': True, 'source': str(Path(lv5['_level_path']).relative_to(ROOT)),
            'source_level4': str(Path(lv4['_level_path']).relative_to(ROOT)),
            'map_yaml': str(Path(lv5['_map_path']).relative_to(ROOT)),
            'level4': geo4, 'level5': geo5, 'fixed_layout': layout['art_zones'],
            'entities': entries, 'fan_relationships': relationships,
            'left_house_watcher_aabb_gap_m': house_watcher_gap,
            'paths': pgm.paths(layout['start_poses']['pumpkin'], goals, {'c2': level['rules']['candy']['pickup_radius_m']}),
            'warnings': warnings,
            'limitations': ['New c1/hourglass/cloak coordinates are PGM-verified proposals, not physical survey data.',
                            'Mock monitor paths check cell-center translations, not physical robot rotations.',
                            'Art fans do not assert real-camera detection or lens calibration.']}, pgm


def annotate(report, pgm, destination):
    scale, border = 9, 45
    image = Image.new('RGB', (pgm.w * scale + 2 * border, pgm.h * scale + 2 * border), '#192134')
    image.paste(pgm.image.resize((pgm.w * scale, pgm.h * scale), Image.Resampling.NEAREST).convert('RGB'), (border, border))
    draw = ImageDraw.Draw(image)

    def point(position):
        return (border + (position['x'] - pgm.ox) / pgm.res * scale,
                border + (pgm.h - (position['y'] - pgm.oy) / pgm.res) * scale)

    for camera in report['fixed_layout']['webcam']:
        center = point(camera['position'])
        arc = [point({'x': camera['position']['x'] + camera['range_m'] * math.cos(a),
                      'y': camera['position']['y'] + camera['range_m'] * math.sin(a)})
               for a in [camera['yaw_rad'] - camera['fov_rad'] / 2 + camera['fov_rad'] * i / 50 for i in range(51)]]
        draw.line([center] + arc + [center], fill='#d68582', width=3)
    for entry in report['entities']:
        x, y = point(entry['position'])
        color = {'treat': '#408aff', 'cloak': '#39b8e1', 'hourglass': '#d9901f', 'candy': '#bc3c79'}[entry['kind']]
        radius = (entry.get('radius_m') or entry.get('pickup_radius_m') or .3) / pgm.res * scale
        draw.ellipse((x - radius, y - radius, x + radius, y + radius), outline=color, width=3)
        draw.line((x - 6, y, x + 6, y), fill=color, width=3)
        draw.line((x, y - 6, x, y + 6), fill=color, width=3)
        draw.text((x + 9, y - 16), entry['id'], fill=color, stroke_width=1, stroke_fill='white')
    draw.text((border, 14), 'LEVEL 5 - actual PGM; unchanged 25-degree fans; pickup/pad circles', fill='white')
    image.save(destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'artifacts/art-preview/level5/geometry')
    args = parser.parse_args()
    report, pgm = audit()
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / 'placement-report.json').write_text(json.dumps(report, indent=2) + '\n')
    annotate(report, pgm, args.output / 'placement-map.png')
    print(json.dumps({'passed': True, 'output': str(args.output), 'reachable': list(report['paths']),
                      'fixed_house_thresholds': [t['threshold'] for t in report['level5']['treats']],
                      'warnings': report['warnings']}, indent=2))


if __name__ == '__main__':
    main()
