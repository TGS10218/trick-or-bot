// 바깥 장식 배치가 지도 영역과 모델 발자국을 보호하고 결정적으로 만들어지는지 검사.

import assert from 'node:assert/strict';
import test from 'node:test';
import { existsSync, readFileSync } from 'node:fs';
import { planExterior, isExteriorPlacementSafe } from '../src/game/exteriorLayout.js';

const map = { w: 93, h: 121, res: 0.05, ox: -5.015, oy: -2.364 };
const distance = (x, z, box) => Math.hypot(
  Math.max(box.minX - x, 0, x - box.maxX), Math.max(box.minZ - z, 0, z - box.maxZ),
);

test('exterior protects the full PGM rectangle and every model footprint, including ambiguous wall openings', () => {
  const plan = planExterior(map);
  for (const [key, value] of Object.entries({ minX: -5.015, maxX: -0.365, minZ: -3.686, maxZ: 2.364 })) {
    assert.ok(Math.abs(plan.bounds[key] - value) < 1e-10, `${key} must follow the session's X=x, Z=-y conversion`);
  }
  assert.ok(plan.placements.length > 150);
  for (const p of plan.placements) {
    assert.ok(isExteriorPlacementSafe(p, plan.bounds, [], plan.borderGap), `${p.kind}/${p.cluster} must remain completely outside the map`);
    assert.ok(distance(p.x, p.z, plan.bounds) > p.radius + 0.12);
    assert.ok(p.x - p.radius >= plan.groundBounds.minX && p.x + p.radius <= plan.groundBounds.maxX);
    assert.ok(p.z - p.radius >= plan.groundBounds.minZ && p.z + p.radius <= plan.groundBounds.maxZ);
  }
  // A false/open occupancy perimeter cannot affect exterior classification.
  assert.deepEqual(planExterior({ ...map, occ: 'AAAA' }), plan);
});

test('all sides, all corners and all distance bands receive deterministic uneven clusters without changing inputs', () => {
  const settings = Object.freeze({ seed: 41, borderGap: 0.2 });
  const before = structuredClone(map);
  const first = planExterior(Object.freeze(map), settings);
  assert.deepEqual(first, planExterior(map, settings));
  assert.notDeepEqual(first.placements, planExterior(map, { seed: 42 }).placements);
  assert.deepEqual(map, before);
  for (const side of ['west', 'east', 'north', 'south']) {
    for (const band of ['near', 'mid', 'far']) assert.ok(first.placements.some(p => p.side === side && p.band === band));
  }
  for (const sx of [-1, 1]) for (const sz of [-1, 1]) {
    assert.ok(first.placements.some(p => p.cluster === `corner-${sx}-${sz}`));
  }
  assert.ok(new Set(first.placements.map(p => p.scale)).size > 30);
  assert.ok(new Set(first.placements.map(p => p.yaw)).size > 30);
});

test('near belt and camera-facing southern corners stay below the foreground height limit', () => {
  const plan = planExterior(map);
  for (const p of plan.placements) {
    const front = p.z + p.radius >= plan.foregroundLowZone.minZ
      && distance(p.x, p.z, plan.bounds) - p.radius < plan.foregroundLowZone.maxDistance;
    if (p.band === 'near' || front) assert.ok(p.maxHeight <= 0.35 + 1e-10, `${p.cluster} would obscure a foreground character`);
  }
  assert.ok(plan.placements.some(p => p.band === 'mid' && p.maxHeight > 0.7), 'distant houses must retain a three-dimensional silhouette');
});

test('explicit functional-art circle and box reservations protect the complete object footprint', () => {
  const unreserved = planExterior(map);
  const house = unreserved.placements.find(p => p.kind === 'house' && p.side === 'west');
  const exclusions = [
    { x: house.x, z: house.z, radius: 1.15 },
    { minX: -2, maxX: 1, minZ: 2.5, maxZ: 5.8 },
  ];
  const before = structuredClone(exclusions);
  const reserved = planExterior(map, {}, exclusions);
  assert.ok(reserved.placements.length < unreserved.placements.length);
  assert.equal(reserved.exclusionCount, 2);
  for (const p of reserved.placements) assert.ok(isExteriorPlacementSafe(p, reserved.bounds, exclusions, reserved.borderGap));
  assert.deepEqual(exclusions, before);
  assert.throws(() => planExterior(map, {}, [{ x: 3, z: 2, radius: NaN }]), /exclusions/);
  assert.throws(() => planExterior(map, {}, [{ minX: 3, maxX: 2, minZ: 0, maxZ: 1 }]), /bounds/);
});

test('model footprint overrides govern the actual radius and height and larger models remain outside', () => {
  const plan = planExterior(map, { footprints: { house: { radius: 1.4, height: 1.8 } } });
  for (const p of plan.placements.filter(p => p.kind === 'house')) {
    assert.equal(p.radius, 1.4 * p.scale);
    assert.equal(p.maxHeight, 1.8 * p.scale);
    assert.ok(isExteriorPlacementSafe(p, plan.bounds, [], plan.borderGap));
  }
});

const previewPath = new URL('../.art-preview/session.json', import.meta.url);
test('all exported level sessions share the same conservative exterior layout', {
  skip: !existsSync(previewPath) && 'Generate the offline preview session first.',
}, () => {
  const payload = JSON.parse(readFileSync(previewPath, 'utf8'));
  const base = planExterior((payload.session ?? payload).map);
  for (const level of payload.levels ?? []) assert.deepEqual(planExterior(level.session.map), base);
});
