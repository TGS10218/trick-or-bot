import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import * as THREE from 'three';
import { createInteractionEnvironment } from '../src/game/createInteractionEnvironment.js';
import { createExteriorEnvironment } from '../src/game/createExteriorEnvironment.js';
import { getLevelTheme } from '../src/game/levelThemes.js';
import { disposeScene } from '../src/game/sceneResources.js';

const catalog = JSON.parse(readFileSync(new URL('../.art-preview/session.json', import.meta.url)));
const session = catalog.levels.find(item => item.session.lv === 2).session;
const close = (actual, expected) => assert.ok(Math.abs(actual - expected) < 1e-6, `${actual} != ${expected}`);

test('only configured decorations appear; pad, crow and fan preserve shared map coordinates', () => {
  const before = JSON.stringify(session);
  const art = createInteractionEnvironment(session, getLevelTheme(2), { labels: false });
  assert.equal(art.treats.size, 1); assert.equal(art.webcams.size, 1);
  const treatZone = session.artZones.treat[0], webcamZone = session.artZones.webcam[0];
  const house = art.treats.get(treatZone.id), watcher = art.webcams.get(webcamZone.id);
  art.group.updateMatrixWorld(true);
  assert.deepEqual(house.pad.getWorldPosition(new THREE.Vector3()).toArray(),
    [treatZone.position.x, 0, -treatZone.position.y]);
  const origin = watcher.group.getWorldPosition(new THREE.Vector3());
  assert.deepEqual(origin.toArray(), [webcamZone.position.x, 0, -webcamZone.position.y]);
  const tip = new THREE.Vector3(0, 0, webcamZone.range_m).applyMatrix4(watcher.group.matrixWorld).sub(origin);
  close(tip.x, Math.cos(webcamZone.yaw_rad) * webcamZone.range_m);
  close(tip.z, -Math.sin(webcamZone.yaw_rad) * webcamZone.range_m);
  assert.ok(house.house.getWorldPosition(new THREE.Vector3()).x > treatZone.position.x);
  const doorDirection = new THREE.Vector3(0, 0, 1).transformDirection(house.house.matrixWorld);
  close(doorDirection.x, -1); close(doorDirection.z, 0);
  for (const stage of [0, 1, 2, 3, 3, 0]) {
    art.setPreviewState({ treat: [{ id: treatZone.id, stage }], webcam: [{ id: webcamZone.id, detected: true }] }, true);
    assert.equal(house.lamps.filter(lamp => lamp.material.emissiveIntensity > 0).length, stage);
  }
  // Live renderer supplies no preview state: lamps/window stay off, independent of poses.
  art.setPreviewState();
  assert.equal(house.group.userData.visualStage, 0);
  assert.equal(art.markers.visible, false);
  assert.equal(JSON.stringify(session), before);
  disposeScene(art.group);
  for (const entry of catalog.levels.filter(item => ![2, 3, 4].includes(item.session.lv))) {
    const other = createInteractionEnvironment(entry.session, getLevelTheme(entry.session.lv), { labels: false });
    assert.equal(other.treats.size + other.webcams.size, 0); disposeScene(other.group);
  }
});

test('level 4 keeps two independent houses and hides only the collected item by ID', () => {
  const level4 = structuredClone(catalog.levels.find(item => item.session.lv === 4).session);
  const level3 = catalog.levels.find(item => item.session.lv === 3).session;
  assert.deepEqual(level4.artZones.webcam, level3.artZones.webcam);
  assert.deepEqual(level4.artZones.treat[0], level3.artZones.treat[0]);
  level4.artZones.treat.reverse(); // State matching must not depend on array order.
  const art = createInteractionEnvironment(level4, getLevelTheme(4), { labels: false });
  try {
    assert.equal(art.treats.size, 2); assert.equal(art.webcams.size, 2); assert.equal(art.items.size, 2);
    const right = art.treats.get('treat-2-1'), left = art.treats.get('treat-4-2');
    const base = { status: 'authoritative', round: 'level4', treat: [{ id: 't2', stage: 0 }, { id: 't1', stage: 0 }] };
    art.setPreviewState(base);
    art.setPreviewState({ ...base, treat: [{ id: 't2', stage: 1 }, { id: 't1', stage: 3, completed: true }],
      items: [{ id: 'cloak-4-1', collected: true }, { id: 'hourglass-4-1', collected: false }] });
    assert.equal(right.lamps.filter(n => n.material.emissiveIntensity > 0).length, 3);
    assert.equal(left.lamps.filter(n => n.material.emissiveIntensity > 0).length, 1);
    assert.equal(right.window.material.emissiveIntensity > 0, true);
    assert.equal(left.window.material.emissiveIntensity, 0);
    assert.equal(right.celebration.visible, false); // Lv4 adds no fireworks.
    assert.equal(art.items.get('cloak-4-1').group.visible, false);
    assert.equal(art.items.get('hourglass-4-1').group.visible, true);
    art.setPreviewState({ ...base, round: 'new-round' });
    assert.equal(right.group.userData.visualStage, 0); assert.equal(left.group.userData.visualStage, 0);
    assert.equal(art.items.get('cloak-4-1').group.visible, true);
  } finally { disposeScene(art.group); }
});

test('exterior reserves the complete house, pad, pedestal and fan instead of hiding functional-looking art', () => {
  const theme = getLevelTheme(2);
  const art = createInteractionEnvironment(session, theme, { labels: false });
  const exterior = createExteriorEnvironment(session.map, theme, { exclusions: art.exclusions });
  for (const placement of exterior.group.userData.plan.placements) for (const area of art.exclusions) {
    const dx = Math.max(area.minX - placement.x, 0, placement.x - area.maxX);
    const dz = Math.max(area.minZ - placement.z, 0, placement.z - area.maxZ);
    assert.ok(Math.hypot(dx, dz) > placement.radius);
  }
  // These shapes add no light that could alter the existing game flashlight.
  art.group.traverse(node => assert.ok(!node.isLight));
  disposeScene(art.group); disposeScene(exterior.group);
});

test('level 3 has two independent 25° fans, one anchored treat house and authoritative hourglass visibility', () => {
  const level3 = catalog.levels.find(item => item.session.lv === 3).session;
  const art = createInteractionEnvironment(level3, getLevelTheme(3), { labels: false });
  try {
    assert.equal(art.treats.size, 1); assert.equal(art.webcams.size, 2); assert.equal(art.items.size, 1);
    assert.deepEqual(level3.artZones.treat[0].position, session.artZones.treat[0].position);
    const leftZone = level3.artZones.webcam[0];
    for (const key of ['position', 'yaw_rad', 'range_m']) assert.deepEqual(leftZone[key], session.artZones.webcam[0][key]);
    for (const zone of level3.artZones.webcam) {
      close(zone.fov_rad, 25 * Math.PI / 180);
      const marker = art.markers.getObjectByName(`coordinate-${zone.id}`);
      const rays = marker.children.filter(node => node.name === 'fan-boundary');
      assert.equal(rays.length, 2);
      const angle = ray => { const p = ray.geometry.attributes.position; return Math.atan2(-p.getZ(1), p.getX(1)); };
      close(Math.abs(Math.atan2(Math.sin(angle(rays[1]) - angle(rays[0])), Math.cos(angle(rays[1]) - angle(rays[0])))), zone.fov_rad);
    }
    const house = [...art.treats.values()][0], [left, right] = [...art.webcams.values()];
    const item = [...art.items.values()][0], itemId = level3.items[0].id;
    const state = (stage, detected, collected = false) => ({ round: 'test', status: 'authoritative',
      treat: [{ id: level3.artZones.treat[0].rule_id, stage, completed: stage === 3 }],
      webcams: level3.artZones.webcam.map((zone, index) => ({ id: zone.id, detected: detected[index] })),
      items: [{ id: itemId, collected }] });
    art.setPreviewState(state(0, [false, false]), true);
    art.setPreviewState(state(1, [true, false]));
    assert.equal(house.group.userData.visualStage, 1);
    assert.equal(left.group.userData.detected, true); assert.equal(right.group.userData.detected, false);
    art.setPreviewState(state(2, [true, true]));
    art.setPreviewState(state(3, [false, true], true));
    assert.equal(left.group.userData.detected, false); assert.equal(right.group.userData.detected, true);
    assert.equal(house.celebration.visible, true); assert.equal(item.group.visible, false);
    art.update(3); assert.equal(house.celebration.visible, false);
    art.setPreviewState(state(3, [false, true], true));
    assert.equal(house.celebration.visible, false, 'repeated complete messages do not restart celebration');
    art.setPreviewState({ ...state(0, [false, false]), round: 'next' });
    assert.equal(house.group.userData.visualStage, 0); assert.equal(item.group.visible, true);
  } finally { disposeScene(art.group); }
});
