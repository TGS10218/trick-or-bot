// 집·파수꾼·모래시계·망토 모델이 명시된 시각 상태만 보여 주고 판정을 추측하지 않는지 검사.

import assert from 'node:assert/strict';
import test from 'node:test';
import * as THREE from 'three';
import {
  createTreatHouseModel, createWatcherModel, createHourglassModel,
  createCloakModel, disposeArtObject,
} from '../src/game/interactionModels.js';
import { getLevelTheme } from '../src/game/levelThemes.js';

test('all five house skins have exactly three lamps and show only explicit visual stages', () => {
  for (let themeLevel = 1; themeLevel <= 5; themeLevel++) {
    const model = createTreatHouseModel({ themeLevel });
    try {
      assert.equal(model.lamps.length, 3, `theme ${themeLevel}`);
      assert.equal(new Set(model.lamps.map(lamp => lamp.material)).size, 3);
      const order = [0, 1, 2, 3, 0, 3, 1];
      for (const stage of order) {
        model.setVisualState({ stage });
        assert.deepEqual(model.lamps.map(lamp => lamp.material.emissiveIntensity > 0),
          [stage >= 1, stage >= 2, stage >= 3]);
        assert.equal(model.window.material.emissiveIntensity > 0, stage === 3);
      }
      model.setVisualState({ stage: 3, enabled: false });
      assert.equal(model.pad.visible, false);
      assert.ok(model.lamps.every(lamp => lamp.material.emissiveIntensity === 0));
      assert.equal(model.window.material.emissiveIntensity, 0);
      model.setVisualState();
      assert.equal(model.pad.visible, true);
      assert.ok(model.lamps.every(lamp => lamp.material.emissiveIntensity === 0));
    } finally { disposeArtObject(model.group); }
  }
});

test('pad remains the local origin independently of house artwork and visual stage', () => {
  const model = createTreatHouseModel({ themeLevel: 4 });
  try {
    assert.deepEqual(model.pad.position.toArray(), [0, 0, 0]);
    assert.notDeepEqual(model.house.position.toArray(), model.pad.position.toArray());
    // A later adapter can set the parent transform from verified configuration.
    // Changing appearance must not shift that transform or the pad anchor.
    model.group.position.set(7, 0, -9);
    model.group.rotation.y = 0.72;
    model.group.updateMatrixWorld(true);
    const before = model.pad.getWorldPosition(new THREE.Vector3());
    for (const stage of [1, 2, 3, 0]) {
      model.setVisualState({ stage });
      model.group.updateMatrixWorld(true);
      assert.deepEqual(model.pad.getWorldPosition(new THREE.Vector3()).toArray(), before.toArray());
    }
  } finally { disposeArtObject(model.group); }
});

test('watcher requires explicit visual fan dimensions and does not infer detection from a position', () => {
  assert.throws(() => createWatcherModel(), TypeError);
  assert.throws(() => createWatcherModel({ fanRadius: 2 }), TypeError);
  assert.throws(() => createWatcherModel({ fanRadius: -1, fanAngleRad: Math.PI }), TypeError);
  assert.throws(() => createWatcherModel({ fanRadius: 2, fanAngleRad: 8 }), TypeError);
  const watcher = createWatcherModel({ fanRadius: 1.25, fanAngleRad: Math.PI / 2 });
  try {
    const before = Array.from(watcher.fan.geometry.attributes.position.array);
    watcher.setVisualState({ detected: true });
    const alertColor = watcher.fan.material.color.getHex();
    assert.equal(alertColor, 0xff1a14);
    assert.deepEqual(Array.from(watcher.fan.geometry.attributes.position.array), before);
    // Only the declared visual state is read. No game-state/API fields required.
    const explicitVisualState = new Proxy({ detected: false, visible: true }, {
      get(target, field) {
        assert.ok(['detected', 'visible'].includes(field), `unexpected state field ${String(field)}`);
        return target[field];
      },
    });
    watcher.setVisualState(explicitVisualState);
    assert.notEqual(watcher.fan.material.color.getHex(), alertColor);
    assert.deepEqual(watcher.group.position.toArray(), [0, 0, 0]);
  } finally { disposeArtObject(watcher.group); }
});

test('each webcam fan becomes clear red independently and restores its exact idle style after clearing', () => {
  const style = watcher => [watcher.fan.material.color.getHex(), watcher.fan.material.opacity,
    watcher.border.material.color.getHex(), watcher.border.material.opacity];
  for (const themeLevel of [1, 2, 3, 4, 5]) {
    const watchers = [0, 1].map(() => createWatcherModel({ themeLevel, fanRadius: 1.8, fanAngleRad: 25 * Math.PI / 180 }));
    try {
      const [left, right] = watchers, idle = style(left);
      const geometry = Array.from(left.fan.geometry.attributes.position.array);
      assert.notEqual(left.fan.material, right.fan.material);
      assert.notEqual(left.border.material, right.border.material);
      assert.ok(left.fan.material.isMeshBasicMaterial);
      left.setVisualState({ detected: true }); left.update(.12);
      assert.equal(left.fan.material.color.getHex(), 0xff1a14);
      assert.ok(left.fan.material.opacity >= .45 && left.fan.material.opacity > idle[1] * 3);
      assert.equal(left.border.material.color.getHex(), 0xff3329);
      assert.ok(left.border.material.opacity >= .8);
      assert.deepEqual(style(right), idle, 'other camera remains idle');
      right.setVisualState({ detected: true });
      left.setVisualState({ detected: false }); left.update(.12);
      assert.deepEqual(style(left), idle, 'normal no-detection restores the original color and brightness');
      assert.equal(right.group.userData.detected, true, 'one camera clearing never clears another');
      assert.deepEqual(Array.from(left.fan.geometry.attributes.position.array), geometry, 'warning does not alter FOV');
      right.setVisualState({ detected: false }); right.update(1);
      assert.deepEqual(style(right), idle, 'timeout uses the same idle reset');
    } finally { watchers.forEach(watcher => disposeArtObject(watcher.group)); }
  }
});

test('item visibility is explicit and requires no pickup, timer, or candy-list data', () => {
  for (const create of [createHourglassModel, createCloakModel]) {
    const item = create();
    try {
      assert.deepEqual(item.group.position.toArray(), [0, 0, 0]);
      for (const visible of [false, true, false]) {
        const state = new Proxy({ visible }, {
          get(target, field) {
            assert.equal(field, 'visible');
            return target[field];
          },
        });
        item.setVisualState(state);
        assert.equal(item.group.visible, visible);
      }
    } finally { disposeArtObject(item.group); }
  }
});

test('shared art geometry, materials and felt texture are each disposed once', () => {
  const house = createTreatHouseModel({ themeLevel: 5 });
  const resources = new Set();
  house.group.traverse(node => {
    if (node.geometry) resources.add(node.geometry);
    for (const material of [].concat(node.material ?? [])) {
      resources.add(material);
      for (const value of Object.values(material)) if (value?.isTexture) resources.add(value);
    }
  });
  assert.ok(resources.size > 0);
  const counts = new Map();
  for (const resource of resources) resource.addEventListener('dispose', () => {
    counts.set(resource, (counts.get(resource) ?? 0) + 1);
  });
  disposeArtObject(house.group);
  assert.equal(counts.size, resources.size);
  assert.ok([...counts.values()].every(count => count === 1));
});

test('configured pad radius stays exact while east-side house and south fence keep the approach open', () => {
  const radius = 0.3;
  const model = createTreatHouseModel({
    themeLevel: 2,
    padRadius: radius,
    appearance: {
      houseOffset: [0.63, 0], houseYawRad: -Math.PI / 2, houseScale: 0.6,
      fence: { minX: -0.35, maxX: 0.97, z: 0.38, height: 0.12 },
    },
  });
  try {
    model.group.updateMatrixWorld(true);
    const fill = model.pad.getObjectByName('authoritative-treat-pad');
    assert.equal(fill.geometry.parameters.radius, radius);
    assert.deepEqual(model.pad.position.toArray(), [0, 0, 0]);
    const houseBox = new THREE.Box3().setFromObject(model.house);
    const fenceBox = new THREE.Box3().setFromObject(model.fence);
    assert.ok(houseBox.min.x > radius, 'building leaves the whole pad clear');
    assert.ok(fenceBox.min.z > radius, 'low fence stays south of the pad');
    assert.ok(fenceBox.max.y <= 0.121, 'fence stays below the player body');
    const facing = new THREE.Vector3(0, 0, 1).applyQuaternion(model.house.quaternion);
    assert.ok(facing.x < -0.999, 'house door faces west toward pad');
    assert.ok(Math.abs(facing.z) < 1e-6);
    const initialBounds = model.bounds.clone();
    for (const stage of [1, 2, 3, 0]) model.setVisualState({ stage });
    assert.ok(new THREE.Box3().setFromObject(model.group).equals(initialBounds));
    assert.throws(() => createTreatHouseModel({ padRadius: 0 }), TypeError);
    assert.throws(() => createTreatHouseModel({ appearance: { houseScale: -1 } }), TypeError);
  } finally { disposeArtObject(model.group); }
});

test('crow scaling cannot resize or move the supplied surveillance fan', () => {
  const radius = 1.7, angle = Math.PI / 3;
  const watcher = createWatcherModel({ themeLevel: 2, fanRadius: radius, fanAngleRad: angle, appearance: { modelScale: 0.65 } });
  try {
    assert.equal(watcher.figure.name, 'binocular-crow');
    assert.equal(watcher.bell.name, 'watcher-little-bell');
    assert.deepEqual(watcher.body.scale.toArray(), [0.65, 0.65, 0.65]);
    assert.deepEqual(watcher.fan.scale.toArray(), [1, 1, 1]);
    const positions = watcher.fan.geometry.attributes.position;
    assert.equal(positions.getX(0), 0);
    assert.equal(positions.getZ(0), 0);
    for (let i = 1; i < positions.count; i++) {
      assert.ok(Math.abs(Math.hypot(positions.getX(i), positions.getZ(i)) - radius) < 1e-6);
    }
    assert.ok(Math.abs(Math.atan2(positions.getX(1), positions.getZ(1)) + angle / 2) < 1e-6);
    assert.ok(Math.abs(Math.atan2(positions.getX(positions.count - 1), positions.getZ(positions.count - 1)) - angle / 2) < 1e-6);
    // Existing world conversion: map X => world X, map Y => minus world Z.
    const yawMap = -0.62;
    watcher.group.rotation.y = Math.PI / 2 + yawMap;
    const centreDirection = new THREE.Vector3(0, 0, 1).applyQuaternion(watcher.group.quaternion);
    assert.ok(Math.abs(centreDirection.x - Math.cos(yawMap)) < 1e-6);
    assert.ok(Math.abs(centreDirection.z + Math.sin(yawMap)) < 1e-6);
    watcher.setVisualState({ detected: true });
    assert.notEqual(watcher.bell.rotation.z, 0);
    watcher.setVisualState({ detected: false });
    assert.equal(watcher.fan.material.color.getHex(), 0xef786a, 'idle fan remains coral');
    assert.equal(watcher.bell.rotation.z, 0);
    assert.deepEqual(watcher.group.position.toArray(), [0, 0, 0]);
    assert.throws(() => createWatcherModel({ fanRadius: radius, fanAngleRad: angle, appearance: { modelScale: 0 } }), TypeError);
  } finally { disposeArtObject(watcher.group); }
});

test('two spider watchers keep exact 25 degree world fans and independent alert animation', () => {
  const angle = 25 * Math.PI / 180, radius = 1.8;
  const watchers = [0.5, 0.8].map(modelScale => createWatcherModel({
    themeLevel: 3, fanRadius: radius, fanAngleRad: angle, appearance: { modelScale },
  }));
  try {
    for (const watcher of watchers) {
      assert.equal(watcher.figure.name, 'binocular-spider');
      assert.ok(watcher.body.getObjectByName('watcher-teal-thread-spool'));
      const legs = watcher.figure.children.filter(node => node.name.startsWith('spider-leg-'));
      assert.equal(legs.length, 8);
      const vertices = watcher.fan.geometry.attributes.position;
      const first = Math.atan2(vertices.getX(1), vertices.getZ(1));
      const last = Math.atan2(vertices.getX(vertices.count - 1), vertices.getZ(vertices.count - 1));
      assert.ok(Math.abs(first + 12.5 * Math.PI / 180) < 1e-6);
      assert.ok(Math.abs(last - 12.5 * Math.PI / 180) < 1e-6);
      assert.ok(Math.abs(last - first - angle) < 1e-6);
      assert.ok(Math.abs(Math.hypot(vertices.getX(1), vertices.getZ(1)) - radius) < 1e-6);
    }
    const [left, right] = watchers;
    assert.notEqual(left.fan.material, right.fan.material);
    left.setVisualState({ detected: true });
    left.update(0.12); right.update(0.12);
    assert.equal(left.group.userData.detected, true);
    assert.equal(right.group.userData.detected, false);
    assert.notEqual(left.bell.rotation.z, 0);
    assert.equal(right.bell.rotation.z, 0);
    assert.ok(left.figure.position.y > 0);
    assert.equal(right.figure.position.y, 0);
    right.setVisualState({ detected: true });
    left.setVisualState({ detected: false });
    left.update(0.12); right.update(0.12);
    assert.equal(left.bell.rotation.z, 0);
    assert.equal(left.figure.position.y, 0);
    assert.notEqual(right.bell.rotation.z, 0);
    const beforePause = right.bell.rotation.z;
    right.update(0);
    assert.equal(right.bell.rotation.z, beforePause);
  } finally { watchers.forEach(watcher => disposeArtObject(watcher.group)); }
});

test('workshop completion effect requires an explicit trigger and does not change lamp state or pad geometry', () => {
  const model = createTreatHouseModel({ themeLevel: 3, padRadius: 0.3 });
  try {
    assert.ok(model.house.getObjectByName('workshop-roof-clock'));
    assert.ok(model.house.getObjectByName('workshop-soft-thread-web'));
    assert.equal(model.celebration.visible, false);
    model.setVisualState({ stage: 3 });
    model.update(0.3);
    assert.equal(model.celebration.visible, false, 'repeated state alone does not replay effects');
    model.celebrate();
    assert.equal(model.celebration.visible, true);
    model.update(0.3);
    const positions = model.celebration.children.map(node => node.position.toArray());
    model.update(0);
    assert.deepEqual(model.celebration.children.map(node => node.position.toArray()), positions);
    model.update(2);
    assert.equal(model.celebration.visible, false);
    model.setVisualState({ stage: 3 }); model.update(0.3);
    assert.equal(model.celebration.visible, false);
    assert.ok(model.lamps.every(lamp => lamp.material.emissiveIntensity > 0));
    assert.deepEqual(model.pad.position.toArray(), [0, 0, 0]);
    assert.equal(model.pad.getObjectByName('authoritative-treat-pad').geometry.parameters.radius, 0.3);
    model.celebrate(); model.resetCelebration();
    assert.equal(model.celebration.visible, false, 'caller can reset on restart without advancing stage');
  } finally { disposeArtObject(model.group); }
});

test('hourglass floor glow is local artwork with no real light and disappears with the item', () => {
  const item = createHourglassModel();
  try {
    const halo = item.group.getObjectByName('hourglass-floor-glow');
    assert.ok(halo.children.length > 0);
    item.group.traverse(node => assert.ok(!node.isLight));
    for (const part of halo.children) {
      assert.equal(part.material.depthWrite, false);
      assert.equal(part.material.blending, THREE.AdditiveBlending);
    }
    item.setVisualState({ visible: false });
    assert.equal(item.group.visible, false);
  } finally { disposeArtObject(item.group); }
});

test('blanket and base garden skins preserve the same envelope under equal visual placement', () => {
  const garden = getLevelTheme(4).interactions, fortress = getLevelTheme(5).interactions;
  const before = JSON.stringify(garden);
  assert.notEqual(garden.treatById, fortress.treatById);
  for (const [id, mapPosition] of [['treat-2-1', [-1.29, -1.539]], ['treat-4-2', [-3.64, .811]]]) {
    const models = [4, 5].map(themeLevel => {
      const model = createTreatHouseModel({ themeLevel, padRadius: .30,
        // Compare base skin normalization at the unchanged fortress placement.
        // The level 4 wall mount is resolved from session anchors by the adapter,
        // and is tested separately with the combined cottage and cat.
        appearance: { ...fortress.treat, ...fortress.treatById[id],
          progressLights: undefined, houseStyle: undefined } });
      model.group.position.set(mapPosition[0], 0, -mapPosition[1]);
      model.group.updateMatrixWorld(true);
      return model;
    });
    const [old, current] = models;
    try {
      assert.ok(current.house.getObjectByName('fortress-low-quilt-roof'));
      assert.ok(current.house.getObjectByName('fortress-cream-cushion-walls'));
      assert.ok(current.house.getObjectByName('fortress-star-moon-embroidery'));
      assert.ok(current.house.getObjectByName('fortress-little-ghost-badge'));
      assert.ok(!current.house.getObjectByName('mushroom-house-berry-cap'));
      assert.deepEqual(current.house.matrixWorld.elements, old.house.matrixWorld.elements);
      assert.deepEqual(current.door.matrixWorld.elements, old.door.matrixWorld.elements);
      const threshold = model => model.house.localToWorld(new THREE.Vector3(.1, .025, .45)).toArray();
      assert.deepEqual(threshold(current), threshold(old));
      assert.deepEqual(new THREE.Box3().setFromObject(current.house), new THREE.Box3().setFromObject(old.house),
        'normalization preserves the actual envelope, not merely the scale number');
      assert.deepEqual(new THREE.Box3().setFromObject(current.fence), new THREE.Box3().setFromObject(old.fence));
      assert.deepEqual(current.pad.matrixWorld.elements, old.pad.matrixWorld.elements);
      assert.equal(current.pad.getObjectByName('authoritative-treat-pad').geometry.parameters.radius, .30);
      const configured = getLevelTheme(5).interactions;
      assert.equal(current.house.scale.x, (configured.treatById[id] ?? configured.treat).houseScale);
      current.setVisualState({ stage: 3 }); current.celebrate(); current.update(.1);
      assert.equal(current.celebration.visible, false, 'completion must not introduce fireworks');
      assert.ok(current.lamps.every(lamp => lamp.material.emissiveIntensity > 0));
      assert.ok(current.window.material.emissiveIntensity > 0);
      assert.ok(old.lamps.every(lamp => lamp.material.emissiveIntensity === 0));
      assert.equal(old.window.material.emissiveIntensity, 0, 'theme instances have independent state');
    } finally { models.forEach(model => disposeArtObject(model.group)); }
  }
  assert.equal(JSON.stringify(garden), before, 'constructing and completing level 5 cannot mutate level 4 settings');
});

test('reference cottage and crouched cat keep plush features local to the selected art skin', () => {
  const settings = getLevelTheme(4).interactions;
  const house = createTreatHouseModel({ themeLevel: 4, padRadius: .30,
    appearance: { ...settings.treat, ...settings.treatById['treat-4-2'] } });
  const watcher = createWatcherModel({ themeLevel: 4, fanRadius: 1.8, fanAngleRad: Math.PI * 25 / 180,
    // 왼쪽 웹캠 = webcam2(옛 webcam-2-1, 2026-10-14 id 변경). ROS 웹캠 출처와 같은 id다.
    appearance: { ...settings.watcher, ...settings.watcherById['webcam2'] } });
  try {
    for (const name of ['reference-cottage-broad-cream-stem', 'reference-scalloped-raspberry-mushroom-cap',
      'reference-roof-moss-cat-bedding', 'reference-hanging-candy-sign', 'reference-roof-lantern-branch',
      'reference-round-cottage-window-frame', 'reference-door-oval-window-frame']) {
      assert.ok(house.house.getObjectByName(name), name);
    }
    for (const name of ['cottage-cat-crouched-body', 'cottage-cat-plush-head',
      'cottage-cat-golden-binoculars', 'cottage-cat-crooked-felt-witch-hat',
      'cottage-cat-visible-eye--1', 'cottage-cat-visible-eye-1']) {
      assert.ok(watcher.figure.getObjectByName(name), name);
    }
    house.group.updateMatrixWorld(true); watcher.group.updateMatrixWorld(true);
    const cap = house.house.getObjectByName('reference-scalloped-raspberry-mushroom-cap');
    const stem = house.house.getObjectByName('reference-cottage-broad-cream-stem');
    const size = object => new THREE.Box3().setFromObject(object).getSize(new THREE.Vector3());
    assert.ok(size(cap).x > size(stem).x && size(cap).z > size(stem).z, 'cap overhangs the rounded cottage');
    assert.equal(house.house.scale.x, settings.treatById['treat-4-2'].houseScale,
      'the reference sculpt does not solve visibility by changing the placement scale');
    assert.ok(Math.abs(watcher.footHeight - .458) < 1e-6, 'new crouched paws keep the established foot height');
    assert.deepEqual(house.pad.position.toArray(), [0, 0, 0]);
    assert.equal(house.pad.getObjectByName('authoritative-treat-pad').geometry.parameters.radius, .30);
    house.setVisualState({ stage: 3, enabled: false });
    assert.ok(house.lamps.every(lamp => lamp.material.emissiveIntensity === 0));
    assert.equal(house.pad.visible, false);
    house.setVisualState({ stage: 2 });
    assert.deepEqual(house.lamps.map(lamp => lamp.material.emissiveIntensity > 0), [true, true, false]);
    for (const root of [house.house, watcher.figure]) root.traverse(node => assert.ok(!node.isLight));
  } finally { disposeArtObject(house.group); disposeArtObject(watcher.group); }
});

test('sleep-cap watcher preserves the garden fan and binoculars inside the former visual envelope', () => {
  const watchers = [4, 5].map(themeLevel => createWatcherModel({ themeLevel,
    fanRadius: 2.2, fanAngleRad: 25 * Math.PI / 180, appearance: { modelScale: .65 } }));
  const [old, current] = watchers;
  try {
    assert.equal(current.figure.name, 'binocular-sleepy-cat');
    assert.ok(current.body.getObjectByName('watcher-cushion-pedestal'));
    assert.ok(current.figure.getObjectByName('watcher-starry-sleep-cap'));
    assert.deepEqual(current.fan.geometry.attributes.position.array, old.fan.geometry.attributes.position.array);
    assert.deepEqual(current.bell.matrixWorld.elements, old.bell.matrixWorld.elements);
    for (const axis of ['x', 'z']) {
      assert.ok(current.bodyBounds.min[axis] >= old.bodyBounds.min[axis] - 1e-6);
      assert.ok(current.bodyBounds.max[axis] <= old.bodyBounds.max[axis] + 1e-6);
    }
    assert.ok(current.bodyBounds.min.y >= 0);
    assert.ok(current.bodyBounds.max.y <= old.bodyBounds.max.y);
    current.setVisualState({ detected: true }); current.update(.12);
    assert.notEqual(current.bell.rotation.z, 0);
    assert.equal(old.bell.rotation.z, 0, 'alert state stays per watcher');
    current.setVisualState({ detected: false });
    assert.equal(current.bell.rotation.z, 0);
    assert.equal(current.figure.position.y, 0);
  } finally { watchers.forEach(model => disposeArtObject(model.group)); }
});
