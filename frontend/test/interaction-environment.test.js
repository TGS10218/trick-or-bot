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
  const houseYaw = getLevelTheme(2).interactions.treat.houseYawRad ?? 0;
  close(doorDirection.x, Math.sin(houseYaw)); close(doorDirection.z, Math.cos(houseYaw));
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
  for (const entry of catalog.levels.filter(item => ![2, 3, 4, 5].includes(item.session.lv))) {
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
    assert.ok(left.window.material.emissiveIntensity > 0, 'the left window is its first progress light');
    assert.equal(right.celebration.visible, false); // Lv4 adds no fireworks.
    assert.equal(art.items.get('cloak-4-1').group.visible, false);
    assert.equal(art.items.get('hourglass-4-1').group.visible, true);
    art.setPreviewState({ ...base, round: 'new-round' });
    assert.equal(right.group.userData.visualStage, 0); assert.equal(left.group.userData.visualStage, 0);
    assert.equal(art.items.get('cloak-4-1').group.visible, true);
  } finally { disposeScene(art.group); }
});

test('level 4 left cat perches on its house while the pad, webcam anchor and full 25° fan remain authoritative', () => {
  const level4 = catalog.levels.find(item => item.session.lv === 4).session;
  const theme = getLevelTheme(4), before = JSON.stringify(level4);
  const art = createInteractionEnvironment(level4, theme, { labels: false });
  try {
    art.group.updateMatrixWorld(true);
    const house = art.treats.get('treat-4-2'), watcher = art.webcams.get('webcam-2-1');
    const zone = level4.artZones.webcam.find(item => item.id === 'webcam-2-1');
    const rule = level4.treatZones.find(item => item.id === 't2');
    assert.equal(art.treats.size, 2); assert.equal(art.webcams.size, 2);
    assert.equal(watcher.body.parent, house.roofPerch);
    assert.equal(house.roofPerch.parent, house.house);
    assert.equal(watcher.figure.name, 'binocular-cottage-cat');
    assert.equal(watcher.fan.parent, watcher.group);
    assert.equal(watcher.border.parent, watcher.group);
    assert.deepEqual(watcher.group.getWorldPosition(new THREE.Vector3()).toArray(),
      [zone.position.x, 0, -zone.position.y]);
    assert.deepEqual(art.markers.getObjectByName(`coordinate-${zone.id}`).position.toArray(),
      [zone.position.x, 0, -zone.position.y]);
    assert.deepEqual(house.pad.getWorldPosition(new THREE.Vector3()).toArray(), [rule.x, 0, -rule.y]);
    assert.equal(house.pad.getObjectByName('authoritative-treat-pad').geometry.parameters.radius, rule.r);
    assert.equal(rule.r, .30); assert.equal(rule.hold, 4);

    const worldFeet = watcher.body.localToWorld(new THREE.Vector3(0, watcher.footHeight, 0));
    assert.ok(worldFeet.distanceTo(house.roofPerch.getWorldPosition(new THREE.Vector3())) < 1e-6,
      'the seated cat touches the roof without moving the detection anchor');
    // Only the visual assembly advances into the opened wall section. The
    // functional webcam still starts at the unchanged session anchor above.
    const housePosition = house.house.getWorldPosition(new THREE.Vector3());
    for (const [index, expected] of [-4.465, 0, -1.211].entries()) close(housePosition.getComponent(index), expected);
    close(house.house.scale.x, .552);
    const doorPosition = house.door.getWorldPosition(new THREE.Vector3());
    const toPad = house.pad.getWorldPosition(new THREE.Vector3()).sub(doorPosition).setY(0).normalize();
    const doorFacing = new THREE.Vector3(0, 0, 1).transformDirection(house.house.matrixWorld);
    assert.ok(doorFacing.dot(toPad) > .99999, 'the shifted cottage door faces the stationary pad');
    assert.equal(art.wallReplacements.length, 1);
    const replacement = art.wallReplacements[0];
    for (const [key, expected] of Object.entries({ minX: -4.665, maxX: -4.215, minZ: -1.286, maxZ: -1.136 })) {
      close(replacement[key], expected);
    }
    const scale = watcher.body.getWorldScale(new THREE.Vector3());
    for (const component of scale.toArray()) close(component, theme.interactions.watcher.modelScale);
    const catFacing = new THREE.Vector3(0, 0, 1).transformDirection(watcher.body.matrixWorld);
    close(catFacing.x, Math.cos(zone.yaw_rad)); close(catFacing.z, -Math.sin(zone.yaw_rad));
    const vertices = watcher.fan.geometry.attributes.position;
    const first = new THREE.Vector3().fromBufferAttribute(vertices, 1);
    const last = new THREE.Vector3().fromBufferAttribute(vertices, vertices.count - 1);
    close(Math.hypot(first.x, first.z), zone.range_m);
    close(Math.hypot(last.x, last.z), zone.range_m);
    close(Math.atan2(last.x, last.z) - Math.atan2(first.x, first.z), zone.fov_rad);
    close(zone.fov_rad, 25 * Math.PI / 180);
    const origin = new THREE.Vector3().fromBufferAttribute(vertices, 0).applyMatrix4(watcher.fan.matrixWorld);
    close(origin.x, zone.position.x); close(origin.z, -zone.position.y);

    const bodyBefore = watcher.body.matrixWorld.toArray(), fanBefore = watcher.fan.matrixWorld.toArray();
    art.setPreviewState({ round: 'perch', status: 'authoritative',
      webcams: [{ id: zone.id, detected: true }] });
    art.update(.25); art.group.updateMatrixWorld(true);
    assert.equal(watcher.group.userData.detected, true);
    assert.ok(watcher.figure.position.y > 0, 'the perched cat still consumes its existing detection state');
    assert.deepEqual(watcher.body.matrixWorld.toArray(), bodyBefore);
    assert.deepEqual(watcher.fan.matrixWorld.toArray(), fanBefore);
    assert.equal(art.webcams.get('webcam-3-2').group.userData.detected, false);
    art.setPreviewState({ round: 'restarted', status: 'authoritative' });
    assert.equal(watcher.figure.position.y, 0);
    assert.equal(watcher.group.userData.detected, false);
    let catCount = 0;
    art.group.traverse(node => {
      if (['binocular-fluffy-cat', 'binocular-cottage-cat'].includes(node.name)) catCount++;
      assert.ok(!node.isLight);
    });
    assert.equal(catCount, 2, 'the left cat has one owner and no duplicate remains at its old pedestal');
    const visualBox = new THREE.Box3().setFromObject(watcher.body);
    assert.ok(art.exclusions.some(area => area.minX <= visualBox.min.x && area.maxX >= visualBox.max.x &&
      area.minZ <= visualBox.min.z && area.maxZ >= visualBox.max.z), 'exterior foliage reserves the perched visual');
    assert.equal(JSON.stringify(level4), before, 'visual composition never mutates rule or observation coordinates');
  } finally { disposeScene(art.group); }
});

test('only the level 4 left house uses window, door and lantern for its three independent progress stages', () => {
  const four = catalog.levels.find(item => item.session.lv === 4).session;
  const five = catalog.levels.find(item => item.session.lv === 5).session;
  const art = createInteractionEnvironment(four, getLevelTheme(4), { labels: false });
  const level5 = createInteractionEnvironment(five, getLevelTheme(5), { labels: false });
  try {
    const left = art.treats.get('treat-4-2'), right = art.treats.get('treat-2-1');
    assert.equal(left.lamps.length, 3);
    assert.equal(left.lamps[0], left.window);
    assert.deepEqual(left.lamps.map(lamp => lamp.userData.progressPart), ['window', 'door', 'roof-lantern']);
    assert.deepEqual(left.lamps.map(lamp => lamp.userData.progressStage), [1, 2, 3]);
    assert.equal(new Set(left.lamps.map(lamp => lamp.material)).size, 3);
    assert.ok(left.house.getObjectByName('reference-mushroom-watchpost-cottage'));
    assert.ok(art.webcams.get('webcam-2-1').figure.getObjectByName('cottage-cat-golden-binoculars'));
    for (const stage of [0, 1, 2, 3, 3, 2, 0]) {
      art.setPreviewState({ round: 'lights', status: 'authoritative',
        treat: [{ id: 't1', stage: 1 }, { id: 't2', stage, completed: stage === 3 }] });
      assert.deepEqual(left.lamps.map(lamp => lamp.material.emissiveIntensity > 0),
        [stage > 0, stage > 1, stage > 2]);
      assert.deepEqual(left.progressGlows.map(glow => glow.visible), [stage > 0, stage > 1, stage > 2]);
      assert.equal(right.lamps.filter(lamp => lamp.material.emissiveIntensity > 0).length, 1);
      assert.equal(right.window.material.emissiveIntensity, 0);
    }
    art.setPreviewState({ round: 'new-round', status: 'authoritative' });
    assert.ok(left.lamps.every(lamp => lamp.material.emissiveIntensity === 0));
    assert.ok(left.progressGlows.every(glow => !glow.visible));
    for (const model of [right, ...level5.treats.values()]) {
      assert.equal(model.house.getObjectByName('reference-mushroom-watchpost-cottage'), undefined);
      assert.notEqual(model.lamps[0], model.window, 'right house and level 5 keep their existing three roof lamps');
      assert.equal(model.lamps.length, 3);
      assert.equal(model.window.material.emissiveIntensity, 0);
    }
    for (const env of [art, level5]) {
      const rightWatcher = env.webcams.get('webcam-3-2');
      assert.equal(rightWatcher.body.parent, rightWatcher.group);
    }
    const oldStyleLeft = level5.webcams.get('webcam-2-1');
    assert.equal(oldStyleLeft.body.parent, oldStyleLeft.group, 'level 5 keeps its separate watcher');
    assert.equal(oldStyleLeft.figure.name, 'binocular-sleepy-cat');
    assert.equal(art.webcams.get('webcam-3-2').figure.name, 'binocular-fluffy-cat');
  } finally { disposeScene(art.group); disposeScene(level5.group); }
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

test('level 4 wall-mounted cottage preserves level 5 placement and all shared functional transforms', () => {
  const four = catalog.levels.find(item => item.session.lv === 4).session;
  const five = catalog.levels.find(item => item.session.lv === 5).session;
  const before = JSON.stringify(four), themeBefore = JSON.stringify(getLevelTheme(4));
  assert.deepEqual(five.artZones, four.artZones);
  assert.deepEqual(five.treatZones, four.treatZones);
  assert.deepEqual(five.map, four.map);
  const a = createInteractionEnvironment(four, getLevelTheme(4), { labels: false });
  const b = createInteractionEnvironment(five, getLevelTheme(5), { labels: false });
  try {
    for (const env of [a, b]) { env.group.updateMatrixWorld(true); assert.equal(env.treats.size, 2); assert.equal(env.webcams.size, 2); assert.equal(env.items.size, 2); }
    for (const [id, original] of a.treats) {
      const final = b.treats.get(id);
      // Only the level 4 left house/cat moves into its own visual wall opening.
      // Level 5 retains its previous left cottage placement and separate cat.
      const transformKeys = id === 'treat-4-2' ? ['group', 'pad', 'fence']
        : ['group', 'house', 'pad', 'door', 'fence'];
      for (const key of transformKeys) {
        if (!original[key]) { assert.equal(final[key], original[key]); continue; }
        assert.deepEqual(final[key].matrixWorld.toArray(), original[key].matrixWorld.toArray(), `${id} ${key} transform`);
      }
      if (id !== 'treat-4-2') {
        assert.deepEqual(final.house.localToWorld(new THREE.Vector3(.1, .025, .45)).toArray(),
          original.house.localToWorld(new THREE.Vector3(.1, .025, .45)).toArray(), `${id} threshold`);
      } else {
        const oldPosition = final.house.getWorldPosition(new THREE.Vector3());
        for (const [index, expected] of [-4.87, 0, -1.761].entries()) close(oldPosition.getComponent(index), expected);
        close(final.house.rotation.y, Math.atan2(1.28, .95));
        assert.notDeepEqual(final.house.matrixWorld.toArray(), original.house.matrixWorld.toArray());
      }
      assert.equal(final.pad.getObjectByName('authoritative-treat-pad').geometry.parameters.radius,
        original.pad.getObjectByName('authoritative-treat-pad').geometry.parameters.radius);
      assert.equal(final.lamps.length, 3);
    }
    for (const [id, original] of a.webcams) {
      const final = b.webcams.get(id);
      assert.deepEqual(final.group.matrixWorld.toArray(), original.group.matrixWorld.toArray());
      assert.deepEqual(Array.from(final.fan.geometry.attributes.position.array), Array.from(original.fan.geometry.attributes.position.array));
    }
    assert.equal(a.wallReplacements.length, 1);
    assert.equal(b.wallReplacements.length, 0);
    for (const [env, source] of [[a, four], [b, five]]) for (const item of source.items) {
      assert.deepEqual(env.items.get(item.id).group.getWorldPosition(new THREE.Vector3()).toArray(),
        [item.position.x, 0, -item.position.y], `${item.id} remains at its level-specific source position`);
    }
    const state = { round: 'five', status: 'authoritative', treat: [{ id: 't2', stage: 0 }, { id: 't1', stage: 0 }] };
    b.setPreviewState(state);
    b.setPreviewState({ ...state, treat: [{ id: 't2', stage: 3, completed: true }, { id: 't1', stage: 1 }],
      webcams: [{ id: 'webcam-2-1', detected: false }, { id: 'webcam-3-2', detected: true }],
      items: five.items.map(item => ({ id: item.id, collected: item.kind === 'cloak' })) });
    const left = b.treats.get('treat-4-2'), right = b.treats.get('treat-2-1');
    assert.equal(left.lamps.filter(lamp => lamp.material.emissiveIntensity > 0).length, 3);
    assert.ok(left.window.material.emissiveIntensity > 0);
    assert.equal(right.lamps.filter(lamp => lamp.material.emissiveIntensity > 0).length, 1);
    assert.equal(right.window.material.emissiveIntensity, 0);
    assert.equal(left.celebration.visible, false);
    assert.equal(b.webcams.get('webcam-2-1').group.userData.detected, false);
    assert.equal(b.webcams.get('webcam-3-2').group.userData.detected, true);
    for (const item of five.items) assert.equal(b.items.get(item.id).group.visible, item.kind !== 'cloak');
    assert.ok([...a.treats.values()].every(model => model.group.userData.visualStage === 0));
    b.setPreviewState({ ...state, round: 'restarted' });
    assert.ok([...b.treats.values()].every(model => model.group.userData.visualStage === 0));
    assert.ok([...b.items.values()].every(model => model.group.visible));
    assert.equal(JSON.stringify(four), before); assert.equal(JSON.stringify(getLevelTheme(4)), themeBefore);
  } finally { disposeScene(a.group); disposeScene(b.group); }
});

test('disposing the combined cottage releases its reparented cat and shared felt resources once', () => {
  const four = catalog.levels.find(item => item.session.lv === 4).session;
  const art = createInteractionEnvironment(four, getLevelTheme(4), { labels: false });
  const resources = new Set(), catResources = new Set(), counts = new Map();
  const collect = (root, target) => root.traverse(node => {
    if (node.geometry) target.add(node.geometry);
    for (const material of [].concat(node.material ?? [])) {
      target.add(material);
      for (const value of Object.values(material)) if (value?.isTexture) target.add(value);
    }
  });
  collect(art.group, resources);
  collect(art.webcams.get('webcam-2-1').body, catResources);
  assert.ok(catResources.size > 0);
  assert.ok([...catResources].every(resource => resources.has(resource)));
  for (const resource of resources) resource.addEventListener('dispose', () => {
    counts.set(resource, (counts.get(resource) ?? 0) + 1);
  });
  disposeScene(art.group);
  assert.equal(counts.size, resources.size);
  assert.ok([...counts.values()].every(count => count === 1));
});
