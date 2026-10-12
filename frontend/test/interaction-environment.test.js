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
  for (const entry of catalog.levels.filter(item => item.session.lv !== 2)) {
    const other = createInteractionEnvironment(entry.session, getLevelTheme(entry.session.lv), { labels: false });
    assert.equal(other.treats.size + other.webcams.size, 0); disposeScene(other.group);
  }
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
